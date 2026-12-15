"""A page template brings its own message to every map it is used on.

THE BUG (reported 2026-12-15). Five templates were built by editing one page
and saving it under five names. Each stored its own words, and each also
stored the text label the page had on the map it was built on. Applied
anywhere, all five pointed at that one label, so every event showed whatever
the first map's text says — and, the label being another map's, the event
locked into a Raw Page.

The rules: the template's words win, each event gets its own label in its own
map's text file, the map the template was built on is not touched, and a
template saved from now on does not carry a label that belongs to one place.
"""
import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402

HOME_LABEL = 'PalletTown_Text_1'


def _tpl(words, label=HOME_LABEL):
    return [['message', label, words, 'MSGBOX_DEFAULT'], ['end']]


STORE = {
    'Small': _tpl('Worth 5 coins!\nNot too shabby...$'),
    'Big': _tpl('Worth 100 coins!$'),
    'Common': _tpl('Please wait.$', 'gText_Common'),
    'No Words': _tpl('', HOME_LABEL),
}


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


class _StubMW:
    def log_message(self, *a, **k):
        pass

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))


@pytest.fixture
def project(qapp, tmp_path, monkeypatch):
    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(
            eet.QMessageBox, name,
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
            raising=False)
    for name, scripts in (('PalletTown', 'A'), ('Route1', 'AB')):
        objs = [{'graphics_id': 'OBJ_EVENT_GFX_ITEM_BALL', 'x': i, 'y': 1,
                 'elevation': 0, 'script': f'{name}_EventScript_{x}',
                 'flag': '0'} for i, x in enumerate(scripts)]
        d = tmp_path / 'data' / 'maps' / name
        _write(d / 'map.json', json.dumps(
            {'id': f'MAP_{name.upper()}', 'name': name,
             'object_events': objs, 'warp_events': [], 'coord_events': [],
             'bg_events': []}, indent=2) + '\n')
        _write(d / 'scripts.inc', f'{name}_MapScripts::\n\t.byte 0\n' + ''.join(
            f'\n{name}_EventScript_{x}::\n\tend\n' for x in scripts))
    _write(tmp_path / 'data/maps/PalletTown/text.inc',
           f'{HOME_LABEL}::\n\t.string "Worth 100 coins!$"\n')
    _write(tmp_path / 'data/maps/Route1/text.inc',
           'Route1_Text_1::\n\t.string "Mine.$"\n')
    _write(tmp_path / 'data/text/common.inc',
           'gText_Common::\n\t.string "Please wait.$"\n')
    _write(tmp_path / 'data/event_scripts.s',
           '\t.include "data/maps/PalletTown/scripts.inc"\n'
           '\t.include "data/maps/Route1/scripts.inc"\n'
           '\t.include "data/maps/PalletTown/text.inc"\n'
           '\t.include "data/maps/Route1/text.inc"\n')
    _write(tmp_path / 'eventide_page_templates.json',
           json.dumps(STORE, indent=2))
    return tmp_path


def _open(root, map_name):
    mw = _StubMW()
    mw.project_dir = str(root)
    tab = eet.EventEditorTab(mw)
    tab._root_dir = root
    tab._load_map(root / 'data' / 'maps' / map_name)
    return tab


def _select(tab, script):
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == script)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab._objects[i]


def _message(obj):
    return next(c for c in obj['_pages'][0]['commands'] if c[0] == 'message')


def _read(root, rel):
    return (root / rel).read_text(encoding='utf-8')


def test_each_event_gets_the_templates_words_in_its_own_map(project):
    pallet = _read(project, 'data/maps/PalletTown/text.inc')
    store = _read(project, 'eventide_page_templates.json')
    tab = _open(project, 'Route1')
    for x, name in (('A', 'Small'), ('B', 'Big')):
        obj = _select(tab, f'Route1_EventScript_{x}')
        tab._apply_page_template(obj, f'Route1_EventScript_{x}', name)
    tab._on_save()

    scripts = _read(project, 'data/maps/Route1/scripts.inc')
    texts = _read(project, 'data/maps/Route1/text.inc')
    assert HOME_LABEL not in scripts
    assert 'msgbox Route1_Text_2, MSGBOX_DEFAULT' in scripts
    assert 'msgbox Route1_Text_3, MSGBOX_DEFAULT' in scripts
    assert 'Worth 5 coins!' in texts and 'Worth 100 coins!' in texts
    assert 'Mine.' in texts
    assert _read(project, 'data/maps/PalletTown/text.inc') == pallet
    assert _read(project, 'eventide_page_templates.json') == store

    # Reopened: an ordinary event, with the right words.
    again = _open(project, 'Route1')
    obj = _select(again, 'Route1_EventScript_A')
    assert not obj.get('_raw_mode')
    assert 'Worth 5 coins!' in _message(obj)[2]


def test_on_the_map_it_came_from_it_is_a_copy_too(project):
    """Same label, different words: the label's own text must survive."""
    tab = _open(project, 'PalletTown')
    obj = _select(tab, 'PalletTown_EventScript_A')
    tab._apply_page_template(obj, 'PalletTown_EventScript_A', 'Small')
    tab._on_save()
    texts = _read(project, 'data/maps/PalletTown/text.inc')
    assert 'Worth 100 coins!' in texts and 'Worth 5 coins!' in texts


def test_insert_template_follows_the_same_rule(project):
    tab = _open(project, 'Route1')
    _select(tab, 'Route1_EventScript_A')
    tab._insert_page_template('Small')
    msg = next(c for c in tab._cmd_tuples if c[0] == 'message')
    assert msg[1] is None and 'Worth 5 coins!' in msg[2]


def test_project_wide_text_and_wordless_labels_are_kept(project):
    tab = _open(project, 'Route1')
    assert tab._own_template_texts(STORE['Common'])[0][1] == 'gText_Common'
    assert tab._own_template_texts(STORE['No Words'])[0][1] == HOME_LABEL
    # Reworded in the template: no longer the project-wide text.
    assert tab._own_template_texts(
        _tpl('Wait!$', 'gText_Common'))[0][1:3] == (None, 'Wait!$')


def test_a_new_template_does_not_store_this_maps_label(project, monkeypatch):
    tab = _open(project, 'Route1')
    obj = _select(tab, 'Route1_EventScript_A')
    obj['_pages'][0]['commands'] = [
        ('message', 'Route1_Text_1', 'Mine.$', 'MSGBOX_DEFAULT'), ('end',)]
    tab._display_object(tab._current_obj_idx)
    tab._loading = False
    monkeypatch.setattr(eet.QInputDialog, 'getText',
                        staticmethod(lambda *a, **k: ('New One', True)))
    tab._save_current_page_as_template()
    data = json.loads(_read(project, 'eventide_page_templates.json'))
    entry = data['New One']
    rows = entry['commands'] if isinstance(entry, dict) else entry
    assert rows[0][:3] == ['message', None, 'Mine.$']
    assert {k: data[k] for k in STORE} == STORE, 'existing templates untouched'
    # Saving a template leaves the page it came from alone.
    assert _message(obj)[1] == 'Route1_Text_1'
