"""Nested Show Choices: a choice inside another choice's branch.

A reported book event ("Keep reading?" Yes/No inside the Yes of another
Yes/No) opened in the editor completely flat after reopening, and edits showed
branch markers that seemed to belong to the wrong block. What was on disk was
correct. Causes found (BUGS.md 2026-12-21):

* rows were drawn in three places; two of them (``refresh_display_names``,
  which runs once a map's names arrive, and ``_refresh_item``, after an edit)
  wrote the bare command text, dropping the indentation and branch names;
* Up / Down swapped single rows, so a Show Choices, When or Branch End line
  could be moved away from its block;
* a command added with a Show Choices line selected went between it and its
  first When line, where it belongs to no branch;
* Copy took only the selected rows, so half a block could be pasted.

Everything runs on throwaway projects in the test's temp folder.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

import eventide.ui.event_editor_tab as eet  # noqa: E402

from test_eventide_choice_menus import (  # noqa: E402,F401
    SAVED_MAP, _answer, _labels_ok, _make_tab, _select, qapp)

SCRIPT = 'Woods_EventScript_Man'
PAD = '      '                    # one level of indentation in the list

NESTED_SAVED = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tmsgbox Woods_Text_Open, MSGBOX_YESNO\n'
    '\tgoto_if_eq VAR_RESULT, NO, Woods_EventScript_Man_YesNo1_No\n'
    '\tmsgbox Woods_Text_1, MSGBOX_DEFAULT\n'
    '\tmsgbox Woods_Text_More, MSGBOX_YESNO\n'
    '\tgoto_if_eq VAR_RESULT, NO, Woods_EventScript_Man_YesNo2_No\n'
    '\tgoto Woods_EventScript_Man_YesNo2_End\n'
    '\n'
    'Woods_EventScript_Man_YesNo2_No::\n'
    '\tgoto Woods_EventScript_Man_YesNo2_End\n'
    '\n'
    'Woods_EventScript_Man_YesNo2_End::\n'
    '\tgoto Woods_EventScript_Man_YesNo1_End\n'
    '\n'
    'Woods_EventScript_Man_YesNo1_No::\n'
    '\tgoto Woods_EventScript_Man_YesNo1_End\n'
    '\n'
    'Woods_EventScript_Man_YesNo1_End::\n'
    '\trelease\n'
    '\tend\n'
)

# kind and depth of every row of NESTED_SAVED, as RPG Maker shows it
NESTED_SHAPE = [
    ('lock', 0), ('message', 0), ('choice_yesno', 0),
    ('when_yes', 0),
    ('message', 1), ('message', 1), ('choice_yesno', 1),
    ('when_yes', 1), ('when_no', 1), ('branch_end', 1),
    ('when_no', 0), ('branch_end', 0),
    ('release', 0), ('end', 0)]


def _shape(tab):
    """(kind, depth) of every row, depth read from what the list SHOWS."""
    out = []
    for i, ct in enumerate(tab._cmd_tuples):
        text = tab._cmd_list.item(i).text()
        first = text.split('\n')[0]
        depth = (len(first) - len(first.lstrip(' '))) // len(PAD)
        out.append((ct[0], depth))
        # every line of a multi-line row carries the same indentation
        for ln in text.split('\n')[1:]:
            assert ln.startswith(PAD * depth), (i, text)
    return out


def _open(qapp, tmp_path, monkeypatch, scripts=NESTED_SAVED):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=scripts)
    _select(tab, SCRIPT)
    return tab, d


def _reopen(tab, d):
    tab._load_map(d)
    _select(tab, SCRIPT)


def _msg(text):
    return ('message', None, text + '$', 'MSGBOX_DEFAULT')


def _add_under(tab, row, cmd):
    """Select *row* and add *cmd*, the way the user does."""
    tab._cmd_list.setCurrentRow(row)
    at = tab._insert_at(row)
    tab._add_list_item(cmd, at)
    tab._cmd_list.setCurrentRow(at)
    tab._mark_dirty()
    return at


def _add_choices_under(tab, monkeypatch, row, question=None):
    tab._cmd_list.setCurrentRow(row)
    _answer(monkeypatch, ['Yes', 'No'], question=question)
    tab._on_add_choices()


def _nth(tab, kind, n=0):
    return [i for i, c in enumerate(tab._cmd_tuples) if c[0] == kind][n]


# ── what is shown ─────────────────────────────────────────────────────────────

def test_a_saved_nested_choice_opens_indented(qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    assert _shape(tab) == NESTED_SHAPE


def test_names_arriving_after_the_map_opened_keep_the_indentation(
        qapp, tmp_path, monkeypatch):
    """The real app calls refresh_display_names once a map's names and texts
    are known; it used to flatten every block."""
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    tab.refresh_display_names()
    assert _shape(tab) == NESTED_SHAPE
    inner_yes = _nth(tab, 'when_yes', 1)
    assert 'nothing yet' in tab._cmd_list.item(inner_yes).text()


def test_editing_a_row_inside_the_inner_block_keeps_the_indentation(
        qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    row = 4
    tab._cmd_tuples[row] = _msg('Changed')
    tab._refresh_item(row)
    assert _shape(tab) == NESTED_SHAPE


# ── building the book the way the user does ───────────────────────────────────

def _build_book(tab, monkeypatch):
    """Show Choices > Yes: chapter 1, "Keep reading?", Show Choices > Yes:
    chapter 2, "Keep reading?", Show Choices > Yes: chapter 3."""
    tab._rebuild_cmd_list([('lock',), ('release',), ('end',)])
    _add_choices_under(tab, monkeypatch, 0, question='Read the book?')
    for n in (1, 2):
        yes = _nth(tab, 'when_yes', n - 1)
        at = _add_under(tab, yes, _msg(f'Chapter {n}'))
        at = _add_under(tab, at, _msg('Keep reading?'))
        # the question row is selected: it becomes the new block's question
        _add_choices_under(tab, monkeypatch, at)
    _add_under(tab, _nth(tab, 'when_yes', 2), _msg('Chapter 3'))
    tab._reindent_list()
    tab._mark_dirty()


BOOK_SHAPE = [
    ('lock', 0), ('message', 0), ('choice_yesno', 0),
    ('when_yes', 0),
    ('message', 1), ('message', 1), ('choice_yesno', 1),
    ('when_yes', 1),
    ('message', 2), ('message', 2), ('choice_yesno', 2),
    ('when_yes', 2),
    ('message', 3),
    ('when_no', 2), ('branch_end', 2),
    ('when_no', 1), ('branch_end', 1),
    ('when_no', 0), ('branch_end', 0),
    ('release', 0), ('end', 0)]


def test_three_deep_book_builds_saves_and_reopens_as_built(
        qapp, tmp_path, monkeypatch):
    tab, d = _open(qapp, tmp_path, monkeypatch)
    _build_book(tab, monkeypatch)
    assert _shape(tab) == BOOK_SHAPE
    built = list(tab._cmd_tuples)
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert text.count('MSGBOX_YESNO') == 3
    _reopen(tab, d)
    tab.refresh_display_names()
    assert _shape(tab) == BOOK_SHAPE
    assert [c[0] for c in tab._cmd_tuples] == [c[0] for c in built]
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    tab._on_save()
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before


def test_adding_with_show_choices_selected_goes_into_its_first_branch(
        qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    inner = _nth(tab, 'choice_yesno', 1)
    at = _add_under(tab, inner, _msg('Inside'))
    assert tab._cmd_tuples[at - 1][0] == 'when_yes'
    assert _shape(tab)[at] == ('message', 2)


# ── Up / Down ────────────────────────────────────────────────────────────────

def test_up_down_move_a_show_choices_line_with_its_whole_block(
        qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    inner = _nth(tab, 'choice_yesno', 1)
    block = tab._cmd_tuples[inner:inner + 4]
    tab._cmd_list.setCurrentRow(inner)
    tab._on_move_up()
    assert tab._cmd_tuples[inner - 1:inner + 3] == block
    assert _shape(tab)[inner - 1] == ('choice_yesno', 1)


def test_when_and_branch_end_lines_do_not_move_on_their_own(
        qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    before = list(tab._cmd_tuples)
    for kind, n in (('when_no', 0), ('branch_end', 0), ('when_yes', 1)):
        tab._cmd_list.setCurrentRow(_nth(tab, kind, n))
        tab._on_move_up()
        tab._on_move_down()
    assert tab._cmd_tuples == before


def test_a_command_never_lands_between_show_choices_and_its_first_when(
        qapp, tmp_path, monkeypatch):
    tab, _d = _open(qapp, tmp_path, monkeypatch)
    # "Keep reading?" sits right above the inner Show Choices; Down takes the
    # message into the inner block's first branch
    row = _nth(tab, 'choice_yesno', 1) - 1
    moved = tab._cmd_tuples[row]
    tab._cmd_list.setCurrentRow(row)
    tab._on_move_down()
    at = tab._cmd_tuples.index(moved)
    assert tab._cmd_tuples[at - 1][0] == 'when_yes'
    # and Up takes it back out above the Show Choices line
    tab._cmd_list.setCurrentRow(at)
    tab._on_move_up()
    at = tab._cmd_tuples.index(moved)
    assert tab._cmd_tuples[at + 1][0] == 'choice_yesno'
    # every Show Choices line is still followed by its first When line
    for i, c in enumerate(tab._cmd_tuples):
        if c[0] in eet._CHOICE_OPENERS:
            assert tab._cmd_tuples[i + 1][0] in eet._CHOICE_ARMS


# ── Copy / Paste ─────────────────────────────────────────────────────────────

def test_copying_a_show_choices_line_copies_its_whole_block(
        qapp, tmp_path, monkeypatch):
    tab, d = _open(qapp, tmp_path, monkeypatch)
    inner = _nth(tab, 'choice_yesno', 1)
    tab._cmd_list.setCurrentRow(inner)
    tab._on_copy()
    kinds = [c[0] for c in tab._clipboard]
    assert kinds == ['choice_yesno', 'when_yes', 'when_no', 'branch_end']

    # paste it into the inner Yes branch: a third level, saved and reopened
    tab._cmd_list.setCurrentRow(_nth(tab, 'when_yes', 1))
    tab._on_paste()
    tab._on_save()
    _labels_ok((d / 'scripts.inc').read_text(encoding='utf-8'))
    _reopen(tab, d)
    tab.refresh_display_names()
    depths = [dep for k, dep in _shape(tab) if k == 'choice_yesno']
    assert depths == [0, 1, 2]


# ── keyboard: Shift still held after a Shift+click selection ─────────────────

def test_ctrl_shift_c_then_ctrl_v_on_an_empty_branch(qapp, tmp_path,
                                                     monkeypatch):
    """Reported: Release and End picked with Shift+click and copied with
    Ctrl+Shift+C, then pasted onto an empty When [No] ("nothing yet") row:
    nothing happened. The live app's log showed the copy never ran — only
    Ctrl+C was bound — so the paste had nothing to put in."""
    from PyQt6.QtCore import QItemSelectionModel, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    tab, d = _open(qapp, tmp_path, monkeypatch)
    eet.EventEditorTab._clipboard = None
    tab.show()
    tab.activateWindow()
    QApplication.processEvents()
    lst = tab._cmd_list
    lst.setFocus()
    n = len(tab._cmd_tuples)
    lst.setCurrentRow(n - 2)
    lst.setCurrentRow(n - 1, QItemSelectionModel.SelectionFlag.Select)
    QTest.keyClick(lst, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier
                   | Qt.KeyboardModifier.ShiftModifier)
    assert [c[0] for c in eet.EventEditorTab._clipboard] == ['release', 'end']
    empty_no = _nth(tab, 'when_no', 0)            # the inner block's No
    assert 'nothing yet' in lst.item(empty_no).text()
    lst.setCurrentRow(empty_no)
    QTest.keyClick(lst, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert [c[0] for c in tab._cmd_tuples[empty_no:empty_no + 3]] == [
        'when_no', 'release', 'end']
    assert _shape(tab)[empty_no + 1] == ('release', 2)
    tab.hide()
