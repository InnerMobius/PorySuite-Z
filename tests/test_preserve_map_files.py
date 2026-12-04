"""Map, region-map, warp, layout and tileset tools keep data they did not edit.

Every case here destroyed or changed project data before its fix:

* the Maps tab read and wrote JSON in the platform encoding (cp1252 on
  Windows): "POKéMON MANSION" came back as mojibake, and a map.json holding
  bytes cp1252 cannot decode (Á Í Ï Ð Ý) could not be saved at all;
* Clean Orphaned Data deleted a map's folder AND its layout folder when its
  map.json failed to parse, and blanked the name out of every file;
* Clean Invalid Warps used an id list from startup, deleted warps into maps
  it could not read, and renumbered warps without repointing arrivals;
* renaming MAPSEC_ROUTE_1 rewrote MAPSEC_ROUTE_10; renaming tileset Cave
  rewrote CaveDeep; the region map saved a stale copy of the sections file;
* layouts.json's empty {} placeholders crashed rename/delete;
* renaming a var/flag dropped non-UTF-8 bytes and CRLF from every file.

All of it runs on throwaway trees in tmp_path; the reference is only read.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

import _project_mirror as pm

VAN = Path(pm.VANILLA)
needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason='needs the vanilla FireRed reference')

# Bytes a cp1252 read cannot decode (0x81, 0x8D, 0x8F, 0x90, 0x9D).
_HARD = 'ÁÍÏÐÝ café'


def _dump(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n'


def _wjson(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dump(data), encoding='utf-8', newline='\n')


def _rjson(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


# ── Maps tab (real tab, real save) ────────────────────────────────────────

@pytest.fixture
def maps_project(tmp_path):
    if not pm.has_vanilla():
        pytest.skip('needs the vanilla FireRed reference')
    root = tmp_path / 'proj'
    shutil.copytree(VAN / 'data' / 'maps', root / 'data' / 'maps',
                    ignore=shutil.ignore_patterns('*.inc', '*.bin', '*.pory'))
    rm = root / 'src' / 'data' / 'region_map'
    rm.mkdir(parents=True)
    shutil.copyfile(VAN / 'src' / 'data' / 'region_map' /
                    'region_map_sections.json', rm / 'region_map_sections.json')
    return root


class _MW:
    def __init__(self):
        self.logs = []

    def log_message(self, m, *a, **k):
        self.logs.append(str(m))

    def set_page_dirty(self, *a):
        pass


_APP = []     # keeps the QApplication alive; a collected one aborts Qt


def _maps_tab(root, monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PyQt6.QtWidgets')
    from PyQt6.QtWidgets import QApplication
    if not _APP:
        _APP.append(QApplication.instance() or QApplication([]))
    import eventide.ui.maps_tab as mt
    errors = []
    monkeypatch.setattr(mt.QMessageBox, 'critical',
                        staticmethod(lambda *a, **k: errors.append(a)),
                        raising=False)
    tab = mt.MapsTab(_MW())
    tab.load_project({'dir': str(root)})
    return tab, errors


def test_maps_tab_rename_keeps_accented_section_names(maps_project,
                                                      monkeypatch):
    rms = maps_project / 'src/data/region_map/region_map_sections.json'
    before = rms.read_text(encoding='utf-8')
    assert 'POKéMON MANSION' in before, 'premise'
    tab, errors = _maps_tab(maps_project, monkeypatch)
    assert tab._mapsec_names['MAPSEC_POKEMON_MANSION'] == 'POKéMON MANSION'
    tab._apply_ingame_rename_global('MAPSEC_PALLET_TOWN', 'NEW TOWN',
                                    tab._mapsec_names['MAPSEC_PALLET_TOWN'],
                                    [])
    assert tab.save(), errors
    after = rms.read_text(encoding='utf-8')
    old_name = _rjson(VAN / 'src/data/region_map/region_map_sections.json')
    old_name = next(e['name'] for e in old_name['map_sections']
                    if e['id'] == 'MAPSEC_PALLET_TOWN')
    expected = before.replace(f'"name": "{old_name}"', '"name": "NEW TOWN"', 1)
    assert after == expected, 'more than the one name changed'


def test_maps_tab_section_change_on_non_ascii_map_json(maps_project,
                                                       monkeypatch):
    mj = maps_project / 'data/maps/PalletTown/map.json'
    data = _rjson(mj)
    data['custom_note'] = {'text': _HARD, 'list': [1, {'deep': 'é'}]}
    _wjson(mj, data)
    tab, errors = _maps_tab(maps_project, monkeypatch)
    old = data['region_map_section']
    tab._apply_ingame_assign('PalletTown', 'MAPSEC_VIRIDIAN_CITY', old)
    assert tab.save(), errors
    got = _rjson(mj)
    assert got['region_map_section'] == 'MAPSEC_VIRIDIAN_CITY'
    got['region_map_section'] = old
    assert _dump(got) == _dump(data), 'other map.json content changed'
    assert _HARD in mj.read_text(encoding='utf-8'), 'not stored as UTF-8 text'


def test_map_renamer_json_writers_keep_non_ascii(tmp_path):
    from eventide.backend.map_renamer import MapRenamer
    root = tmp_path
    _wjson(root / 'data/maps/map_groups.json',
           {'group_order': ['gMapGroup_A'], 'gMapGroup_A': ['Town']})
    mj = root / 'data/maps/Town/map.json'
    _wjson(mj, {'id': 'MAP_TOWN', 'name': 'Town', 'note': _HARD,
                'region_map_section': 'MAPSEC_A'})
    r = MapRenamer(str(root))
    r._update_map_section('Town', 'MAPSEC_B')
    r.update_map_json('Town', 'Town', 'MAP_TOWN')
    got = _rjson(mj)
    assert got['note'] == _HARD and got['region_map_section'] == 'MAPSEC_B'


# ── Clean Orphaned Data ───────────────────────────────────────────────────

def _orphan_project(root: Path):
    _wjson(root / 'data/maps/map_groups.json', {
        'group_order': ['gMapGroup_Routes'],
        'gMapGroup_Routes': ['Route1', 'Route10', 'Route11']})
    for m, mid in (('Route10', 'MAP_ROUTE10'), ('Route11', 'MAP_ROUTE11')):
        _wjson(root / f'data/maps/{m}/map.json', {'id': mid, 'name': m})
        (root / f'data/maps/{m}/scripts.inc').write_text(
            f'{m}_EventScript_Sign::\n\twarp MAP_ROUTE1, 1, 1\n\tend\n',
            encoding='utf-8')
    (root / 'data/layouts/Route1').mkdir(parents=True)
    (root / 'data/layouts/Route1/map.bin').write_bytes(b'\x01\x02')
    (root / 'data/layouts/Route10').mkdir(parents=True)
    (root / 'data/layouts/Route10/map.bin').write_bytes(b'\x03')


def test_unreadable_map_json_is_reported_and_nothing_deleted(tmp_path):
    from eventide.backend.map_renamer import MapRenamer
    _orphan_project(tmp_path)
    bad = tmp_path / 'data/maps/Route10/map.json'
    bad.write_text('{"id": "MAP_ROUTE10", "name": "Route10",}\n',
                   encoding='utf-8')                    # hand-edit slip
    groups_before = (tmp_path / 'data/maps/map_groups.json').read_bytes()
    r = MapRenamer(str(tmp_path))
    r._generate_headers = lambda: None
    with pytest.raises(RuntimeError) as ei:
        r.clean_orphaned_map_data(ensure_headers=True)
    assert 'Route10' in str(ei.value)
    assert (tmp_path / 'data/maps/Route10/scripts.inc').is_file()
    assert (tmp_path / 'data/layouts/Route10/map.bin').is_file()
    assert (tmp_path / 'data/maps/map_groups.json').read_bytes() == \
        groups_before


def test_orphan_cleanup_touches_only_the_orphan(tmp_path):
    from eventide.backend.map_renamer import MapRenamer
    _orphan_project(tmp_path)
    r = MapRenamer(str(tmp_path))
    r._generate_headers = lambda: None
    assert r.clean_orphaned_map_data() == 1
    groups = _rjson(tmp_path / 'data/maps/map_groups.json')
    assert groups['gMapGroup_Routes'] == ['Route10', 'Route11']
    s10 = (tmp_path / 'data/maps/Route10/scripts.inc').read_text(
        encoding='utf-8')
    assert s10.startswith('Route10_EventScript_Sign::'), 'Route1 blanked'
    assert 'warp MAP_UNDEFINED, 1, 1' in s10
    assert _rjson(tmp_path / 'data/maps/Route11/map.json')['id'] == \
        'MAP_ROUTE11'
    # The layout folder named like the orphan may be shared: never deleted.
    assert (tmp_path / 'data/layouts/Route1/map.bin').is_file()


# ── Clean Invalid Warps ───────────────────────────────────────────────────

def _warp(dest, wid='0', x=1):
    return {'x': x, 'y': 1, 'elevation': 0, 'dest_map': dest,
            'dest_warp_id': wid}


def _warp_project(root: Path):
    _wjson(root / 'data/maps/A/map.json', {
        'id': 'MAP_A', 'name': 'A', 'custom': {'k': [1, 2]},
        'warp_events': [_warp('MAP_GONE'), _warp('MAP_B', '0', 2)]})
    _wjson(root / 'data/maps/B/map.json', {
        'id': 'MAP_B', 'name': 'B',
        'warp_events': [_warp('MAP_A', '1'), _warp('MAP_C', '0', 3)]})
    _wjson(root / 'data/maps/C/map.json', {
        'id': 'MAP_C', 'name': 'C', 'note': _HARD,
        'warp_events': [_warp('MAP_B', '1')]})


def test_clean_warps_reads_utf8_and_repoints_arrivals(tmp_path):
    from eventide.backend.warp_validator import WarpValidator
    _warp_project(tmp_path)
    v = WarpValidator(str(tmp_path))
    # A map added AFTER the validator was made must count as existing.
    _wjson(tmp_path / 'data/maps/D/map.json', {
        'id': 'MAP_D', 'name': 'D', 'warp_events': [_warp('MAP_A', '1')]})
    _wjson(tmp_path / 'data/maps/B/map.json', {
        'id': 'MAP_B', 'name': 'B',
        'warp_events': [_warp('MAP_A', '1'), _warp('MAP_C', '0', 3),
                        _warp('MAP_D', '0', 4)]})
    removed, folders = v.clean_invalid_warps()
    assert removed == 1
    a = _rjson(tmp_path / 'data/maps/A/map.json')
    assert a['warp_events'] == [_warp('MAP_B', '0', 2)]
    assert a['custom'] == {'k': [1, 2]}
    b = _rjson(tmp_path / 'data/maps/B/map.json')
    assert [w['dest_map'] for w in b['warp_events']] == \
        ['MAP_A', 'MAP_C', 'MAP_D'], 'a warp into a readable map was deleted'
    assert b['warp_events'][0]['dest_warp_id'] == '0', 'arrival not repointed'
    d = _rjson(tmp_path / 'data/maps/D/map.json')
    assert d['warp_events'][0]['dest_warp_id'] == '0'
    assert _rjson(tmp_path / 'data/maps/C/map.json')['note'] == _HARD


def test_clean_warps_refuses_when_a_map_cannot_be_read(tmp_path):
    from eventide.backend.warp_validator import WarpValidator
    _warp_project(tmp_path)
    (tmp_path / 'data/maps/C/map.json').write_text('{"id": "MAP_C",}',
                                                   encoding='utf-8')
    before = (tmp_path / 'data/maps/B/map.json').read_bytes()
    with pytest.raises(RuntimeError):
        WarpValidator(str(tmp_path)).clean_invalid_warps()
    assert (tmp_path / 'data/maps/B/map.json').read_bytes() == before


def test_clean_warps_refuses_to_strand_an_arrival(tmp_path):
    from eventide.backend.warp_validator import WarpValidator
    _warp_project(tmp_path)
    _wjson(tmp_path / 'data/maps/C/map.json', {
        'id': 'MAP_C', 'name': 'C', 'warp_events': [_warp('MAP_A', '0')]})
    before = (tmp_path / 'data/maps/A/map.json').read_bytes()
    with pytest.raises(RuntimeError):
        WarpValidator(str(tmp_path)).clean_invalid_warps()
    assert (tmp_path / 'data/maps/A/map.json').read_bytes() == before


# ── Region map ────────────────────────────────────────────────────────────

def _rmm(root: Path, sections):
    from eventide.backend.region_map_manager import RegionMapManager
    m = RegionMapManager.__new__(RegionMapManager)
    m.root_dir = str(root)
    m.sections_path = str(root / 'src/data/region_map/region_map_sections.json')
    m.template_dir = str(root / 'src/data/region_map')
    m.sections = sections
    m.layouts, m.dungeon_layouts = {}, {}
    m._generate_headers = lambda: None
    return m


def test_rename_section_is_whole_word_and_uses_the_file_as_it_is_now(
        tmp_path):
    secs = {'map_sections': [{'id': 'MAPSEC_ROUTE_1', 'name': 'ROUTE 1'},
                             {'id': 'MAPSEC_ROUTE_10', 'name': 'ROUTE 10'}]}
    path = tmp_path / 'src/data/region_map/region_map_sections.json'
    on_disk = json.loads(json.dumps(secs))
    on_disk['map_sections'].append({'id': 'MAPSEC_ADDED', 'name': 'NEW é'})
    _wjson(path, on_disk)
    code = tmp_path / 'src/thing.c'
    code.write_text('x = MAPSEC_ROUTE_1; y = MAPSEC_ROUTE_10;\n',
                    encoding='utf-8')
    m = _rmm(tmp_path, secs)            # stale in-memory copy
    m.rename_section('MAPSEC_ROUTE_1', 'MAPSEC_ROUTE_ONE')
    assert code.read_text(encoding='utf-8') == \
        'x = MAPSEC_ROUTE_ONE; y = MAPSEC_ROUTE_10;\n'
    ids = [e['id'] for e in _rjson(path)['map_sections']]
    assert ids == ['MAPSEC_ROUTE_ONE', 'MAPSEC_ROUTE_10', 'MAPSEC_ADDED']


def test_save_grid_keeps_another_regions_section_and_disk_entries(
        tmp_path, monkeypatch):
    path = tmp_path / 'src/data/region_map/region_map_sections.json'
    _wjson(path, {'map_sections': [
        {'id': 'MAPSEC_SHARED', 'name': 'S', 'x': 0, 'y': 0,
         'width': 1, 'height': 1},
        {'id': 'MAPSEC_K', 'name': 'K', 'x': 1, 'y': 0,
         'width': 1, 'height': 1},
        {'id': 'MAPSEC_FROM_MAPS_TAB', 'name': 'M'}]})
    m = _rmm(tmp_path, {'map_sections': []})
    m.layouts = {'kanto': [['MAPSEC_SHARED', 'MAPSEC_K']],
                 'sevii': [['MAPSEC_SHARED', None]]}
    m.region = 'kanto'
    monkeypatch.setattr(m, '_save_layout_both', lambda: None, raising=False)
    m.save_grid([[None, 'MAPSEC_K']])
    got = {e['id']: e for e in _rjson(path)['map_sections']}
    assert 'MAPSEC_FROM_MAPS_TAB' in got, 'stale copy overwrote the file'
    assert got['MAPSEC_SHARED'].get('width') == 1, \
        "another region's section lost its coordinates"


@needs_vanilla
def test_layout_rows_found_by_shape_not_offset(tmp_path):
    src = VAN / 'src/data/region_map/region_map_layout_kanto.h'
    text = src.read_text(encoding='utf-8')
    text = text.replace('    [LAYER_MAP] =\n    {\n', '    [LAYER_MAP] = {\n', 1)
    d = tmp_path / 'src/data/region_map'
    d.mkdir(parents=True)
    p = d / 'region_map_layout_kanto.h'
    p.write_text(text, encoding='utf-8', newline='\n')
    m = _rmm(tmp_path, {'map_sections': []})
    m.region = 'kanto'
    grid, dng = m._load_layout(p.name)
    m.layouts['kanto'], m.dungeon_layouts['kanto'] = grid, dng
    m._save_layout_both()
    assert p.read_text(encoding='utf-8') == text


# ── Tilesets / layouts / symbol rename ────────────────────────────────────

def test_tileset_rename_leaves_a_longer_named_tileset_alone(tmp_path):
    from eventide.backend.tileset_renamer import TilesetRenamer
    g = tmp_path / 'src/data/tilesets/graphics.h'
    g.parent.mkdir(parents=True)
    g.write_text(
        'const u32 gTilesetTiles_Cave[] = INCBIN_U32("data/tilesets/'
        'secondary/cave/tiles.4bpp.lz");\n'
        'const u32 gTilesetTiles_CaveDeep[] = INCBIN_U32("data/tilesets/'
        'secondary/cave_deep/tiles.4bpp.lz");\n', encoding='utf-8')
    (tmp_path / 'data/tilesets/secondary/cave').mkdir(parents=True)
    (tmp_path / 'data/tilesets/secondary/cave_deep').mkdir(parents=True)
    h = tmp_path / 'src/data/tilesets/headers.h'
    h.write_text('gTileset_Cave gTileset_CaveDeep gMetatiles_CaveDeep\n'
                 '#define METATILE_Cave_Rock 1\n'
                 '#define METATILE_CaveDeep_Rock 2\n', encoding='utf-8')
    TilesetRenamer(str(tmp_path)).rename_tileset('Cave', 'cave',
                                                 'Grotto', 'grotto')
    out = h.read_text(encoding='utf-8')
    assert out == ('gTileset_Grotto gTileset_CaveDeep gMetatiles_CaveDeep\n'
                   '#define METATILE_Grotto_Rock 1\n'
                   '#define METATILE_CaveDeep_Rock 2\n')
    gh = g.read_text(encoding='utf-8')
    assert 'secondary/cave_deep/' in gh and 'gTilesetTiles_CaveDeep' in gh
    assert 'secondary/grotto/' in gh


def test_layout_placeholders_and_unreadable_maps(tmp_path):
    from eventide.backend.layout_renamer import LayoutRenamer
    _wjson(tmp_path / 'data/layouts/layouts.json', {
        'layouts_table_label': 'gMapLayouts',
        'layouts': [{}, {'id': 'LAYOUT_TOWN', 'name': 'Town_Layout',
                         'blockdata_filepath': 'data/layouts/Town/map.bin',
                         'border_filepath': 'data/layouts/Town/border.bin',
                         'note': _HARD}]})
    (tmp_path / 'data/layouts/Town').mkdir()
    (tmp_path / 'data/maps/Odd').mkdir(parents=True)
    (tmp_path / 'data/maps/Odd/map.json').write_text('{"layout": ',
                                                     encoding='utf-8')
    r = LayoutRenamer(str(tmp_path))
    assert r.maps_using_layout('LAYOUT_TOWN'), \
        'an unreadable map must count as possibly using the layout'
    r.rename_layout('LAYOUT_TOWN', 'LAYOUT_VILLAGE')
    got = _rjson(tmp_path / 'data/layouts/layouts.json')
    assert got['layouts'][0] == {}
    assert got['layouts'][1]['id'] == 'LAYOUT_VILLAGE'
    assert got['layouts'][1]['note'] == _HARD


def test_rename_symbol_keeps_foreign_bytes_and_crlf(tmp_path):
    from eventide.backend.var_flag_manager import rename_symbol
    f = tmp_path / 'data/scripts/thing.inc'
    f.parent.mkdir(parents=True)
    raw = b'@ caf\xe9 note\r\n\tsetflag FLAG_OLD_ONE\r\n\tsetflag FLAG_OLD_ONE_X\r\n'
    f.write_bytes(raw)
    n, _paths, _bk = rename_symbol(tmp_path, 'FLAG_OLD_ONE', 'FLAG_NEW_ONE')
    assert n == 1
    assert f.read_bytes() == raw.replace(b'FLAG_OLD_ONE\r', b'FLAG_NEW_ONE\r')
