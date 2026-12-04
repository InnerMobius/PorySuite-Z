"""EVENTide keeps project data it did not change — round 2.

Each case changed data the user never asked to change:

* G1-a: every EVENTide save renamed an object `local_id` that did not start
  with LOCALID_ (e.g. ``MYGAME_RIVAL``) to ``LOCALID_<MAP>_<NAME>``, leaving
  every script that used the old name pointing at nothing. Now a valid C
  identifier is kept; only an id the build cannot use is repaired, together
  with its references in the map's scripts.inc — and kept (with a message)
  when a file EVENTide cannot update also uses it.
* G1-b: renaming a map replaced the folder name as a plain substring across
  the whole project — dialogue, tileset names, and a doubled path when the
  new name began with the old one. Deleting a map / cleaning orphans removed
  a group left empty, renumbering every later group's MAP_ constants.
* G1-c: just LOOKING at an object, trigger or hidden item added keys it
  never had (`script`, `graphics_id`, `elevation`, `underfoot`) and retyped
  stored values.
* G1-d: moving a trainer battle turned CRLF files into LF and crashed on a
  byte that is not UTF-8.

The editor is rooted at a private copy of the reference (vanilla_mirror);
every other project here is built in tmp_path.
"""
from __future__ import annotations

import json
import os
import shutil

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend.map_renamer import MapRenamer  # noqa: E402
from eventide.backend.trainer_mover import TrainerMover  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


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
def shown(monkeypatch):
    out = []
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(
            eet.QMessageBox, name,
            staticmethod(lambda *a, **k: out.append(a[2] if len(a) > 2
                                                    else '')),
            raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)
    return out


def _open(root, dest):
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    tab = eet.EventEditorTab(_StubMW())
    tab._root_dir = root
    tab._load_map(dest)
    return tab


def _view_everything(tab):
    for i in range(len(tab._objects)):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
    tab._collect_current()


def _files(d):
    return {n: (d / n).read_bytes()
            for n in ('map.json', 'scripts.inc', 'text.inc')}


def _route22(vanilla_mirror, tmp_path, rival_id):
    """Route22 with its rival's id spelled *rival_id* everywhere the map uses
    it, plus a line of dialogue that mentions the id as a word."""
    src = vanilla_mirror / 'data' / 'maps' / 'Route22'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no Route22')
    dest = tmp_path / 'Route22'
    shutil.copytree(src, dest)
    for name in ('map.json', 'scripts.inc'):
        p = dest / name
        b = p.read_bytes()
        assert b'LOCALID_ROUTE22_RIVAL' in b, 'premise'
        p.write_bytes(b.replace(b'LOCALID_ROUTE22_RIVAL',
                                rival_id.encode('ascii')))
    with (dest / 'text.inc').open('ab') as f:
        f.write(b'\nRoute22_Text_G1Probe::\n\t.string "' +
                rival_id.encode('ascii') + b' waits here.$"\n')
    return dest


# ── G1-a: object local ids ────────────────────────────────────────────────

def test_a_valid_custom_local_id_survives_a_save(
        qapp, shown, vanilla_mirror, tmp_path):
    dest = _route22(vanilla_mirror, tmp_path, 'MYGAME_RIVAL')
    before = _files(dest)
    tab = _open(vanilla_mirror, dest)
    _view_everything(tab)
    tab._on_save()
    after = _files(dest)
    ids = [o.get('local_id') for o in
           json.loads(after['map.json'])['object_events']]
    assert 'MYGAME_RIVAL' in ids, 'the custom id was renamed: %s' % ids
    for n in before:
        assert after[n] == before[n], f'{n} changed'


def test_an_unusable_local_id_is_repaired_with_its_references(
        qapp, shown, vanilla_mirror, tmp_path):
    dest = _route22(vanilla_mirror, tmp_path, 'rival-1')
    text_before = (dest / 'text.inc').read_bytes()
    uses = (dest / 'scripts.inc').read_text(encoding='utf-8').count('rival-1')
    assert uses > 1, 'premise'
    tab = _open(vanilla_mirror, dest)
    _view_everything(tab)
    tab._on_save()
    data = json.loads((dest / 'map.json').read_text(encoding='utf-8'))
    assert [o.get('local_id') for o in data['object_events']] == \
        ['LOCALID_ROUTE22_RIVAL_1']
    scripts = (dest / 'scripts.inc').read_text(encoding='utf-8')
    assert 'rival-1' not in scripts, 'a reference was left dangling'
    assert scripts.count('LOCALID_ROUTE22_RIVAL_1') == uses
    # dialogue is text, not a reference
    assert (dest / 'text.inc').read_bytes() == text_before


def test_an_unusable_local_id_used_elsewhere_is_kept_and_explained(
        qapp, shown, vanilla_mirror, tmp_path):
    dest = _route22(vanilla_mirror, tmp_path, 'rival-1')
    probe = vanilla_mirror / 'data' / 'scripts' / 'zz_g1_probe.inc'
    probe.parent.mkdir(parents=True, exist_ok=True)
    probe.write_text('Probe_EventScript_X::\n\tremoveobject rival-1\n\tend\n',
                     encoding='utf-8')
    try:
        before = _files(dest)
        tab = _open(vanilla_mirror, dest)
        _view_everything(tab)
        tab._on_save()
        after = _files(dest)
        ids = [o.get('local_id') for o in
               json.loads(after['map.json'])['object_events']]
        assert ids == ['rival-1']
        assert after['scripts.inc'] == before['scripts.inc']
        msg = ' '.join(shown)
        assert 'zz_g1_probe.inc' in msg and 'rival-1' in msg, shown
        assert probe.read_text(encoding='utf-8').count('rival-1') == 1
    finally:
        probe.unlink()


def test_the_id_rules_directly():
    class _T:
        _normalize_local_id = eet.EventEditorTab._normalize_local_id
        _local_id_from_name = eet.EventEditorTab._local_id_from_name
        _map_dir = None
    t = _T()
    assert t._normalize_local_id('npc_one') == 'npc_one'
    assert t._normalize_local_id('MYGAME_GUARD') == 'MYGAME_GUARD'
    assert t._normalize_local_id('001') == 'LOCALID_MAP_001'
    assert t._normalize_local_id('npc one') == 'LOCALID_MAP_NPC_ONE'
    assert t._normalize_local_id('') == ''
    # a NEW name typed in the ID box is still minted as LOCALID_<MAP>_<NAME>
    assert t._local_id_from_name('Jim') == 'LOCALID_MAP_JIM'


# ── G1-c: viewing adds no keys ────────────────────────────────────────────

def test_viewing_adds_no_keys_and_keeps_value_types(
        qapp, shown, vanilla_mirror, tmp_path):
    src = vanilla_mirror / 'data' / 'maps' / 'Route22'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no Route22')
    dest = tmp_path / 'Route22'
    shutil.copytree(src, dest)
    data = json.loads((dest / 'map.json').read_text(encoding='utf-8'))
    obj = data['object_events'][0]
    bare = {'type': 'object', 'x': str(obj['x'] + 2), 'y': obj['y'],
            'graphics_id': obj['graphics_id'], 'custom': {'k': [1, 2]}}
    data['object_events'].append(bare)      # no script/elevation/flag...
    data['coord_events'][0].pop('elevation')
    data['coord_events'][0]['x'] = str(data['coord_events'][0]['x'])
    (dest / 'map.json').write_text(
        json.dumps(data, indent=2) + '\n', encoding='utf-8', newline='\n')
    before = (dest / 'map.json').read_bytes()
    tab = _open(vanilla_mirror, dest)
    _view_everything(tab)
    tab._on_save()
    after = (dest / 'map.json').read_bytes()
    assert after == before, 'viewing + saving added or retyped keys'


def test_viewing_a_hidden_item_adds_no_keys(
        qapp, shown, vanilla_mirror, tmp_path):
    src = vanilla_mirror / 'data' / 'maps' / 'CeladonCity_GameCorner'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no CeladonCity_GameCorner')
    dest = tmp_path / 'CeladonCity_GameCorner'
    shutil.copytree(src, dest)
    data = json.loads((dest / 'map.json').read_text(encoding='utf-8'))
    hidden = [e for e in data['bg_events'] if e.get('type') == 'hidden_item']
    assert hidden, 'premise'
    hidden[0].pop('underfoot', None)
    hidden[0]['quantity'] = str(hidden[0].get('quantity', 1))
    (dest / 'map.json').write_text(
        json.dumps(data, indent=2) + '\n', encoding='utf-8', newline='\n')
    before = (dest / 'map.json').read_bytes()
    tab = _open(vanilla_mirror, dest)
    _view_everything(tab)
    tab._on_save()
    assert (dest / 'map.json').read_bytes() == before


def test_a_real_position_edit_is_still_written(
        qapp, shown, vanilla_mirror, tmp_path):
    src = vanilla_mirror / 'data' / 'maps' / 'Route22'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no Route22')
    dest = tmp_path / 'Route22'
    shutil.copytree(src, dest)
    tab = _open(vanilla_mirror, dest)
    tab.obj_combo.setCurrentIndex(0)
    tab._display_object(0)
    tab._loading = False
    tab.elev_spin.setValue(5)
    tab.script_edit.setText('Route22_EventScript_G1')
    tab._collect_current()
    obj = tab._objects[0]
    assert obj['elevation'] == 5
    assert obj['script'] == 'Route22_EventScript_G1'


# ── G1-b: map rename / delete / orphan clean ──────────────────────────────

def _w(path, text, eol='\n'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', eol).encode('utf-8'))


def _map_project(root, maps, groups=None):
    for folder in maps:
        ident = 'MAP_' + folder.upper()
        _w(root / 'data/maps' / folder / 'map.json', json.dumps({
            'id': ident, 'name': folder, 'layout': 'LAYOUT_' + folder.upper(),
            'object_events': [{'script': f'{folder}_EventScript_Sign',
                               'x': 1, 'y': 1}],
            'warp_events': []}, indent=2) + '\n')
        _w(root / 'data/maps' / folder / 'scripts.inc',
           f'{folder}_MapScripts::\n\t.byte 0\n\n'
           f'{folder}_EventScript_Sign::\n'
           f'\tmsgbox {folder}_Text_Sign, MSGBOX_SIGN\n\tend\n')
        _w(root / 'data/maps' / folder / 'text.inc',
           f'{folder}_Text_Sign::\n\t.string "Welcome to {folder}.$"\n')
        _w(root / 'data/layouts' / folder / 'map.bin', '')
    groups = groups or {'gMapGroup_Main': list(maps)}
    _w(root / 'data/maps/map_groups.json', json.dumps(dict(
        {'group_order': list(groups)}, **groups,
        connections_include_order=list(maps)), indent=2) + '\n')
    _w(root / 'data/layouts/layouts.json', json.dumps({'layouts': [
        {'id': 'LAYOUT_' + f.upper(), 'name': f + '_Layout',
         'blockdata_filepath': f'data/layouts/{f}/map.bin'} for f in maps]},
        indent=2) + '\n')
    _w(root / 'data/event_scripts.s', ''.join(
        f'\t.include "data/maps/{f}/scripts.inc"\n' for f in maps))
    r = MapRenamer(str(root))
    # mapjson is an external build tool absent from this fixture; only that
    # call is stubbed, every file written by the operation is still checked.
    r._generate_headers = lambda: None
    return r


def test_rename_rewrites_only_real_references(tmp_path):
    r = _map_project(tmp_path, ['Forest', 'Cavern'])
    other_text = tmp_path / 'data/maps/Cavern/text.inc'
    _w(other_text, 'Cavern_Text_Sign::\n'
       '\t.string "The Forest lies north.$"\n', eol='\r\n')
    cavern = tmp_path / 'data/maps/Cavern/scripts.inc'
    _w(cavern, 'Cavern_EventScript_Sign::\n'
       '\twarp MAP_FOREST, 1, 1\n'
       '\tgoto Forest_EventScript_Sign\n'
       '\tsetmetatile 1, 1, METATILE_ID(Forest, Tree), TRUE\n'
       '\tcall gTileset_Forest_Helper\n'
       '\tend\n', eol='\r\n')
    text_before = other_text.read_bytes()
    logs = []
    r.rename_map('gMapGroup_Main', 'Forest', new_folder='Woods',
                 callback=logs.append)
    s = cavern.read_bytes().decode('utf-8')
    assert 'warp MAP_WOODS, 1, 1\r\n' in s
    assert 'goto Woods_EventScript_Sign\r\n' in s
    # not references to the map: a tileset's name, another identifier
    assert 'METATILE_ID(Forest, Tree)' in s
    assert 'gTileset_Forest_Helper' in s
    assert other_text.read_bytes() == text_before, 'dialogue was rewritten'
    own = tmp_path / 'data/maps/Woods'
    assert (own / 'scripts.inc').read_text(encoding='utf-8').startswith(
        'Woods_MapScripts::')
    assert '"Welcome to Forest.$"' in (own / 'text.inc').read_text(
        encoding='utf-8'), 'the map\'s own dialogue was rewritten'
    assert json.loads((own / 'map.json').read_text(encoding='utf-8'))[
        'object_events'][0]['script'] == 'Woods_EventScript_Sign'
    es = (tmp_path / 'data/event_scripts.s').read_text(encoding='utf-8')
    assert 'data/maps/Woods/scripts.inc' in es
    lay = json.loads((tmp_path / 'data/layouts/layouts.json').read_text(
        encoding='utf-8'))['layouts'][0]
    assert lay['name'] == 'Woods_Layout'
    assert lay['blockdata_filepath'] == 'data/layouts/Woods/map.bin'
    groups = json.loads((tmp_path / 'data/maps/map_groups.json').read_text(
        encoding='utf-8'))
    assert groups['connections_include_order'] == ['Woods', 'Cavern']
    # what was left alone is shown, dialogue never listed
    assert any('Cavern/scripts.inc:4' in x for x in r.last_rename_leftovers)
    assert not any('text.inc' in x for x in r.last_rename_leftovers)


def test_rename_to_a_longer_name_does_not_double_the_path(tmp_path):
    r = _map_project(tmp_path, ['Meadow', 'Cavern'])
    r.rename_map('gMapGroup_Main', 'Meadow', new_folder='MeadowEast')
    es = (tmp_path / 'data/event_scripts.s').read_text(encoding='utf-8')
    assert 'data/maps/MeadowEast/scripts.inc' in es
    assert 'MeadowEastEast' not in es
    lay = (tmp_path / 'data/layouts/layouts.json').read_text(encoding='utf-8')
    assert 'MeadowEastEast' not in lay


def test_deleting_the_last_map_of_a_group_keeps_the_group(tmp_path):
    r = _map_project(tmp_path, ['Meadow', 'Cavern'], groups={
        'gMapGroup_A': ['Meadow'], 'gMapGroup_B': ['Cavern']})
    # Delete refuses while other files name the map; this test is about
    # the group, so nothing else does.
    (tmp_path / 'data/event_scripts.s').unlink()
    (tmp_path / 'data/layouts/layouts.json').unlink()
    g = tmp_path / 'data/maps/map_groups.json'
    data = json.loads(g.read_text(encoding='utf-8'))
    data.pop('connections_include_order')
    g.write_text(json.dumps(data), encoding='utf-8')
    r.groups = r.load_map_groups()
    r.delete_map('gMapGroup_A', 'Meadow')
    g = json.loads((tmp_path / 'data/maps/map_groups.json').read_text(
        encoding='utf-8'))
    assert g['group_order'] == ['gMapGroup_A', 'gMapGroup_B'], \
        'removing the group renumbers every later group'
    assert g['gMapGroup_A'] == [] and g['gMapGroup_B'] == ['Cavern']


def test_orphan_cleanup_keeps_a_group_left_empty(tmp_path):
    r = _map_project(tmp_path, ['Meadow', 'Cavern'], groups={
        'gMapGroup_A': ['Meadow'], 'gMapGroup_B': ['Cavern'],
        'gMapGroup_Empty': []})
    shutil.rmtree(tmp_path / 'data/maps/Meadow')
    assert r.clean_orphaned_map_data() == 1
    g = json.loads((tmp_path / 'data/maps/map_groups.json').read_text(
        encoding='utf-8'))
    assert g['group_order'] == ['gMapGroup_A', 'gMapGroup_B',
                                'gMapGroup_Empty']
    assert g['gMapGroup_A'] == [] and g['gMapGroup_Empty'] == []


# ── G1-d: trainer mover keeps line endings and foreign bytes ──────────────

def _trainer_project(root, eol):
    for m in ('SrcTown', 'DstTown'):
        _w(root / 'data/maps' / m / 'map.json', json.dumps({
            'id': 'MAP_' + m.upper(), 'name': m, 'object_events': [
                {'script': f'{m}_EventScript_Guard' if m == 'SrcTown'
                 else 'DstTown_EventScript_Hello', 'x': 2, 'y': 2}]},
            indent=2) + '\n', eol=eol)
    _w(root / 'data/maps/SrcTown/scripts.inc',
       'SrcTown_EventScript_Guard::\n'
       '\ttrainerbattle_single TRAINER_CUSTOM_GUARD, '
       'SrcTown_Text_GuardIntro, SrcTown_Text_GuardDefeat\n'
       '\tend\n\n'
       '@ keep this comment\n'
       'SrcTown_EventScript_Other::\n\tend\n', eol=eol)
    _w(root / 'data/maps/SrcTown/text.inc',
       'SrcTown_Text_GuardIntro::\n\t.string "Halt!$"\n\n'
       'SrcTown_Text_GuardDefeat::\n\t.string "Ow.$"\n\n'
       'SrcTown_Text_Other::\n\t.string "Hi.$"\n', eol=eol)
    _w(root / 'data/maps/DstTown/scripts.inc',
       'DstTown_EventScript_Hello::\n\tend\n', eol=eol)
    _w(root / 'data/maps/DstTown/text.inc',
       'DstTown_Text_Hello::\n\t.string "Hello.$"\n', eol=eol)
    _w(root / 'data/event_scripts.s',
       '\t.include "data/maps/SrcTown/scripts.inc"\n'
       '\t.include "data/maps/DstTown/scripts.inc"\n'
       '\t.include "data/maps/SrcTown/text.inc"\n', eol=eol)


def _all_text(root):
    return {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}


def test_trainer_move_keeps_crlf_everywhere(tmp_path):
    _trainer_project(tmp_path, '\r\n')
    res = TrainerMover(str(tmp_path)).move(
        'TRAINER_CUSTOM_GUARD', 'SrcTown', 'DstTown', 5, 6)
    assert res['ok'], res
    for p, b in _all_text(tmp_path).items():
        assert b.count(b'\n') == b.count(b'\r\n'), f'{p} lost CRLF'
    dst = (tmp_path / 'data/maps/DstTown/scripts.inc').read_bytes()
    assert b'DstTown_EventScript_Guard::\r\n' in dst
    es = (tmp_path / 'data/event_scripts.s').read_bytes()
    assert b'data/maps/DstTown/text.inc"\r\n' in es


def test_trainer_move_keeps_bytes_that_are_not_utf8(tmp_path):
    _trainer_project(tmp_path, '\n')
    src = tmp_path / 'data/maps/SrcTown/scripts.inc'
    src.write_bytes(src.read_bytes().replace(
        b'@ keep this comment', b'@ keep this comment \xe9\xff'))
    res = TrainerMover(str(tmp_path)).move(
        'TRAINER_CUSTOM_GUARD', 'SrcTown', 'DstTown', 5, 6)
    assert res['ok'], res
    assert b'@ keep this comment \xe9\xff\n' in src.read_bytes()


# ── Round 3: the Maps tab shows what a rename leaves alone ────────────────

def _forest_project(root):
    r = _map_project(root, ['Forest', 'Cavern'])
    _w(root / 'data/maps/Cavern/text.inc', 'Cavern_Text_Sign::\n'
       '\t.string "The Forest lies north.$"\n')
    _w(root / 'data/maps/Cavern/scripts.inc', 'Cavern_EventScript_Sign::\n'
       '\twarp MAP_FOREST, 1, 1\n'
       '\tsetmetatile 1, 1, METATILE_ID(Forest, Tree), TRUE\n'
       '\tend\n')
    return r


def _tree_bytes(root):
    return {str(p.relative_to(root)): p.read_bytes()
            for p in root.rglob('*') if p.is_file()}


def test_rename_preview_writes_nothing_and_matches_the_real_run(tmp_path):
    r = _forest_project(tmp_path)
    before = _tree_bytes(tmp_path)
    preview = r.preview_rename('Forest', 'Woods')
    assert _tree_bytes(tmp_path) == before, 'the preview wrote files'
    assert preview['changed'], 'premise: something refers to the map'
    assert preview['leftovers'] == ['data/maps/Cavern/scripts.inc:3']
    # dialogue: Cavern's line and the map's own "Welcome to Forest."
    assert sorted(preview['dialogue']) == [
        'data/maps/Cavern/text.inc:2', 'data/maps/Woods/text.inc:2']
    r.rename_map('gMapGroup_Main', 'Forest', new_folder='Woods')
    assert r.last_rename_leftovers == preview['leftovers']
    assert sorted(r.last_rename_dialogue) == sorted(preview['dialogue'])


def test_rename_preview_refuses_where_the_rename_would(tmp_path):
    from eventide.backend.map_renamer import UnsafeMapOperationError
    r = _map_project(tmp_path, ['Route1', 'Route10'])
    with pytest.raises(UnsafeMapOperationError):
        r.preview_rename('Route1', 'Coast')


def _maps_tab_with(renamer, monkeypatch, selected):
    import eventide.ui.maps_tab as mt
    from PyQt6.QtWidgets import QDialog, QLineEdit
    texts = {'warning': [], 'information': [], 'critical': []}

    def _box(kind, answer):
        def f(*a, **k):
            texts[kind].append(a[2] if len(a) > 2 else '')
            return answer
        return staticmethod(f)
    monkeypatch.setattr(mt.QMessageBox, 'warning',
                        _box('warning', mt.QMessageBox.StandardButton.Ok))
    monkeypatch.setattr(mt.QMessageBox, 'information',
                        _box('information', None))
    monkeypatch.setattr(mt.QMessageBox, 'critical', _box('critical', None))
    tab = mt.MapsTab(_StubMW())
    tab._renamer = renamer
    monkeypatch.setattr(tab, '_selected_item_data', lambda: selected)
    for name in ('_populate_tree', '_apply_dirty_styling', '_mark_dirty'):
        monkeypatch.setattr(tab, name, lambda *a, **k: None)
    return tab, texts, QDialog, QLineEdit


def test_rename_dialog_lists_what_is_left_before_and_after(
        qapp, tmp_path, monkeypatch):
    r = _forest_project(tmp_path)
    tab, texts, QDialog, QLineEdit = _maps_tab_with(
        r, monkeypatch, {'type': 'map', 'folder': 'Forest',
                         'group': 'gMapGroup_Main'})

    def _exec(dlg):
        dlg.findChild(QLineEdit).setText('Woods')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, 'exec', _exec)
    tab._on_rename_map()
    assert not texts['critical'], texts['critical']
    confirm = texts['warning'][-1]
    assert 'data/maps/Cavern/scripts.inc:3' in confirm
    assert '2 dialogue line(s)' in confirm and 'never changed' in confirm
    done = texts['information'][-1]
    assert 'not references to the map' in done
    assert 'data/maps/Cavern/scripts.inc:3' in done
    assert 'data/maps/Cavern/text.inc:2' in done
    assert (tmp_path / 'data/maps/Woods').is_dir()


def test_delete_and_clean_say_an_emptied_group_is_kept(
        qapp, tmp_path, monkeypatch):
    r = _map_project(tmp_path, ['Meadow', 'Cavern'], groups={
        'gMapGroup_A': ['Meadow'], 'gMapGroup_B': ['Cavern']})
    (tmp_path / 'data/event_scripts.s').unlink()
    (tmp_path / 'data/layouts/layouts.json').unlink()
    g = tmp_path / 'data/maps/map_groups.json'
    data = json.loads(g.read_text(encoding='utf-8'))
    data.pop('connections_include_order')
    g.write_text(json.dumps(data), encoding='utf-8')
    r.groups = r.load_map_groups()
    tab, texts, _d, _l = _maps_tab_with(
        r, monkeypatch, {'type': 'map', 'folder': 'Meadow',
                         'group': 'gMapGroup_A'})
    import eventide.ui.maps_tab as mt
    monkeypatch.setattr(mt.QMessageBox, 'warning', staticmethod(
        lambda *a, **k: mt.QMessageBox.StandardButton.Yes))
    tab._on_delete_map()
    msg = texts['information'][-1]
    assert 'gMapGroup_A' in msg and 'kept' in msg and 'Delete Group' in msg
    # orphan clean: Cavern's folder vanishes, leaving gMapGroup_B empty
    shutil.rmtree(tmp_path / 'data/maps/Cavern')
    tab._on_clean_orphaned()
    msg = texts['information'][-1]
    assert 'Removed 1 orphaned map(s).' in msg
    assert 'gMapGroup_B' in msg and 'Delete Group' in msg
