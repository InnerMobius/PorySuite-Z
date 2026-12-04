"""EVENTide's "Saved <map>." box after Save can be hidden for good.

It blocked the window on every save with no way to turn it off. It now has
"Don't show this again", like the app's other routine messages, and Settings
lists it so it can be turned back on.

The map is invented in the test's temp folder; the settings file is the test
run's throwaway one (conftest starts it with this box hidden).
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
import suppress_dialog  # noqa: E402

KEY = 'eventide_map_saved'


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def shown(monkeypatch):
    """Turn the box back on; record each one shown, and its checkbox."""
    suppress_dialog.suppress(KEY, False)

    class Boxes(list):
        tick = False    # tick "Don't show this again" before OK

    boxes = Boxes()

    def fake_exec(dlg):
        boxes.append(dlg.text())
        if boxes.tick:
            dlg.checkBox().setChecked(True)
        return QMessageBox.StandardButton.Ok.value

    monkeypatch.setattr(QMessageBox, 'exec', fake_exec)
    yield boxes
    suppress_dialog.suppress(KEY, True)


@pytest.fixture
def tab(qapp, tmp_path, monkeypatch):
    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    d = tmp_path / 'data' / 'maps' / 'Town'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps({
        'name': 'Town',
        'object_events': [{
            'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
            'elevation': 3, 'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': 'Town_EventScript_Man', 'flag': '0'}]}),
        encoding='utf-8')
    (d / 'scripts.inc').write_text(
        'Town_EventScript_Man::\n\tlock\n\tfaceplayer\n\trelease\n\tend\n',
        encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t


def test_the_box_is_listed_in_settings():
    assert KEY in suppress_dialog.SUPPRESSIBLE


def test_save_shows_the_box_with_dont_show_again(tab, shown):
    tab._on_save()
    assert shown == ['Saved Town.']


def test_ticking_dont_show_again_hides_it_from_then_on(tab, shown):
    shown.tick = True
    tab._on_save()
    assert suppress_dialog.is_suppressed(KEY)
    tab._on_save()
    assert shown == ['Saved Town.'], 'shown once, then never again'
