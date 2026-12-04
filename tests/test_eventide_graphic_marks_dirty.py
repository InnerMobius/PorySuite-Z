"""Regression guard: changing an event's Graphic must count as an unsaved change.

THE BUG (2026-12-01, reported from real use). In the Event Editor the user set an
object's Graphic with the Browse... button (the sprite gallery), saw the new sprite in
the preview, saved, built -- and the game still showed the old sprite. map.json had
not been written at all.

Why: the Graphic box is an EDITABLE dropdown. Browse (and typing a name) set its
TEXT; on an editable QComboBox that does not move the selected index. Only
`currentIndexChanged` was wired to `_mark_dirty`, so the map never became "changed".
The main window's Save All only calls EVENTide's save when EVENTide reports unsaved
changes, so it skipped the map and nothing reached disk -- silently. The preview, wired
to `currentTextChanged`, kept showing the new sprite, so it looked saved.

THE RULE: any change of the Graphic text the user makes marks the map changed; merely
loading or selecting an event never does ("looking is not editing").
"""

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


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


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
        "script": "Town_EventScript_Boy", "flag": "0"}],
}


class _MainWindow:
    """The two things the tab needs from the real window: a log, and the
    window-modified flag that the real EVENTide window sets on data_changed and
    that Save All reads to decide whether EVENTide has anything to save."""

    def __init__(self):
        self.modified = False
        self.messages = []

    def log_message(self, msg):
        self.messages.append(msg)

    def isWindowModified(self):
        return self.modified

    def setWindowModified(self, value):
        self.modified = value


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    import eventide.ui.event_editor_tab as mod
    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(mod.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)


@pytest.fixture
def tab(tmp_path, qapp):
    from eventide.ui.event_editor_tab import EventEditorTab

    d = tmp_path / 'data' / 'maps' / 'Town'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP_JSON), encoding='utf-8')
    (d / 'scripts.inc').write_text(
        'Town_EventScript_Boy::\n\tlock\n\tfaceplayer\n\trelease\n\tend\n',
        encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    mw = _MainWindow()
    t = EventEditorTab(mw)
    # What eventide/mainwindow.py wires: data_changed -> window modified.
    t.data_changed.connect(lambda: mw.setWindowModified(True))
    t._root_dir = tmp_path
    t._load_map(d)
    t._confirm_overwrite_external = lambda stale: False
    mw.modified = False          # a fresh load is clean
    return t


def _saved_graphic(tab):
    data = json.loads((tab._map_dir / 'map.json').read_text(encoding='utf-8'))
    return data['object_events'][0]['graphics_id']


def test_loading_and_selecting_an_event_is_not_a_change(tab):
    tab.obj_combo.setCurrentIndex(0)
    assert tab.gfx_combo.currentText() == 'OBJ_EVENT_GFX_BOY'
    assert not tab._mw.isWindowModified()


def test_browse_setting_the_graphic_marks_the_map_changed(tab):
    """The reported bug: Browse... calls gfx_combo.setCurrentText."""
    tab.gfx_combo.setCurrentText('OBJ_EVENT_GFX_ITEM_BALL')
    assert tab.gfx_combo.currentText() == 'OBJ_EVENT_GFX_ITEM_BALL'
    assert tab._mw.isWindowModified(), \
        'the new graphic is on screen but the map is not marked changed -- Save All skips it'


def test_typing_a_graphic_marks_the_map_changed(tab):
    tab.gfx_combo.setEditText('OBJ_EVENT_GFX_GIRL')
    assert tab._mw.isWindowModified()


def test_setting_the_same_graphic_again_is_not_a_change(tab):
    tab.gfx_combo.setCurrentText('OBJ_EVENT_GFX_BOY')
    assert not tab._mw.isWindowModified()


def test_a_browsed_graphic_reaches_map_json_on_save(tab):
    tab.gfx_combo.setCurrentText('OBJ_EVENT_GFX_ITEM_BALL')
    # Save All's own gate: it only saves EVENTide when EVENTide says it changed.
    assert tab._mw.isWindowModified()
    tab._on_save()
    assert _saved_graphic(tab) == 'OBJ_EVENT_GFX_ITEM_BALL'
