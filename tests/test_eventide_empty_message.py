"""A Show Message nobody typed into must not stop the build.

Show Message adds a blank row without opening its box. Saved as it was, it
became `msgbox ""`, which reaches the assembler as a missing value ("Missing
value for required parameter `text' of macro `msgbox'"). It now gets a text
label like any other message, and Problems lists it.
"""
from __future__ import annotations

import os
import re

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend.scene_checks import scene_problems  # noqa: E402

from tests.test_eventide_conditions_unified import (  # noqa: E402
    _LIVE_TABS, _make_tab, _select)
from tests.test_eventide_message_text_save import _reap, qapp  # noqa: E402,F401

MAN = 'Woods_EventScript_Man'


def _add_blank_message(tab, monkeypatch):
    """What picking Show Message in the command window does."""
    monkeypatch.setattr(eet._CommandSelectorDialog, 'get_command',
                        staticmethod(lambda *a, **k: 'message'))
    row = next(i for i, c in enumerate(tab._cmd_tuples)
               if c and c[0] == 'message')
    tab._cmd_list.setCurrentRow(row)
    tab._on_add_command()
    assert tab._cmd_tuples[row + 1] == ('message',), 'a blank row was added'


def test_a_blank_message_saves_as_a_real_text(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    said = []
    monkeypatch.setattr(tab._mw, 'log_message', said.append, raising=False)
    _select(tab, MAN)
    _add_blank_message(tab, monkeypatch)
    tab._on_save()

    scripts = (d / 'scripts.inc').read_text(encoding='utf-8')
    texts = (d / 'text.inc').read_text(encoding='utf-8')
    assert 'msgbox ""' not in scripts
    labels = re.findall(r'msgbox (\w+)', scripts)
    new = [lb for lb in labels if re.fullmatch(r'Woods_Text_\d+', lb)]
    assert len(new) == 1
    assert re.search(new[0] + r'::?\s*\n\s*\.string "\$"', texts)
    assert any(MAN in s and 'no text' in s for s in said), said


def test_a_map_already_holding_one_is_repaired_when_edited(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    path = d / 'scripts.inc'
    src = path.read_text(encoding='utf-8')
    path.write_text(re.sub(r'(\tmsgbox Woods_Text_Hello[^\n]*\n)',
                           r'\1\tmsgbox ""\n', src, count=1),
                    encoding='utf-8', newline='\n')
    tab._load_map(d)
    _select(tab, MAN)
    row = next(i for i, c in enumerate(tab._cmd_tuples)
               if c and c[0] == 'message' and not c[1])
    old = tab._cmd_tuples[row]
    tab._cmd_tuples[row] = (old[0], None, 'Second line.$', 'MSGBOX_DEFAULT')
    tab._mark_dirty()
    tab._on_save()
    assert 'msgbox ""' not in path.read_text(encoding='utf-8')
    assert 'Second line.' in (d / 'text.inc').read_text(encoding='utf-8')


@pytest.mark.parametrize('cmd, empty', [
    (('message',), True),
    (('message', None, '', None), True),
    (('message', 'Town_Text_1', '$', 'MSGBOX_DEFAULT'), True),
    (('message', 'gText_FromAnotherFile', '', 'MSGBOX_DEFAULT'), False),
    (('message', None, 'Hi!$', 'MSGBOX_DEFAULT'), False),
    (('message', None, '{STR_VAR_1}$', 'MSGBOX_DEFAULT'), False),
])
def test_problems_lists_an_empty_message(cmd, empty):
    kinds = [p['kind'] for p in scene_problems([cmd])]
    assert ('empty_message' in kinds) is empty
