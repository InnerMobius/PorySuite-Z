"""Choice blocks in EVENTide: the Show Choices command (Yes/No or a menu).

BUGS.md "EVENTide: a choice menu saves differently from what was built".
A Yes/No block built on a new NPC saved as a script that stopped half way
through its branch, with labels named `NULL_YesNo1_*` that were never
defined, and the multichoice command offered no way to give each option its
own commands. These tests hold the fix:

* what is built is what is saved, and it reads back as the same block;
* branch labels keep their names across saves, and a new branch is written
  under the script that owns it;
* a script nobody edited keeps its exact bytes;
* a menu block names each branch with the option's own words;
* Show Choices asks only for the question and the answers: Yes and No make
  the Yes/No box, other words use the project's menu that says them or add
  one, and the screen position is worked out.

Everything runs on throwaway projects in the test's temp folder. The vanilla
reference is only READ (two C files are copied out of it).
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend.eventide_utils import (  # noqa: E402
    desugar_choices, parse_script_snippet, resugar_choices)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def _cmds(text: str) -> list:
    """Command tuples for a script, its first label being the page's own."""
    return parse_script_snippet(text)


# ═══════════════════════════════════════════════════════════════════════════
# Expand / fold: what is built is what is saved, and it reads back the same
# ═══════════════════════════════════════════════════════════════════════════

YESNO = '''X::
\tmsgbox X_Text_Q, MSGBOX_YESNO
\tgoto_if_eq VAR_RESULT, NO, X_Declined
\tsetflag FLAG_0x010
\tgoto X_After
X_Declined::
\tsetflag FLAG_0x011
\tgoto X_After
X_After::
\trelease
\tend
'''

MENU = '''X::
\tmessage X_Text_Q
\twaitmessage
\tmultichoice 0, 0, MULTICHOICE_PAIR, TRUE
\tswitch VAR_RESULT
\tcase 0, X_One
\tcase 1, X_Two
\tcase 127, X_Cancel
\tgoto X_Done
X_One::
\tsetflag FLAG_0x010
\tgoto X_Done
X_Two::
\tsetflag FLAG_0x011
\tgoto X_Done
X_Cancel::
\tgoto X_Done
X_Done::
\trelease
\tend
'''


def test_yes_no_folds_and_expands_to_the_same_commands():
    raw = _cmds(YESNO)
    shown = resugar_choices(raw)
    heads = [c[0] for c in shown]
    assert heads == ['message', 'choice_yesno', 'when_yes', 'setflag',
                     'when_no', 'setflag', 'branch_end', 'release', 'end']
    # the branch names ride on the markers, so a re-save keeps them
    assert ('when_no', 'X_Declined') in shown
    assert ('branch_end', 'X_After') in shown
    assert desugar_choices(shown, 'X') == raw


def test_an_older_yes_no_whose_no_branch_falls_through_still_folds():
    """EVENTide used to end the No branch without a goto. Those scripts are
    in people's projects and must still open as a block."""
    raw = _cmds(YESNO.replace('\tsetflag FLAG_0x011\n\tgoto X_After\n',
                              '\tsetflag FLAG_0x011\n'))
    shown = resugar_choices(raw)
    assert [c[0] for c in shown][1:7] == [
        'choice_yesno', 'when_yes', 'setflag', 'when_no', 'setflag',
        'branch_end']


def test_menu_folds_into_one_branch_per_option_and_back():
    raw = _cmds(MENU)
    shown = resugar_choices(raw)
    assert shown[0][0] == 'message'
    assert shown[1:3] == [('waitmessage',),
                          ('choice_menu', '0, 0, MULTICHOICE_PAIR, TRUE')]
    assert shown[3:] == [
        ('when_option', '0', 'X_One'), ('setflag', 'FLAG_0x010'),
        ('when_option', '1', 'X_Two'), ('setflag', 'FLAG_0x011'),
        ('when_option', '127', 'X_Cancel'),
        ('branch_end', 'X_Done'), ('release',), ('end',)]
    assert desugar_choices(shown, 'X') == raw


def test_a_new_menu_block_gets_new_names_that_collide_with_nothing():
    block = [('choice_menu', '0, 0, MULTICHOICE_PAIR, FALSE'),
             ('when_option', '0'), ('setflag', 'FLAG_0x010'),
             ('when_option', '1'), ('setflag', 'FLAG_0x011'),
             ('branch_end',), ('release',), ('end',)]
    out = desugar_choices(block, 'Town_EventScript_Clerk',
                          taken={'Town_EventScript_Clerk_Choice1_End'})
    assert out == [
        ('multichoice', '0, 0, MULTICHOICE_PAIR, FALSE'),
        ('switch', 'VAR_RESULT'),
        ('case', '0, Town_EventScript_Clerk_Choice2_0'),
        ('case', '1, Town_EventScript_Clerk_Choice2_1'),
        ('goto', 'Town_EventScript_Clerk_Choice2_End'),
        ('_label_marker', 'Town_EventScript_Clerk_Choice2_0'),
        ('setflag', 'FLAG_0x010'),
        ('goto', 'Town_EventScript_Clerk_Choice2_End'),
        ('_label_marker', 'Town_EventScript_Clerk_Choice2_1'),
        ('setflag', 'FLAG_0x011'),
        ('goto', 'Town_EventScript_Clerk_Choice2_End'),
        ('_label_marker', 'Town_EventScript_Clerk_Choice2_End'),
        ('release',), ('end',)]
    # ...and it reads back as the same block
    back = resugar_choices(out)
    assert [c[0] for c in back] == [c[0] for c in block]


def test_a_duplicated_block_gets_its_own_names():
    shown = resugar_choices(_cmds(YESNO))
    blk = shown[1:7]
    doubled = shown[:7] + blk + shown[7:]
    out = desugar_choices(doubled, 'X')
    defined = [c[1] for c in out if c[0] == '_label_marker']
    assert len(defined) == len(set(defined)) == 4
    assert 'X_Declined' in defined and 'X_After' in defined


def test_a_yes_no_inside_a_menu_option_round_trips():
    shown = [('choice_menu', '0, 0, MULTICHOICE_PAIR, FALSE'),
             ('when_option', '0'),
             ('message', 'X_Text_Sure', '', 'MSGBOX_DEFAULT'),
             ('choice_yesno',), ('when_yes',), ('setflag', 'FLAG_0x012'),
             ('when_no',), ('setflag', 'FLAG_0x013'), ('branch_end',),
             ('when_option', '1'), ('setflag', 'FLAG_0x011'),
             ('branch_end',), ('end',)]
    out = desugar_choices(shown, 'X')
    back = resugar_choices(out)
    assert [c[0] for c in back] == [c[0] for c in shown]
    assert desugar_choices(back, 'X') == out


def test_the_vanilla_menu_idiom_is_left_as_it_is():
    """Vanilla jumps to shared scripts elsewhere and ends; that is not a
    block EVENTide can redraw exactly, so it stays plain commands."""
    raw = _cmds('''X::
\tmultichoice 0, 0, MULTICHOICE_THIRSTY_GIRL_FRESH_WATER, FALSE
\tswitch VAR_RESULT
\tcase 0, X_Give
\tcase 1, X_DontGive
\tcase 127, X_DontGive
\tend
''')
    assert resugar_choices(raw) == raw


def test_a_branch_some_other_script_jumps_into_is_not_folded():
    raw = _cmds(YESNO.replace('\tsetflag FLAG_0x010\n',
                              '\tsetflag FLAG_0x010\nX_Middle::\n'
                              '\tsetflag FLAG_0x014\n'))
    assert resugar_choices(raw) == raw


# ═══════════════════════════════════════════════════════════════════════════
# The project's own menus
# ═══════════════════════════════════════════════════════════════════════════

MENU_H = '''#define SCR_MENU_CANCEL 127
#define MULTICHOICE_YES_NO        0
#define MULTICHOICE_PAIR          1
'''
SCRIPT_MENU_C = '''struct MultichoiceListStruct { const struct MenuAction *list; u8 count; };
#define MULTICHOICE(name) {name, ARRAY_COUNT(name)}
static const struct MenuAction sMultichoiceList_YesNo[] = {
    { gText_Yes },
    { gText_No }
};
static const struct MenuAction sMultichoiceList_Pair[] = {
    { gText_OptionOne },
    { gText_OptionTwo },
};
static const struct MultichoiceListStruct sMultichoiceLists[] = {
    [MULTICHOICE_YES_NO] = MULTICHOICE(sMultichoiceList_YesNo),
    [MULTICHOICE_PAIR]  = MULTICHOICE(sMultichoiceList_Pair),
};
'''
STRINGS_C = '''const u8 gText_Yes[] = _("YES");
const u8 gText_No[] = _("NO");
const u8 gText_OptionOne[] = _("OPTION ONE");
const u8 gText_OptionTwo[] = _("OPTION{PAUSE 5} TWO");
'''


def _write_menus(root: Path) -> None:
    (root / 'include' / 'constants').mkdir(parents=True, exist_ok=True)
    (root / 'include' / 'constants' / 'menu.h').write_text(
        MENU_H, encoding='utf-8')
    (root / 'src').mkdir(parents=True, exist_ok=True)
    (root / 'src' / 'script_menu.c').write_text(SCRIPT_MENU_C,
                                                encoding='utf-8')
    (root / 'src' / 'strings.c').write_text(STRINGS_C, encoding='utf-8')


def test_menus_are_read_from_the_project(tmp_path):
    from eventide.backend.multichoice_lists import read_multichoice_lists
    _write_menus(tmp_path)
    assert read_multichoice_lists(tmp_path) == {
        'MULTICHOICE_YES_NO': ['YES', 'NO'],
        'MULTICHOICE_PAIR': ['OPTION ONE', 'OPTION TWO']}
    assert read_multichoice_lists(tmp_path / 'nowhere') == {}


VANILLA = Path(os.environ.get('EVENTIDE_VANILLA_ROOT',
                              r'C:\GBA\READONLYREFERENCE\pokefirered'))


@pytest.mark.skipif(not (VANILLA / 'src' / 'script_menu.c').is_file(),
                    reason='needs the vanilla FireRed reference tree')
def test_vanilla_menus_are_read(tmp_path):
    """On a copy of vanilla's three source files (the reference is only
    read)."""
    from eventide.backend.multichoice_lists import read_multichoice_lists
    for rel in ('src/script_menu.c', 'src/strings.c',
                'include/constants/menu.h'):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(VANILLA / rel, dst)
    menus = read_multichoice_lists(tmp_path)
    assert menus['MULTICHOICE_YES_NO'] == ['YES', 'NO']
    assert len(menus) > 50
    assert all(menus.values())


# ═══════════════════════════════════════════════════════════════════════════
# In the editor: build, save, read back
# ═══════════════════════════════════════════════════════════════════════════

MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'script': 'Woods_EventScript_Man', 'flag': '0'},
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 2, 'y': 2,
         'elevation': 3, 'script': 'NULL', 'flag': '0'},
    ],
}

SCRIPTS = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tsetflag FLAG_0x002\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Other::\n'
    '\tsetvar VAR_TEMP_1, 1\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None,
              scripts=SCRIPTS):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.No),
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
    _write_menus(tmp_path)
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(map_data or MAP, indent=2) + '\n',
                                encoding='utf-8', newline='\n')
    (d / 'scripts.inc').write_text(scripts, encoding='utf-8', newline='\n')
    (d / 'text.inc').write_text('', encoding='utf-8')
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select(tab, script):
    for i, o in enumerate(tab._objects):
        if o.get('script') == script:
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return i
    raise AssertionError(f'{script} not found')


def _add_after(tab, head_value, cmd):
    """Add *cmd* as the first command under the marker equal to
    *head_value*, the way the user does: select that line, add."""
    row = tab._cmd_tuples.index(head_value)
    tab._add_list_item(cmd, row + 1)
    tab._mark_dirty()


def _labels_ok(text: str) -> None:
    """Every label the script jumps to is defined, once; nothing NULL_."""
    assert 'NULL' not in text
    defined = re.findall(r'^(\w+)::', text, re.M)
    assert len(defined) == len(set(defined)), defined
    for target in re.findall(
            r'^\t(?:goto|goto_if_eq [^,]+, [^,]+,|case [^,]+,) (\w+)$',
            text, re.M):
        assert target in defined, f'{target} is used but never defined'


def test_yes_no_on_a_new_npc_saves_what_was_built(qapp, tmp_path,
                                                  monkeypatch):
    """The reported case: the No branch, both branch labels and the
    commands after the block used to be lost, the rest named NULL_."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'NULL')
    for c in [('lockall',),
              ('message', 'Woods_Text_Q', 'Ready?', '')]:
        tab._add_list_item(c)
        tab._mark_dirty()
    tab._cmd_list.setCurrentRow(len(tab._cmd_tuples) - 1)
    _answer(monkeypatch, ['Yes', 'No'])
    tab._on_add_choices()
    # the selected message became the question, asked by the Yes/No box
    assert ('message', 'Woods_Text_Q', 'Ready?', 'MSGBOX_YESNO') \
        in tab._cmd_tuples
    _add_after(tab, ('when_yes',), ('setflag', 'FLAG_0x010'))
    _add_after(tab, ('when_no',), ('setflag', 'FLAG_0x011'))
    tab._add_list_item(('releaseall',))
    tab._add_list_item(('end',))
    tab._mark_dirty()
    built = list(tab._cmd_tuples)
    tab._on_save()

    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert text.startswith(SCRIPTS), 'the existing scripts must be untouched'
    assert 'setflag FLAG_0x011' in text, 'the No branch was lost'
    assert '\treleaseall\n\tend\n' in text
    assert '\nend\n' not in text, 'an `end` written flush-left'

    # Reading it back gives the block that was built.
    _select(tab, 'Woods_EventScript_NPC1')
    assert [c[0] for c in tab._cmd_tuples] == [c[0] for c in built]


def _answer(monkeypatch, answers, *, question=None, allow_b=False):
    """Fill in Show Choices the way a user does and press OK."""
    def _exec(self):
        if question is not None:
            self.question_edit.setPlainText(question)
        self.answers_edit.setPlainText('\n'.join(answers))
        self.b_combo.setCurrentIndex(1 if allow_b else 0)
        assert self._ok.isEnabled(), self.status.text()
        self._on_ok()
        return self.result()
    monkeypatch.setattr(eet._ShowChoicesDialog, 'exec', _exec)


def _rows(tab):
    return [tab._cmd_list.item(i).text().strip()
            for i in range(len(tab._cmd_tuples))]


def test_menu_block_gives_each_option_its_own_commands(qapp, tmp_path,
                                                       monkeypatch):
    """What the user asked for: an NPC offers two options and each one runs
    different commands."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cmd_list.setCurrentRow(1)              # after `setflag`
    # The answers are typed, not picked: the project's menu that says them
    # is found by its words.
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'], allow_b=True)
    tab._on_add_choices()
    rows = _rows(tab)
    assert '@>Show Choices: OPTION ONE, OPTION TWO' in rows
    # every branch is still empty, and says how to fill it
    for name in ('OPTION ONE', 'OPTION TWO', 'Cancel (B Button)'):
        assert f': When [{name}]' + eet._EMPTY_BRANCH_HINT in rows
    _add_after(tab, ('when_option', '0'), ('setflag', 'FLAG_0x010'))
    _add_after(tab, ('when_option', '1'), ('setflag', 'FLAG_0x011'))
    built = list(tab._cmd_tuples)
    tab._on_save()

    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    from core.gba_text_metrics import load_text_metrics
    from eventide.backend.multichoice_lists import default_menu_position
    x, y = default_menu_position(['OPTION ONE', 'OPTION TWO'],
                                 load_text_metrics(str(tmp_path)))
    assert (f'\tmultichoice {x}, {y}, MULTICHOICE_PAIR, TRUE\n'
            '\tswitch VAR_RESULT\n'
            '\tcase 0, Woods_EventScript_Man_Choice1_0\n'
            '\tcase 1, Woods_EventScript_Man_Choice1_1\n'
            '\tcase 127, Woods_EventScript_Man_Choice1_Cancel\n') in text
    # The branches sit right under the script that owns them, before the
    # next script in the file — not at the bottom.
    man_at = text.index('Woods_EventScript_Man::')
    other_at = text.index('Woods_EventScript_Other::')
    for lbl in ('_Choice1_0::', '_Choice1_1::', '_Choice1_End::'):
        assert man_at < text.index('Woods_EventScript_Man' + lbl) < other_at
    # The untouched script keeps its bytes.
    assert text.endswith('Woods_EventScript_Other::\n'
                         '\tsetvar VAR_TEMP_1, 1\n\tend\n')

    _select(tab, 'Woods_EventScript_Man')
    assert [c[0] for c in tab._cmd_tuples] == [c[0] for c in built]
    assert ('when_option', '0', 'Woods_EventScript_Man_Choice1_0') \
        in tab._cmd_tuples


SAVED_MENU = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tmultichoice 0, 0, MULTICHOICE_PAIR, FALSE\n'
    '\tswitch VAR_RESULT\n'
    '\tcase 0, Woods_EventScript_Man_One\n'
    '\tcase 1, Woods_EventScript_Man_Two\n'
    '\tgoto Woods_EventScript_Man_Done\n'
    '\n'
    'Woods_EventScript_Man_One::\n'
    '\tsetflag FLAG_0x010\n'
    '\tgoto Woods_EventScript_Man_Done\n'
    '\n'
    'Woods_EventScript_Man_Two::\n'
    '\tsetflag FLAG_0x011\n'
    '\tgoto Woods_EventScript_Man_Done\n'
    '\n'
    'Woods_EventScript_Man_Done::\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Other::\n'
    '\tsetvar VAR_TEMP_1, 1\n'
    '\tend\n'
)
SAVED_MAP = {'name': 'Woods', 'object_events': [MAP['object_events'][0]]}


def test_a_saved_menu_opens_as_a_block_and_an_untouched_save_changes_nothing(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    assert [c[0] for c in tab._cmd_tuples] == [
        'lock', 'choice_menu', 'when_option', 'setflag', 'when_option',
        'setflag', 'branch_end', 'release', 'end']
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before


def test_editing_one_branch_changes_only_that_line(qapp, tmp_path,
                                                   monkeypatch):
    """Saving no longer renames the branches or moves anything around."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    row = tab._cmd_tuples.index(('setflag', 'FLAG_0x011'))
    tab._cmd_tuples[row] = ('setflag', 'FLAG_0x015')
    tab._refresh_item(row)
    tab._mark_dirty()
    tab._on_save()
    after = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert after == SAVED_MENU.replace('FLAG_0x011', 'FLAG_0x015')


def test_changing_the_menu_keeps_each_branch(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    head = next(i for i, c in enumerate(tab._cmd_tuples)
                if c[0] == 'choice_menu')
    # the menu's words are already filled in; only B is changed
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'], allow_b=True)
    tab._edit_choices(head)
    assert tab._cmd_tuples[head:head + 8] == [
        ('choice_menu', '0, 0, MULTICHOICE_PAIR, TRUE'),
        ('when_option', '0', 'Woods_EventScript_Man_One'),
        ('setflag', 'FLAG_0x010'),
        ('when_option', '1', 'Woods_EventScript_Man_Two'),
        ('setflag', 'FLAG_0x011'),
        ('when_option', '127'),
        ('branch_end', 'Woods_EventScript_Man_Done'),
        ('release',)]
    rows = _rows(tab)
    assert ': When [OPTION ONE]' in rows and ': When [OPTION TWO]' in rows
    assert ': When [Cancel (B Button)]' + eet._EMPTY_BRANCH_HINT in rows


def test_choice_lines_are_not_opened_as_commands(qapp, tmp_path,
                                                 monkeypatch):
    """Double-clicking a When line used to open a generic edit box that could
    rewrite it into something the block cannot read back."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    opened = []
    monkeypatch.setattr(eet._CommandEditDialog, 'exec',
                        lambda self: opened.append(1) or 0)
    # a When line asks what to add to its branch instead (nothing here)
    monkeypatch.setattr(eet._CommandSelectorDialog, 'get_command',
                        staticmethod(lambda *a, **k: None))
    before = list(tab._cmd_tuples)
    for i, c in enumerate(list(tab._cmd_tuples)):
        if c[0] in ('when_option', 'branch_end'):
            tab._on_edit_command(tab._cmd_list.item(i))
    assert opened == []
    assert tab._cmd_tuples == before



def test_a_block_pasted_into_another_event_gets_its_own_labels(
        qapp, tmp_path, monkeypatch):
    """The branch names belong to the block they were read from. Reusing
    them in a second event would define the same label twice."""
    two = {'name': 'Woods', 'object_events': [
        MAP['object_events'][0],
        dict(MAP['object_events'][0], x=4, script='Woods_EventScript_Other')]}
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=two,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    head = next(i for i, c in enumerate(tab._cmd_tuples)
                if c[0] == 'choice_menu')
    end = tab._choice_block_end(head)
    tab._put_on_clipboard(tab._cmd_tuples[head:end + 1])
    _select(tab, 'Woods_EventScript_Other')
    tab._cmd_list.setCurrentRow(0)
    tab._on_paste()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert 'Woods_EventScript_Other_Choice1_0::' in text
    assert text.startswith(SAVED_MENU.split('Woods_EventScript_Other::')[0])


# ═══════════════════════════════════════════════════════════════════════════
# New menus with the user's own option words
# ═══════════════════════════════════════════════════════════════════════════

def _is_only_additions(before: str, after: str) -> bool:
    """Every line of *before* is still in *after*, in order."""
    it = iter(after.splitlines())
    return all(any(line == a for a in it) for line in before.splitlines())


def test_a_new_menu_is_added_and_read_back(tmp_path):
    from eventide.backend.multichoice_lists import (
        add_multichoice_menu, read_multichoice_lists)
    _write_menus(tmp_path)
    h = tmp_path / 'include' / 'constants' / 'menu.h'
    c = tmp_path / 'src' / 'script_menu.c'
    h0, c0 = h.read_text(encoding='utf-8'), c.read_text(encoding='utf-8')
    const = add_multichoice_menu(tmp_path, 'Trade options',
                                 ['OPTION ONE', 'OPTION TWO', "Not now"])
    assert const == 'MULTICHOICE_TRADE_OPTIONS'
    assert read_multichoice_lists(tmp_path)[const] == [
        'OPTION ONE', 'OPTION TWO', "Not now"]
    h1, c1 = h.read_text(encoding='utf-8'), c.read_text(encoding='utf-8')
    assert re.search(r'^#define MULTICHOICE_TRADE_OPTIONS\s+2$', h1, re.M)
    assert _is_only_additions(h0, h1) and _is_only_additions(c0, c1)
    # the earlier menus are untouched
    assert read_multichoice_lists(tmp_path)['MULTICHOICE_PAIR'] == [
        'OPTION ONE', 'OPTION TWO']


def test_a_new_menu_keeps_the_files_line_endings(tmp_path):
    from eventide.backend.multichoice_lists import add_multichoice_menu
    _write_menus(tmp_path)
    for rel in ('include/constants/menu.h', 'src/script_menu.c'):
        p = tmp_path / rel
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n')
                      .replace(b'\n', b'\r\n'))
    add_multichoice_menu(tmp_path, 'Sides', ['LEFT', 'RIGHT'])
    for rel in ('include/constants/menu.h', 'src/script_menu.c'):
        raw = (tmp_path / rel).read_bytes()
        assert raw.count(b'\n') == raw.count(b'\r\n')


@pytest.mark.parametrize('name,options,why', [
    ('Pair', ['A', 'B'], 'already exists'),
    ('Many', [str(i) for i in range(9)], 'at most 8'),
    ('Quote', ['SAY "HI"'], 'cannot hold'),
    ('Empty', [], 'at least one'),
    ('', ['A'], 'name'),
])
def test_unusable_menus_are_refused_and_nothing_is_written(
        tmp_path, name, options, why):
    from eventide.backend.multichoice_lists import (
        MenuCreateError, add_multichoice_menu)
    _write_menus(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    with pytest.raises(MenuCreateError, match=why):
        add_multichoice_menu(tmp_path, name, options)
    assert {p: p.read_bytes() for p in tmp_path.rglob('*')
            if p.is_file()} == before


def test_an_option_too_wide_for_the_window_is_refused():
    from eventide.backend.multichoice_lists import option_problems

    class _Metrics:
        exact = True
        charmap = {ch: 0 for ch in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ '}

        def width_px(self, text):
            return 6 * len(text)
    assert option_problems(['A' * 30], _Metrics()) == []
    assert 'pixels wide' in option_problems(['A' * 40], _Metrics())[0]
    assert 'no letter for' in option_problems(['ÄB'], _Metrics())[0]


def test_if_the_second_file_fails_the_first_is_put_back(tmp_path,
                                                        monkeypatch):
    import eventide.backend.eventide_utils as eu
    from eventide.backend.multichoice_lists import add_multichoice_menu
    _write_menus(tmp_path)
    h = tmp_path / 'include' / 'constants' / 'menu.h'
    h0 = h.read_bytes()
    real = eu.write_file_atomically

    def _flaky(path, text, newline='\n'):
        if Path(path).name == 'script_menu.c':
            raise OSError('disk full')
        return real(path, text, newline=newline)
    monkeypatch.setattr(eu, 'write_file_atomically', _flaky)
    with pytest.raises(OSError):
        add_multichoice_menu(tmp_path, 'Sides', ['LEFT', 'RIGHT'])
    assert h.read_bytes() == h0


@pytest.mark.skipif(not (VANILLA / 'src' / 'script_menu.c').is_file(),
                    reason='needs the vanilla FireRed reference tree')
def test_a_new_menu_on_a_copy_of_vanilla(tmp_path):
    """Vanilla's own layout (aligned columns, 65 menus, MULTICHOICE_NONE at
    255): the new one gets 65, and nothing else in either file moves."""
    from eventide.backend.multichoice_lists import (
        add_multichoice_menu, read_multichoice_lists)
    for rel in ('src/script_menu.c', 'src/strings.c',
                'include/constants/menu.h'):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(VANILLA / rel, dst)
    before = {rel: (tmp_path / rel).read_text(encoding='utf-8')
              for rel in ('src/script_menu.c', 'include/constants/menu.h')}
    const = add_multichoice_menu(tmp_path, 'Two options',
                                 ['OPTION ONE', 'OPTION TWO'])
    h = (tmp_path / 'include/constants/menu.h').read_text(encoding='utf-8')
    assert re.search(rf'^#define {const} +65$', h, re.M)
    assert '#define MULTICHOICE_NONE                                      255' \
        in h
    for rel, text in before.items():
        assert _is_only_additions(
            text, (tmp_path / rel).read_text(encoding='utf-8'))
    assert read_multichoice_lists(tmp_path)[const] == ['OPTION ONE',
                                                       'OPTION TWO']


def _yes_to_questions(monkeypatch):
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)


def test_new_answers_are_added_to_the_game_as_a_menu(qapp, tmp_path,
                                                     monkeypatch):
    """Answers no menu of the game says yet: the user is asked once, then a
    menu is added and named from its own words. No constant, no menu
    list, no second dialog."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _yes_to_questions(monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cmd_list.setCurrentRow(1)
    _answer(monkeypatch, ['First pick', 'Second pick'])
    tab._on_add_choices()
    const = 'MULTICHOICE_FIRST_PICK_SECOND_PICK'
    assert const in (tmp_path / 'include' / 'constants' / 'menu.h'
                     ).read_text(encoding='utf-8')
    head = next(c for c in tab._cmd_tuples if c[0] == 'choice_menu')
    assert eet._menu_args(head[1])[2] == const
    assert '@>Show Choices: First pick, Second pick' in _rows(tab)
    assert ': When [First pick]' + eet._EMPTY_BRANCH_HINT in _rows(tab)


def test_saying_no_to_adding_a_menu_changes_nothing(qapp, tmp_path,
                                                    monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)       # question -> No
    _select(tab, 'Woods_EventScript_Man')
    before_cmds = list(tab._cmd_tuples)
    before = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    _answer(monkeypatch, ['First pick', 'Second pick'])
    tab._on_add_choices()
    assert tab._cmd_tuples == before_cmds
    assert {p: p.read_bytes() for p in tmp_path.rglob('*')
            if p.is_file()} == before


def test_a_menu_question_stays_on_screen_while_the_player_chooses(
        qapp, tmp_path, monkeypatch):
    """A plain message waits for a button and the menu would come up after
    it, or with the box closed. The question above a menu becomes the
    message that stays open, followed by Wait for Message."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'NULL')
    for c in [('lockall',),
              ('message', 'Woods_Text_Q', 'Pick one?', 'MSGBOX_DEFAULT')]:
        tab._add_list_item(c)
        tab._mark_dirty()
    tab._cmd_list.setCurrentRow(len(tab._cmd_tuples) - 1)
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'])
    tab._on_add_choices()
    k = tab._cmd_tuples.index(('message', 'Woods_Text_Q', 'Pick one?', '',
                               'raw'))
    assert tab._cmd_tuples[k + 1] == ('waitmessage',)
    assert tab._cmd_tuples[k + 2][0] == 'choice_menu'
    tab._add_list_item(('releaseall',))
    tab._add_list_item(('end',))
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert re.search(r'\tmessage Woods_Text_Q\n\twaitmessage\n'
                     r'\tmultichoice \d+, \d+, MULTICHOICE_PAIR, FALSE\n',
                     text)


def test_a_typed_question_is_put_above_the_choices(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cmd_list.setCurrentRow(1)              # `setflag`, not a message
    _answer(monkeypatch, ['Yes', 'No'], question='Continue?')
    tab._on_add_choices()
    assert tab._cmd_tuples[2:5] == [
        ('message', None, 'Continue?$', 'MSGBOX_YESNO'),
        ('choice_yesno',), ('when_yes',)]


def test_an_answer_whose_branch_has_commands_is_not_thrown_away(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cmd_list.setCurrentRow(1)
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'], allow_b=True)
    tab._on_add_choices()
    _add_after(tab, ('when_option', eet.MENU_CANCEL_VALUE), ('setflag', 'FLAG_0x012'))
    warned = []
    monkeypatch.setattr(eet.QMessageBox, 'warning',
                        staticmethod(lambda *a, **k: warned.append(a[2])),
                        raising=False)
    before = list(tab._cmd_tuples)
    head = next(i for i, c in enumerate(tab._cmd_tuples)
                if c[0] == 'choice_menu')
    _answer(monkeypatch, ['OPTION ONE', 'OPTION TWO'], allow_b=False)
    tab._edit_choices(head)
    assert tab._cmd_tuples == before
    assert warned and 'Cancel (B Button)' in warned[0]


def test_a_menu_turned_into_yes_no_keeps_its_branches(qapp, tmp_path,
                                                      monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    head = next(i for i, c in enumerate(tab._cmd_tuples)
                if c[0] == 'choice_menu')
    _answer(monkeypatch, ['Yes', 'No'])
    tab._edit_choices(head)
    assert tab._cmd_tuples[head:head + 6] == [
        ('choice_yesno',), ('when_yes',), ('setflag', 'FLAG_0x010'),
        ('when_no',), ('setflag', 'FLAG_0x011'), ('branch_end',)]
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert 'multichoice' not in text.split('Woods_EventScript_Other::')[0]
    assert text.endswith('Woods_EventScript_Other::\n'
                         '\tsetvar VAR_TEMP_1, 1\n\tend\n')


def test_double_clicking_an_answer_adds_into_its_branch(qapp, tmp_path,
                                                        monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    monkeypatch.setattr(eet._CommandSelectorDialog, 'get_command',
                        staticmethod(lambda *a, **k: 'waitmessage'))
    row = next(i for i, c in enumerate(tab._cmd_tuples)
               if c[0] == 'when_option' and c[1] == '1')
    tab._on_edit_command(tab._cmd_list.item(row))
    assert tab._cmd_tuples[row + 1] == ('waitmessage',)


def test_the_show_choices_line_opens_the_dialog_with_its_answers(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=SAVED_MAP,
                       scripts=SAVED_MENU)
    _select(tab, 'Woods_EventScript_Man')
    seen = []

    def _exec(self):
        seen.append((self.answers(), self.allows_b(),
                     self.pos_toggle.isChecked()))
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(eet._ShowChoicesDialog, 'exec', _exec)
    head = next(i for i, c in enumerate(tab._cmd_tuples)
                if c[0] == 'choice_menu')
    tab._on_edit_command(tab._cmd_list.item(head))
    # 0, 0 is not where the editor would put it, so it shows as chosen
    assert seen == [(['OPTION ONE', 'OPTION TWO'], False, True)]


def test_the_command_palette_offers_one_show_choices(qapp):
    """One way to ask a question; the bare menu and Yes/No box commands,
    which ask for screen positions, are not offered for new choices."""
    offered = [cmd for page in (eet._PAGE_1_COMMANDS,)
               for _sec, items in page for _lbl, cmd in items]
    assert 'choice_menu' in offered
    for gone in ('choice_yesno', 'multichoice', 'yesnobox'):
        assert gone not in offered


def test_a_menu_is_found_by_its_exact_words():
    from eventide.backend.multichoice_lists import find_menu_with_options
    menus = {'MULTICHOICE_A': ['YES', 'NO'],
             'MULTICHOICE_B': ['OPTION ONE', 'OPTION TWO']}
    assert find_menu_with_options(menus, ['OPTION ONE', 'OPTION TWO']) == \
        'MULTICHOICE_B'
    # the game prints the words as written, so case counts
    assert find_menu_with_options(menus, ['Option One', 'Option Two']) == ''
    assert find_menu_with_options(menus, ['OPTION TWO', 'OPTION ONE']) == ''


def test_a_new_menu_name_comes_from_its_words_and_is_unique():
    from eventide.backend.multichoice_lists import auto_menu_constant
    assert auto_menu_constant(['Option One', 'Option Two'], ()) == \
        'MULTICHOICE_OPTION_ONE_OPTION_TWO'
    assert auto_menu_constant(['Option One', 'Option Two'],
                              {'MULTICHOICE_OPTION_ONE_OPTION_TWO'}) == \
        'MULTICHOICE_OPTION_ONE_OPTION_TWO_2'
    long = auto_menu_constant(['A very long first answer',
                               'And another long one', 'Third'], ())
    assert len(long) <= len('MULTICHOICE_') + 40
    assert not long.endswith('_')


@pytest.mark.parametrize('count', range(1, 9))
def test_the_default_position_fits_and_clears_the_message_box(count):
    from eventide.backend.multichoice_lists import (
        _MC_WINDOW_HEIGHT, default_menu_position, menu_width_tiles)
    opts = [f'ANSWER {n}' for n in range(count)]
    x, y = default_menu_position(opts)
    assert x + menu_width_tiles(opts) <= 28
    if _MC_WINDOW_HEIGHT[count] + 2 <= 14:
        assert y + _MC_WINDOW_HEIGHT[count] + 2 <= 14


def test_a_commented_define_still_counts_when_numbering(tmp_path):
    """Missing it would hand out a number another menu already has."""
    from eventide.backend.multichoice_lists import add_multichoice_menu
    _write_menus(tmp_path)
    h = tmp_path / 'include' / 'constants' / 'menu.h'
    h.write_text(h.read_text(encoding='utf-8').replace(
        '#define MULTICHOICE_PAIR          1',
        '#define MULTICHOICE_PAIR          7 // a comment'),
        encoding='utf-8')
    const = add_multichoice_menu(tmp_path, 'Sides', ['LEFT', 'RIGHT'])
    assert re.search(rf'^#define {const}\s+8$',
                     h.read_text(encoding='utf-8'), re.M)


def test_an_untouched_question_keeps_its_exact_text(qapp):
    """The question box shows the message without its end mark; a question
    nobody edits comes back byte for byte, and an edited one gets the end
    mark back."""
    q = 'First line\nsecond line\n\nNext page$'
    dlg = eet._ShowChoicesDialog(None, question=q, answers=['Yes', 'No'])
    assert dlg.question_edit.toPlainText() == q[:-1]
    assert dlg.question() == q
    dlg.question_edit.setPlainText('Go on?')
    assert dlg.question() == 'Go on?$'
    dlg.question_edit.setPlainText('   ')
    assert dlg.question() == ''


# ═══════════════════════════════════════════════════════════════════════════
# "If the player has enough money": one branch when they can pay, one when not
# ═══════════════════════════════════════════════════════════════════════════

MONEY = '''X::
\tlock
\tcheckmoney 20, 0
\tgoto_if_eq VAR_RESULT, NO, X_Short
\tmessage X_Text_Q
\twaitmessage
\tmultichoice 20, 8, MULTICHOICE_PAIR, FALSE
\tswitch VAR_RESULT
\tcase 0, X_A
\tcase 1, X_B
\tgoto X_MenuEnd
X_A::
\tremovemoney 20, 0
\tgoto X_MenuEnd
X_B::
\tremovemoney 20, 0
\tgoto X_MenuEnd
X_MenuEnd::
\tgoto X_End
X_Short::
\tmsgbox X_Text_Poor, MSGBOX_DEFAULT
\tgoto X_End
X_End::
\trelease
\tend
'''


def test_a_money_check_with_two_branches_folds_and_expands_the_same():
    """The shape a hand-built "can they pay?" takes, with a menu inside the
    branch for when they can, opens as one block and saves unchanged."""
    raw = _cmds(MONEY)
    shown = resugar_choices(raw)
    assert [c[0] for c in shown] == [
        'lock', 'if_money', 'when_yes', 'message', 'waitmessage',
        'choice_menu', 'when_option', 'removemoney', 'when_option',
        'removemoney', 'branch_end', 'when_no', 'message', 'branch_end',
        'release', 'end']
    assert shown[1] == ('if_money', '20, 0', 'NO')
    assert desugar_choices(shown, 'X') == raw


def test_vanilla_money_checks_that_jump_elsewhere_are_left_alone():
    text = ('X::\n\tcheckmoney 200\n'
            '\tgoto_if_eq VAR_RESULT, FALSE, Y_NotEnough\n'
            '\tremovemoney 200\n\trelease\n\tend\n')
    raw = _cmds(text)
    assert resugar_choices(raw) == raw


def test_a_new_money_block_is_written_as_the_usual_check():
    shown = [('if_money', '50'), ('when_yes',), ('removemoney', '50'),
             ('when_no',), ('setflag', 'FLAG_0x010'), ('branch_end',),
             ('end',)]
    raw = desugar_choices(shown, 'X')
    assert raw[:2] == [('checkmoney', '50'),
                       ('goto_if_eq', 'VAR_RESULT', 'FALSE',
                        'X_Money1_TooLittle')]
    back = resugar_choices(raw)
    assert [c[0] for c in back] == [c[0] for c in shown]


def test_if_money_is_built_in_the_editor_and_saved(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cmd_list.setCurrentRow(1)
    monkeypatch.setattr(eet.QInputDialog, 'getInt',
                        staticmethod(lambda *a, **k: (20, True)))
    tab._on_add_money_branch()
    rows = _rows(tab)
    assert '@>If the player has 20 money' in rows
    assert ': When [has 20 or more]' + eet._EMPTY_BRANCH_HINT in rows
    assert ': When [has less than 20]' + eet._EMPTY_BRANCH_HINT in rows
    _add_after(tab, ('when_yes',), ('removemoney', '20'))
    _add_after(tab, ('when_no',), ('setflag', 'FLAG_0x011'))
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    _labels_ok(text)
    assert ('\tcheckmoney 20\n\tgoto_if_eq VAR_RESULT, FALSE, '
            'Woods_EventScript_Man_Money1_TooLittle\n') in text
    assert text.endswith('Woods_EventScript_Other::\n'
                         '\tsetvar VAR_TEMP_1, 1\n\tend\n')
    _select(tab, 'Woods_EventScript_Man')
    assert ('if_money', '20', 'FALSE') in tab._cmd_tuples


def test_changing_the_amount_keeps_the_branches_and_the_files_words(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._rebuild_cmd_list([('if_money', '20, 0', 'NO'), ('when_yes',),
                           ('removemoney', '20'), ('when_no',),
                           ('branch_end',), ('end',)])
    monkeypatch.setattr(eet.QInputDialog, 'getInt',
                        staticmethod(lambda *a, **k: (35, True)))
    tab._on_edit_command(tab._cmd_list.item(0))
    assert tab._cmd_tuples[0] == ('if_money', '35, 0', 'NO')
    assert tab._cmd_tuples[2] == ('removemoney', '20')


def test_the_palette_offers_if_money(qapp):
    pages = [v for k, v in vars(eet).items()
             if k.startswith('_PAGE_') and k.endswith('_COMMANDS')]
    offered = [cmd for page in pages for _sec, items in page
               for _lbl, cmd in items]
    assert 'if_money' in offered
