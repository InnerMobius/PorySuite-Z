"""EVENTide keeps map.json fields, templates and script blocks it did not edit.

Each case below changed data on a save where the user edited nothing (or
something else):

* viewing an object rewrote ``"flag": "123"`` to ``FLAG_0x123`` (a different
  flag), and added a ``flag`` key the object never had;
* viewing a trigger rewrote ``"var": "0x40FF"`` to ``VAR_0x40FF`` and an int
  ``var_value`` to a string;
* the My Templates store (a user document) was wiped by a save after it
  failed to parse, and lost keys / rows the loader does not know;
* deleting an event's script block took the next block's comments with it,
  collapsed blank lines file-wide and turned CRLF into LF.

The editor is rooted at a private copy of the reference (vanilla_mirror).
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
def quiet(monkeypatch):
    shown = []
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(
            eet.QMessageBox, name,
            staticmethod(lambda *a, **k: shown.append(a[2] if len(a) > 2
                                                      else '')),
            raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)
    return shown


def _open(root, dest):
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    tab = eet.EventEditorTab(_StubMW())
    tab._root_dir = root
    tab._load_map(dest)
    return tab


def _dump(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + '\n'


@pytest.fixture
def route22(vanilla_mirror, tmp_path):
    src = vanilla_mirror / 'data' / 'maps' / 'Route22'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no Route22')
    dest = tmp_path / 'Route22'
    shutil.copytree(src, dest)
    data = json.loads((dest / 'map.json').read_text(encoding='utf-8'))
    obj = data['object_events'][0]
    obj['flag'] = '123'                    # decimal flag id
    extra = dict(obj, local_id='LOCALID_ROUTE22_HELPER', x=obj['x'] + 1)
    extra.pop('flag')                      # an object with no flag key
    data['object_events'].append(extra)
    for row in data['coord_events']:
        row['var'] = '0x40FF'
        row['var_value'] = int(row['var_value'])
    (dest / 'map.json').write_text(_dump(data), encoding='utf-8',
                                   newline='\n')
    return dest


def _view_everything(tab):
    for i in range(len(tab._objects)):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
    tab._collect_current()


def test_viewing_and_saving_changes_no_map_json_bytes(
        qapp, quiet, vanilla_mirror, route22):
    before = (route22 / 'map.json').read_bytes()
    tab = _open(vanilla_mirror, route22)
    _view_everything(tab)
    tab._on_save()
    after = (route22 / 'map.json').read_bytes()
    assert after == before, 'viewing + saving rewrote map.json'


def test_a_real_flag_and_id_edit_is_still_written(
        qapp, quiet, vanilla_mirror, route22):
    tab = _open(vanilla_mirror, route22)
    idx = next(i for i, o in enumerate(tab._objects)
               if o.get('local_id') == 'LOCALID_ROUTE22_RIVAL')
    tab.obj_combo.setCurrentIndex(idx)
    tab._display_object(idx)
    tab._loading = False
    tab.obj_flag_combo.setEditText('0x20')
    tab.obj_id_edit.setText('Bob')
    tab._collect_current()
    obj = tab._objects[idx]
    assert obj['flag'] == 'FLAG_0x20'
    assert obj['local_id'] == 'LOCALID_ROUTE22_BOB'


# ── My Templates store ────────────────────────────────────────────────────

def _tab_at(root):
    tab = eet.EventEditorTab(_StubMW())
    tab._root_dir = root
    return tab


def test_template_save_keeps_unknown_data_and_bom(qapp, quiet, tmp_path):
    store = tmp_path / 'eventide_page_templates.json'
    original = {
        'Plain': [['msgbox', 'Text_A', 'MSGBOX_DEFAULT'], ['end']],
        'Fancy': {'commands': [['lock'], 'not a row', ['end']],
                  'properties': {'graphics_id': 'OBJ_EVENT_GFX_BOY',
                                 'custom_prop': 7},
                  'note': {'author': 'me', 'tags': ['a', 'b']}},
    }
    store.write_bytes(('﻿' + json.dumps(original, indent=4))
                      .encode('utf-8'))
    tab = _tab_at(tmp_path)
    templates = tab._load_page_templates()
    assert set(templates) == {'Plain', 'Fancy'}, 'BOM must not hide the store'
    templates['Added'] = {'commands': [('release',), ('end',)],
                          'properties': {}}
    assert tab._save_page_templates(templates)
    raw = store.read_bytes()
    assert raw.startswith('﻿'.encode('utf-8'))
    saved = json.loads(raw.decode('utf-8-sig'))
    assert list(saved) == ['Plain', 'Fancy', 'Added']
    assert saved['Plain'] == original['Plain']
    assert saved['Fancy'] == original['Fancy'], 'untouched entry rewritten'
    assert saved['Added'] == [['release'], ['end']]


def test_editing_one_template_keeps_its_extra_keys(qapp, quiet, tmp_path):
    store = tmp_path / 'eventide_page_templates.json'
    store.write_text(json.dumps({
        'T': {'commands': [['end']], 'properties': {},
              'note': 'keep me'}}), encoding='utf-8')
    tab = _tab_at(tmp_path)
    templates = tab._load_page_templates()
    templates['T'] = {'commands': [('lock',), ('end',)], 'properties': {}}
    assert tab._save_page_templates(templates)
    saved = json.loads(store.read_text(encoding='utf-8'))
    assert saved['T'] == {'note': 'keep me', 'commands': [['lock'], ['end']]}


def test_unreadable_store_is_never_overwritten(qapp, quiet, tmp_path):
    store = tmp_path / 'eventide_page_templates.json'
    broken = b'{"Mine": [["end"]],}\n'          # trailing comma
    store.write_bytes(broken)
    tab = _tab_at(tmp_path)
    assert tab._load_page_templates() == {}
    ok = tab._save_page_templates(
        {'New': {'commands': [('end',)], 'properties': {}}})
    assert ok is False
    assert store.read_bytes() == broken, 'the store was overwritten'
    assert quiet, 'the user must be told why nothing was saved'


# ── Deleting script blocks ────────────────────────────────────────────────

_INC = ('Map_EventScript_Keep::\r\n'
        '\tend\r\n'
        '\r\n'
        '\r\n'
        '\r\n'
        'Map_EventScript_Gone::\r\n'
        '\tmsgbox Map_Text_Gone\r\n'
        '\tend\r\n'
        '\r\n'
        '@ This comment belongs to the next script\r\n'
        'Map_EventScript_Next::\r\n'
        '\tend\r\n')


def test_strip_label_blocks_keeps_neighbours_and_crlf(tmp_path):
    p = tmp_path / 'scripts.inc'
    p.write_bytes(_INC.encode('utf-8'))
    assert eet._strip_label_blocks(p, {'Map_EventScript_Gone'}) == 1
    got = p.read_bytes().decode('utf-8')
    assert 'Map_EventScript_Gone' not in got
    assert '@ This comment belongs to the next script\r\n' \
           'Map_EventScript_Next::' in got
    assert '\n' not in got.replace('\r\n', ''), 'line endings changed'
    assert got == ('Map_EventScript_Keep::\r\n\tend\r\n\r\n'
                   '@ This comment belongs to the next script\r\n'
                   'Map_EventScript_Next::\r\n\tend\r\n')


def test_blank_runs_away_from_the_cut_are_kept(tmp_path):
    p = tmp_path / 'scripts.inc'
    text = ('A::\n\tend\n\n\n\nB::\n\tend\n\nNULL::\n\tend\n\nC::\n\tend\n')
    p.write_text(text, encoding='utf-8', newline='')
    assert eet._strip_sentinel_blocks(p)
    assert p.read_text(encoding='utf-8', newline='') == (
        'A::\n\tend\n\n\n\nB::\n\tend\n\nC::\n\tend\n')


def test_trainer_mover_strip_keeps_next_blocks_comment():
    from eventide.backend.trainer_mover import _strip_blocks
    text = ('A::\n\tend\n\n\n\nGone::\n\tend\n\n@ about B\nB::\n\tend\n')
    out, n = _strip_blocks(text, {'Gone'})
    assert n == 1
    assert out == 'A::\n\tend\n\n@ about B\nB::\n\tend\n'
    text2 = 'X::\n\tend\n\n\n\nY::\n\tend\n\nGone::\n\tend\n'
    out2, _ = _strip_blocks(text2, {'Gone'})
    assert out2.startswith('X::\n\tend\n\n\n\nY::'), 'far blank run collapsed'
