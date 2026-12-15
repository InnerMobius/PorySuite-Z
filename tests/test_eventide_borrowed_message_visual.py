"""A script that shows a message ANOTHER MAP owns is an ordinary script.

THE BUG (reported 2026-12-15 with a screenshot). Four plain commands, one of
them a ``msgbox`` whose text label lives in a different map's ``text.inc``,
opened as a Raw Page: "advanced commands or a structure EVENTide cannot
safely display". Nothing about the script was advanced.

The load baseline is taken before borrowed words are looked up, so it held
the message with no words while the page held it with them. The check that
decides on Raw Pages compared the two including the words, and so did the
save's "has this script changed?" filter. The words are not part of the
script file at all; it only says ``msgbox <label>``.

The rules pinned here: such a script opens as commands, an untouched save
changes no bytes, and an edit lands where it belongs and nowhere else.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402

BALL = 'Route1_EventScript_ItemBall'
TEXT = 'PalletTown_Text_Found'

# Odd spacing on purpose: an untouched save must not tidy it.
ROUTE1 = (
    'Route1_MapScripts::\n'
    '\t.byte 0\n'
    '\n\n\n'
    f'{BALL}::\n'
    '\tgiveitem  ITEM_POTION, 1\n'
    f'\tmsgbox {TEXT}, MSGBOX_DEFAULT\n'
    '\trelease\n'
    '\tend\n'
)
PALLET = f'{TEXT}::\n\t.string "Found something!$"\n'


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


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def opened(qapp, tmp_path, monkeypatch):
    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(
            eet.QMessageBox, name,
            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
            raising=False)
    maps = tmp_path / 'data' / 'maps'
    ball = {'graphics_id': 'OBJ_EVENT_GFX_ITEM_BALL', 'x': 8, 'y': 6,
            'elevation': 0, 'movement_type': 'MOVEMENT_TYPE_NONE',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': BALL, 'flag': 'FLAG_0x021'}
    for name, objects in (('Route1', [ball]), ('PalletTown', [])):
        _write(maps / name / 'map.json', json.dumps(
            {'id': f'MAP_{name.upper()}', 'name': name,
             'object_events': objects, 'warp_events': [],
             'coord_events': [], 'bg_events': []}, indent=2) + '\n')
    _write(maps / 'Route1' / 'scripts.inc', ROUTE1)
    _write(maps / 'Route1' / 'text.inc',
           'Route1_Text_Own::\n\t.string "Mine.$"\n')
    _write(maps / 'PalletTown' / 'scripts.inc',
           'PalletTown_MapScripts::\n\t.byte 0\n')
    _write(maps / 'PalletTown' / 'text.inc', PALLET)
    _write(tmp_path / 'data' / 'event_scripts.s',
           'Common_EventScript_Nop::\n\treturn\n'
           + ''.join(f'\t.include "data/maps/{m}/{k}.inc"\n'
                     for k in ('scripts', 'text')
                     for m in ('Route1', 'PalletTown')))

    mw = _StubMW()
    mw.project_dir = str(tmp_path)
    tab = eet.EventEditorTab(mw)
    tab._root_dir = tmp_path
    tab._load_map(maps / 'Route1')
    i = next(i for i, o in enumerate(tab._objects) if o.get('script') == BALL)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab, tab._objects[i], tmp_path


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob('*') if p.is_file()}


def _changed(before, after):
    return sorted(p for p in set(before) | set(after)
                  if before.get(p) != after.get(p))


def test_it_opens_as_commands_with_the_words_shown(opened):
    tab, obj, _ = opened
    assert not obj.get('_raw_mode')
    assert tab._right_stack.currentIndex() == 0, 'the command list shows'
    cmds = obj['_pages'][0]['commands']
    assert [c[0] for c in cmds if c][:2] == ['giveitem', 'message']
    assert 'Found something!' in next(c for c in cmds if c[0] == 'message')[2]
    assert not tab._event_rewrites_unfaithfully(obj)


def test_looking_and_saving_changes_no_byte(opened):
    tab, _, root = opened
    before = _tree(root)
    tab._on_save()
    assert _changed(before, _tree(root)) == []


def test_a_command_edit_lands_in_this_maps_script_only(opened):
    tab, obj, root = opened
    before = _tree(root)
    page = obj['_pages'][0]
    page['commands'] = [('giveitem', 'ITEM_ANTIDOTE, 1')
                        if c and c[0] == 'giveitem' else c
                        for c in page['commands']]
    tab._display_object(tab._current_obj_idx)
    tab._loading = False
    tab._mark_dirty()
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == ['data/maps/Route1/scripts.inc']
    saved = after['data/maps/Route1/scripts.inc'].decode('utf-8')
    assert 'giveitem ITEM_ANTIDOTE, 1' in saved
    assert f'msgbox {TEXT}, MSGBOX_DEFAULT' in saved


def test_a_structure_the_pages_cannot_rebuild_is_still_caught(opened):
    """Only the words are ignored: any other difference still counts."""
    tab, obj, _ = opened
    tab._script_baseline[BALL] = [
        ('message', 'Other_Label', '', *c[3:]) if c[0] == 'message' else c
        for c in tab._script_baseline[BALL]]
    assert tab._event_rewrites_unfaithfully(obj)
