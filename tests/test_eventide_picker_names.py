"""Dropdowns show the PROJECT's names for things, not names derived from
constants.

THE GAP (reported 2026-11-29). A project renames an item (the constant stays,
the name the player reads changes). The command list already showed the real
name (_stringize reads _DISPLAY_NAMES), but every ConstantPicker dropdown
derived its pretty name from the constant's spelling — so the list said one
name and the picker offered another, and the picker's name was one the game
no longer uses anywhere. "Those item names don't match my actual game items."

WHAT IS GUARDED HERE:
  * With project names installed (widgets.set_pretty_names), a picker shows
    them; the raw constant stays visible and is still what comes back.
  * Without them (tests, early startup), the derived spelling is unchanged.
  * set_constant still finds the renamed entry.
  * _set_display_data installs the names as part of its normal run.
"""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
import eventide.ui.widgets as w  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def names(qapp):
    yield
    # Never leak into other tests: reset BOTH the picker names and the
    # event editor's display dicts (which _set_display_data also fills).
    eet._set_display_data(species=[], items=[], moves=[], trainers={})
    w.set_pretty_names({})


def _displays(picker):
    return [picker.itemText(i) for i in range(picker.count())]


def test_project_names_win_and_the_raw_constant_still_comes_back(names):
    w.set_pretty_names({'ITEM_POTION': 'Recovery Heart'})
    p = w.ConstantPicker(['ITEM_POTION', 'ITEM_NUGGET'], prefix='ITEM_')
    assert 'Recovery Heart  (ITEM_POTION)' in _displays(p)
    assert 'Nugget  (ITEM_NUGGET)' in _displays(p)   # no name -> derived
    p.set_constant('ITEM_POTION')
    assert p.currentText() == 'Recovery Heart  (ITEM_POTION)'
    assert p.selected_constant() == 'ITEM_POTION'


def test_without_installed_names_nothing_changes(names):
    w.set_pretty_names({})
    p = w.ConstantPicker(['ITEM_POTION'], prefix='ITEM_')
    assert _displays(p) == ['Potion  (ITEM_POTION)']


def test_set_display_data_installs_the_names(names):
    eet._set_display_data(
        species=[], items=[('ITEM_POTION', 'Recovery Heart')],
        moves=[], trainers={})
    p = w.ConstantPicker(['ITEM_POTION'], prefix='ITEM_')
    assert _displays(p) == ['Recovery Heart  (ITEM_POTION)']
