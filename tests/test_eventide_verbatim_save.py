"""Saving a map must not rewrite scripts nobody edited.

Phase 0 of docs/EVENTIDE_PAGES_REDESIGN_PLAN.md ("verbatim-unless-edited").
Before this rule, every label any event's pages covered was re-rendered from
parsed tuples on EVERY save — so round-trip fidelity rested entirely on the
parser and writer agreeing, and one parser path (the inline guard chain)
actively restructured scripts that were never touched.

The rule, pinned here:
1. An untouched map saves byte-identically (scripts.inc).
2. A script whose shape the pipeline would restructure is preserved verbatim
   while untouched — never silently simplified.
3. A label the user actually edited is still re-rendered (the rule must not
   freeze real edits out).
4. Unusual formatting in an untouched block survives a save that edits a
   DIFFERENT part of the same event.
5. Overwriting an acknowledged external change still writes the editor's
   state (pinned in test_eventide_external_change.py; listed here for the
   reader).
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
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'script': 'Woods_EventScript_Man'},
    ],
}

# Ordinary condition-page shape, with deliberately odd-but-legal formatting
# the renderer would normalize: doubled spaces and an extra blank line.
SCRIPTS_ODD_FORMATTING = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Flagged\n'
    '\tsetflag  FLAG_0x002\n'
    '\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man_Flagged::\n'
    '\tsetflag FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
)

# An inline guard chain: two checks sharing a target, then the body inline.
# The page pipeline restructures this shape into _When/_Skip labels on
# re-render — exactly what must NOT happen while nobody edits it.
SCRIPTS_INLINE_CHAIN = (
    'Woods_EventScript_Man::\n'
    '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Done\n'
    '\tgoto_if_set FLAG_0x002, Woods_EventScript_Man_Done\n'
    '\tsetflag FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man_Done::\n'
    '\trelease\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, scripts_text, monkeypatch):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    class _StubMW:
        def __init__(self):
            self.logs = []

        def log_message(self, msg, *a, **k):
            self.logs.append(str(msg))

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text(scripts_text, encoding='utf-8',
                                   newline='\n')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select_man(tab):
    for i, o in enumerate(tab._objects):
        if o.get('script') == 'Woods_EventScript_Man':
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return i
    raise AssertionError('Man not found')


def test_an_untouched_map_saves_byte_identically(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_ODD_FORMATTING, monkeypatch)
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    after = (d / 'scripts.inc').read_bytes()
    assert after == before, (
        'saving without edits rewrote scripts.inc — formatting, spacing or '
        'structure were normalized behind the user\'s back')


def test_an_untouched_unusual_script_is_not_restructured(qapp, tmp_path,
                                                         monkeypatch):
    """The inline guard chain used to come back as _When/_Skip labels."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_INLINE_CHAIN, monkeypatch)
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    after = (d / 'scripts.inc').read_bytes()
    assert after == before
    assert b'_When' not in after and b'_Skip' not in after


def test_a_real_edit_is_still_written(qapp, tmp_path, monkeypatch):
    """The rule must not freeze the editor: an edited page saves."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_ODD_FORMATTING, monkeypatch)
    _select_man(tab)
    tab._add_list_item(('setflag', 'FLAG_0x009'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x009' in text


def test_an_unusual_script_becomes_a_raw_page(qapp, tmp_path,
                                              monkeypatch):
    """Phase 3 upgraded the Phase 0 warning: a shape the pipeline would
    restructure is no longer an editable-but-warned command list — it is a
    Raw Page. The user sees the preserved script text, a plain-English
    explanation, and an Edit Raw Code path; the visual command list (whose
    edits would restructure the script) is off."""
    tab, _ = _make_tab(qapp, tmp_path, SCRIPTS_INLINE_CHAIN, monkeypatch)
    _select_man(tab)
    obj = tab._objects[tab._current_obj_idx]
    assert obj.get('_raw_mode'), 'the inline guard chain cannot round-trip'
    assert tab._right_stack.currentIndex() == 2, 'the raw panel is shown'
    assert 'goto_if_set FLAG_0x001' in tab._raw_view.toPlainText(), (
        'the ACTUAL on-disk script is what the user reads')
    assert 'preserved' in tab._raw_explain.text()


def test_an_ordinary_script_shows_no_rewrite_warning(qapp, tmp_path,
                                                     monkeypatch):
    tab, _ = _make_tab(qapp, tmp_path, SCRIPTS_ODD_FORMATTING, monkeypatch)
    _select_man(tab)
    assert tab.fragile_warn_lbl.isHidden()


def test_editing_one_page_leaves_the_other_pages_bytes_alone(qapp, tmp_path,
                                                             monkeypatch):
    """Touching is per-label in effect: editing page 2's body re-renders
    only that label; page 1's odd spacing survives untouched."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_ODD_FORMATTING, monkeypatch)
    _select_man(tab)
    if tab.page_tabs.count() > 1:
        tab.page_tabs.setCurrentIndex(1)
    tab._add_list_item(('setflag', 'FLAG_0x00A'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x00A' in text, 'the page-2 edit must land'
    assert 'setflag  FLAG_0x002' in text, (
        "page 1's block was re-rendered (double space normalized) even "
        'though only page 2 was edited')
