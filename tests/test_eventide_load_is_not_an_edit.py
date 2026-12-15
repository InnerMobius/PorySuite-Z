"""Looking at a map is not editing it.

THE BUG (reported 2026-11-25). Open a map in EVENTide, switch to another one,
and "You have unsaved changes to the current map" came up every time -- on a
map the user had only looked at. The prompt itself is right to exist; what was
wrong is that merely loading a map could mark the editor dirty, so the warning
cried wolf and the obvious reflex -- Discard -- became the habit. A warning
that fires when nothing was edited is worse than none, because the one time it
matters it gets dismissed with the rest.

EVENTide marks itself dirty in exactly one place, `_mark_dirty`, which emits
`data_changed`; the main window turns that into the window-modified flag, and
the switch guard reads that flag. `_mark_dirty` is suppressed while
`self._loading` is set. So every path that populates a widget during a load
must run inside that suppression, and this file pins that down from the
outside: load, switch, and browse, then assert the flag is still clear.

It is asserted against the user's REAL maps as well as a throwaway pair,
because the synthetic case passed while the reported one did not -- map
scripts, several pages, borrowed text and external scripts are exactly the
shapes a hand-built fixture leaves out.

WHAT MUST NOT BREAK:

* `_loading` must bracket every widget-populating path reached from a load.
  If a new field is populated outside it, these tests go red.
* `_mark_dirty` stays the ONE writer of dirty state. Were a second appear,
  the switch guard and these tests would disagree about what dirty means.
* The clean -> dirty transition is logged with its origin. That log line is
  how this class of bug gets diagnosed by someone who cannot run a debugger,
  which is everyone reporting it.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core'), os.path.join(_ROOT, 'ui')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets', reason='needs PyQt6')

from PyQt6.QtWidgets import QApplication  # noqa: E402

GAME = os.path.join(_ROOT, 'pokefirered')
REAL_MAPS = os.path.join(GAME, 'data', 'maps')


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """A regression guard that HANGS on a dialog reads as broken plumbing
    rather than as the bug it was written for."""
    import eventide.ui.event_editor_tab as mod
    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(mod.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)


class _StubMainWindow:
    """Just enough main window to carry the modified flag and the log."""

    def __init__(self):
        self.modified = False
        self.messages = []

    def log_message(self, msg):
        self.messages.append(msg)

    def isWindowModified(self):
        return self.modified

    def setWindowModified(self, value):
        self.modified = value


def _tab(root):
    """An Event Editor wired to the flag exactly as the real window wires it."""
    from eventide.ui.event_editor_tab import EventEditorTab
    mw = _StubMainWindow()
    t = EventEditorTab(mw)
    t._root_dir = root
    # eventide/mainwindow.py connects data_changed to setWindowModified(True).
    t.data_changed.connect(lambda: mw.setWindowModified(True))
    return t, mw


_MAP_JSON = {
    "id": "MAP_TOWN", "name": "Town", "layout": "LAYOUT_TOWN",
    "music": "MUS_PALLET", "region_map_section": "MAPSEC_PALLET_TOWN",
    "requires_flash": False, "weather": "WEATHER_NONE",
    "map_type": "MAP_TYPE_TOWN", "allow_cycling": True,
    "allow_escaping": False, "allow_running": True, "show_map_name": True,
    "floor_number": 0, "battle_scene": "MAP_BATTLE_SCENE_NORMAL",
    "connections": [], "warp_events": [], "coord_events": [], "bg_events": [],
    "object_events": [],
}


def _make_map(root, name):
    import pathlib
    d = pathlib.Path(root) / 'data' / 'maps' / name
    d.mkdir(parents=True)
    j = dict(_MAP_JSON)
    j['id'] = f'MAP_{name.upper()}'
    j['name'] = name
    j['object_events'] = [{
        "graphics_id": "OBJ_EVENT_GFX_BOY", "x": 5, "y": 5, "elevation": 3,
        "movement_type": "MOVEMENT_TYPE_FACE_DOWN", "movement_range_x": 0,
        "movement_range_y": 0, "trainer_type": "TRAINER_TYPE_NONE",
        "trainer_sight_or_berry_tree_id": "0",
        "script": f"{name}_EventScript_Boy", "flag": "0",
        "local_id": f"LOCALID_{name.upper()}_BOY"}]
    (d / 'map.json').write_text(json.dumps(j), encoding='utf-8')
    (d / 'scripts.inc').write_text(
        f'{name}_EventScript_Boy::\n\tlock\n\tfaceplayer\n'
        f'\tmsgbox {name}_Text_Hi\n\trelease\n\tend\n', encoding='utf-8')
    (d / 'text.inc').write_text(
        f'{name}_Text_Hi::\n\t.string "Hi$"\n', encoding='utf-8')
    return d


# ─────────────────────────────────────────────────────────────────────────────
# A throwaway project
# ─────────────────────────────────────────────────────────────────────────────

def test_loading_a_map_does_not_mark_it_edited(tmp_path, qapp):
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    assert not mw.modified, (
        'opening a map marked it as having unsaved changes; the switch '
        'prompt will now fire on a map nobody edited')


def test_switching_maps_does_not_mark_them_edited(tmp_path, qapp):
    """The reported path: open one map, go to another."""
    _make_map(tmp_path, 'Town')
    _make_map(tmp_path, 'Village')
    t, mw = _tab(tmp_path)
    t._load_map(tmp_path / 'data' / 'maps' / 'Town')
    mw.modified = False
    t._load_map(tmp_path / 'data' / 'maps' / 'Village')
    assert not mw.modified


def test_browsing_events_does_not_mark_them_edited(tmp_path, qapp):
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    for i in range(len(t._objects)):
        t._on_object_changed(i)
    assert not mw.modified, (
        'selecting an event in the dropdown counted as editing it')


# ─────────────────────────────────────────────────────────────────────────────
# The user's real maps — the shapes a fixture does not have
# ─────────────────────────────────────────────────────────────────────────────

REAL = pytest.mark.skipif(not os.path.isdir(REAL_MAPS),
                          reason='needs the pokefirered data/maps folder')


def _some_real_maps(limit=12):
    import pathlib
    root = pathlib.Path(REAL_MAPS)
    if not root.is_dir():
        return []
    out = [p for p in sorted(root.iterdir()) if (p / 'map.json').is_file()]
    return out[:limit]


@REAL
def test_no_real_map_is_dirty_just_from_being_opened(qapp):
    import pathlib
    maps = _some_real_maps()
    if not maps:
        pytest.skip('no maps in this project')
    t, mw = _tab(pathlib.Path(GAME))
    for d in maps:
        mw.modified = False
        mw.messages.clear()
        t._load_map(d)
        if mw.modified:
            origin = [m for m in mw.messages if 'FIRST UNSAVED CHANGE' in m]
            pytest.fail(f'opening {d.name} marked it edited. '
                        f'{origin[0] if origin else "no origin logged"}')


@REAL
def test_no_real_map_is_dirty_from_browsing_its_events(qapp):
    import pathlib
    maps = _some_real_maps(limit=6)
    if not maps:
        pytest.skip('no maps in this project')
    t, mw = _tab(pathlib.Path(GAME))
    for d in maps:
        t._load_map(d)
        mw.modified = False
        mw.messages.clear()
        for i in range(len(t._objects)):
            t._on_object_changed(i)
            if mw.modified:
                origin = [m for m in mw.messages
                          if 'FIRST UNSAVED CHANGE' in m]
                pytest.fail(
                    f'{d.name}: selecting event #{i} marked it edited. '
                    f'{origin[0] if origin else "no origin logged"}')


# ─────────────────────────────────────────────────────────────────────────────
# The diagnostic that makes the next one of these reportable
# ─────────────────────────────────────────────────────────────────────────────

def test_a_real_edit_still_marks_it_dirty(tmp_path, qapp):
    """The guard must not have been bought by suppressing dirty altogether."""
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    t._mark_dirty()
    assert mw.modified, 'an actual edit no longer registers as unsaved work'


def test_the_log_names_where_the_first_change_came_from(tmp_path, qapp):
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    mw.messages.clear()

    def an_edit_handler():
        t._mark_dirty()

    an_edit_handler()
    lines = [m for m in mw.messages if 'FIRST UNSAVED CHANGE' in m]
    assert lines, 'nothing said what marked the editor dirty'
    assert 'an_edit_handler' in lines[0], (
        f'the log must name the caller, got: {lines[0]}')


def test_only_the_first_change_is_logged(tmp_path, qapp):
    """One line per editing session, not one per keystroke."""
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    mw.messages.clear()
    for _ in range(5):
        t._mark_dirty()
    lines = [m for m in mw.messages if 'FIRST UNSAVED CHANGE' in m]
    assert len(lines) == 1, f'expected one origin line, got {len(lines)}'


def test_the_diagnostic_cannot_break_an_edit(tmp_path, qapp):
    """A diagnostic that can raise is a diagnostic that eats the user's work."""
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False

    def boom(*_a, **_k):
        raise RuntimeError('log panel is gone')

    t._mw.log_message = boom
    t._mark_dirty()
    assert mw.modified, 'a failing log line swallowed the edit itself'


# ─────────────────────────────────────────────────────────────────────────────
# "NULL" is not an identity
# ─────────────────────────────────────────────────────────────────────────────
#
# Switching maps "restores" the event you were on, matched by identity. An
# event with no local_id and `"script": "NULL"` -- which is how map.json spells
# "this event has no script" -- used to key as ('object', 'NULL'), the same in
# every map. 62 of this project's maps can produce it, so switching between any
# two of them landed the user on an unrelated scriptless NPC rather than at the
# start of the map they just opened.

def _ident(**obj):
    from eventide.ui.event_editor_tab import EventEditorTab
    obj.setdefault('_event_type', 'object')
    return EventEditorTab._object_identity(obj)


def test_null_script_is_not_an_identity():
    a = _ident(script='NULL', x=3, y=7)
    assert a != ('object', 'NULL'), 'NULL is the absence of a script, not a name'


def test_two_scriptless_npcs_in_different_maps_are_not_the_same_event():
    a = _ident(script='NULL', x=3, y=7)
    b = _ident(script='NULL', x=11, y=2)
    assert a != b, (
        'two unrelated scriptless NPCs matched each other, so switching maps '
        'jumped to the wrong event')


def test_a_scriptless_npc_still_matches_itself_after_a_reload():
    """The restore has to keep working -- that is what identity is for."""
    assert _ident(script='NULL', x=3, y=7) == _ident(script='NULL', x=3, y=7)


def test_a_named_npc_is_still_keyed_by_its_name():
    assert _ident(local_id='LOCALID_TOWN_BOY', script='NULL', x=1, y=1) == (
        'object', 'LOCALID_TOWN_BOY')


def test_a_scripted_npc_is_still_keyed_by_its_script():
    assert _ident(script='Town_EventScript_Boy', x=1, y=1) == (
        'object', 'Town_EventScript_Boy')


def test_a_placeholder_local_id_falls_through_to_the_script():
    assert _ident(local_id='0', script='Town_EventScript_Boy') == (
        'object', 'Town_EventScript_Boy')


def test_a_null_map_script_identifies_nothing():
    assert _ident(_event_type='map_script', script='NULL') is None


# ─────────────────────────────────────────────────────────────────────────────
# Where the user was is a place in the map they were in
# ─────────────────────────────────────────────────────────────────────────────
#
# Identity cannot be made unique across maps and should not be: a shared map
# script really is one script in many maps (CableClub_OnResume is in every
# Pokemon Center). The rule is narrower — the restore is for RELOADING THE MAP
# YOU ARE IN, after Porymap or a git pull rewrites it under you. Opening a
# DIFFERENT map starts at its first event, because a different map has no
# "where you were" to go back to.

def _add_scriptless_npc(map_dir, x, y):
    """An NPC with no name and no script — `"script": "NULL"` in map.json.

    This is the reported shape: two of these in different maps used to look
    like the same event.
    """
    p = map_dir / 'map.json'
    j = json.loads(p.read_text(encoding='utf-8'))
    j['object_events'].append({
        "graphics_id": "OBJ_EVENT_GFX_MAN", "x": x, "y": y, "elevation": 0,
        "movement_type": "MOVEMENT_TYPE_JOG_IN_PLACE_WATCHFUL",
        "movement_range_x": 0, "movement_range_y": 0,
        "trainer_type": "TRAINER_TYPE_NONE",
        "trainer_sight_or_berry_tree_id": "0",
        "script": "NULL", "flag": "0"})
    p.write_text(json.dumps(j), encoding='utf-8')


def test_opening_a_different_map_starts_at_its_first_event(tmp_path, qapp):
    """Both maps hold a scriptless NPC, as 62 of the real ones do."""
    a = _make_map(tmp_path, 'Town')
    b = _make_map(tmp_path, 'Village')
    _add_scriptless_npc(a, 7, 3)
    _add_scriptless_npc(b, 7, 3)

    t, _mw = _tab(tmp_path)
    t._load_map(a)
    t._on_object_changed(1)                 # sit on Town's scriptless NPC
    assert t._current_obj_idx == 1
    t._load_map(b)
    assert t._current_obj_idx == 0, (
        'switching maps carried the previous map’s selection across; the '
        'user lands on an arbitrary scriptless NPC instead of the start '
        'of the map they just opened')


def test_reloading_the_same_map_keeps_the_user_where_they_were(tmp_path, qapp):
    """The behaviour the restore exists for — it must survive the fix."""
    import pathlib
    d = pathlib.Path(tmp_path) / 'data' / 'maps' / 'Town'
    _make_map(tmp_path, 'Town')
    # Two events so there is somewhere else to be.
    j = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    second = dict(j['object_events'][0])
    second['script'] = 'Town_EventScript_Girl'
    second['local_id'] = 'LOCALID_TOWN_GIRL'
    second['x'] = 9
    j['object_events'].append(second)
    (d / 'map.json').write_text(json.dumps(j), encoding='utf-8')
    (d / 'scripts.inc').write_text(
        'Town_EventScript_Boy::\n\tlock\n\trelease\n\tend\n'
        'Town_EventScript_Girl::\n\tlock\n\trelease\n\tend\n', encoding='utf-8')

    t, _mw = _tab(tmp_path)
    t._load_map(d)
    t._on_object_changed(1)
    assert t._current_obj_idx == 1
    t._load_map(d)                      # the Porymap-saved-under-you case
    assert t._current_obj_idx == 1, (
        'reloading the same map bounced the user off the event they were on')


def _maps_sharing_an_event_key(root, want=4):
    """Stock maps whose events key the same, e.g. the Union Room attendant
    every Pokemon Center's second floor borrows."""
    by_script: dict = {}
    for p in sorted((root / 'data' / 'maps').glob('*/map.json')):
        for o in json.loads(p.read_text(encoding='utf-8')).get(
                'object_events', []):
            if not o.get('local_id') and o.get('script') not in (
                    None, '', '0', 'NULL'):
                by_script.setdefault(o['script'], {})[p.parent] = None
    script, dirs = max(by_script.items(), key=lambda kv: len(kv[1]))
    return script, list(dirs)[:want]


def test_stock_maps_sharing_a_script_never_carry_the_selection_across(
        qapp, vanilla_mirror):
    """The reported shape, over stock maps.

    This used to demand that no two maps hold an event with the same key.
    They legitimately do: one script can be used by an NPC on many maps. What
    matters is that OPENING another map starts at its first event, while
    reloading the same one stays put.
    """
    t, _mw = _tab(vanilla_mirror)
    script, maps = _maps_sharing_an_event_key(vanilla_mirror)
    assert len(maps) >= 2, 'the reference no longer has maps sharing a script'
    key = ('object', script)

    tried = 0
    for here, there in zip(maps, maps[1:]):
        t._load_map(there)
        target = t._find_object_by_identity(key)
        t._load_map(here)
        idx = t._find_object_by_identity(key)
        assert idx >= 0 and target >= 0, f'{script} did not key as {key!r}'
        if target == 0 or idx == 0:
            continue            # landing on 0 would prove nothing
        tried += 1
        t._on_object_changed(idx)
        t._load_map(here)
        assert t._current_obj_idx == idx, 'reloading the same map lost the place'
        t._load_map(there)
        assert t._current_obj_idx == 0, (
            f'{here.name} -> {there.name} restored the selection onto the '
            f'event that shares {script}')
    assert tried, 'every shared event is the first on its map; nothing proven'


# ─────────────────────────────────────────────────────────────────────────────
# The diagnostic has to reach a FILE
# ─────────────────────────────────────────────────────────────────────────────
#
# The window's Log panel is no use to someone who is not already looking at it
# and cannot be talked through finding it. `porysuite/eventide.log` can be
# opened afterwards and sent on, which is the whole point of writing it down.

def test_there_is_an_eventide_log_file_handler():
    import logging
    import eventide.ui.event_editor_tab as mod
    log = logging.getLogger('EVENTide.EventEditor')
    paths = [getattr(h, 'baseFilename', None) for h in log.handlers]
    assert mod._log_path in paths, (
        'the Event Editor has no file handler, so its diagnostics go nowhere '
        f'a user can read them. handlers: {paths}')


def test_the_log_file_sits_beside_the_application_not_in_the_game(
        monkeypatch):
    # In the running app the log sits beside the application. Under the test
    # suite (tests/conftest.py sets PORYSUITE_STATE_DIR) it sits in a scratch
    # folder, so a test run never appends to or rotates the real app's log.
    import os
    import eventide.ui.event_editor_tab as mod
    from core.app_info import state_path
    assert os.path.basename(mod._log_path) == 'eventide.log'
    assert os.path.normcase(mod._log_path) == os.path.normcase(
        state_path('eventide.log'))
    assert os.path.normcase(os.path.dirname(mod._log_path)) != (
        os.path.normcase(str(_ROOT))), (
        'under the test suite the log must NOT be the real app log')
    monkeypatch.delenv('PORYSUITE_STATE_DIR', raising=False)
    real = state_path('eventide.log')
    assert os.path.normcase(os.path.dirname(real)) == os.path.normcase(
        str(_ROOT)), f'the app log must live beside the application: {real}'
    assert 'pokefirered' not in mod._log_path, (
        'nothing of ours belongs in the game tree')


def test_the_first_change_reaches_the_file_with_the_map_name(tmp_path, qapp):
    import logging
    import eventide.ui.event_editor_tab as mod

    written = []

    class _Capture(logging.Handler):
        def emit(self, record):
            written.append(record.getMessage())

    cap = _Capture()
    mod._log.addHandler(cap)
    try:
        a = _make_map(tmp_path, 'Town')
        t, mw = _tab(tmp_path)
        t._load_map(a)
        mw.modified = False
        written.clear()

        def an_edit_handler():
            t._mark_dirty()

        an_edit_handler()
    finally:
        mod._log.removeHandler(cap)

    hits = [m for m in written if 'FIRST UNSAVED CHANGE' in m]
    assert hits, 'nothing was written to the Event Editor log file'
    assert 'Town' in hits[0], f'the line must name the map, got: {hits[0]}'
    assert 'an_edit_handler' in hits[0], (
        f'the line must name the caller, got: {hits[0]}')


def test_the_log_records_no_project_content(tmp_path, qapp):
    """Code positions and a map name. Not the user's scripts or text.

    `core/diag_log.py` exists because two earlier diagnostics quietly wrote a
    running transcript of the project's own data into the app folder. This one
    is on by default, so it must never be that.
    """
    import logging
    import eventide.ui.event_editor_tab as mod

    written = []

    class _Capture(logging.Handler):
        def emit(self, record):
            written.append(record.getMessage())

    cap = _Capture()
    mod._log.addHandler(cap)
    try:
        a = _make_map(tmp_path, 'Town')
        t, mw = _tab(tmp_path)
        t._load_map(a)
        mw.modified = False
        written.clear()
        t._mark_dirty()
    finally:
        mod._log.removeHandler(cap)

    blob = '\n'.join(written)
    for secret in ('Town_EventScript_Boy', 'Town_Text_Hi', 'Hi$',
                   'LOCALID_TOWN_BOY'):
        assert secret not in blob, (
            f'the log leaked project content: {secret!r}')


def test_a_broken_log_file_cannot_swallow_an_edit(tmp_path, qapp):
    import logging
    import eventide.ui.event_editor_tab as mod

    class _Exploding(logging.Handler):
        def emit(self, record):
            raise RuntimeError('disk full')

    bad = _Exploding()
    mod._log.addHandler(bad)
    try:
        a = _make_map(tmp_path, 'Town')
        t, mw = _tab(tmp_path)
        t._load_map(a)
        mw.modified = False
        t._mark_dirty()
    finally:
        mod._log.removeHandler(bad)
    assert mw.modified, 'a failing log handler ate the edit itself'


# ─────────────────────────────────────────────────────────────────────────────
# The actual cause: the mouse wheel was editing the map
# ─────────────────────────────────────────────────────────────────────────────
#
# THE DIAGNOSIS (2026-11-25). The log line the user's own run produced read:
#
#     FIRST UNSAVED CHANGE on Kakariko_Post — <lambda>:8899 < <module>:577
#
# Two frames: the lambda wired to `x_spin.valueChanged`, called straight from
# the Qt event loop. Not during a load — while the window sat idle. The user
# scrolls this panel with a two-finger gesture over Chrome Remote Desktop, and
# the cursor crossing the X box stepped the NPC's position.
#
# So the unsaved-changes warning was telling the truth. The map really had been
# changed — by scrolling past it. The warning was the symptom; the damage was
# characters being moved on maps nobody had edited.
#
# `ui/custom_widgets/scroll_guard.py` has existed for exactly this, and
# CLAUDE.md requires it on every spin box and dropdown in the project. This tab
# imported it and used it on ONE dialog; the Event Properties panel was bare.

def _wheel_at(widget):
    from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
    from PyQt6.QtGui import QWheelEvent
    return QWheelEvent(
        QPointF(widget.rect().center()),
        QPointF(widget.mapToGlobal(widget.rect().center())),
        QPoint(0, -120), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False)


def _scroll_over(widget, times=5):
    from PyQt6.QtWidgets import QApplication
    for _ in range(times):
        QApplication.sendEvent(widget, _wheel_at(widget))


def test_scrolling_over_the_x_box_does_not_move_the_npc(tmp_path, qapp):
    """The reported bug, exactly."""
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    before = t.x_spin.value()
    _scroll_over(t.x_spin)
    assert t.x_spin.value() == before, (
        f'scrolling moved the NPC from x={before} to x={t.x_spin.value()}')
    assert not mw.modified, 'scrolling past the X box marked the map edited'


def test_scrolling_over_the_y_box_does_not_move_the_npc(tmp_path, qapp):
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    before = t.y_spin.value()
    _scroll_over(t.y_spin)
    assert t.y_spin.value() == before
    assert not mw.modified


def test_scrolling_over_the_elevation_box_changes_nothing(tmp_path, qapp):
    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False
    before = t.elev_spin.value()
    _scroll_over(t.elev_spin)
    assert t.elev_spin.value() == before
    assert not mw.modified


def test_every_value_widget_in_the_properties_panel_is_guarded(tmp_path, qapp):
    """Not just the three that were reported.

    A panel is guarded as a whole or not at all — picking off the boxes named
    in one report leaves the next one to be found by a user.
    """
    from PyQt6.QtWidgets import QComboBox, QSpinBox, QDoubleSpinBox, QSlider
    from ui.custom_widgets.scroll_guard import _handles_its_own_wheel

    a = _make_map(tmp_path, 'Town')
    t, mw = _tab(tmp_path)
    t._load_map(a)
    mw.modified = False

    guarded_types = (QComboBox, QSpinBox, QDoubleSpinBox, QSlider)
    unguarded = []
    for w in t.findChildren(tuple(guarded_types)):
        if _handles_its_own_wheel(w):
            continue                      # has its own deliberate wheelEvent
        if isinstance(w, (QSpinBox, QDoubleSpinBox, QSlider)):
            before = w.value()
            _scroll_over(w, times=3)
            if w.value() != before:
                unguarded.append(f'{w.objectName() or type(w).__name__} '
                                 f'({before} -> {w.value()})')
        else:
            before = w.currentIndex()
            _scroll_over(w, times=3)
            if w.currentIndex() != before:
                unguarded.append(f'{w.objectName() or type(w).__name__} '
                                 f'(index {before} -> {w.currentIndex()})')
    assert not unguarded, (
        'the mouse wheel still changes these: ' + ', '.join(unguarded))
    assert not mw.modified, 'scrolling the panel marked the map edited'
