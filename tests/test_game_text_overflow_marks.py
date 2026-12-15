"""Characters past the per-line limit are tinted red in the message box.

The mark is an overlay (extra selections), so it must never change the text
that is saved, and it is opt-in: only boxes that ask for it get it.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


@pytest.fixture(scope='module')
def qapp():
    pytest.importorskip('PyQt6.QtWidgets')
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_overflow_starts_at_the_first_character_past_the_limit():
    from ui.game_text_edit import overflow_start
    assert overflow_start('a' * 36, 36) is None
    assert overflow_start('a' * 37, 36) == 36
    # Placeholders take no columns, as the counter says.
    line = '{PLAYER}' + 'a' * 37
    assert overflow_start(line, 36) == len('{PLAYER}') + 36
    assert overflow_start('{PLAYER}' + 'a' * 36, 36) is None


def _marks(edit):
    return [(s.cursor.selectionStart(), s.cursor.selectionEnd())
            for s in edit.editor.extraSelections()]


def test_the_box_marks_only_the_overflow(qapp):
    from ui.game_text_edit import GameTextEdit
    w = GameTextEdit(max_chars_per_line=36, max_lines=20, mark_overflow=True)
    w.set_eventide_text('short line\n' + 'b' * 40 + '$')
    plain = w.editor.toPlainText()
    second = plain.index('b')
    assert _marks(w) == [(second + 36, second + 40)]
    w.editor.setPlainText('fits')
    assert _marks(w) == []
    w.deleteLater()
    qapp.processEvents()


def test_marking_never_changes_the_saved_text(qapp):
    from ui.game_text_edit import GameTextEdit
    text = 'x' * 50 + '$'
    plain_box = GameTextEdit(max_chars_per_line=36, max_lines=20)
    marked = GameTextEdit(max_chars_per_line=36, max_lines=20,
                          mark_overflow=True)
    plain_box.set_eventide_text(text)
    marked.set_eventide_text(text)
    assert marked.get_eventide_text() == plain_box.get_eventide_text()
    plain_box.deleteLater()
    marked.deleteLater()
    qapp.processEvents()


def test_boxes_that_do_not_ask_are_unchanged(qapp):
    from ui.game_text_edit import GameTextEdit
    w = GameTextEdit(max_chars_per_line=36, max_lines=20)
    w.set_eventide_text('y' * 50 + '$')
    assert _marks(w) == []
    w.deleteLater()
    qapp.processEvents()


def test_eventide_message_box_marks_past_36(qapp):
    from eventide.ui.event_editor_tab import _MessageWidget
    w = _MessageWidget(text='z' * 40 + '$', msg_type='MSGBOX_DEFAULT')
    assert _marks(w.text_edit) == [(36, 40)]
    w.deleteLater()
    qapp.processEvents()
