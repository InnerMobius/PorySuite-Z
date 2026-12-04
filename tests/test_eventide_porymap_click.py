"""Clicking an event in Porymap selects THAT event in EVENTide.

Porymap reports a click as the event's type, its row in its map.json list, and
its script. An event with no script reports the script as "NULL". EVENTide used
to look the script up first, so "NULL" matched the FIRST scriptless event on the
map: clicking the 23rd object (a scriptless man) selected the 12th (a scriptless
bird), and a second click changed nothing. Its fallback, by type and row, read a
field no event ever had, so it never matched anything.

The row is now what decides; a real script only confirms it, and is the
fallback when EVENTide's rows differ from the file (unsaved added events).

Everything here runs against a map invented in a temp directory.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def _obj(x, script='NULL', gfx='OBJ_EVENT_GFX_MAN'):
    return {'graphics_id': gfx, 'x': x, 'y': 5, 'elevation': 3,
            'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': script, 'flag': '0'}


MAP = {
    'name': 'Town',
    'object_events': [
        _obj(1, 'Town_EventScript_Girl'),
        _obj(2),                      # first scriptless: what "NULL" used to hit
        _obj(3, 'Town_EventScript_Boy'),
        _obj(4),
        _obj(5),                      # the one clicked
    ],
    'warp_events': [{'x': 9, 'y': 9, 'elevation': 0, 'dest_map': 'MAP_TOWN',
                     'dest_warp_id': '0'}],
    'coord_events': [
        {'type': 'trigger', 'x': 6, 'y': 1, 'elevation': 3, 'var': 'VAR_TEMP_1',
         'var_value': '0', 'script': 'Town_EventScript_TriggerA'},
        {'type': 'trigger', 'x': 7, 'y': 1, 'elevation': 3, 'var': 'VAR_TEMP_2',
         'var_value': '0', 'script': 'Town_EventScript_TriggerB'},
    ],
    'bg_events': [{'type': 'sign', 'x': 8, 'y': 2, 'elevation': 0,
                   'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
                   'script': 'Town_EventScript_Sign'}],
}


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

    d = tmp_path / 'data' / 'maps' / 'Town'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text('', encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t


def _shown(tab):
    return tab._objects[tab.obj_combo.currentIndex()]


def test_scriptless_object_selects_its_own_row(tab):
    assert tab.select_event_by_bridge('Object', 4, 'NULL')
    assert _shown(tab) is tab._map_data['object_events'][4]


def test_clicking_another_scriptless_object_moves_the_selection(tab):
    assert tab.select_event_by_bridge('Object', 4, 'NULL')
    assert tab.select_event_by_bridge('Object', 3, '0')
    assert _shown(tab) is tab._map_data['object_events'][3]


@pytest.mark.parametrize('kind,row,label,group', [
    ('Object', 2, 'Town_EventScript_Boy', 'object_events'),
    ('Trigger', 1, 'Town_EventScript_TriggerB', 'coord_events'),
    ('Sign', 0, 'Town_EventScript_Sign', 'bg_events'),
])
def test_each_kind_selects_its_row(tab, kind, row, label, group):
    assert tab.select_event_by_bridge(kind, row, label)
    assert _shown(tab) is tab._map_data[group][row]


def test_rows_out_of_step_fall_back_to_the_script(tab):
    """EVENTide's rows differ from Porymap's (say, an unsaved added event):
    the row holds a different script, so the script decides."""
    assert tab.select_event_by_bridge('Object', 0, 'Town_EventScript_Boy')
    assert _shown(tab) is tab._map_data['object_events'][2]


def test_unknown_row_without_a_script_selects_nothing(tab):
    tab.select_event_by_bridge('Object', 0, 'Town_EventScript_Girl')
    assert not tab.select_event_by_bridge('Object', 40, 'NULL')
    assert _shown(tab) is tab._map_data['object_events'][0]


def test_a_warp_is_not_an_eventide_event(tab):
    assert not tab.select_event_by_bridge('Warp', 0, '')
