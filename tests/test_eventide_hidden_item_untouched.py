"""Looking at a hidden item must never change it.

BUGS.md, MEDIUM 2026-11-30: vanilla CeladonCity_GameCorner has a hidden
item with ``"quantity": 100``. The Quantity box stopped at 99, so SHOWING
the item put 99 in the box, and Save wrote 99 to map.json. No edit made.

Two rules now hold, tested separately:
* the box's range is the engine's (7 bits: 1..127), so 100 shows as 100;
* a number the user did not change is handed back exactly as stored, so
  even a value the box cannot show survives being looked at.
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


def _open(qapp, monkeypatch, root, dest):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    tab = eet.EventEditorTab(_StubMW())
    tab._root_dir = root
    tab._load_map(dest)
    return tab


def _select_every_event(tab):
    for i in range(len(tab._objects)):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False


def _hidden_quantities(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    return [e.get('quantity') for e in data.get('bg_events', [])
            if e.get('type') == 'hidden_item']


@pytest.fixture
def game_corner(vanilla_mirror, tmp_path):
    src = vanilla_mirror / 'data' / 'maps' / 'CeladonCity_GameCorner'
    if not (src / 'map.json').is_file():
        pytest.skip('reference has no CeladonCity_GameCorner')
    dest = tmp_path / 'CeladonCity_GameCorner'
    shutil.copytree(src, dest)
    assert 100 in _hidden_quantities(dest / 'map.json'), (
        'premise: vanilla has a hidden item holding 100')
    return dest


def test_looking_at_every_event_then_saving_changes_nothing(
        qapp, monkeypatch, vanilla_mirror, game_corner):
    before = {n: (game_corner / n).read_bytes()
              for n in ('map.json', 'scripts.inc', 'text.inc')}
    tab = _open(qapp, monkeypatch, vanilla_mirror, game_corner)
    _select_every_event(tab)
    tab._on_save()
    for n, b in before.items():
        assert (game_corner / n).read_bytes() == b, f'{n} changed'


def test_a_value_the_box_cannot_show_survives_being_looked_at(qapp):
    panel = eet._HiddenItemPanel()
    obj = {'type': 'hidden_item', 'item': 'ITEM_POTION', 'flag': 'FLAG_X',
           'quantity': 500, 'x': 3, 'y': 4, 'elevation': 3,
           'underfoot': False}
    panel.load(obj)
    assert panel.collect()['quantity'] == 500


def test_a_real_change_is_still_saved(qapp):
    panel = eet._HiddenItemPanel()
    panel.load({'type': 'hidden_item', 'item': 'ITEM_POTION',
                'flag': 'FLAG_X', 'quantity': 100, 'x': 3, 'y': 4,
                'elevation': 3, 'underfoot': False})
    assert panel.qty_spin.value() == 100, 'the box must be able to show 100'
    panel.qty_spin.setValue(7)
    panel.x_spin.setValue(9)
    got = panel.collect()
    assert got['quantity'] == 7 and got['x'] == 9 and got['y'] == 4


def test_the_quantity_limit_is_the_projects_own(tmp_path, vanilla_mirror):
    """Read from the project's include/global.fieldmap.h, not hardcoded:
    vanilla gives 127; a project that widened the field gets its real
    limit; a project without the header falls back to vanilla's."""
    assert eet._hidden_item_quantity_max(vanilla_mirror) == 127
    wide = tmp_path / 'wide'
    (wide / 'include').mkdir(parents=True)
    src = (vanilla_mirror / 'include' / 'global.fieldmap.h').read_text(
        encoding='utf-8')
    assert '#define HIDDEN_ITEM_QUANTITY_BITS   7' in src, 'premise'
    (wide / 'include' / 'global.fieldmap.h').write_text(
        src.replace('#define HIDDEN_ITEM_QUANTITY_BITS   7',
                    '#define HIDDEN_ITEM_QUANTITY_BITS   9'),
        encoding='utf-8')
    assert eet._hidden_item_quantity_max(wide) == 511
    assert eet._hidden_item_quantity_max(tmp_path / 'nothing') == 127


def test_the_box_takes_the_projects_limit(qapp):
    panel = eet._HiddenItemPanel()
    panel.load({'type': 'hidden_item', 'item': 'ITEM_POTION',
                'flag': 'FLAG_X', 'quantity': 300, 'x': 1, 'y': 1,
                'elevation': 3, 'underfoot': False}, quantity_max=511)
    assert panel.qty_spin.value() == 300
