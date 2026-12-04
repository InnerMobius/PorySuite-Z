"""EVENTide's warp box: a warp goes to a numbered warp OR a tile, never both.

The game's `warp MAP, N, X, Y` uses warp N and never looks at X/Y, and every
map with a warp has a warp 0, so the editor showing (and writing) both meant
coordinates that did nothing. Everything here runs on a throwaway project in
the test's temp folder.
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


@pytest.fixture
def project(tmp_path, monkeypatch):
    d = tmp_path / 'data' / 'maps' / 'PalletTown'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps({
        'id': 'MAP_PALLET_TOWN', 'name': 'PalletTown',
        'warp_events': [
            {'x': 6, 'y': 7, 'elevation': 0, 'dest_map': 'MAP_ROUTE1',
             'dest_warp_id': '0'},
            {'x': 15, 'y': 7, 'elevation': 0, 'dest_map': 'MAP_ROUTE2',
             'dest_warp_id': '1'}]}), encoding='utf-8')
    monkeypatch.setattr(eet, '_PROJECT_ROOT', str(tmp_path))
    monkeypatch.setattr(eet.ConstantsManager, 'MAP_CONSTANTS',
                        ['MAP_PALLET_TOWN', 'MAP_ROUTE1', 'MAP_GROUPS_COUNT'])
    eet._MAP_FOLDER_BY_ID.clear()
    return tmp_path


def test_a_warp_with_a_number_and_coordinates_shows_and_keeps_the_number(
        qapp, project):
    ct = ('warp', 'MAP_PALLET_TOWN', 1, 0, 0)
    assert eet._stringize(ct) == '@>Warp: MAP_PALLET_TOWN, at warp 1'
    w = eet._widget_for_tuple(ct)
    assert w.at_warp.isChecked()
    assert w.map_picker.x_spin.isHidden()
    assert w.warp_combo.currentText().startswith('Warp 1: at tile 15, 7')
    # saved with only the part the game uses
    assert w.to_tuple() == ('warp', 'MAP_PALLET_TOWN', 1)


def test_the_map_list_holds_the_games_map_names(qapp, project):
    w = eet._widget_for_tuple(('warp', 'MAP_PALLET_TOWN', 0))
    names = [w.map_picker.map_combo.itemText(i)
             for i in range(w.map_picker.map_combo.count())]
    assert names == ['MAP_PALLET_TOWN', 'MAP_ROUTE1']


def test_a_warp_written_with_the_folder_name_is_flagged_and_fixed(qapp,
                                                                  project):
    """`warp PalletTown, 1` does not build: the assembler has no symbol
    PalletTown. The line says so, and OK in the warp box writes the map's
    real name."""
    ct = ('warp', 'PalletTown', 1, 0, 0)
    assert eet._BAD_WARP_MAP_NOTE in eet._stringize(ct)
    assert eet._BAD_WARP_MAP_NOTE not in eet._stringize(
        ('warp', 'MAP_PALLET_TOWN', 1))
    w = eet._widget_for_tuple(ct)
    assert w.map_picker.map_name() == 'MAP_PALLET_TOWN'
    assert w.warp_combo.count() == 2
    assert w.to_tuple() == ('warp', 'MAP_PALLET_TOWN', 1)


def test_a_tile_warp_stays_a_tile(qapp, project):
    ct = ('warp', 'MAP_PALLET_TOWN', 5, 6)
    assert eet._stringize(ct) == '@>Warp: MAP_PALLET_TOWN, at tile 5, 6'
    w = eet._widget_for_tuple(ct)
    assert w.at_tile.isChecked()
    assert not w.map_picker.x_spin.isHidden()
    assert w.to_tuple() == ct


def test_switching_to_a_tile_writes_no_warp_number(qapp, project):
    w = eet._widget_for_tuple(('warp', 'MAP_PALLET_TOWN', 0))
    w.at_tile.setChecked(True)
    w.map_picker.x_spin.setValue(3)
    w.map_picker.y_spin.setValue(4)
    assert w.to_tuple() == ('warp', 'MAP_PALLET_TOWN', 3, 4)


def test_the_warps_are_found_by_the_maps_constant_too(qapp, project):
    w = eet._widget_for_tuple(('warpsilent', 'MAP_PALLET_TOWN', 0))
    assert w.warp_combo.count() == 2
    assert 'leads to MAP_ROUTE1' in w.warp_combo.itemText(0)


def test_a_warp_number_the_map_does_not_have_is_shown_as_such(qapp,
                                                              project):
    w = eet._widget_for_tuple(('warp', 'MAP_PALLET_TOWN', 9))
    assert 'no warp 9' in w.warp_combo.currentText()
    assert w.to_tuple() == ('warp', 'MAP_PALLET_TOWN', 9)
