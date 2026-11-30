"""Editing a message's TEXT (label and commands unchanged) must reach
text.inc on the FIRST save.

The dialog's edit lives in the command tuple. It used to reach
``self._texts`` only as a side effect of rendering script blocks — which
happens AFTER text.inc is written — so a text-only edit landed one save
late. In practice it looked like the edit silently REVERTED: save, build,
old text in game; restart the app and the edit is gone for good. Worse,
a text-only edit leaves the script bytes identical, so nothing else ever
forced the text through.

``_sync_message_texts`` pushes every labeled message tuple's text into
``self._texts`` before text.inc is written, walking events with the
current one last (several events can share one text label; the current
event's copy is the newest — same stale-copy rule as the script save).
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tests.test_eventide_conditions_unified import (  # noqa: E402
    _LIVE_TABS, _make_tab, _select)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reap(qapp):
    yield
    while _LIVE_TABS:
        _LIVE_TABS.pop().deleteLater()
    qapp.processEvents()


def _edit_message_text(tab, new_text):
    """Replace the current page's message TEXT the way the Edit dialog's
    OK does: new tuple into _cmd_tuples, then mark dirty."""
    idx = next(i for i, ct in enumerate(tab._cmd_tuples)
               if ct and ct[0] == 'message')
    old = tab._cmd_tuples[idx]
    tab._cmd_tuples[idx] = (old[0], old[1], new_text, *old[3:])
    tab._mark_dirty()
    return old[1]


def test_text_only_edit_lands_on_the_first_save(qapp, tmp_path,
                                                monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    _edit_message_text(tab, 'Hello there!$')
    tab._on_save()
    txt = (d / 'text.inc').read_text(encoding='utf-8')
    assert 'Hello there!' in txt
    assert 'Hi!$' not in txt


def test_a_sibling_events_stale_copy_never_reverts_the_edit(
        qapp, tmp_path, monkeypatch):
    """Both the NPC and the sign reference Woods_Text_Hello, each with
    its own embedded copy from load. Editing through the NPC must win —
    on the first save AND on a later save made while a different event
    is selected."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    label = _edit_message_text(tab, 'Hello there!$')
    assert label == 'Woods_Text_Hello'
    tab._on_save()
    assert 'Hello there!' in (d / 'text.inc').read_text(encoding='utf-8')
    # Now select the OTHER event that shares the label and save again —
    # its stale tuple must not drag the old text back.
    _select(tab, 'Woods_EventScript_Sign')
    tab._mark_dirty()
    tab._on_save()
    txt = (d / 'text.inc').read_text(encoding='utf-8')
    assert 'Hello there!' in txt
    assert 'Hi!$' not in txt


def test_the_edit_survives_reopening_and_resaving(qapp, tmp_path,
                                                  monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    _edit_message_text(tab, 'Hello there!$')
    tab._on_save()
    bytes_1 = (d / 'text.inc').read_bytes()
    tab._load_map(d)
    obj = _select(tab, 'Woods_EventScript_Man')
    cmds = obj['_pages'][0].get('commands') or []
    msg = next(ct for ct in cmds if ct and ct[0] == 'message')
    assert 'Hello there!' in str(msg[2])
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'text.inc').read_bytes() == bytes_1


def test_browsing_without_edits_still_writes_nothing(qapp, tmp_path,
                                                     monkeypatch):
    """The sync must not defeat verbatim-unless-edited: untouched tuples
    hold the same text self._texts already has."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before = (d / 'text.inc').read_bytes()
    _select(tab, 'Woods_EventScript_Man')
    _select(tab, 'Woods_EventScript_Sign')
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'text.inc').read_bytes() == before
