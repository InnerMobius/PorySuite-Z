"""The Raw Message Text window must not let text land behind the end mark.

In the game's text `$` means "end of message". The Raw window used to show
the message's closing `$`. Emptying a message left the window holding only
`$`; text pasted after it was saved as `$My text...$`, and the game showed an
empty box. The window now hides the closing mark, adds it back on Save, and
refuses a `$` typed or pasted anywhere in the box.

Drives the real window with QDialog.exec replaced by a stand-in "user".
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit)

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def user(qapp, monkeypatch):
    """Stand-in for the person at the Raw window: shows what the box held,
    then pastes `paste` at the END of the box (where a click puts the cursor)
    and presses Save."""
    seen = {'warnings': []}
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(
        lambda *a, **k: seen['warnings'].append(a[2])))

    def exec_(dlg):
        box = dlg.findChild(QPlainTextEdit)
        seen['shown'] = box.toPlainText()
        cur = box.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        cur.insertText(seen['paste'])
        box.setTextCursor(cur)
        dlg.findChild(QDialogButtonBox).button(
            QDialogButtonBox.StandardButton.Save).click()
        return dlg.result() or QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, 'exec', exec_)
    return seen


def _widget(text):
    return eet._MessageWidget('Town_EventScript_Man_Text', text,
                              'MSGBOX_DEFAULT')


def test_emptied_message_then_paste_keeps_the_words(user):
    w = _widget('Hello there!$')
    w.text_edit.set_eventide_text('')          # the user removed the text
    user['paste'] = 'My boss has been away\nfor a while!'
    w._edit_raw_text()
    assert user['shown'] == '', 'the end mark is not shown'
    text = w.to_tuple()[2]
    assert text == 'My boss has been away\nfor a while!$'
    assert text.count('$') == 1 and not text.startswith('$')


def test_existing_text_is_shown_without_its_end_mark(user):
    w = _widget('Hello there!$')
    user['paste'] = ''
    w._edit_raw_text()
    assert user['shown'] == 'Hello there!'
    assert w.to_tuple()[2] == 'Hello there!$', 'unchanged by a plain Save'


def test_a_stray_end_mark_is_refused(user):
    w = _widget('Hello there!$')
    user['paste'] = ' $Bye'
    w._edit_raw_text()
    assert user['warnings'], 'the user is told why'
    assert w.to_tuple()[2] == 'Hello there!$', 'nothing was taken in'


def test_colour_tokens_survive_the_round_trip(user):
    src = '{COLOR RED}{SHADOW LIGHT_RED}boss{COLOR DARK_GRAY}{SHADOW LIGHT_GRAY} is away$'
    w = _widget(src)
    user['paste'] = ''
    w._edit_raw_text()
    assert '$' not in user['shown']
    assert w.to_tuple()[2] == w.text_edit.get_eventide_text()
    assert w.to_tuple()[2].endswith(' is away$')
