"""Saving must never strip the opening checks of a script in a shared file.

THE BUG (found 2026-11-30, by a whole-project sweep). Open a map, click
through its events, press Save. No edit. On some maps a script in a SHARED
file was rewritten with its opening ``goto_if_set FLAG, ..._AlreadyDone``
line gone. In the game the "already done" branch is then never taken: a
move tutor teaches its move again and again, a one-time gift is handed out
every time.

WHY. A script that opens with condition jumps is shown as condition PAGES;
the jumps are lifted out of the page's command list. The map's own save puts
them back when it writes. The shared-file save did not: it took the page's
commands as they stood (jumps lifted out), compared them with the file (jumps
present), saw a "change" nobody made, and wrote it. It also had no "only if
the user edited it" rule, so looking was enough.

Measured on the vanilla reference (every map: load, select every event, Save,
compare the whole tree, put it back): 29 maps rewrote three shared files —
the cable club room setup on all 20 maps that use it, eight move tutors, the
VS Seeker woman.

THE RULES pinned here, the same two the map's own file follows:

* VERBATIM UNLESS EDITED — a shared script is written only for an event the
  user actually edited;
* WHAT IS WRITTEN HAS ITS CHECKS — an edited script goes back with the lifted
  jumps put back, by the same flattening the map save uses;

and one consequence:

* a shared script the pages CANNOT reproduce exactly (a check sitting between
  ``lock`` and ``faceplayer``, a branch that repeats the lock) is a Raw Page,
  like a local script of that kind, so an edit never quietly reshapes a file
  the rest of the project uses.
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


# ── a small project: a plaza whose people all run shared scripts ─────────

TUTORS = (
    '@ People who teach something once.\n'
    'Tutor_EventScript_Guide::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tgoto_if_set FLAG_GOT_PRIZE, Tutor_EventScript_GuideDone\n'
    '\tmsgbox Tutor_Text_Offer\n'
    '\tsetflag FLAG_GOT_PRIZE                       @ only once\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_GuideDone::\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    '@ Two checks, two different answers.\n'
    'Tutor_EventScript_Twins::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tgoto_if_set FLAG_TWIN_ONE, Tutor_EventScript_TwinsOne\n'
    '\tgoto_if_unset FLAG_TWIN_TWO, Tutor_EventScript_TwinsTwo\n'
    '\tmsgbox Tutor_Text_Offer\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_TwinsOne::\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_TwinsTwo::\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    '@ The check sits BETWEEN lock and faceplayer.\n'
    'Tutor_EventScript_Sentry::\n'
    '\tlock\n'
    '\tgoto_if_set FLAG_SENTRY, Tutor_EventScript_SentryDone\n'
    '\tfaceplayer\n'
    '\tmsgbox Tutor_Text_Offer\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_SentryDone::\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    '@ The other branch locks again.\n'
    'Tutor_EventScript_Usher::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tgoto_if_set FLAG_USHER, Tutor_EventScript_UsherDone\n'
    '\tmsgbox Tutor_Text_Offer\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_UsherDone::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
)

# A map script that picks a handler from several values of one variable,
# two of them sharing a handler.
HALL = (
    'Hall_OnLoad::\n'
    '\tgoto_if_eq VAR_HALL_STATE, 1, Hall_EventScript_FromArena\n'
    '\tgoto_if_eq VAR_HALL_STATE, 2, Hall_EventScript_FromArena\n'
    '\tgoto_if_eq VAR_HALL_STATE, 3, Hall_EventScript_FromShop\n'
    '\tend\n'
    '\n'
    'Hall_EventScript_FromArena::\n'
    '\tcall Hall_EventScript_OpenGate\n'
    '\tend\n'
    '\n'
    'Hall_EventScript_FromShop::\n'
    '\tsetmetatile 1, 1, 5, 0\n'
    '\tend\n'
    '\n'
    'Hall_EventScript_OpenGate::\n'
    '\tsetmetatile 9, 3, 4, 0\n'
    '\treturn\n'
)

PLAZA_SCRIPTS = (
    'Plaza_MapScripts::\n'
    '\tmap_script MAP_SCRIPT_ON_LOAD, Hall_OnLoad\n'
    '\t.byte 0\n'
    '\n'
    'Plaza_EventScript_Sign::\n'
    '\tmsgbox Plaza_Text_Sign, MSGBOX_SIGN\n'
    '\tend\n'
)

TUTORS_INC = 'data/scripts/tutors.inc'
HALL_INC = 'data/scripts/hall.inc'
PLAZA_INC = 'data/maps/Plaza/scripts.inc'

GUIDE_CHECK = '\tgoto_if_set FLAG_GOT_PRIZE, Tutor_EventScript_GuideDone\n'


def _npc(script, x):
    return {'type': 'object', 'graphics_id': 'OBJ_EVENT_GFX_MAN',
            'x': x, 'y': 1, 'elevation': 3,
            'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': script, 'flag': '0'}


PLAZA_MAP = {
    'name': 'Plaza',
    'object_events': [
        _npc('Tutor_EventScript_Guide', 1),
        _npc('Tutor_EventScript_Twins', 2),
        _npc('Tutor_EventScript_Sentry', 3),
        _npc('Tutor_EventScript_Usher', 4),
    ],
    'warp_events': [], 'coord_events': [],
    'bg_events': [{'type': 'sign', 'x': 1, 'y': 5, 'elevation': 0,
                   'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
                   'script': 'Plaza_EventScript_Sign'}],
}


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


def _project(root):
    _write(root / 'asm' / 'macros' / 'event.inc',
           '\t.macro msgbox text:req, type=0\n\t.endm\n')
    plaza = root / 'data' / 'maps' / 'Plaza'
    _write(plaza / 'map.json', json.dumps(PLAZA_MAP, indent=2) + '\n')
    _write(plaza / 'scripts.inc', PLAZA_SCRIPTS)
    _write(plaza / 'text.inc',
           'Plaza_Text_Sign::\n\t.string "PLAZA$"\n')
    _write(root / 'data' / 'scripts' / 'tutors.inc', TUTORS)
    _write(root / 'data' / 'scripts' / 'hall.inc', HALL)
    _write(root / 'data' / 'text' / 'tutors.inc',
           'Tutor_Text_Offer::\n\t.string "Shall I teach you?$"\n\n'
           'Tutor_Text_Done::\n\t.string "I taught you already.$"\n')
    return plaza


class _StubMW:
    def __init__(self):
        self.logs = []

    def log_message(self, msg, *a, **k):
        self.logs.append(str(msg))

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


@pytest.fixture
def boxes(monkeypatch):
    """Every message box the editor raises, instead of a real dialog."""
    seen: list = []

    def _box(kind):
        def f(*a, **k):
            seen.append((kind, ' | '.join(str(x) for x in a[1:3])))
            return QMessageBox.StandardButton.Yes
        return staticmethod(f)

    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(eet.QMessageBox, name, _box(name), raising=False)
    return seen


def _open(root, map_dir):
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    mw = _StubMW()
    mw.project_dir = str(root)
    tab = eet.EventEditorTab(mw)
    tab._root_dir = root
    tab._load_map(map_dir)
    return tab


@pytest.fixture
def plaza(qapp, tmp_path, boxes):
    d = _project(tmp_path)
    return _open(tmp_path, d), tmp_path


def _select(tab, script):
    hits = [i for i, o in enumerate(tab._objects)
            if o.get('script') == script]
    assert hits, f'{script} is not on this map'
    i = hits[0]
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab._objects[i]


def _select_every_event(tab):
    for i in range(len(tab._objects)):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False


def _tree(root):
    out = {}
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, 'rb') as fh:
                out[os.path.relpath(p, root).replace('\\', '/')] = fh.read()
    return out


def _changed(before, after):
    return sorted(p for p in set(before) | set(after)
                  if before.get(p) != after.get(p))


def _insert_before_end(tab, obj, cmd, page=0):
    """What adding a command in the list does: it goes into the page, and
    the editor marks the event as edited."""
    pg = obj['_pages'][page]
    cmds = list(pg['commands'])
    idx = next(i for i, c in enumerate(cmds) if c and c[0] == 'end')
    cmds.insert(idx, cmd)
    pg['commands'] = cmds
    tab._display_object(tab._current_obj_idx)
    tab._loading = False
    tab._mark_dirty()


def _lines(data: bytes) -> list:
    """A file's commands, one per line, without layout or comments."""
    out = []
    for line in data.decode('utf-8').splitlines():
        line = line.split('@', 1)[0].strip()
        if line:
            out.append(' '.join(line.split()))
    return out


def _line_delta(before: bytes, after: bytes):
    """(removed, added) command lines between two versions of a file."""
    import difflib
    removed, added = [], []
    for d in difflib.ndiff(_lines(before), _lines(after)):
        if d.startswith('- '):
            removed.append(d[2:])
        elif d.startswith('+ '):
            added.append(d[2:])
    return removed, added


MARK = ('setvar', 'VAR_0x8004, 77')
MARK_TEXT = 'setvar VAR_0x8004, 77'


# ── 0. the premise: the check is shown as a page, not as a command ───────

def test_an_opening_check_is_lifted_into_a_condition_page(plaza):
    """Why the old comparison saw a change nobody made."""
    tab, _root = plaza
    obj = _select(tab, 'Tutor_EventScript_Guide')
    assert not obj.get('_raw_mode')
    assert len(obj['_pages']) == 2
    shown = [c for p in obj['_pages'] for c in p['commands']]
    assert not any(c and str(c[0]).startswith('goto_if_set') for c in shown)
    # ...while what was read from the file has it.
    read = tab._external_baseline['Tutor_EventScript_Guide']
    assert any(c and c[0] == 'goto_if_set' for c in read)


# ── 1. verbatim unless edited ────────────────────────────────────────────

def test_looking_at_every_event_and_saving_changes_no_file(plaza):
    tab, root = plaza
    before = _tree(root)
    _select_every_event(tab)
    tab._on_save()
    assert _changed(before, _tree(root)) == []


def test_saving_straight_after_opening_changes_no_file(plaza):
    tab, root = plaza
    before = _tree(root)
    tab._on_save()
    assert _changed(before, _tree(root)) == []


def test_editing_another_event_leaves_shared_scripts_alone(plaza):
    """An edit to the sign is an edit to the sign."""
    tab, root = plaza
    before = _tree(root)
    _select_every_event(tab)
    sign = _select(tab, 'Plaza_EventScript_Sign')
    _insert_before_end(tab, sign, MARK)
    tab._on_save()
    assert _changed(before, _tree(root)) == [PLAZA_INC]


def test_a_shared_script_is_written_only_for_an_edited_event(plaza):
    """A page that differs from the file WITHOUT an edit is the editor's
    own doing (that is what lifting a check is), never the user's. It is
    not written."""
    tab, root = plaza
    before = _tree(root)
    obj = _select(tab, 'Tutor_EventScript_Guide')
    page = obj['_pages'][0]
    kept = [c for c in page['commands'] if not (c and c[0] == 'setflag')]
    assert len(kept) < len(page['commands']), 'the copy does differ'
    page['commands'] = kept
    tab._save_external_scripts()
    assert _changed(before, _tree(root)) == []


# ── 2. an edit goes back WITH its checks ─────────────────────────────────

def test_editing_a_gated_script_keeps_its_check(plaza):
    tab, root = plaza
    before = _tree(root)
    obj = _select(tab, 'Tutor_EventScript_Guide')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [TUTORS_INC]
    assert GUIDE_CHECK.encode() in after[TUTORS_INC], (
        'the "already done" check was stripped by an edit')
    removed, added = _line_delta(before[TUTORS_INC], after[TUTORS_INC])
    assert (removed, added) == ([], [MARK_TEXT])


def test_the_edit_lands_in_the_main_branch_after_the_check(plaza):
    tab, root = plaza
    obj = _select(tab, 'Tutor_EventScript_Guide')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    block = (root / TUTORS_INC).read_text(encoding='utf-8').split(
        'Tutor_EventScript_Guide::', 1)[1].split('::', 1)[0]
    order = [l.split('@')[0].split()[0] for l in block.splitlines()
             if l.split('@')[0].strip() and '::' not in l
             and not l.startswith('Tutor_')]
    assert order[:3] == ['lock', 'faceplayer', 'goto_if_set']
    assert order.index('setvar') > order.index('goto_if_set')


def test_editing_the_already_done_branch_keeps_the_check(plaza):
    tab, root = plaza
    before = _tree(root)
    obj = _select(tab, 'Tutor_EventScript_Guide')
    done = next(i for i, p in enumerate(obj['_pages'])
                if p.get('_label') == 'Tutor_EventScript_GuideDone')
    _insert_before_end(tab, obj, MARK, page=done)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [TUTORS_INC]
    assert GUIDE_CHECK.encode() in after[TUTORS_INC]
    removed, added = _line_delta(before[TUTORS_INC], after[TUTORS_INC])
    assert (removed, added) == ([], [MARK_TEXT])
    done_block = after[TUTORS_INC].decode().split(
        'Tutor_EventScript_GuideDone::', 1)[1].split('::', 1)[0]
    assert MARK_TEXT in done_block


def test_editing_a_script_with_two_checks_keeps_both(plaza):
    tab, root = plaza
    before = _tree(root)
    obj = _select(tab, 'Tutor_EventScript_Twins')
    assert not obj.get('_raw_mode')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [TUTORS_INC]
    removed, added = _line_delta(before[TUTORS_INC], after[TUTORS_INC])
    assert (removed, added) == ([], [MARK_TEXT])


def test_an_edit_keeps_the_files_comments(plaza):
    tab, root = plaza
    obj = _select(tab, 'Tutor_EventScript_Guide')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    text = (root / TUTORS_INC).read_text(encoding='utf-8')
    for note in ('@ People who teach something once.', '@ only once',
                 '@ Two checks, two different answers.',
                 '@ The check sits BETWEEN lock and faceplayer.'):
        assert note in text


def test_saved_edit_reloads_as_the_same_pages(plaza):
    """What was written is what the editor reads back: the check is still
    a condition page and the new command is still in the main branch."""
    tab, root = plaza
    obj = _select(tab, 'Tutor_EventScript_Guide')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    again = _open(root, root / 'data' / 'maps' / 'Plaza')
    obj2 = _select(again, 'Tutor_EventScript_Guide')
    assert [p.get('_label') for p in obj2['_pages']] == [
        'Tutor_EventScript_Guide', 'Tutor_EventScript_GuideDone']
    assert MARK in [tuple(c) for c in obj2['_pages'][0]['commands']]
    # ...and that reloaded state is itself stable.
    before = _tree(root)
    _select_every_event(again)
    again._on_save()
    assert _changed(before, _tree(root)) == []


# ── 3. a map script with several checks ──────────────────────────────────

def test_a_map_script_with_several_checks_survives_a_save(plaza):
    """The shape of the worst damage: every check gone and another
    script's body in their place."""
    tab, root = plaza
    assert 'Hall_OnLoad' in tab._external_script_labels
    before = _tree(root)
    _select_every_event(tab)
    tab._on_save()
    after = _tree(root)
    assert after[HALL_INC] == before[HALL_INC]
    assert _changed(before, after) == []


# ── 4. a shared script the pages cannot reproduce is a Raw Page ──────────

@pytest.mark.parametrize('script', [
    'Tutor_EventScript_Sentry',     # check between lock and faceplayer
    'Tutor_EventScript_Usher',      # the other branch locks again
])
def test_a_shared_script_the_pages_cannot_reproduce_is_a_raw_page(
        plaza, script):
    tab, _root = plaza
    obj = _select(tab, script)
    assert obj.get('_raw_mode'), (
        'an edit would have reshaped a script the whole project uses')
    shown = tab._raw_view.toPlainText()
    assert f'{script}::' in shown and 'goto_if_set' in shown
    assert 'data/scripts/tutors.inc' in tab._raw_explain.text()
    assert tab._render_event_raw(obj)


@pytest.mark.parametrize('script', [
    'Tutor_EventScript_Guide', 'Tutor_EventScript_Twins',
])
def test_a_shared_script_the_pages_do_reproduce_stays_ordinary(plaza, script):
    """The guard on the rule above: an ordinary gated script must NOT be
    pushed into a Raw Page."""
    tab, _root = plaza
    obj = _select(tab, script)
    assert not obj.get('_raw_mode')
    assert tab._borrowed_blocks_that_differ(obj) == {}


def test_a_message_bearing_shared_script_is_not_called_different(plaza):
    """Message words are filled in after the script is read; they must not
    make a script look changed (that once turned 37 ordinary events into
    Raw Pages)."""
    tab, _root = plaza
    for script in ('Tutor_EventScript_Guide', 'Tutor_EventScript_Twins'):
        obj = _select(tab, script)
        words = [c[2] for p in obj['_pages'] for c in p['commands']
                 if c and c[0] == 'message' and len(c) > 2]
        assert any(words), 'the premise: the words were filled in'
        assert tab._borrowed_blocks_that_differ(obj) == {}, script
    read = tab._external_baseline['Tutor_EventScript_GuideDone']
    key = tab._borrowed_compare_key
    filled = [('message', c[1], 'words', *c[3:])
              if c and c[0] == 'message' else c for c in read]
    assert key(filled) == key(read)
    assert key(read + [('nop',)]) != key(read)


# ── 5. the real thing: the vanilla maps that lost their checks ───────────

_VANILLA = os.environ.get(
    'EVENTIDE_VANILLA_ROOT', r'C:\GBA\READONLYREFERENCE\pokefirered')

requires_vanilla = pytest.mark.skipif(
    not os.path.isdir(os.path.join(_VANILLA, 'data', 'maps')),
    reason='needs the vanilla FireRed reference tree')


# `vanilla_mirror` (a private copy of the reference) comes from conftest.py.


def _put_back(root, before, changed):
    """The mirror is shared by this module's tests: whatever one of them
    changed is restored, so a failure cannot hide or fake the next one."""
    for rel in changed:
        path = os.path.join(str(root), rel)
        if rel in before:
            with open(path, 'wb') as fh:
                fh.write(before[rel])
        else:
            os.remove(path)


@requires_vanilla
@pytest.mark.parametrize('map_name,owner,check', [
    ('CeladonCity_PokemonCenter_2F', 'data/scripts/cable_club.inc',
     'goto_if_eq VAR_CABLE_CLUB_STATE, USING_SINGLE_BATTLE, '
     'EventScript_OnLoadFromColosseum'),
    ('FuchsiaCity', 'data/scripts/move_tutors.inc',
     'goto_if_set FLAG_TUTOR_SUBSTITUTE, EventScript_SubstituteTaught'),
    ('VermilionCity_PokemonCenter_1F', 'data/event_scripts.s',
     'goto_if_set FLAG_GOT_VS_SEEKER, '
     'VermilionCity_PokemonCenter_1F_EventScript_ExplainVSSeeker'),
])
def test_vanilla_maps_that_lost_their_checks(qapp, boxes, vanilla_mirror,
                                             map_name, owner, check):
    before = _tree(vanilla_mirror)
    assert check.encode() in before[owner]
    tab = _open(vanilla_mirror, vanilla_mirror / 'data' / 'maps' / map_name)
    _select_every_event(tab)
    tab._on_save()
    changed = _changed(before, _tree(vanilla_mirror))
    _put_back(vanilla_mirror, before, changed)
    assert changed == []


@requires_vanilla
def test_editing_a_vanilla_move_tutor_keeps_its_check(qapp, boxes,
                                                      vanilla_mirror):
    owner = 'data/scripts/move_tutors.inc'
    before = _tree(vanilla_mirror)
    tab = _open(vanilla_mirror, vanilla_mirror / 'data' / 'maps' / 'FuchsiaCity')
    obj = _select(tab, 'FuchsiaCity_EventScript_SubstituteTutor')
    assert not obj.get('_raw_mode')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    after = _tree(vanilla_mirror)
    changed = _changed(before, after)
    _put_back(vanilla_mirror, before, changed)
    assert changed == [owner]
    removed, added = _line_delta(before[owner], after[owner])
    assert (removed, added) == ([], [MARK_TEXT])
