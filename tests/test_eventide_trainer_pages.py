"""Trainers in the event editor: a page can depend on whether a trainer has
been beaten, and a trainer's one long script is shown a part at a time.

The case that asked for it: "beat these three before you can fight this one,
and this walking trigger turns you back until you have beaten him".
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend import trainer_sections as ts  # noqa: E402
from eventide.backend.constants_manager import ConstantsManager  # noqa: E402
from tests.test_eventide_conditions_unified import (  # noqa: E402,F401
    _make_tab, _reap_tabs, _select, qapp)

TRAINERS = ['TRAINER_NONE', 'TRAINER_A', 'TRAINER_B', 'TRAINER_C',
            'TRAINER_BOSS', 'TRAINER_ELSEWHERE']


def _npc(script, x, **extra):
    return {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': x, 'y': 1,
            'elevation': 3, 'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0', 'script': script,
            'flag': '0', **extra}


MAP = {
    'name': 'Woods',
    'object_events': [_npc('Woods_EventScript_A', 1),
                      _npc('Woods_EventScript_Boss', 2)],
    'coord_events': [
        {'type': 'trigger', 'x': 5, 'y': 5, 'elevation': 0,
         'var': 'VAR_TEMP_0', 'var_value': '0',
         'script': 'Woods_EventScript_Gate'}],
    'bg_events': [],
}
SCRIPTS = (
    'Woods_EventScript_A::\n'
    '\ttrainerbattle_single TRAINER_A, Woods_Text_Hello, Woods_Text_Hello\n'
    '\tspecialvar VAR_RESULT, ShouldTryRematchBattle\n'
    '\tgoto_if_eq VAR_RESULT, TRUE, Woods_EventScript_ARematch\n'
    '\tmsgbox Woods_Text_Hello, MSGBOX_AUTOCLOSE\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_ARematch::\n'
    '\ttrainerbattle_rematch TRAINER_A, Woods_Text_Hello, Woods_Text_Hello\n'
    '\tmsgbox Woods_Text_Hello, MSGBOX_AUTOCLOSE\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Boss::\n'
    '\ttrainerbattle_single TRAINER_BOSS, Woods_Text_Hello, Woods_Text_Hello\n'
    '\tmsgbox Woods_Text_Hello, MSGBOX_AUTOCLOSE\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Gate::\n'
    '\tlockall\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\treleaseall\n'
    '\tend\n'
)


@pytest.fixture
def tab(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(ConstantsManager, 'TRAINERS', list(TRAINERS))
    t, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=MAP,
                     scripts=SCRIPTS)
    # _make_tab loads the map, which re-reads constants from the bare copy.
    ConstantsManager.TRAINERS = list(TRAINERS)
    t.map_dir_for_test = d
    return t


def _visible(tab):
    return [tab._cmd_tuples[r] for r in range(len(tab._cmd_tuples))
            if not tab._cmd_list.isRowHidden(r)]


def _show(tab, part):
    bar = tab._trainer_tabs
    bar.setCurrentIndex([bar.tabData(i) for i in range(bar.count())]
                        .index(part))


def _block(text, label):
    body = text.split(f'{label}::\n', 1)[1].split('::\n', 1)[0]
    return [ln.strip() for ln in body.splitlines()
            if ln.startswith('\t') and ln.strip()]


# ── one part at a time ───────────────────────────────────────────────────

def test_a_trainer_opens_on_the_first_battle_only(tab):
    _select(tab, 'Woods_EventScript_A')
    assert not tab._trainer_tabs.isHidden()
    assert [c[0] for c in _visible(tab)] == ['trainerbattle_single']
    _show(tab, ts.AFTER)
    assert [c[0] for c in _visible(tab)] == ['msgbox', 'end'] or \
        [c[0] for c in _visible(tab)] == ['message', 'end']
    _show(tab, ts.REMATCH)
    heads = [c[0] for c in _visible(tab)]
    assert heads[:4] == ['specialvar', 'goto_if_eq', '_label_marker',
                         'trainerbattle_rematch']
    _show(tab, '')
    assert len(_visible(tab)) == len(tab._cmd_tuples)


def test_the_beaten_part_says_the_trainer_stops_moving(tab):
    """The Movement box holds the event's one setting; the game swaps it for
    standing still when the battle starts, so the beaten part must say so."""
    note = tab._trainer_move_note
    _select(tab, 'Woods_EventScript_A')
    assert note.isHidden()
    _show(tab, ts.AFTER)
    assert not note.isHidden() and 'stands still' in note.text()
    _show(tab, ts.REMATCH)
    assert 'VS Seeker' in note.text()
    _show(tab, '')
    assert note.isHidden()
    _show(tab, ts.AFTER)
    _select(tab, 'Woods_EventScript_Gate')
    assert note.isHidden()


def test_every_row_is_in_exactly_one_part(tab):
    _select(tab, 'Woods_EventScript_A')
    rows = sorted(r for rs in tab._trainer_parts.values() for r in rs)
    assert rows == list(range(len(tab._cmd_tuples)))


def test_looking_at_the_parts_changes_nothing(tab):
    path = tab.map_dir_for_test / 'scripts.inc'
    before = path.read_bytes()
    _select(tab, 'Woods_EventScript_A')
    for part in (ts.AFTER, ts.REMATCH, '', ts.BATTLE):
        _show(tab, part)
    _select(tab, 'Woods_EventScript_Boss')
    tab._on_save()
    assert path.read_bytes() == before


def test_an_ordinary_page_has_no_part_tabs(tab):
    _select(tab, 'Woods_EventScript_A')
    _select(tab, 'Woods_EventScript_Gate')
    assert tab._trainer_tabs.isHidden()
    assert len(_visible(tab)) == len(tab._cmd_tuples)


def test_a_command_added_to_a_part_lands_in_that_part(tab, monkeypatch):
    """With nothing selected it used to go to the very end of the script,
    which is the rematch."""
    _select(tab, 'Woods_EventScript_A')
    _show(tab, ts.AFTER)
    monkeypatch.setattr(eet._CommandSelectorDialog, 'get_command',
                        staticmethod(lambda *a, **k: 'closemessage'))
    tab._on_add_command()
    heads = [c[0] for c in _visible(tab)]
    assert heads[-2:] == ['closemessage', 'end']
    tab._on_save()
    text = (tab.map_dir_for_test / 'scripts.inc').read_text('utf-8')
    assert _block(text, 'Woods_EventScript_A')[-2:] == ['closemessage', 'end']
    assert 'closemessage' not in _block(text, 'Woods_EventScript_ARematch')


def test_delete_never_touches_a_row_out_of_sight(tab):
    _select(tab, 'Woods_EventScript_A')
    _show(tab, ts.AFTER)
    tab._cmd_list.selectAll()
    assert all(not tab._cmd_list.isRowHidden(r)
               for r in tab._selected_cmd_rows())
    tab._on_del_command()
    assert any(c[0] == 'trainerbattle_single' for c in tab._cmd_tuples)
    assert any(c[0] == 'trainerbattle_rematch' for c in tab._cmd_tuples)


def test_jumping_to_a_hidden_row_shows_its_part(tab):
    _select(tab, 'Woods_EventScript_A')
    r = next(i for i, c in enumerate(tab._cmd_tuples)
             if c[0] == 'trainerbattle_rematch')
    tab._cmd_list.setCurrentRow(r)
    assert not tab._cmd_list.isRowHidden(r)
    assert tab._trainer_part == ts.REMATCH


def test_the_script_run_after_winning_is_its_own_part():
    cmds = [('trainerbattle_single', 'TRAINER_A, I, D, Won'),
            ('msgbox', 'After'), ('end',),
            ('_label_marker', 'Won'), ('setflag', 'FLAG_X'), ('end',)]
    parts = ts.split_trainer_rows(
        cmds, lambda c: 'Won' if c[0].startswith('trainerbattle') else None)
    assert parts == {ts.BATTLE: [0], ts.WON: [3, 4, 5], ts.AFTER: [1, 2]}


# ── "this trainer is beaten" ─────────────────────────────────────────────

def test_the_final_trainer_waits_for_the_other_three(tab):
    """Page 1 turns the player away; page 2 fights once all three are
    beaten. Written as the game's own checks, and read back the same."""
    obj = _select(tab, 'Woods_EventScript_Boss')
    battle = list(obj['_pages'][0]['commands'])
    tab._on_add_page()
    page = obj['_pages'][1]
    page['commands'] = battle
    obj['_pages'][0]['commands'] = [
        ('lock',), ('faceplayer',), ('msgbox', 'Woods_Text_Hello'),
        ('release',), ('end',)]
    tab._loading = True
    tab._display_page(page)
    tab._loading = False
    tab._cond_trainer_check.setChecked(True)
    i = tab._cond_trainer_picker.findData('TRAINER_A')
    tab._cond_trainer_picker.setCurrentIndex(i)
    tab._extra_conditions = [('goto_if_defeated', 'TRAINER_B'),
                             ('goto_if_defeated', 'TRAINER_C')]
    tab._apply_condition_edit()
    tab._on_save()

    text = (tab.map_dir_for_test / 'scripts.inc').read_text('utf-8')
    body = _block(text, 'Woods_EventScript_Boss')
    skip = 'Woods_EventScript_Boss_Skip1'
    assert body == ['lock', 'faceplayer',
                    f'goto_if_not_defeated TRAINER_A, {skip}',
                    f'goto_if_not_defeated TRAINER_B, {skip}',
                    f'goto_if_not_defeated TRAINER_C, {skip}',
                    'goto Woods_EventScript_Boss_2']
    assert _block(text, 'Woods_EventScript_Boss_2')[0].startswith(
        'trainerbattle_single TRAINER_BOSS')

    tab._load_map(tab.map_dir_for_test)
    ConstantsManager.TRAINERS = list(TRAINERS)
    obj = _select(tab, 'Woods_EventScript_Boss')
    assert [p.get('_conditions') for p in obj['_pages']] == [
        [], [('goto_if_defeated', 'TRAINER_A'),
             ('goto_if_defeated', 'TRAINER_B'),
             ('goto_if_defeated', 'TRAINER_C')]]
    before = (tab.map_dir_for_test / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (tab.map_dir_for_test / 'scripts.inc').read_bytes() == before


def test_a_trigger_can_run_only_until_a_trainer_is_beaten(tab):
    obj = _select(tab, 'Woods_EventScript_Gate')
    tab._cond_trainer_check.setChecked(True)
    tab._cond_trainer_picker.setCurrentIndex(
        tab._cond_trainer_picker.findData('TRAINER_BOSS'))
    tab._cond_trainer_state.setCurrentIndex(1)
    tab._on_save()
    text = (tab.map_dir_for_test / 'scripts.inc').read_text('utf-8')
    entry = _block(text, 'Woods_EventScript_Gate')
    check = [c for c in entry if 'defeated' in c]
    assert len(check) == 1
    assert check[0].startswith('goto_if_not_defeated TRAINER_BOSS, ')
    assert entry[-1] == 'end'
    body = _block(text, check[0].split(', ')[1])
    # Nothing ran before the check, so the page keeps its own lockall.
    assert body[0] == 'lockall'
    assert any(c.startswith('msgbox') for c in body)

    tab._load_map(tab.map_dir_for_test)
    ConstantsManager.TRAINERS = list(TRAINERS)
    _select(tab, obj['script'])
    assert tab._cond_trainer_check.isChecked()
    assert tab._cond_trainer_picker.currentText().endswith('(TRAINER_BOSS)')
    assert tab._cond_trainer_state.currentIndex() == 1
    assert tab._cmd_tuples[0] == ('lockall',)


def test_a_page_drops_only_the_lock_the_default_page_already_ran(tab):
    strip = tab._strip_leading_preamble
    page = [('lock',), ('faceplayer',), ('msgbox', 'X'), ('lock',)]
    assert strip(page, [('lock',), ('faceplayer',)]) == page[2:]
    assert strip(page, [('lockall',)]) == page[1:]
    assert strip(page, []) == page
    blue, red = ('textcolor', 'BLUE'), ('textcolor', 'RED')
    assert strip([blue], [red]) == [blue]
    assert strip([blue], [blue]) == []


def test_this_maps_trainers_are_offered_first(tab):
    _select(tab, 'Woods_EventScript_Boss')
    consts = [c for _, c in tab._trainer_choices()]
    assert consts[:2] == ['TRAINER_A', 'TRAINER_BOSS']
    assert sorted(consts) == sorted(set(TRAINERS) - {'TRAINER_NONE'})


def test_an_unknown_trainer_is_kept_and_flagged(tab):
    _select(tab, 'Woods_EventScript_Gate')
    tab._cond_trainer_check.setChecked(True)
    tab._cond_trainer_picker.setEditText('TRAINER_TYPO')
    obj = tab._objects[tab._current_obj_idx]
    assert obj['_pages'][0]['_conditions'] == [
        ('goto_if_defeated', 'TRAINER_TYPO')]
    assert 'TRAINER_TYPO' in tab._condition_validity_text(
        obj['_pages'][0]['_conditions'])


def test_conditions_on_a_trainer_who_spots_you_are_warned_about(tab):
    obj = _select(tab, 'Woods_EventScript_Boss')
    pages = [{'_conditions': [('goto_if_defeated', 'TRAINER_A')],
              'commands': [('trainerbattle_single', 'TRAINER_BOSS, I, D')]}]
    assert not tab._sight_trainer_text(obj, pages)
    obj = dict(obj, trainer_type='TRAINER_TYPE_NORMAL',
               trainer_sight_or_berry_tree_id='3')
    assert 'sight range to 0' in tab._sight_trainer_text(obj, pages)


@pytest.mark.parametrize('line', [
    'goto_if_defeated TRAINER_A, Woods_X',
    'goto_if_not_defeated TRAINER_A, Woods_X',
    'call_if_defeated TRAINER_A, Woods_X',
    'call_if_not_defeated TRAINER_A Woods_X',      # the game's own odd one
])
def test_the_checks_are_written_back_as_read(line):
    from eventide.backend import eventide_utils as eu
    cmds = eu._parse_script_lines([f'\t{line}', '\tend'], {})
    widget_args = cmds[0]
    assert line.split()[0] == widget_args[0]
    assert len(widget_args) == (3 if ',' in line else 2)


def test_a_battle_inside_a_choice_branch_leaves_the_page_whole():
    """A battle the player reaches by answering Yes is one step of an ordinary
    event: the page must not be cut into trainer parts (that split the branch
    across two tabs and hid half of it)."""
    from eventide.backend import trainer_sections as ts
    cmds = [('lock',), ('message', 'T', 'Fight?$', 'MSGBOX_YESNO'),
            ('choice_yesno',), ('when_yes',),
            ('trainerbattle_single', 'TRAINER_X, T, T'),
            ('when_no',), ('branch_end',), ('release',), ('end',)]
    assert ts.split_trainer_rows(cmds, lambda c: None) is None
    # the same battle at the top of the page is still a trainer's script
    top = [('trainerbattle_single', 'TRAINER_X, T, T'),
           ('message', 'T', 'Beaten.$', 'MSGBOX_AUTOCLOSE'), ('end',)]
    assert ts.split_trainer_rows(top, lambda c: None) is not None


# ── keep going once the player wins (a gym leader's battle) ──────────────────

def _tick_keep_going(tab, monkeypatch, row):
    """Double-click the battle, tick "Keep going once the player wins", OK."""
    real = eet._CommandEditDialog

    class _Dlg(real):
        def exec(self):
            self._widget._won_check.setChecked(True)
            return eet.QDialog.DialogCode.Accepted
    monkeypatch.setattr(eet, '_CommandEditDialog', _Dlg)
    tab._on_edit_command(tab._cmd_list.item(row))


def test_keep_going_after_a_win_adds_a_part_that_saves_and_builds(
        tab, monkeypatch):
    _select(tab, 'Woods_EventScript_Boss')
    _tick_keep_going(tab, monkeypatch, 0)
    assert tab._trainer_part == ts.WON
    assert [c[0] for c in _visible(tab)] == ['_label_marker', 'release', 'end']
    # a command added to the new part goes before its Release
    monkeypatch.setattr(eet._CommandSelectorDialog, 'get_command',
                        staticmethod(lambda *a, **k: 'closemessage'))
    tab._on_add_command()
    assert [c[0] for c in _visible(tab)][1:] == ['closemessage', 'release',
                                                 'end']
    tab._on_save()
    text = (tab.map_dir_for_test / 'scripts.inc').read_text('utf-8')
    first = _block(text, 'Woods_EventScript_Boss')
    assert first[0] == ('trainerbattle_single TRAINER_BOSS, Woods_Text_Hello, '
                        'Woods_Text_Hello, Woods_EventScript_Boss_Won')
    # what they say when talked to later is unchanged
    assert first[1:] == ['msgbox Woods_Text_Hello, MSGBOX_AUTOCLOSE', 'end']
    assert _block(text, 'Woods_EventScript_Boss_Won') == [
        'closemessage', 'release', 'end']
    assert eet.NEW_WON_PART not in text


def test_keep_going_needs_no_new_part_when_it_already_has_one(
        tab, monkeypatch):
    """Ticking it on a battle that already goes somewhere keeps that place."""
    w = eet._TrainerBattleWidget(
        'trainerbattle_single', 'TRAINER_A', 'T', 'T', 'Somewhere_Else')
    assert w._won_check.isChecked()
    assert w.to_tuple()[1].endswith(', Somewhere_Else')
    w._won_check.setChecked(False)
    assert w.to_tuple()[1] == 'TRAINER_A, T, T'


@pytest.mark.parametrize('cmd, args', [
    # FireRed's gym leaders: a place to carry on at, then NO_MUSIC
    ('trainerbattle_single', 'TRAINER_A, T, D, Somewhere, NO_MUSIC'),
    ('trainerbattle_single', 'TRAINER_A, T, D, FALSE'),
    ('trainerbattle_single', 'TRAINER_A, T, D'),
    ('trainerbattle_double', 'TRAINER_A, T, D, N, Somewhere, NO_MUSIC'),
    ('trainerbattle_rematch_double', 'TRAINER_A, T, D, N'),
    ('trainerbattle_no_intro', 'TRAINER_A, D'),
])
def test_opening_a_battle_and_pressing_ok_changes_nothing(cmd, args):
    """The box used to drop every argument it did not show, so OK on a gym
    leader's battle took away its NO_MUSIC."""
    w = eet._widget_for_tuple((cmd, args))
    assert w.to_tuple() == (cmd, args)


def test_a_vanilla_gym_leader_opens_with_its_after_winning_part():
    """FireRed's own gym leader shape: something before the battle, a place
    to carry on at after a win, NO_MUSIC, and a prize given from either."""
    cmds = [('famechecker', 'X, Y'),
            ('trainerbattle_single', 'TRAINER_A, I, D, Gym_Won, NO_MUSIC'),
            ('goto_if_unset', 'FLAG_GOT_PRIZE, Gym_Prize'),
            ('message', 'T', 'Later.$', ''), ('release',), ('end',),
            ('_label_marker', 'Gym_Won'), ('setflag', 'FLAG_BADGE'),
            ('goto', 'Gym_Prize'),
            ('_label_marker', 'Gym_Prize'), ('message', 'T', 'Take it.$', ''),
            ('release',), ('end',)]
    target = {'goto_if_unset': lambda c: c[1].split(', ')[1],
              'goto': lambda c: c[1]}

    parts = ts.split_trainer_rows(
        cmds, lambda c: target[c[0]](c) if c[0] in target else None)
    assert parts[ts.BATTLE] == [0, 1]
    assert parts[ts.WON] == [6, 7, 8]
    assert sorted(sum(parts.values(), [])) == list(range(len(cmds)))
