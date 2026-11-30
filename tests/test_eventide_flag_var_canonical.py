"""Typed flag/variable text is canonicalized to a real project constant.

The condition pickers and the trigger's Fires-while row are editable, and
the dropdown lists deliberately hide the hex-named constants (VAR_0x402C,
FLAG_0x020) — which makes them exactly what users type by hand. The save
path used to write the typed text verbatim, so '402C' landed in
scripts.inc as ``goto_if_eq 402C, 1, ...`` and broke the GAME build
("junk at end of line, first unrecognized character is `C'").

Canonicalization lives in ``ConstantsManager.canonical_flag_or_var`` and
is applied by ``ConstantPicker.selected_constant`` (trigger gate, every
var/flag command argument) and by the condition rows' save path.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from eventide.backend.constants_manager import ConstantsManager  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    pytest.importorskip('PyQt6.QtWidgets')
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _known_names(monkeypatch):
    """Pin the known-name lists so results don't depend on whether (or
    with which project) ConstantsManager was loaded earlier in the run."""
    monkeypatch.setattr(ConstantsManager, 'VARS_ALL',
                        ['VAR_0x402C', 'VAR_STARTER_MON'])
    monkeypatch.setattr(ConstantsManager, 'FLAGS_ALL', ['FLAG_0x020'])


def test_bare_hex_becomes_the_var_constant():
    f = ConstantsManager.canonical_flag_or_var
    assert f('402C', 'VAR_') == 'VAR_0x402C'
    assert f('  402c ', 'VAR_') == 'VAR_0x402C'
    assert f('0x402c', 'VAR_') == 'VAR_0x402C'
    assert f('VAR_402C', 'VAR_') == 'VAR_0x402C'
    assert f('var_0x402c', 'VAR_') == 'VAR_0x402C'


def test_hex_not_in_the_headers_is_still_constructed():
    # A project may not define every hex var; the constructed name is the
    # only form that can ever build, and the manage dialog can add it.
    assert ConstantsManager.canonical_flag_or_var('4050', 'VAR_') == \
        'VAR_0x4050'
    assert ConstantsManager.canonical_flag_or_var('0x2A0', 'FLAG_') == \
        'FLAG_0x2A0'


def test_flags_canonicalize_like_vars():
    f = ConstantsManager.canonical_flag_or_var
    assert f('20', 'FLAG_') == 'FLAG_0x20'
    assert f('0x020', 'FLAG_') == 'FLAG_0x020', 'header spelling wins'
    assert f('flag_0x020', 'FLAG_') == 'FLAG_0x020'


def test_known_names_get_their_exact_spelling():
    f = ConstantsManager.canonical_flag_or_var
    assert f('VAR_STARTER_MON', 'VAR_') == 'VAR_STARTER_MON'
    assert f('var_starter_mon', 'VAR_') == 'VAR_STARTER_MON'


def test_names_that_are_not_hex_ids_are_left_alone():
    f = ConstantsManager.canonical_flag_or_var
    # All-letter tokens are names, even when the letters happen to be
    # valid hex digits.
    assert f('FADE', 'VAR_') == 'FADE'
    # Another family's prefix is never rewritten into this family.
    assert f('FLAG_20', 'VAR_') == 'FLAG_20'
    assert f('VAR_20', 'FLAG_') == 'VAR_20'
    # A project's own named constant passes through untouched.
    assert f('MY_STORY_COUNTER', 'VAR_') == 'MY_STORY_COUNTER'
    assert f('', 'VAR_') == ''
    # Five hex digits is not a 16-bit id.
    assert f('12345', 'VAR_') == '12345'


def test_constant_picker_returns_the_canonical_var(qapp):
    from eventide.ui.widgets import ConstantPicker
    picker = ConstantPicker(['VAR_STARTER_MON'], prefix='VAR_')
    picker.setEditText('402C')
    assert picker.selected_constant() == 'VAR_0x402C'
    picker.setEditText('VAR_STARTER_MON')
    assert picker.selected_constant() == 'VAR_STARTER_MON'
    picker.setEditText('MY_STORY_COUNTER')
    assert picker.selected_constant() == 'MY_STORY_COUNTER'
    picker.deleteLater()
    qapp.processEvents()
