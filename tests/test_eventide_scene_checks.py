"""Scenes built from Yes/No, money checks and menus, nested in each other.

BUGS.md "EVENTide: a Yes/No with another command above it asked nothing".
A talking NPC was built as: a question, a money check, a Yes/No, a menu,
a warp. It saved as a script that never asked the Yes/No, ended two messages
at a "$" typed in a price, ran commands after the warp, and left the map's
NPCs frozen on the one path that did not warp. One of those was the editor
writing something other than what it showed; the rest were things it let
through without a word. These tests hold both halves:

* a Yes/No block always asks, whatever sits above it, and reads back;
* Yes/No, money check and menu nest in each other, save as built, read back
  as built, and an untouched save changes nothing;
* a "$" inside a message, a command after a Warp, and a locked scene that
  ends without a Release are refused or listed in Problems.

Everything runs on throwaway projects in the test's temp folder.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend.eventide_utils import (  # noqa: E402
    desugar_choices, parse_script_snippet, resugar_choices)
from eventide.backend.scene_checks import scene_problems  # noqa: E402

from test_eventide_choice_menus import (  # noqa: E402,F401
    SAVED_MAP, _add_after, _answer, _labels_ok, _make_tab, _rows, _select,
    qapp)


def _row_of(tab, value, nth=0):
    hits = [i for i, c in enumerate(tab._cmd_tuples) if c == value]
    return hits[nth]


def _reopen(tab, d, script):
    """Load the map again from disk, as opening it afresh does."""
    tab._load_map(d)
    _select(tab, script)
    return tab


# ═══════════════════════════════════════════════════════════════════════════
# Nesting: Yes/No > money check > menu
# ═══════════════════════════════════════════════════════════════════════════

def _build_nested(tab, monkeypatch):
    """lock, question, Yes/No; Yes holds a money check; "enough" holds a
    menu with a command per option; every other branch says something."""
    tab._rebuild_cmd_list([('lock',), ('faceplayer',)])
    tab._cmd_list.setCurrentRow(1)
    _answer(monkeypatch, ['Yes', 'No'], question='Want to buy one?')
    tab._on_add_choices()
    tab._cmd_list.setCurrentRow(_row_of(tab, ('when_yes',)))
    monkeypatch.setattr(eet.QInputDialog, 'getInt',
                        staticmethod(lambda *a, **k: (20, True)))
    tab._on_add_money_branch()
    # the "has enough" branch is the second When [..] of the two `when_yes`
    tab._cmd_list.setCurrentRow(_row_of(tab, ('when_yes',), 1))
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'],
            question='Which one?')
    tab._on_add_choices()
    _add_after(tab, ('when_option', '0'), ('setflag', 'FLAG_0x010'))
    _add_after(tab, ('when_option', '1'), ('setflag', 'FLAG_0x011'))
    # too little money, and the No answer
    _add_after(tab, ('when_no',), ('setflag', 'FLAG_0x012'))
    tab._add_list_item(('setflag', 'FLAG_0x013'),
                       _row_of(tab, ('when_no',), 1) + 1)
    tab._add_list_item(('release',))
    tab._add_list_item(('end',))
    tab._reindent_list()
    tab._mark_dirty()


def test_yes_no_money_and_menu_nest_and_save_as_built(qapp, tmp_path,
                                                      monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP)
    _select(tab, 'Woods_EventScript_Man')
    _build_nested(tab, monkeypatch)
    built = [c[0] for c in tab._cmd_tuples]
    assert built == [
        'lock', 'faceplayer', 'message', 'choice_yesno',
        'when_yes',
        'if_money',
        'when_yes',
        'message', 'waitmessage', 'choice_menu',
        'when_option', 'setflag', 'when_option', 'setflag', 'branch_end',
        'when_no', 'setflag', 'branch_end',
        'when_no', 'setflag', 'branch_end',
        'release', 'end']
    tab._on_save()

    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    man = text.split('Woods_EventScript_Other::')[0]
    # the question is asked, THEN the money is checked, THEN the menu
    order = [man.index(s) for s in (
        'MSGBOX_YESNO\n\tgoto_if_eq VAR_RESULT, NO, ',
        '\tcheckmoney 20\n\tgoto_if_eq VAR_RESULT, FALSE, ',
        '\twaitmessage\n\tmultichoice ',
        'setflag FLAG_0x010', 'setflag FLAG_0x011',
        'setflag FLAG_0x012', 'setflag FLAG_0x013',
        '\trelease\n\tend\n')]
    assert order == sorted(order), man
    # every way through reaches the one Release at the bottom
    assert man.count('\trelease\n') == 1 and man.count('\tend\n') == 1

    _reopen(tab, d, 'Woods_EventScript_Man')
    assert [c[0] for c in tab._cmd_tuples] == built
    before = {p.name: p.read_bytes() for p in d.iterdir()}
    tab._on_save()
    assert {p.name: p.read_bytes() for p in d.iterdir()} == before


def test_editing_the_innermost_branch_changes_only_that_line(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP)
    _select(tab, 'Woods_EventScript_Man')
    _build_nested(tab, monkeypatch)
    tab._on_save()
    saved = (d / 'scripts.inc').read_text(encoding='utf-8')
    _reopen(tab, d, 'Woods_EventScript_Man')
    row = _row_of(tab, ('setflag', 'FLAG_0x011'))
    tab._cmd_tuples[row] = ('setflag', 'FLAG_0x015')
    tab._refresh_item(row)
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_text(encoding='utf-8') == \
        saved.replace('FLAG_0x011', 'FLAG_0x015')


# ═══════════════════════════════════════════════════════════════════════════
# A Yes/No block always asks
# ═══════════════════════════════════════════════════════════════════════════

def test_a_yes_no_with_another_command_above_it_still_asks():
    """The block used to borrow the message right above for its Yes/No box
    and, when the line above was anything else, write only the "was the
    answer No?" test. Nothing was asked, so the test read whatever the
    command above had left behind."""
    shown = [('message', 'X_Text_Q', 'Want one?$', 'MSGBOX_DEFAULT'),
             ('checkmoney', '20'),
             ('choice_yesno',), ('when_yes',), ('setflag', 'FLAG_0x010'),
             ('when_no',), ('branch_end',), ('end',)]
    raw = desugar_choices(shown, 'X')
    at = raw.index(('goto_if_eq', 'VAR_RESULT', 'NO', 'X_YesNo1_No'))
    assert raw[at - 1] == ('yesnobox', '20, 8')
    # the message two lines up is NOT turned into the box: it is not what
    # the player answers
    assert raw[0] == shown[0]
    back = resugar_choices(raw)
    assert [c[0] for c in back] == [c[0] for c in shown]
    assert desugar_choices(back, 'X') == raw


def test_a_yes_no_box_written_by_hand_opens_as_a_block():
    raw = parse_script_snippet(
        'X::\n\tmessage X_Text_Q\n\twaitmessage\n\tyesnobox 20, 8\n'
        '\tgoto_if_eq VAR_RESULT, NO, X_No\n\tsetflag FLAG_0x010\n'
        '\tgoto X_End\nX_No::\n\tgoto X_End\nX_End::\n\tend\n')
    shown = resugar_choices(raw)
    assert ('choice_yesno', '20, 8') in shown
    assert desugar_choices(shown, 'X') == raw


def test_a_command_put_between_the_question_and_its_yes_no_is_saved_asking(
        qapp, tmp_path, monkeypatch):
    """Through the editor: select the question, add a command. It lands
    between the question and the block."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP)
    _select(tab, 'Woods_EventScript_Man')
    tab._rebuild_cmd_list([('lock',)])
    tab._cmd_list.setCurrentRow(0)
    _answer(monkeypatch, ['Yes', 'No'], question='Want one?')
    tab._on_add_choices()
    _add_after(tab, ('when_yes',), ('setflag', 'FLAG_0x010'))
    tab._add_list_item(('release',))
    tab._add_list_item(('end',))
    q = [i for i, c in enumerate(tab._cmd_tuples) if c[0] == 'message'][0]
    tab._add_list_item(('checkmoney', '20'), q + 1)
    tab._reindent_list()
    tab._mark_dirty()
    assert any('no question right above' in r for r in _rows(tab))
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert ('\tcheckmoney 20\n\tyesnobox 20, 8\n'
            '\tgoto_if_eq VAR_RESULT, NO, ') in text
    _reopen(tab, d, 'Woods_EventScript_Man')
    assert [c[0] for c in tab._cmd_tuples] == [
        'lock', 'message', 'checkmoney', 'choice_yesno', 'when_yes',
        'setflag', 'when_no', 'branch_end', 'release', 'end']
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before


# ═══════════════════════════════════════════════════════════════════════════
# Things that say nothing in game
# ═══════════════════════════════════════════════════════════════════════════

def _kinds(cmds):
    return [(p['kind'], p['cmd_idx']) for p in scene_problems(cmds)]


def test_a_dollar_sign_inside_a_message_is_reported():
    cmds = [('message', 'X_Text_1', 'It costs $20 here.$', 'MSGBOX_DEFAULT'),
            ('message', 'X_Text_2', 'A normal line.$', 'MSGBOX_DEFAULT'),
            ('end',)]
    assert _kinds(cmds) == [('end_mark', 0)]


def test_the_message_box_refuses_a_dollar_sign(qapp):
    w = eet._MessageWidget('X_Text_1', 'It costs $20 here.$',
                           'MSGBOX_DEFAULT')
    assert '"$"' in (w.validation_error() or '')
    ok = eet._MessageWidget('X_Text_1', 'It costs ¥20 here.$',
                            'MSGBOX_DEFAULT')
    assert ok.validation_error() is None


def test_show_choices_refuses_a_dollar_sign_in_the_question(qapp):
    dlg = eet._ShowChoicesDialog(None, question='', answers=['Yes', 'No'])
    dlg.question_edit.setPlainText('Pay $20?')
    dlg._update()
    assert not dlg._ok.isEnabled()
    assert '"$"' in dlg.status.text()
    dlg.question_edit.setPlainText('Pay ¥20?')
    dlg._update()
    assert dlg._ok.isEnabled()


def test_commands_after_a_warp_are_reported():
    """The map reloads at a Warp and the script is thrown away, so what
    follows it never finishes."""
    cmds = [('lock',),
            ('choice_yesno',), ('when_yes',),
            ('warp', 'MAP_PALLET_TOWN', '0'),
            ('applymovement', 'OBJ_EVENT_ID_PLAYER', 'X_Move'),
            ('waitmovement', '0'),
            ('when_no',),
            ('warp', 'MAP_PALLET_TOWN', '1'), ('waitstate',),
            ('branch_end',),
            ('release',), ('end',)]
    assert _kinds(cmds) == [('after_warp', 4)]


def test_the_usual_endings_after_a_warp_are_fine():
    for tail in ([('waitstate',), ('release',), ('end',)],
                 [('waitstate',), ('releaseall',), ('end',)],
                 [('end',)], []):
        assert _kinds([('lock',), ('warp', 'MAP_PALLET_TOWN', '0')]
                      + tail) == []


def test_a_locked_scene_that_can_end_without_release_is_reported():
    cmds = [('lockall',),
            ('if_money', '20'), ('when_yes',),
            ('warp', 'MAP_PALLET_TOWN', '0'), ('waitstate',),
            ('when_no',),
            ('message', 'X_Text_1', 'Not enough.$', 'MSGBOX_DEFAULT'),
            ('branch_end',),
            ('end',)]
    assert _kinds(cmds) == [('no_release', 8)]
    fixed = cmds[:-1] + [('releaseall',), ('end',)]
    assert _kinds(fixed) == []


def test_scenes_that_let_go_some_other_way_are_not_reported():
    quiet = [
        # never locked
        [('setflag', 'FLAG_0x010'), ('end',)],
        # the message types that lock and let go by themselves
        [('message', 'X_Text_1', 'Hi.$', 'MSGBOX_NPC'), ('end',)],
        # leaves for another script, which is not ours to judge
        [('lock',), ('goto', 'EventScript_Somewhere')],
        # plain labels: the paths cannot be followed, so say nothing
        [('lock',), ('goto_if_set', 'FLAG_0x010', 'X_B'), ('release',),
         ('end',), ('_label_marker', 'X_B'), ('end',)],
    ]
    for cmds in quiet:
        assert _kinds(cmds) == [], cmds


def test_problems_lists_them_for_the_map(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP)
    _select(tab, 'Woods_EventScript_Man')
    tab._rebuild_cmd_list([
        ('lock',),
        ('message', 'Woods_Text_1', 'It costs $20.$', 'MSGBOX_DEFAULT'),
        ('warp', 'MAP_PALLET_TOWN', '0'),
        ('fadescreen', 'FADE_FROM_BLACK'),
        ('end',)])
    found = {(p['severity'], p['cmd_idx']) for p in tab.scan_problems()}
    assert ('warning', 1) in found          # the "$"
    assert ('warning', 3) in found          # after the warp


# ═══════════════════════════════════════════════════════════════════════════
# Stock FireRed must come up clean: a warning there is a wrong warning
# ═══════════════════════════════════════════════════════════════════════════

def _stock_scenes(root):
    """(map, script, commands as shown) for every script of every map that
    nothing else jumps into, put together the way a page is."""
    from eventide.backend.eventide_utils import parse_scripts_inc
    target = eet.EventEditorTab._extract_goto_target
    for d in sorted((root / 'data' / 'maps').iterdir()):
        if not (d / 'scripts.inc').exists():
            continue
        scripts, _hidden = parse_scripts_inc(d)
        jumped_to = {target(None, c) for cmds in scripts.values()
                     for c in cmds if c}
        for entry in scripts:
            if entry in jumped_to:
                continue
            seen, queue, labels = set(), [entry], []
            while queue:
                lbl = queue.pop(0)
                if lbl in seen or lbl not in scripts:
                    continue
                seen.add(lbl)
                labels.append(lbl)
                queue.extend(t for t in (target(None, c)
                                         for c in scripts[lbl] if c) if t)
            merged: list = []
            for n, lbl in enumerate(
                    eet.EventEditorTab._in_file_order(labels, scripts)):
                if n:
                    merged.append(('_label_marker', lbl))
                merged.extend(scripts[lbl])
            yield d.name, entry, resugar_choices(merged)


def test_stock_firered_has_none_of_these():
    from test_eventide_choice_menus import VANILLA
    if not (VANILLA / 'data' / 'maps').is_dir():
        pytest.skip('no vanilla reference on this machine')
    scenes = 0
    wrong = []
    for map_name, script, shown in _stock_scenes(VANILLA):
        scenes += 1
        wrong += [(p['kind'], map_name, script)
                  for p in scene_problems(shown)]
    assert scenes > 1500, 'the sweep did not read the scripts'
    assert wrong == []
