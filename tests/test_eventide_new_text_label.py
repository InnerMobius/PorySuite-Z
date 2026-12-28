"""A message given a NEW label in its Label box saves its text.

Reported (BUGS.md 2026-12-21): a sign's commands were copied onto a second
sign and each message given its own new label in the Label box, with new
words. Save wrote scripts.inc naming the new labels but never wrote them to
text.inc, and the build stopped with "undefined reference to ..._Text_5".
The save copied message text only for labels text.inc already had (or for a
message with no label at all).

Everything runs on a throwaway map in the test's temp folder.
"""
from __future__ import annotations

import os
import re

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from test_eventide_choice_menus import (  # noqa: E402,F401
    _make_tab, _select, qapp)

SCRIPT = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tmsgbox Woods_Text_Hello, MSGBOX_DEFAULT\n'
    '\trelease\n'
    '\tend\n'
)
TEXT = 'Woods_Text_Hello::\n    .string "Hello!$"\n'


def _open(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=SCRIPT)
    (d / 'text.inc').write_text(TEXT, encoding='utf-8')
    tab._load_map(d)
    _select(tab, 'Woods_EventScript_Man')
    return tab, d


def _retype(tab, monkeypatch):
    """Double-click the message and give it a new label and new words."""
    import eventide.ui.event_editor_tab as eet
    row = [i for i, c in enumerate(tab._cmd_tuples) if c[0] == 'message'][0]

    class _Dlg(eet._CommandEditDialog):
        def exec(self):
            return eet.QDialog.DialogCode.Accepted

        def result_tuple(self):
            return ('message', 'Woods_Text_Chapter', 'Chapter one.$',
                    'MSGBOX_DEFAULT')
    monkeypatch.setattr(eet, '_CommandEditDialog', _Dlg)
    tab._on_edit_command(tab._cmd_list.item(row))


def test_a_new_label_typed_into_a_message_is_written_to_text_inc(
        qapp, tmp_path, monkeypatch):
    tab, d = _open(qapp, tmp_path, monkeypatch)
    _retype(tab, monkeypatch)
    tab._on_save()
    text = (d / 'text.inc').read_text(encoding='utf-8')
    scripts = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'msgbox Woods_Text_Chapter' in scripts
    assert re.search(r'^Woods_Text_Chapter::\n\s+\.string "Chapter one\.\$"',
                     text, re.M), text
    # the old text is kept, untouched
    assert text.startswith(TEXT)


def test_the_new_text_survives_reopening(qapp, tmp_path, monkeypatch):
    tab, d = _open(qapp, tmp_path, monkeypatch)
    _retype(tab, monkeypatch)
    tab._on_save()
    tab._load_map(d)
    _select(tab, 'Woods_EventScript_Man')
    msgs = [c for c in tab._cmd_tuples if c[0] == 'message']
    assert msgs[0][1] == 'Woods_Text_Chapter'
    assert msgs[0][2] == 'Chapter one.$'


# ── a page with choices saved as a template and used again ───────────────────

BOOK = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tmsgbox Woods_Text_Title, MSGBOX_YESNO\n'
    '\tgoto_if_eq VAR_RESULT, NO, Woods_EventScript_Man_YesNo1_No\n'
    '\tmsgbox Woods_Text_Ch1, MSGBOX_DEFAULT\n'
    '\tmsgbox Woods_Text_More, MSGBOX_YESNO\n'
    '\tgoto_if_eq VAR_RESULT, NO, Woods_EventScript_Man_YesNo2_No\n'
    '\tmsgbox Woods_Text_Ch2, MSGBOX_DEFAULT\n'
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
BOOK_TEXT = ''.join(f'{lbl}::\n    .string "{words}$"\n\n' for lbl, words in (
    ('Woods_Text_Title', 'A book. Read it?'), ('Woods_Text_Ch1', 'One.'),
    ('Woods_Text_More', 'Keep reading?'), ('Woods_Text_Ch2', 'Two.')))


def test_a_page_with_choices_saved_as_a_template_builds_when_used(
        qapp, tmp_path, monkeypatch):
    import json
    import eventide.ui.event_editor_tab as eet
    from test_eventide_choice_menus import _labels_ok
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=BOOK)
    (d / 'text.inc').write_text(BOOK_TEXT, encoding='utf-8')
    tab._load_map(d)
    _select(tab, 'Woods_EventScript_Man')
    monkeypatch.setattr(eet.QInputDialog, 'getText',
                        staticmethod(lambda *a, **k: ('Book', True)))
    tab._save_current_page_as_template()
    store = json.loads((tmp_path / 'eventide_page_templates.json')
                       .read_text(encoding='utf-8'))
    entry = store['Book']
    saved = entry['commands'] if isinstance(entry, dict) else entry
    kept = [c[1] for c in saved if c[0] == '_label_marker']
    assert len(kept) == 4                      # each block's No and End

    # use it on the map's other person, who has no script yet
    _select(tab, 'NULL')
    tab._insert_page_template('Book')
    assert [c[0] for c in tab._cmd_tuples].count('choice_yesno') == 2
    tab._mark_dirty()
    tab._on_save()
    scripts = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(scripts)
    import re
    start = [m.start() for m in re.finditer(r'^\w+::', scripts, re.M)
             if not scripts[m.start():].startswith('Woods_EventScript_Man')]
    other = scripts[start[0]:]
    # fresh branch names, never the first event's
    assert 'Woods_EventScript_Man_YesNo' not in other
    # every text the copy shows is defined in text.inc
    text = (d / 'text.inc').read_text(encoding='utf-8')
    for lbl in re.findall(r'msgbox (\w+),', other):
        assert re.search(rf'^{lbl}::', text, re.M), lbl
