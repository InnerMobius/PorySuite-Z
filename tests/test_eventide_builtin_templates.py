"""EVENTide's built-in New Script templates must write real pokefirered code.

Each template in the New Script menu (NPC Scripts, Signs & BG Events, Map
Scripts, Standard Wrappers, Field Objects, and the Item Ball entry) is applied
through the real editor and SAVED through the real save path into a disposable
project folder. The script text that lands in ``scripts.inc`` is then compared,
line by line, with the shape vanilla pokefirered uses for the same thing.

The vanilla script each expectation copies is named next to it, and lives in
the read-only reference (``data/maps/*/scripts.inc``, ``data/scripts/*.inc``).
Nothing here touches a real project: every map is built under ``tmp_path``.

The user's own "My Templates" store is a separate thing and is not tested here.
"""
from __future__ import annotations

import json
import os
import re

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


NPC = 'Woods_EventScript_Man'
SIGN = 'Woods_EventScript_Sign'
FLAG = 'FLAG_UNUSED_0x020'

MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
         'movement_range_x': 0, 'movement_range_y': 0,
         'trainer_type': 'TRAINER_TYPE_NONE',
         'trainer_sight_or_berry_tree_id': '0',
         'script': NPC, 'flag': '0'},
    ],
    'bg_events': [
        {'type': 'sign', 'x': 4, 'y': 4, 'elevation': 0,
         'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
         'script': SIGN},
    ],
}

SCRIPTS = (
    f'{NPC}::\n'
    '\tmsgbox Woods_Text_Old, MSGBOX_NPC\n'
    '\tend\n'
    '\n'
    f'{SIGN}::\n'
    '\tmsgbox Woods_Text_OldSign, MSGBOX_SIGN\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def __init__(self):
            self.logs = []

        def log_message(self, msg, *a, **k):
            self.logs.append(str(msg))

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    (tmp_path / 'data' / 'scripts').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'data' / 'scripts' / 'item_ball_scripts.inc').write_text(
        '', encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(MAP, indent=2) + '\n',
                                encoding='utf-8', newline='\n')
    (d / 'scripts.inc').write_text(SCRIPTS, encoding='utf-8', newline='\n')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)

    # Pickers the templates open, answered the way a user would.
    monkeypatch.setattr(eet.ConstantsManager, 'ITEMS',
                        ['ITEM_POTION', 'ITEM_NONE'], raising=False)
    monkeypatch.setattr(
        eet.QInputDialog, 'getItem',
        staticmethod(lambda *a, **k: ('Potion  (ITEM_POTION)', True)))
    monkeypatch.setattr(QDialog, 'exec',
                        lambda self, *a, **k: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(eet.ConstantPicker, 'selected_constant',
                        lambda self: 'TRAINER_YOUNGSTER_BEN')
    t._find_unused_flags = lambda count=1: [FLAG][:count]
    return t, d


def _select(tab, script):
    for i, o in enumerate(tab._objects):
        if o.get('script') == script:
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return i, o
    raise AssertionError(f'{script} not found')


def _blocks(text):
    """{label: [command lines, stripped]} for every `Label::` in *text*."""
    out, cur = {}, None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r'^(\w+)::', line)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur and line and not line.startswith('@'):
            out[cur].append(line)
    return out


def _apply_and_save(qapp, tmp_path, monkeypatch, method, target=NPC):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _, obj = _select(tab, target)
    getattr(tab, method)(obj, target)
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    return _blocks(text), tab, d


# ── Expected output, copied from vanilla pokefirered ────────────────────────
# Every entry: template method, the event it is applied to, and the exact
# label blocks it must save. `msgbox X, MSGBOX_DEFAULT` assembles identically
# to vanilla's bare `msgbox X` (MSGBOX_DEFAULT is the macro's default type).

EXPECTED = {
    # ViridianCity_PokemonCenter_1F / PewterCity_EventScript_FatMan shape:
    # lock, faceplayer, msgbox, release, end. (Vanilla's one-line form is
    # `msgbox X, MSGBOX_NPC` + `end`, which does the same lock/face/release
    # inside Std_MsgboxNPC — the long form keeps every step visible.)
    '_create_npc_talker': (NPC, {
        NPC: ['lock', 'faceplayer',
              f'msgbox {NPC}_Text, MSGBOX_DEFAULT', 'release', 'end'],
    }),
    # Owner-approved 2026-11-18: lockall + faceplayer + release (NOT
    # releaseall, which strands a face-player'd NPC). Now with its `end`.
    '_create_npc_cutscene_talker': (NPC, {
        NPC: ['lockall', 'faceplayer',
              f'msgbox {NPC}_Text, MSGBOX_DEFAULT', 'release', 'end'],
    }),
    # data/scripts/trainers.inc Route3_EventScript_Ben.
    '_create_npc_trainer': (NPC, {
        NPC: ['trainerbattle_single TRAINER_YOUNGSTER_BEN, '
              'Woods_Text_BenIntro, Woods_Text_BenDefeat',
              'msgbox Woods_Text_BenPostBattle, MSGBOX_AUTOCLOSE',
              'end'],
    }),
    # OneIsland_KindleRoad_EmberSpa_EventScript_RockSmashMan (lock, faceplayer,
    # goto_if_set, msgbox, giveitem, setflag, release, end + AlreadyGot page)
    # and CeladonCity_Condominiums_1F (giveitem then the bag-full check).
    '_create_npc_item_giver': (NPC, {
        NPC: ['lock', 'faceplayer',
              f'goto_if_set {FLAG}, {NPC}_AlreadyGot',
              f'msgbox {NPC}_Text_Give, MSGBOX_DEFAULT',
              'giveitem ITEM_POTION',
              'goto_if_eq VAR_RESULT, FALSE, EventScript_BagIsFull',
              f'setflag {FLAG}', 'release', 'end'],
        f'{NPC}_AlreadyGot': [
              f'msgbox {NPC}_Text_AlreadyGot, MSGBOX_DEFAULT',
              'release', 'end'],
    }),
    # Same lock / faceplayer / goto_if_set / release / end shape.
    '_create_npc_flag_gated': (NPC, {
        NPC: ['lock', 'faceplayer',
              f'goto_if_set {FLAG}, {NPC}_After',
              f'msgbox {NPC}_Text_Before, MSGBOX_DEFAULT', 'release', 'end'],
        f'{NPC}_After': [
              f'msgbox {NPC}_Text_After, MSGBOX_DEFAULT', 'release', 'end'],
    }),
    # Route1 / PalletTown signs: msgbox X, MSGBOX_SIGN + end.
    '_create_sign_simple': (SIGN, {
        SIGN: [f'msgbox {SIGN}_Text, MSGBOX_SIGN', 'end'],
    }),
    # A BG event has no object: `finditem` would `removeobject VAR_LAST_TALKED`
    # (Std_FindItem) and hide whichever NPC was last spoken to. Sign-style
    # lockall/releaseall (Std_MsgboxSign) around a flag-gated giveitem.
    '_create_sign_hidden_item': (SIGN, {
        SIGN: ['lockall',
               f'goto_if_set {FLAG}, {SIGN}_Empty',
               'giveitem ITEM_POTION',
               'goto_if_eq VAR_RESULT, FALSE, EventScript_BagIsFull',
               f'setflag {FLAG}', 'releaseall', 'end'],
        f'{SIGN}_Empty': ['releaseall', 'end'],
    }),
    # warpdoor = the engine's door-warp command (ScrCmd_warpdoor ->
    # DoDoorWarp); ending as OneIsland's scripted warp does.
    '_create_door_warp': (NPC, {
        NPC: ['lockall', 'warpdoor MAP_PALLET_TOWN, 0', 'waitstate',
              'releaseall', 'end'],
    }),
    # FiveIsland_LostCave_Room10: warp, waitstate, releaseall, end.
    '_create_cave_warp': (NPC, {
        NPC: ['lockall', 'warp MAP_PALLET_TOWN, 0', 'waitstate',
              'releaseall', 'end'],
    }),
    # ViridianCity_PokemonCenter_1F_EventScript_Nurse. EventScript_PkmnCenterNurse
    # ends in `return`, so it must be CALLED, not jumped to.
    '_create_nurse_wrapper': (NPC, {
        NPC: ['lock', 'faceplayer', 'call EventScript_PkmnCenterNurse',
              'release', 'end'],
    }),
    # EventScript_PC does its own lockall ... releaseall / end.
    '_create_pc_wrapper': (NPC, {
        NPC: ['goto EventScript_PC'],
    }),
    # ViridianCity_Mart_EventScript_Clerk + ViridianCity_Mart_Items.
    '_create_mart_wrapper': (NPC, {
        NPC: ['lock', 'faceplayer', f'message {NPC}_Text',
              'waitmessage', f'pokemart {NPC}_Mart',
              f'msgbox {NPC}_Text_Bye, MSGBOX_DEFAULT', 'release', 'end',
              '.align 2'],
        f'{NPC}_Mart': ['.2byte ITEM_POKE_BALL', '.2byte ITEM_POTION',
                        '.2byte ITEM_NONE'],
    }),
    # Vanilla cut trees / smashable rocks / boulders use these shared
    # scripts directly (e.g. CeladonCity map.json "EventScript_CutTree").
    # They begin with their own lockall. `special` cannot run a script.
    '_create_field_cut': (NPC, {NPC: ['goto EventScript_CutTree']}),
    '_create_field_rocksmash': (NPC, {NPC: ['goto EventScript_RockSmash']}),
    '_create_field_strength': (NPC, {
        NPC: ['goto EventScript_StrengthBoulder']}),
}


@pytest.mark.parametrize('method', sorted(EXPECTED))
def test_builtin_template_saves_vanilla_shape(qapp, tmp_path, monkeypatch,
                                              method):
    target, want = EXPECTED[method]
    blocks, _, _ = _apply_and_save(qapp, tmp_path, monkeypatch, method,
                                   target)
    for label, lines in want.items():
        assert label in blocks, f'{method}: {label} was not saved'
        assert blocks[label] == lines, (
            f'{method}: {label} saved as\n  ' + '\n  '.join(blocks[label]))


@pytest.mark.parametrize('method', sorted(EXPECTED))
def test_builtin_template_commands_end_visibly(qapp, tmp_path, monkeypatch,
                                               method):
    """What the user SEES in the command list must already be the whole
    script: every code page ends in end / goto (the writer's silent `end`
    must not be what makes it valid), and lock/faceplayer pair with release."""
    target, _ = EXPECTED[method]
    tab, _ = _make_tab(qapp, tmp_path, monkeypatch)
    _, obj = _select(tab, target)
    getattr(tab, method)(obj, target)
    for page in obj['_pages']:
        heads = [str(c[0]) for c in page['commands'] if c]
        if heads and all(h.startswith('.') for h in heads):
            continue                                    # a data list
        code = [h for h in heads if not h.startswith('.')]
        assert code and code[-1] in ('end', 'goto'), (method, heads)
        if 'faceplayer' in heads:
            assert 'releaseall' not in heads, (method, heads)
        if heads[0] in ('lock', 'lockall') or 'faceplayer' in heads:
            assert {'release', 'releaseall'} & set(heads) or (
                'goto' in heads), (method, heads)
        assert 'special' not in heads or not any(
            str(c[1]).startswith('EventScript_')
            for c in page['commands'] if c and c[0] == 'special'), method


def test_item_ball_template_matches_vanilla(qapp, tmp_path, monkeypatch):
    """data/scripts/item_ball_scripts.inc Route2_EventScript_ItemEther:
    finditem ITEM_X / end, written to the shared item-ball file."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _, obj = _select(tab, NPC)
    obj['graphics_id'] = 'OBJ_EVENT_GFX_ITEM_BALL'
    tab._create_item_ball_script(obj, NPC)
    cmds = [tuple(c) for c in obj['_pages'][0]['commands']]
    assert cmds == [('finditem', 'ITEM_POTION'), ('end',)]


@pytest.mark.parametrize('method', sorted(EXPECTED))
def test_builtin_template_survives_reopen_and_resave(qapp, tmp_path,
                                                     monkeypatch, method):
    """Reopening the saved map, touching the event and saving again must
    write the template's script back exactly as it was (the re-render goes
    through EVENTide's own parse of what it wrote)."""
    target, want = EXPECTED[method]
    _, tab, d = _apply_and_save(qapp, tmp_path, monkeypatch, method, target)
    before = (d / 'scripts.inc').read_text(encoding='utf-8')
    tab2, _ = _make_tab.__wrapped__(qapp, tmp_path, monkeypatch, d) \
        if hasattr(_make_tab, '__wrapped__') else (None, None)
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    tab2 = eet.EventEditorTab(tab._mw)
    tab2._root_dir = tmp_path
    tab2._load_map(d)
    _select(tab2, target)
    tab2._mark_dirty()          # touched: the save re-renders it from the parse
    assert target in tab2._touched_labels
    tab2._on_save()
    after = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert after == before
    blocks = _blocks(after)
    for label, lines in want.items():
        assert blocks.get(label) == lines, (method, label, blocks.get(label))
