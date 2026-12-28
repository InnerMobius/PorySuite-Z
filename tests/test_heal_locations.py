"""Heal locations: Save never drops data; extra respawn fields appear only when
the project's own template reads them; Set Respawn lists ids from the JSON.

Every project here is a temp copy (tmp_path) of the read-only vanilla
reference's heal-location files, or a hand-written tmp project. Nothing reads
or writes the live game.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from eventide.backend import heal_locations as hl
from tests._project_mirror import VANILLA

VAN_JSON = Path(VANILLA) / 'src' / 'data' / 'heal_locations.json'
VAN_TMPL = Path(VANILLA) / 'src' / 'data' / 'heal_locations.json.txt'

needs_vanilla = pytest.mark.skipif(
    not (VAN_JSON.is_file() and VAN_TMPL.is_file()),
    reason='vanilla reference heal-location files not available')

# A template reading the optional respawn keys the way a project that extends
# its engine would (each guarded with existsIn, respawn_npc optional too) plus
# one key this editor has never heard of.
EXTENDED_TMPL = '''{{ doNotModifyHeader }}
## for heal_location in heal_locations
    [{{ heal_location.id }} - 1] = {
        .mapGroup = MAP_GROUP({{ heal_location.map }}),
        .x = {{ heal_location.x }},
        .y = {{ heal_location.y }},
    },
## endfor
## for heal_location in heal_locations
    { MAP_GROUP({{ heal_location.respawn_map }}) },
## endfor
## for heal_location in heal_locations
{% if existsIn(heal_location, "respawn_npc") %}{{ heal_location.respawn_npc }}{% else %}0{% endif %},
{% if existsIn(heal_location, "respawn_x") %}{{ heal_location.respawn_x }}{% else %}-1{% endif %},
{% if existsIn(heal_location, "respawn_y") %}{{ heal_location.respawn_y }}{% else %}-1{% endif %},
{% if existsIn( heal_location , 'respawn_dir' ) %}{{ heal_location.respawn_dir }}{% else %}DIR_NONE{% endif %},
{{ heal_location.music_id }},
## endfor
'''


def _project(tmp_path, template=None, entries=None, raw=None):
    root = tmp_path / 'proj'
    data = root / 'src' / 'data'
    data.mkdir(parents=True)
    if raw is not None:
        (data / 'heal_locations.json').write_text(raw, encoding='utf-8',
                                                  newline='\n')
    elif entries is not None:
        (data / 'heal_locations.json').write_text(
            json.dumps({'heal_locations': entries}, indent=2) + '\n',
            encoding='utf-8', newline='\n')
    if template is not None:
        (data / 'heal_locations.json.txt').write_text(template,
                                                      encoding='utf-8')
    return root


# ── 1. Save never drops data ────────────────────────────────────────────────

def test_save_keeps_unknown_keys_order_and_values(tmp_path):
    raw = (
        '{\n'
        '  "heal_locations": [\n'
        '    {\n'
        '      "id": "HEAL_LOCATION_PALLET_TOWN",\n'
        '      "note": {\n'
        '        "why": [\n'
        '          "nested",\n'
        '          1,\n'
        '          true\n'
        '        ]\n'
        '      },\n'
        '      "map": "MAP_PALLET_TOWN",\n'
        '      "x": 6,\n'
        '      "y": 8,\n'
        '      "respawn_map": "MAP_PALLET_TOWN_PLAYERS_HOUSE_1F",\n'
        '      "respawn_npc": 0,\n'
        '      "respawn_x": 5,\n'
        '      "respawn_dir": "DIR_NORTH",\n'
        '      "zz_custom": "Café"\n'
        '    },\n'
        '    {\n'
        '      "id": "HEAL_LOCATION_VIRIDIAN_CITY",\n'
        '      "map": "MAP_VIRIDIAN_CITY",\n'
        '      "x": 26,\n'
        '      "y": 27,\n'
        '      "respawn_map": "MAP_VIRIDIAN_CITY_POKEMON_CENTER_1F"\n'
        '    }\n'
        '  ],\n'
        '  "comment": "kept"\n'
        '}\n')
    root = _project(tmp_path, raw=raw)
    locs = hl.load(str(root))
    ok, msg = hl.save(str(root), locs)
    assert ok, msg
    after = (root / 'src' / 'data' / 'heal_locations.json').read_text(
        encoding='utf-8')
    assert after == raw, 'a load + save without edits must not change a byte'

    data = json.loads(after)
    first = data['heal_locations'][0]
    assert list(first) == ['id', 'note', 'map', 'x', 'y', 'respawn_map',
                           'respawn_npc', 'respawn_x', 'respawn_dir',
                           'zz_custom']
    assert first['respawn_npc'] == 0          # type kept, not turned into "0"
    assert 'respawn_npc' not in data['heal_locations'][1]   # not invented
    assert list(data) == ['heal_locations', 'comment']


@needs_vanilla
def test_stock_file_round_trips_byte_identical(tmp_path):
    root = tmp_path / 'proj'
    (root / 'src' / 'data').mkdir(parents=True)
    shutil.copy(VAN_JSON, root / 'src' / 'data' / 'heal_locations.json')
    before = (root / 'src' / 'data' / 'heal_locations.json').read_bytes()
    ok, msg = hl.save(str(root), hl.load(str(root)))
    assert ok, msg
    assert (root / 'src' / 'data' / 'heal_locations.json').read_bytes() \
        == before


def test_save_writes_values_exactly_as_given(tmp_path):
    """Save never tidies: a blank respawn_npc, a padded string or a null stay
    exactly as they are. (It used to turn "" into "0" on every save.)"""
    root = _project(tmp_path, entries=[{
        'id': 'HEAL_LOCATION_A', 'map': 'MAP_A', 'x': 1, 'y': 2,
        'respawn_map': 'MAP_B', 'respawn_npc': '',
        'respawn_dir': ' DIR_WEST', 'other': None}])
    path = root / 'src' / 'data' / 'heal_locations.json'
    before = path.read_bytes()
    ok, _ = hl.save(str(root), hl.load(str(root)))
    assert ok
    assert path.read_bytes() == before


def test_incomplete_entry_refuses_and_writes_nothing(tmp_path):
    root = _project(tmp_path, entries=[{
        'id': 'HEAL_LOCATION_A', 'map': 'MAP_A', 'x': 1, 'y': 2,
        'respawn_map': 'MAP_B', 'respawn_npc': '0'}])
    path = root / 'src' / 'data' / 'heal_locations.json'
    before = path.read_bytes()
    locs = hl.load(str(root))
    locs.append({'id': '', 'map': 'MAP_C'})
    ok, msg = hl.save(str(root), locs)
    assert not ok and 'no ID' in msg
    locs[-1]['id'] = 'HEAL_LOCATION_A'
    ok, msg = hl.save(str(root), locs)
    assert not ok and 'HEAL_LOCATION_A' in msg
    assert path.read_bytes() == before


# ── 3. What the project's engine reads ──────────────────────────────────────

@needs_vanilla
def test_stock_template_has_no_extended_fields(tmp_path):
    root = tmp_path / 'proj'
    (root / 'src' / 'data').mkdir(parents=True)
    shutil.copy(VAN_TMPL, root / 'src' / 'data' / 'heal_locations.json.txt')
    fields = hl.engine_fields(str(root))
    assert fields == {k: False for k in hl.CORE_FIELDS}


def test_extended_template_detected(tmp_path):
    root = _project(tmp_path, template=EXTENDED_TMPL, entries=[])
    fields = hl.engine_fields(str(root))
    assert fields['respawn_x'] is True and fields['respawn_y'] is True
    assert fields['respawn_dir'] is True        # spaces + single quotes
    assert fields['respawn_npc'] is True
    assert fields['map'] is False and fields['music_id'] is False


def test_missing_required_follows_template(tmp_path):
    entry = {'id': 'HEAL_LOCATION_A', 'map': 'MAP_A', 'x': 1, 'y': 2,
             'respawn_map': 'MAP_B'}
    stockish = _project(tmp_path / 's', template=(
        '{{ heal_location.respawn_npc }}{{ heal_location.map }}'),
        entries=[entry])
    assert hl.missing_required(str(stockish), [entry]) == {
        'HEAL_LOCATION_A': ['respawn_npc']}
    ext = _project(tmp_path / 'e', template=EXTENDED_TMPL, entries=[entry])
    assert hl.missing_required(str(ext), [entry]) == {
        'HEAL_LOCATION_A': ['music_id']}


# A template shaped like a project that extends its engine in a different way:
# respawn_y is printed only inside the respawn_x test, and respawn_npc is
# tested together with a blank check.
NESTED_TMPL = (
    '{{ heal_location.id }} {{ heal_location.map }} {{ heal_location.x }} '
    '{{ heal_location.y }} {{ heal_location.respawn_map }}\n'
    '{% if existsIn(heal_location, "respawn_npc") and '
    'heal_location.respawn_npc != "" %}{{ heal_location.respawn_npc }}'
    '{% else %}0{% endif %}\n'
    '{% if existsIn(heal_location, "respawn_x") %}'
    '{ {{ heal_location.respawn_x }}, {{ heal_location.respawn_y }} }'
    '{% else %}{ -1, -1 }{% endif %}\n'
    '{% if existsIn(heal_location, "respawn_dir") %}'
    '{{ heal_location.respawn_dir }}{% else %}DIR_NONE{% endif %}\n')


def test_key_printed_inside_another_keys_test_is_needed_only_with_it(tmp_path):
    root = _project(tmp_path, template=NESTED_TMPL, entries=[])
    fields = hl.engine_fields(str(root))
    assert fields['respawn_y'] is True and fields['respawn_x'] is True
    assert fields['respawn_npc'] is True and fields['map'] is False
    base = {'id': 'HEAL_LOCATION_A', 'map': 'MAP_A', 'x': 1, 'y': 2,
            'respawn_map': 'MAP_B'}
    assert hl.missing_required(str(root), [base]) == {}
    assert hl.missing_required(str(root), [dict(base, respawn_x=3)]) == {
        'HEAL_LOCATION_A': ['respawn_y']}
    assert hl.missing_required(
        str(root), [dict(base, respawn_x=3, respawn_y=4)]) == {}


# ── 2. Set Respawn lists ids from the JSON, not only the built header ───────

def test_heal_location_ids_merge_json_and_header(tmp_path):
    from eventide.backend.constants_manager import ConstantsManager
    root = _project(tmp_path, entries=[
        {'id': 'HEAL_LOCATION_A', 'map': 'MAP_A'},
        {'id': 'HEAL_LOCATION_NEW_ONE', 'map': 'MAP_B'}])
    inc = root / 'include' / 'constants'
    inc.mkdir(parents=True)
    (inc / 'heal_locations.h').write_text(
        'enum {\n    HEAL_LOCATION_NONE,\n    HEAL_LOCATION_A,\n'
        '    HEAL_LOCATION_DELETED,\n    NUM_HEAL_LOCATIONS\n};\n',
        encoding='utf-8')
    assert ConstantsManager._load_heal_locations(root) == [
        'HEAL_LOCATION_NONE', 'HEAL_LOCATION_A', 'HEAL_LOCATION_NEW_ONE']
    (root / 'src' / 'data' / 'heal_locations.json').unlink()
    assert ConstantsManager._load_heal_locations(root) == [
        'HEAL_LOCATION_NONE', 'HEAL_LOCATION_A', 'HEAL_LOCATION_DELETED']


def test_watcher_reports_the_json_not_the_generated_header():
    from porymap_bridge.shared_file_watcher import SharedFileWatcher
    names = [n for files in SharedFileWatcher._FOLDER_FILES.values()
             for n in files]
    assert 'heal_locations.json' in names
    assert 'heal_locations.h' not in names


# ── The dialog ──────────────────────────────────────────────────────────────

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(scope='module')
def qapp():
    QtW = pytest.importorskip('PyQt6.QtWidgets')
    return QtW.QApplication.instance() or QtW.QApplication([])


@pytest.fixture
def quiet_boxes(monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, 'information', lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a, **k: None)


def _entry(**extra):
    e = {'id': 'HEAL_LOCATION_PALLET_TOWN', 'map': 'MAP_PALLET_TOWN',
         'x': 6, 'y': 8, 'respawn_map': 'MAP_PALLET_TOWN_PLAYERS_HOUSE_1F',
         'respawn_npc': 'LOCALID_MOM'}
    e.update(extra)
    return e


@needs_vanilla
def test_dialog_stock_project_shows_stock_fields_only(qapp, tmp_path,
                                                      quiet_boxes):
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = tmp_path / 'proj'
    (root / 'src' / 'data').mkdir(parents=True)
    shutil.copy(VAN_JSON, root / 'src' / 'data' / 'heal_locations.json')
    shutil.copy(VAN_TMPL, root / 'src' / 'data' / 'heal_locations.json.txt')
    before = (root / 'src' / 'data' / 'heal_locations.json').read_bytes()
    dlg = HealLocationsDialog(str(root))
    assert dlg._rx is None and dlg._ry is None and dlg._rdir is None
    assert dlg._extra == {}
    for row in range(dlg._list.count()):      # looking is not editing
        dlg._list.setCurrentRow(row)
    dlg._on_save()
    assert (root / 'src' / 'data' / 'heal_locations.json').read_bytes() \
        == before


def test_dialog_extended_fields_write_only_what_changed(qapp, tmp_path,
                                                        quiet_boxes):
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = _project(tmp_path, template=EXTENDED_TMPL, entries=[
        _entry(music_id=3, zz_unknown=[1, 2]),
        _entry(id='HEAL_LOCATION_VIRIDIAN_CITY', respawn_x=4, respawn_y=5,
               respawn_dir='DIR_NORTH', music_id='MUS_X')])
    dlg = HealLocationsDialog(str(root))
    assert dlg._rx is not None and dlg._ry is not None
    assert dlg._rdir is not None
    assert list(dlg._extra) == ['music_id']

    # Entry 1: pick a facing and a tile; leave everything else alone.
    dlg._list.setCurrentRow(0)
    assert dlg._rx.value() == -1 and dlg._rdir.value() is None
    dlg._rdir.setCurrentIndex(
        [r for _l, r in dlg._rdir._choices].index('DIR_EAST'))
    dlg._rx.setValue(7)
    # Entry 2: put its tile and facing back to the engine default.
    dlg._list.setCurrentRow(1)
    assert dlg._rx.value() == 4 and dlg._rdir.value() == 'DIR_NORTH'
    dlg._rx.setValue(-1)
    dlg._rdir.setCurrentIndex(0)
    dlg._on_save()

    first, second = hl.load(str(root))
    assert first == _entry(music_id=3, zz_unknown=[1, 2], respawn_dir='DIR_EAST',
                           respawn_x=7)
    assert list(first)[:8] == ['id', 'map', 'x', 'y', 'respawn_map',
                               'respawn_npc', 'music_id', 'zz_unknown']
    assert 'respawn_y' not in first             # untouched: not invented
    assert second == _entry(id='HEAL_LOCATION_VIRIDIAN_CITY', respawn_y=5,
                            music_id='MUS_X')


def test_dialog_save_refreshes_set_respawn_list(qapp, tmp_path, quiet_boxes,
                                                monkeypatch):
    from eventide.backend.constants_manager import ConstantsManager
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = _project(tmp_path, entries=[_entry()])
    monkeypatch.setattr(ConstantsManager, '_loaded', True)
    monkeypatch.setattr(ConstantsManager, '_root', Path(root))
    monkeypatch.setattr(ConstantsManager, 'HEAL_LOCATIONS', [])
    dlg = HealLocationsDialog(str(root))
    dlg._on_add()
    dlg._id_edit.setText('HEAL_LOCATION_ROUTE1')
    dlg._commit()
    dlg._map.set_constant('MAP_ROUTE1')
    dlg._commit()
    dlg._on_save()
    assert ConstantsManager.HEAL_LOCATIONS == [
        'HEAL_LOCATION_PALLET_TOWN', 'HEAL_LOCATION_ROUTE1']


def test_dialog_entry_without_npc_keeps_shape(qapp, tmp_path, quiet_boxes):
    """Reported scenario: an entry with no respawn_npc and its own key order
    (respawn_dir, respawn_x, respawn_y). Opening and saving it untouched
    changes no byte; editing only x changes only x."""
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    inn = {'id': 'HEAL_LOCATION_ROUTE1', 'map': 'MAP_ROUTE1', 'x': 7, 'y': 13,
           'respawn_map': 'MAP_ROUTE1', 'respawn_dir': 'DIR_NORTH',
           'respawn_x': 7, 'respawn_y': 13}
    blank = dict(_entry(id='HEAL_LOCATION_VIRIDIAN_CITY'), respawn_npc='')
    root = _project(tmp_path, template=NESTED_TMPL,
                    entries=[_entry(), inn, blank])
    path = root / 'src' / 'data' / 'heal_locations.json'
    before = path.read_bytes()

    dlg = HealLocationsDialog(str(root))
    for row in range(dlg._list.count()):
        dlg._list.setCurrentRow(row)
    dlg._on_save()
    assert path.read_bytes() == before

    dlg = HealLocationsDialog(str(root))
    dlg._list.setCurrentRow(1)
    dlg._x.setValue(8)
    dlg._list.setCurrentRow(2)
    dlg._list.setCurrentRow(1)
    dlg._on_save()
    after = hl.load(str(root))
    assert after[1] == dict(inn, x=8)
    assert list(after[1]) == list(inn)
    assert 'respawn_npc' not in after[1]
    assert after[0] == _entry() and after[2] == blank


def test_dialog_add_does_not_invent_conditional_keys(qapp, tmp_path,
                                                     quiet_boxes):
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = _project(tmp_path, template=NESTED_TMPL, entries=[_entry()])
    dlg = HealLocationsDialog(str(root))
    dlg._on_add()
    assert dlg._locs[-1] == {'id': 'HEAL_LOCATION_NEW', 'map': '', 'x': 0,
                             'y': 0, 'respawn_map': ''}


# ── One spot for both: respawning on the landing tile ───────────────────────

PAIR_TMPL = (
    '## for heal_location in heal_locations\n'
    '{{ heal_location.map }} {{ heal_location.x }} {{ heal_location.y }} '
    '{{ heal_location.respawn_map }}\n'
    '{% if existsIn(heal_location, "respawn_x") %}'
    '{ {{ heal_location.respawn_x }}, {{ heal_location.respawn_y }} }'
    '{% else %}{ -1, -1 }{% endif %}, // kept\n'
    '## endfor\n')


def _same_map(**extra):
    return _entry(respawn_map='MAP_PALLET_TOWN', **extra)


def _template(root):
    return (root / 'src' / 'data' / 'heal_locations.json.txt').read_bytes()


@pytest.mark.parametrize('template', [PAIR_TMPL, EXTENDED_TMPL])
def test_one_spot_adds_only_its_branch(tmp_path, template):
    root = _project(tmp_path, entries=[])
    path = root / 'src' / 'data' / 'heal_locations.json.txt'
    raw = template.replace('\n', '\r\n').encode()       # line endings kept
    path.write_bytes(raw)
    fields = hl.engine_fields(str(root))
    assert hl.can_use_one_spot(str(root))
    assert not hl.template_uses_one_spot(str(root))
    assert hl.enable_one_spot(str(root)) == (True, '')
    new = path.read_bytes()
    tag = b'{% else if heal_location.map == heal_location.respawn_map %}'
    import re
    assert new.count(tag) in (1, 2)
    assert re.sub(re.escape(tag) + rb'(?:(?!\{%).)*', b'', new) == raw
    # What an entry must hold did not change, and a second run does nothing.
    assert hl.engine_fields(str(root)) == fields
    assert hl.enable_one_spot(str(root)) == (True, '')
    assert path.read_bytes() == new


def test_one_spot_refuses_a_template_it_does_not_know(tmp_path):
    odd = PAIR_TMPL + '{{ heal_location.respawn_x }}\n'
    root = _project(tmp_path, template=odd, entries=[])
    assert not hl.can_use_one_spot(str(root))
    assert not hl.enable_one_spot(str(root))[0]
    assert _template(root) == odd.replace('\n', os.linesep).encode()


def test_dialog_one_spot_follows_the_tile_above(qapp, tmp_path, quiet_boxes):
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = _project(tmp_path, template=PAIR_TMPL, entries=[
        _same_map(respawn_x=6, respawn_y=7, zz=1),
        _entry(id='HEAL_LOCATION_VIRIDIAN_CITY')])
    js = root / 'src' / 'data' / 'heal_locations.json'
    before = js.read_bytes(), _template(root)
    dlg = HealLocationsDialog(str(root))
    for row in (0, 1, 0):                                # looking
        dlg._list.setCurrentRow(row)
        assert dlg._same.isEnabled() == (row == 0)
        assert not dlg._same.isChecked()
    dlg._on_save()
    assert (js.read_bytes(), _template(root)) == before

    dlg = HealLocationsDialog(str(root))
    dlg._list.setCurrentRow(0)
    dlg._same.click()
    assert dlg._same.isChecked() and not dlg._rx.isEnabled()
    dlg._on_save()
    assert hl.load(str(root)) == [
        _same_map(zz=1), _entry(id='HEAL_LOCATION_VIRIDIAN_CITY')]
    assert hl.template_uses_one_spot(str(root))

    # Reopened: still ticked; unticking names the tile in use.
    dlg = HealLocationsDialog(str(root))
    dlg._list.setCurrentRow(0)
    assert dlg._same.isChecked()
    dlg._same.click()
    assert not dlg._same.isChecked() and dlg._rx.isEnabled()
    dlg._on_save()
    assert hl.load(str(root))[0] == _same_map(zz=1, respawn_x=6, respawn_y=8)


def test_dialog_asks_before_one_spot_moves_other_places(qapp, tmp_path,
                                                        quiet_boxes,
                                                        monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    from eventide.ui.heal_locations_dialog import HealLocationsDialog
    root = _project(tmp_path, template=PAIR_TMPL, entries=[
        _same_map(respawn_x=6, respawn_y=7),
        _same_map(id='HEAL_LOCATION_VIRIDIAN_CITY')])
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: (
        asked.append(a[2]), QMessageBox.StandardButton.No)[1])
    dlg = HealLocationsDialog(str(root))
    dlg._list.setCurrentRow(0)
    dlg._same.click()
    assert 'HEAL_LOCATION_VIRIDIAN_CITY' in asked[0]
    assert not dlg._same.isChecked() and not dlg.isWindowModified()
    assert dlg._rx.value() == 6
