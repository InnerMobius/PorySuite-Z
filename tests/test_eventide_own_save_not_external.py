"""EVENTide must not take its OWN save for an outside change.

THE BUG (found 2026-12-03 in eventide.log). The shared file watcher reports
changes to a map's map.json and scripts.inc so EVENTide can pick up Porymap's
saves. EVENTide's own Save changes the same files, and nothing told the watcher
so (its `mark_our_save` was never called). Half a second after every save, while
the "Saved" box was still open, the watcher reported map.json, then scripts.inc,
and the main window reloaded the map for each: three loads for one save.

THE RULE: the save records what it wrote (a content hash, `core/own_writes`),
and the watcher drops a reported change whose file still holds exactly that.
Anything else -- a different file, or the same file changed again afterwards --
is still reported.

Real QFileSystemWatcher, real EventEditorTab, real main-window handlers, on a
throwaway project in the test's temp folder.
"""
from __future__ import annotations

import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core'), os.path.join(_ROOT, 'ui')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets', reason='needs PyQt6')

from PyQt6.QtWidgets import QApplication  # noqa: E402

from porymap_bridge.shared_file_watcher import SharedFileWatcher  # noqa: E402

MAP_JSON = {
    "id": "MAP_TOWN", "name": "Town", "layout": "LAYOUT_TOWN",
    "music": "MUS_PALLET", "region_map_section": "MAPSEC_PALLET_TOWN",
    "requires_flash": False, "weather": "WEATHER_NONE",
    "map_type": "MAP_TYPE_TOWN", "allow_cycling": True,
    "allow_escaping": False, "allow_running": True, "show_map_name": True,
    "floor_number": 0, "battle_scene": "MAP_BATTLE_SCENE_NORMAL",
    "connections": [], "warp_events": [], "coord_events": [], "bg_events": [],
    "object_events": [{
        "graphics_id": "OBJ_EVENT_GFX_BOY", "x": 5, "y": 5, "elevation": 3,
        "movement_type": "MOVEMENT_TYPE_FACE_DOWN", "movement_range_x": 0,
        "movement_range_y": 0, "trainer_type": "TRAINER_TYPE_NONE",
        "trainer_sight_or_berry_tree_id": "0",
        "script": "Town_EventScript_Boy", "flag": "0",
        "local_id": "LOCALID_TOWN_BOY"}],
}
SCRIPTS = ('Town_EventScript_Boy::\n\tlock\n\tfaceplayer\n'
           '\tmsgbox Town_Text_Hi\n\trelease\n\tend\n')
OUTSIDE = ('Town_EventScript_Boy::\n\tlock\n\tfaceplayer\n'
           '\tmessage Town_Text_Hi\n\twaitmessage\n\trelease\n\tend\n')


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def _spin(app, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


class _StubMainWindow:
    def __init__(self):
        self.modified = False
        self.messages = []

    def log_message(self, msg):
        self.messages.append(msg)

    def isWindowModified(self):
        return self.modified

    def setWindowModified(self, value):
        self.modified = value


@pytest.fixture
def rig(tmp_path, qapp, monkeypatch):
    """Tab + watcher + the real main-window handlers that connect them."""
    import eventide.ui.event_editor_tab as mod
    import suppress_dialog
    from eventide.ui.event_editor_tab import EventEditorTab
    from ui.unified_mainwindow import UnifiedMainWindow

    questions = []
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(mod.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        mod.QMessageBox, 'question',
        staticmethod(lambda *a, **k: questions.append(a) or None))
    # The real "Saved" box is modal, and the watcher's half-second timer
    # fires inside it. Keep the event loop running for as long as a person
    # takes to read it, exactly as dlg.exec() does.
    monkeypatch.setattr(
        suppress_dialog, 'maybe_exec',
        lambda *a, **k: _spin(qapp, 1500) or
        mod.QMessageBox.StandardButton.Ok)

    d = tmp_path / 'data' / 'maps' / 'Town'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP_JSON, indent=2) + '\n',
                                encoding='utf-8')
    (d / 'scripts.inc').write_text(SCRIPTS, encoding='utf-8')
    (d / 'text.inc').write_text('Town_Text_Hi::\n\t.string "Hi$"\n',
                                encoding='utf-8')

    mw = _StubMainWindow()
    tab = EventEditorTab(mw)
    tab._root_dir = tmp_path
    tab._load_map(d)
    tab._confirm_overwrite_external = lambda stale: True

    reloads = []
    real_reload = tab.reload_current_map

    def counting_reload(*a, **k):
        reloads.append(a)
        return real_reload(*a, **k)
    tab.reload_current_map = counting_reload

    main = SimpleNamespace(
        _eventide_window=SimpleNamespace(event_editor_tab=tab),
        _porymap_initiated_load=False,
        log_message=mw.log_message)
    w = SharedFileWatcher(str(tmp_path))
    w.map_json_changed.connect(
        lambda m: UnifiedMainWindow._on_shared_map_changed(main, m))
    w.scripts_changed.connect(
        lambda m: UnifiedMainWindow._on_shared_scripts_changed(main, m))
    w.start()
    _spin(qapp, 200)
    yield SimpleNamespace(tab=tab, mw=mw, dir=d, reloads=reloads,
                          questions=questions, app=qapp, watcher=w)
    w.stop()


def _edit_and_save(r):
    """A real edit (a new command on the Boy's page), then Save."""
    tab = r.tab
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Town_EventScript_Boy')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._add_list_item(('setflag', 'FLAG_TEMP_1'), -1)
    tab._mark_dirty()
    r.mw.modified = True
    tab._on_save()


def _outside_save(path, text):
    time.sleep(0.02)            # a new modification time
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(text)


def test_one_save_causes_no_watcher_reload(rig):
    before = (rig.dir / 'scripts.inc').read_text(encoding='utf-8')
    _edit_and_save(rig)
    _spin(rig.app, 1200)        # and after the box closes
    assert 'setflag FLAG_TEMP_1' in (
        rig.dir / 'scripts.inc').read_text(encoding='utf-8') != before
    assert rig.reloads == [], 'EVENTide reloaded the map it had just saved'
    assert not any('changed externally' in m for m in rig.mw.messages)


def test_unsaved_edits_and_selection_survive_the_save(rig):
    _edit_and_save(rig)
    # The user carries on editing while the watcher's timer is pending.
    page = rig.tab.page_tabs.currentIndex()
    obj = rig.tab._current_obj_idx
    rig.tab._add_list_item(('setflag', 'FLAG_TEMP_2'), -1)
    rig.tab._mark_dirty()
    rig.mw.modified = True
    _spin(rig.app, 1500)
    assert rig.questions == [], 'an External Changes prompt appeared'
    assert rig.reloads == []
    assert rig.mw.modified is True
    assert rig.tab._current_obj_idx == obj
    assert rig.tab.page_tabs.currentIndex() == page


def test_an_outside_save_after_ours_is_still_picked_up(rig):
    _edit_and_save(rig)
    rig.mw.modified = False
    _outside_save(rig.dir / 'scripts.inc', OUTSIDE)
    _spin(rig.app, 1500)
    assert rig.reloads, 'the outside change was swallowed'
    assert rig.tab._changed_on_disk() == []     # it was read back in


def test_an_outside_save_landing_right_after_ours_is_not_swallowed(
        rig, monkeypatch):
    """The other program writes while our "Saved" box is still open, inside
    the watcher's half-second debounce."""
    import suppress_dialog
    import eventide.ui.event_editor_tab as mod
    target = rig.dir / 'scripts.inc'

    def box_then_outside_write(*a, **k):
        _outside_save(target, OUTSIDE)
        _spin(rig.app, 1500)
        return mod.QMessageBox.StandardButton.Ok
    monkeypatch.setattr(suppress_dialog, 'maybe_exec', box_then_outside_write)
    _edit_and_save(rig)
    _spin(rig.app, 300)
    assert rig.reloads, 'an outside save inside the debounce was swallowed'
    assert 'waitmessage' in target.read_text(encoding='utf-8')


def test_an_outside_map_json_save_is_still_picked_up(rig):
    rig.mw.modified = False
    data = dict(MAP_JSON, weather='WEATHER_RAIN')
    _outside_save(rig.dir / 'map.json', json.dumps(data, indent=2) + '\n')
    _spin(rig.app, 1500)
    assert rig.reloads
    assert rig.tab._map_data.get('weather') == 'WEATHER_RAIN'
