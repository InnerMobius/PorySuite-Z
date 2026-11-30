"""Adding, editing, deleting or switching pages must never lose commands.

Phase 0 of docs/EVENTIDE_PAGES_REDESIGN_PLAN.md. The 2026-11-25 pipeline audit
traced a silent data-loss path: New Page appends a page with no conditions,
which makes it a DEFAULT page, and the save loop writes EVERY default page
under the entry label — so with condition pages present, the blank page's
(empty) block replaces Page 1's block in the save map. Page 1's commands are
gone from disk after one save.

The fix: only the FIRST default page is the event's entry. Any later
condition-less page is written under its own label, commands untouched —
unreachable until it gets a condition, but never destructive.

These tests drive the REAL load → page ops → _on_save → disk → reload cycle.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'script': 'Woods_EventScript_Man'},
    ],
}

# An NPC with one condition page (flag set -> Flagged) and a default body.
SCRIPTS_WITH_CONDITION_PAGE = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Flagged\n'
    '\tsetflag FLAG_0x002\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man_Flagged::\n'
    '\tsetflag FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
)

# The same NPC with no condition pages at all.
SCRIPTS_PLAIN = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tsetflag FLAG_0x002\n'
    '\trelease\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, scripts_text, monkeypatch):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text(scripts_text, encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select_man(tab):
    for i, o in enumerate(tab._objects):
        if o.get('script') == 'Woods_EventScript_Man':
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return i
    raise AssertionError('Man not found')


def _scripts_text(d):
    return (d / 'scripts.inc').read_text(encoding='utf-8')


# ── THE bug: a blank New Page erased Page 1 on save ──────────────────────

def test_a_blank_new_page_does_not_erase_page_one(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_CONDITION_PAGE,
                       monkeypatch)
    idx = _select_man(tab)
    assert len(tab._objects[idx]['_pages']) == 2, 'fixture should page-split'
    tab._on_add_page()
    tab._on_save()
    text = _scripts_text(d)
    assert 'setflag FLAG_0x002' in text, (
        "Page 1's body vanished from scripts.inc after saving with a blank "
        'new page present')
    assert 'goto_if_set FLAG_0x001' in text, (
        "the condition chain driving page 2 vanished")
    assert 'setflag FLAG_0x003' in text, "page 2's body vanished"


def test_page_one_survives_a_full_reload_cycle(qapp, tmp_path, monkeypatch):
    """Not just bytes on disk: the commands come back as pages."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_CONDITION_PAGE,
                       monkeypatch)
    _select_man(tab)
    tab._on_add_page()
    tab._on_save()
    idx = _select_man(tab)  # _on_save reloads the map
    pages = tab._objects[idx]['_pages']
    all_cmds = [c for p in pages for c in p.get('commands', [])]
    assert ('setflag', 'FLAG_0x002') in all_cmds
    assert ('setflag', 'FLAG_0x003') in all_cmds


def test_blank_page_without_condition_pages_is_harmless(qapp, tmp_path,
                                                        monkeypatch):
    """The no-condition-pages shape wrote an unreachable orphan before; it
    must at minimum keep Page 1 intact."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_PLAIN, monkeypatch)
    _select_man(tab)
    tab._on_add_page()
    tab._on_save()
    assert 'setflag FLAG_0x002' in _scripts_text(d)


def test_commands_put_on_the_new_page_survive_too(qapp, tmp_path,
                                                  monkeypatch):
    """Never erase the OLD page, and never drop the NEW page's commands."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_CONDITION_PAGE,
                       monkeypatch)
    _select_man(tab)
    tab._on_add_page()
    # _on_add_page displays the new page; add the command the way the UI
    # does, so _collect_current picks it up from the live list.
    tab._add_list_item(('setflag', 'FLAG_0x004'), -1)
    tab._on_save()
    text = _scripts_text(d)
    assert 'setflag FLAG_0x002' in text
    assert 'setflag FLAG_0x004' in text


# ── the other page operations ────────────────────────────────────────────

def test_deleting_a_page_keeps_the_others(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_CONDITION_PAGE,
                       monkeypatch)
    idx = _select_man(tab)
    tab._on_add_page()
    pages = tab._objects[idx]['_pages']
    pages.pop()  # drop the blank page again (as _on_del_page does)
    tab._on_save()
    text = _scripts_text(d)
    assert 'setflag FLAG_0x002' in text
    assert 'setflag FLAG_0x003' in text


def test_every_known_conditional_jump_is_followed(qapp):
    """Every goto_if_*/call_if_* variant the backend knows must be followed
    by _extract_goto_target — a sub-label reachable only through an
    unfollowed variant is invisible to page merging and is NOT written on
    save (the call_if_le / call_if_gt gap, BUGS.md 2026-11-25).

    The variant list is derived from the backend's own tables, so a variant
    added there later is covered here automatically."""
    from eventide.backend import eventide_utils as eu

    goto_variants = set(eu._NEGATE_GOTO.keys()) | set(eu._NEGATE_GOTO.values())
    call_variants = {eu._GOTO_TO_CALL[g] for g in eu._GOTO_TO_CALL}

    class _Shim:
        _extract_goto_target = eet.EventEditorTab._extract_goto_target

    shim = _Shim()
    for cmd in sorted(goto_variants | call_variants):
        if cmd.endswith(('_set', '_unset')):
            split = (cmd, 'FLAG_0x001', 'Woods_EventScript_Target')
            generic = (cmd, 'FLAG_0x001, Woods_EventScript_Target')
        else:
            split = (cmd, 'VAR_0x4001', '1', 'Woods_EventScript_Target')
            generic = (cmd, 'VAR_0x4001, 1, Woods_EventScript_Target')
        for tup in (split, generic):
            got = shim._extract_goto_target(tup)
            assert got == 'Woods_EventScript_Target', (
                f'{cmd} target not followed for shape {tup!r} (got {got!r}) '
                f'— its sub-label would silently drop from saves')


def test_a_call_if_le_sublabel_is_merged_into_the_page(qapp, tmp_path,
                                                       monkeypatch):
    """The behavioral half: the body behind a call_if_le must appear in the
    page view (and therefore in the save map)."""
    scripts = (
        'Woods_EventScript_Man::\n'
        '\tsetvar VAR_0x4001, 2\n'
        '\tcall_if_le VAR_0x4001, 3, Woods_EventScript_Man_Low\n'
        '\trelease\n'
        '\tend\n'
        '\n'
        'Woods_EventScript_Man_Low::\n'
        '\tsetflag FLAG_0x005\n'
        '\treturn\n'
    )
    tab, d = _make_tab(qapp, tmp_path, scripts, monkeypatch)
    idx = _select_man(tab)
    pages = tab._objects[idx]['_pages']
    all_cmds = [c for p in pages for c in p.get('commands', [])]
    assert ('setflag', 'FLAG_0x005') in all_cmds, (
        'call_if_le sub-label body missing from the page view')


# ── a previous map's commands must never leak into the next map ──────────

def test_previous_maps_commands_do_not_leak_into_a_hidden_item(
        qapp, tmp_path, monkeypatch):
    """Open map A (sign with commands), switch to map B (hidden item only),
    save B untouched: B's hidden item must not gain a phantom script.

    The command list is not a hidden item's UI — it still holds map A's
    commands when B's hidden item is displayed, and collecting them into
    its page made the save invent `<B>_EventScript_Sign1` and write a
    stray "script" key into B's map.json (found by the untouched-save
    sweep, 2026-11-25)."""
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')

    a = tmp_path / 'data' / 'maps' / 'Meadow'
    a.mkdir(parents=True)
    (a / 'map.json').write_text(json.dumps({
        'name': 'Meadow',
        'bg_events': [{'type': 'sign', 'x': 2, 'y': 2, 'elevation': 0,
                       'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
                       'script': 'Meadow_EventScript_Sign1'}],
    }), encoding='utf-8')
    (a / 'scripts.inc').write_text(
        'Meadow_EventScript_Sign1::\n\tsetflag FLAG_0x001\n\tend\n',
        encoding='utf-8')
    (a / 'text.inc').write_text('', encoding='utf-8')

    b = tmp_path / 'data' / 'maps' / 'Cave'
    b.mkdir(parents=True)
    b_map = {
        'name': 'Cave',
        'bg_events': [{'type': 'hidden_item', 'x': 5, 'y': 5,
                       'elevation': 0, 'item': 'ITEM_POTION',
                       'flag': 'FLAG_HIDDEN_ITEM_CAVE_POTION',
                       'quantity': 1, 'underfoot': False}],
    }
    (b / 'map.json').write_text(json.dumps(b_map), encoding='utf-8')
    (b / 'scripts.inc').write_text('Cave_MapScripts::\n\t.byte 0\n',
                                   encoding='utf-8')
    (b / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(a)
    t._load_map(b)
    t._on_save()

    saved = json.loads((b / 'map.json').read_text(encoding='utf-8'))
    item = saved['bg_events'][0]
    assert 'script' not in item or not item.get('script'), (
        f'hidden item gained a phantom script: {item.get("script")!r}')
    assert 'EventScript_Sign' not in (b / 'scripts.inc').read_text(
        encoding='utf-8')


def test_a_clone_event_survives_open_and_save_untouched(qapp, tmp_path,
                                                        monkeypatch):
    """A clone mirrors an object from another map and may sit at a negative
    border coordinate. Displaying it in the NPC widgets and writing those
    back clamped x (-8 -> 0, physically moving it) and stamped script/flag/
    elevation keys onto it (found by the untouched-save sweep,
    2026-11-25)."""
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Meadow'
    d.mkdir(parents=True)
    clone = {'type': 'clone', 'graphics_id': 'OBJ_EVENT_GFX_CUT_TREE',
             'x': -8, 'y': 12, 'target_local_id': 'LOCALID_TOWN_TREE',
             'target_map': 'MAP_TOWN'}
    (d / 'map.json').write_text(json.dumps({
        'name': 'Meadow', 'object_events': [dict(clone)],
    }), encoding='utf-8')
    (d / 'scripts.inc').write_text('Meadow_MapScripts::\n\t.byte 0\n',
                                   encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    t._on_save()
    saved = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    assert saved['object_events'][0] == clone, (
        f'clone event changed on an untouched save: '
        f'{saved["object_events"][0]}')


# ── two triggers on one tile stay two separate events ────────────────────

STACKED_MAP = {
    'name': 'Woods',
    'coord_events': [
        {'type': 'trigger', 'x': 5, 'y': 5, 'elevation': 0,
         'var': 'VAR_0x4050', 'var_value': '0',
         'script': 'Woods_EventScript_Stage'},
        {'type': 'trigger', 'x': 5, 'y': 5, 'elevation': 0,
         'var': 'VAR_0x4050', 'var_value': '1',
         'script': 'Woods_EventScript_Stage'},
    ],
}

STACKED_SCRIPTS = (
    'Woods_EventScript_Stage::\n'
    '\tsetflag FLAG_0x002\n'
    '\tend\n'
)


def _make_stacked_tab(qapp, tmp_path, monkeypatch, map_data=None):
    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(map_data or STACKED_MAP),
                                encoding='utf-8')
    (d / 'scripts.inc').write_text(STACKED_SCRIPTS, encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def test_stacked_triggers_load_as_one_staged_event(qapp, tmp_path,
                                                   monkeypatch):
    """Same tile + same variable + distinct values is the engine's staging
    shape — since Phase 2 it loads as ONE event whose pages are the stages,
    with a stable identity of its own. Both underlying rows survive intact
    (the save test below proves they both reach disk)."""
    tab, _ = _make_stacked_tab(qapp, tmp_path, monkeypatch)
    trigs = [o for o in tab._objects if o.get('_event_type') == 'coord']
    assert len(trigs) == 1, 'the stack is one event now'
    group = trigs[0]
    rows = group.get('_stage_rows') or []
    assert len(rows) == 2, 'both map.json rows are kept, in stage order'
    assert [r['var_value'] for r in rows] == ['0', '1']
    key = tab._object_identity(group)
    assert key is not None
    assert tab._find_object_by_identity(key) == tab._objects.index(group)


def test_unrelated_same_tile_triggers_keep_distinct_identities(
        qapp, tmp_path, monkeypatch):
    """Two triggers sharing a tile under DIFFERENT variables are unrelated
    events: they must never group, and selection-restore must never confuse
    them."""
    other = json.loads(json.dumps(STACKED_MAP))
    other['coord_events'][1]['var'] = 'VAR_0x40F2'
    tab, _ = _make_stacked_tab(qapp, tmp_path, monkeypatch, map_data=other)
    trigs = [o for o in tab._objects if o.get('_event_type') == 'coord']
    assert len(trigs) == 2, 'different variables never group'
    k0 = tab._object_identity(trigs[0])
    k1 = tab._object_identity(trigs[1])
    assert k0 != k1, 'unrelated triggers collapsed to one identity'
    i0 = tab._find_object_by_identity(k0)
    i1 = tab._find_object_by_identity(k1)
    assert i0 != i1
    assert tab._objects[i0] is trigs[0]
    assert tab._objects[i1] is trigs[1]


def test_saving_keeps_both_stacked_triggers(qapp, tmp_path, monkeypatch):
    tab, d = _make_stacked_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    m = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    events = m.get('coord_events', [])
    assert len(events) == 2, 'a stacked trigger was dropped on save'
    assert {e['var_value'] for e in events} == {'0', '1'}


def test_switching_pages_loses_nothing(qapp, tmp_path, monkeypatch):
    """Display page 2, then page 1, then save — both bodies intact."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_CONDITION_PAGE,
                       monkeypatch)
    idx = _select_man(tab)
    if hasattr(tab, 'page_tabs') and tab.page_tabs.count() > 1:
        tab.page_tabs.setCurrentIndex(1)
        tab.page_tabs.setCurrentIndex(0)
    tab._on_save()
    text = _scripts_text(d)
    assert 'setflag FLAG_0x002' in text
    assert 'setflag FLAG_0x003' in text
