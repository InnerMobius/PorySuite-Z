"""The "Fires while:" row must offer a way to get a free variable.

Regression guard for the 2026-11-25 report: there was no control anywhere in
the Event Editor to get the next available variable — the flag side has
"Find unused" in three places (top bar, Hide when flag, Set Flag), the
variable a trigger fires on had none. The Run-once tick box claims one
silently, which is how a variable "pops up" with no way to ask for another
or to see that it is free.

The button uses the same picking rule as Run once (`_claim_free_variable`):
a lasting variable, plain numbered slots preferred over named ones, anything
already handed out in this session skipped. When the trigger's script holds
the Run-once closing "Set Variable", that step is moved to the new variable
along with the condition, so the pair cannot drift apart.

Maps here are built in a temp directory; no game source is read. The free
pool is stubbed at the `var_flag_manager` boundary so the test controls it.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


MAP = {
    'name': 'Woods',
    'coord_events': [
        # The trigger under test.
        {'type': 'trigger', 'x': 19, 'y': 18, 'elevation': 0,
         'var': 'VAR_0x402A', 'var_value': '0',
         'script': 'Woods_EventScript_Intro'},
        # A second trigger already sitting on the pool's first candidate, so
        # the session-taken exclusion is exercised: the button must skip it.
        {'type': 'trigger', 'x': 20, 'y': 18, 'elevation': 0,
         'var': 'VAR_0x4050', 'var_value': '0', 'script': 'NULL'},
    ],
}

POOL = ['VAR_0x4050', 'VAR_0x4051']


@pytest.fixture
def tab(qapp, tmp_path, monkeypatch):
    # The free pool is what the project scan would hand back; stubbing it at
    # the module boundary keeps the test in charge of what is "free".
    monkeypatch.setattr(eet.var_flag_manager, 'cached_scan',
                        lambda root, kind: object())
    monkeypatch.setattr(eet.var_flag_manager, 'auto_claim_names',
                        lambda entries: list(POOL))
    # Dialogs: confirmations say Yes unless a test overrides.
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text('', encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t


def _select_trigger(tab, n=0):
    idx = [i for i, o in enumerate(tab._objects)
           if o.get('_event_type') == 'coord'][n]
    tab._display_object(idx)
    tab._loading = False
    return idx


def test_the_row_offers_find_unused(tab):
    """The control exists on the Fires-while row — the regression itself."""
    _select_trigger(tab)
    btn = tab._btn_find_trigger_var
    assert btn.text() == 'Find unused'
    assert btn.parentWidget() is tab.trigger_row


def test_it_fills_the_picker_with_a_free_variable(tab):
    """Clicking hands out a variable, skipping one another event holds."""
    _select_trigger(tab)
    fired = []
    tab.data_changed.connect(lambda: fired.append(1))
    tab._btn_find_trigger_var.click()
    # VAR_0x4050 is on the other trigger, so the next candidate wins.
    assert tab.trigger_var_picker.selected_constant() == 'VAR_0x4051'
    assert fired, 'handing out a variable must mark the map dirty'


def test_cancel_keeps_the_current_variable(tab, monkeypatch):
    """The confirm is real: Cancel changes nothing at all."""
    _select_trigger(tab)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Cancel),
        raising=False)
    fired = []
    tab.data_changed.connect(lambda: fired.append(1))
    tab._btn_find_trigger_var.click()
    assert tab.trigger_var_picker.selected_constant() == 'VAR_0x402A'
    assert not fired


def test_the_run_once_setvar_moves_with_the_variable(tab):
    """The closing Set Variable must keep naming the condition's variable.

    Otherwise the trigger fires on the new variable while the script sets the
    old one: the scene plays forever and the Run-once tick quietly unticks.
    """
    _select_trigger(tab)
    tab._add_list_item(('setvar', 'VAR_0x402A, 1'), -1)
    assert tab._run_once_setvar_index('VAR_0x402A') is not None
    tab._btn_find_trigger_var.click()
    assert tab.trigger_var_picker.selected_constant() == 'VAR_0x4051'
    assert tab._run_once_setvar_index('VAR_0x4051') is not None, \
        'the Set Variable step must move to the new variable'
    assert tab._run_once_setvar_index('VAR_0x402A') is None, \
        'no stale Set Variable on the old variable may remain'


def test_an_exhausted_pool_is_reported_not_silently_ignored(tab, monkeypatch):
    """Nothing free: the picker keeps its value and the user is told."""
    _select_trigger(tab)
    monkeypatch.setattr(eet.var_flag_manager, 'auto_claim_names',
                        lambda entries: [])
    told = []
    monkeypatch.setattr(
        eet.QMessageBox, 'information',
        staticmethod(lambda *a, **k: told.append(a)), raising=False)
    tab._btn_find_trigger_var.click()
    assert tab.trigger_var_picker.selected_constant() == 'VAR_0x402A'
    assert told, 'an empty pool must be reported to the user'


# ── the Set Variable command dialog has the same shortcut ──────────────────

def test_set_variable_widget_offers_find_unused(qapp, monkeypatch):
    """Set Flag has had this button; Set Variable gets its twin."""
    monkeypatch.setattr(eet, '_FIND_UNUSED_VAR_CB', lambda: 'VAR_0x4051')
    w = eet._SetVarWidget(var='VAR_0x402A')
    assert w._btn_find.text() == 'Find unused'
    assert not w._btn_find.isHidden()
    w._btn_find.click()
    assert w.picker.selected_constant() == 'VAR_0x4051'
    assert w.to_tuple() == ('setvar', 'VAR_0x4051, 0')


def test_set_variable_button_hides_without_a_project_hook(qapp, monkeypatch):
    """No tab registered (tests, no project open): no dead button."""
    monkeypatch.setattr(eet, '_FIND_UNUSED_VAR_CB', None)
    w = eet._SetVarWidget()
    assert w._btn_find.isHidden()


def test_set_variable_empty_pool_is_reported(qapp, monkeypatch):
    monkeypatch.setattr(eet, '_FIND_UNUSED_VAR_CB', lambda: '')
    told = []
    monkeypatch.setattr(
        eet.QMessageBox, 'information',
        staticmethod(lambda *a, **k: told.append(a)), raising=False)
    w = eet._SetVarWidget(var='VAR_0x402A')
    w._btn_find.click()
    assert w.picker.selected_constant() == 'VAR_0x402A'
    assert told


def test_the_tab_registers_the_variable_hook(tab):
    """Constructing the editor wires the hook, exactly like the flag one."""
    assert eet._FIND_UNUSED_VAR_CB is not None
