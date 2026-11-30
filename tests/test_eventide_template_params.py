"""Inserting a template ASKS which constant its described commands hand out.

THE GAP (reported 2026-11-28). A My Templates entry built around a
project-described command (one with an `@ eventide param` dropdown — an item
hand-out, say) stored one hardcoded constant. Insert Template dropped it in
silently: the stored value just appeared in the list, nothing offered a
choice, and nothing said the row was even editable. "What the hell kind of
template is this, I can't choose an item."

WHAT IS GUARDED HERE:
  * Fields are collected only from project-described commands' prefixed
    parameters — built-in commands and plain-value parameters never prompt.
  * A template with such a field asks, and the choice lands in the inserted
    command (Insert and Apply both).
  * The template's own stored value is what the dialog starts from.
  * Cancel inserts nothing and leaves the script exactly as it was.
  * A template with no such fields never opens a dialog at all.
"""
import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend import macro_params as mp  # noqa: E402
from eventide.backend.constants_manager import ConstantsManager  # noqa: E402


EVENT_INC = """\
\t@ eventide name: Hand Over
\t@ eventide section: Items & Rewards
\t@ eventide help: The player holds a thing up.
\t@ eventide param item: Thing | ITEM_ PRIZE_
\t.macro handover item:req, count=1
\t.endm

\t@ eventide name: Hand Over: Finish
\t.macro handoverend
\t.endm
"""

ITEMS_H = """#define ITEM_NONE 0
#define ITEM_POTION 1
#define ITEM_NUGGET 2
"""

PRIZE_H = """#define PRIZE_COUPON 1
#define PRIZE_TICKET 2
"""

MAP_JSON = {
    "object_events": [
        {"type": "object", "graphics_id": "OBJ_EVENT_GFX_OLD_MAN_1",
         "x": 8, "y": 4, "elevation": 0,
         "movement_type": "MOVEMENT_TYPE_NONE",
         "movement_range_x": 0, "movement_range_y": 0,
         "trainer_type": "TRAINER_TYPE_NONE",
         "trainer_sight_or_berry_tree_id": "0",
         "script": "Cave_EventScript_Man", "flag": "0"},
    ],
    "warp_events": [], "coord_events": [], "bg_events": [],
}

SCRIPT = """Cave_MapScripts::
.byte 0


Cave_EventScript_Man::
lock
faceplayer
release
end
"""

STORE = {
    "Hand Something Over": [["handover", "ITEM_POTION"],
                            ["message", None, "Here you go!$",
                             "MSGBOX_DEFAULT"],
                            ["handoverend"],
                            ["end"]],
    "Plain": [["setflag", "FLAG_UNUSED_0x4A0"], ["end"]],
}


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tab(qapp, tmp_path, monkeypatch):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    (tmp_path / 'asm' / 'macros').mkdir(parents=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        EVENT_INC, encoding='utf-8')
    inc = tmp_path / 'include' / 'constants'
    inc.mkdir(parents=True)
    (inc / 'items.h').write_text(ITEMS_H, encoding='utf-8')
    (inc / 'prize.h').write_text(PRIZE_H, encoding='utf-8')

    d = tmp_path / 'data' / 'maps' / 'Cave'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP_JSON), encoding='utf-8')
    (d / 'scripts.inc').write_text(SCRIPT, encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')
    (tmp_path / 'eventide_page_templates.json').write_text(
        json.dumps(STORE, indent=2), encoding='utf-8')

    mp.clear_cache()
    ConstantsManager.load(str(tmp_path))
    monkeypatch.setattr(eet, '_PROJECT_ROOT', str(tmp_path))

    class StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

    t = eet.EventEditorTab(StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    obj = [o for o in t._objects
           if o.get('script') == 'Cave_EventScript_Man'][0]
    t._display_object(t._objects.index(obj))
    yield t, obj
    mp.clear_cache()


def _heads(t):
    return [c[0] for c in t._cmd_tuples]


def _answer(monkeypatch, value):
    """Stand in for the dialog; records what it was shown."""
    calls = []

    def fake(self, name, fields, title):
        calls.append((name, fields, title))
        return value(fields) if callable(value) else value
    monkeypatch.setattr(eet.EventEditorTab, '_run_template_param_dialog',
                        fake)
    return calls


# ── What gets asked ──────────────────────────────────────────────────────

def test_fields_come_only_from_described_prefixed_params(tab):
    _t, _obj = tab
    cmds = [tuple(c) for c in STORE['Hand Something Over']]
    fields = eet._template_param_fields(cmds)
    assert len(fields) == 1
    f = fields[0]
    assert (f['cmd_idx'], f['arg_idx']) == (0, 0)
    assert f['label'] == 'Thing'
    assert f['cmd_label'] == 'Hand Over'
    assert f['prefixes'] == ('ITEM_', 'PRIZE_')
    assert f['value'] == 'ITEM_POTION'       # the stored choice is the start
    assert f['required'] is True


def test_builtin_commands_and_plain_params_never_prompt(tab):
    _t, _obj = tab
    # setflag is a built-in with its own editor; handover's `count` has no
    # prefixes; handoverend has no parameters at all.
    assert eet._template_param_fields(
        [('setflag', 'FLAG_UNUSED_0x4A0'), ('handoverend',), ('end',)]) == []
    # `count` (no prefixes) contributes nothing even when a value is stored.
    fields = eet._template_param_fields([('handover', 'ITEM_POTION, 3')])
    assert [f['label'] for f in fields] == ['Thing']


# ── Insert ───────────────────────────────────────────────────────────────

def test_insert_asks_and_the_choice_lands(tab, monkeypatch):
    t, _obj = tab
    calls = _answer(monkeypatch, {0: 'PRIZE_TICKET'})
    t._cmd_list.setCurrentRow(1)                     # faceplayer

    t._insert_page_template('Hand Something Over')

    assert len(calls) == 1
    name, fields, title = calls[0]
    assert (name, title) == ('Hand Something Over', 'Insert Template')
    assert fields[0]['value'] == 'ITEM_POTION'
    assert t._cmd_tuples[2] == ('handover', 'PRIZE_TICKET')
    # Everything that was there survives, in order.
    assert _heads(t) == ['lock', 'faceplayer',
                         'handover', 'message', 'handoverend',
                         'release', 'end']


def test_insert_keeps_the_stored_value_when_ok_keeps_it(tab, monkeypatch):
    t, _obj = tab
    _answer(monkeypatch, lambda fields: {0: fields[0]['value']})
    t._cmd_list.setCurrentRow(1)

    t._insert_page_template('Hand Something Over')

    assert t._cmd_tuples[2] == ('handover', 'ITEM_POTION')


def test_cancel_inserts_nothing(tab, monkeypatch):
    t, _obj = tab
    _answer(monkeypatch, None)
    t._cmd_list.setCurrentRow(1)

    t._insert_page_template('Hand Something Over')

    assert _heads(t) == ['lock', 'faceplayer', 'release', 'end']


def test_a_template_with_no_such_fields_opens_no_dialog(tab, monkeypatch):
    t, _obj = tab

    def boom(self, *a, **k):
        raise AssertionError('dialog must not open for a plain template')
    monkeypatch.setattr(eet.EventEditorTab, '_run_template_param_dialog',
                        boom)
    t._cmd_list.setCurrentRow(0)

    t._insert_page_template('Plain')

    assert _heads(t) == ['lock', 'setflag', 'faceplayer', 'release', 'end']


def test_extra_args_beyond_the_prompted_one_survive(tab, monkeypatch):
    t, _obj = tab
    templates = t._load_page_templates()
    templates['Counted'] = {'commands': [('handover', 'ITEM_POTION, 3'),
                                         ('end',)], 'properties': {}}
    t._save_page_templates(templates)
    _answer(monkeypatch, {0: 'ITEM_NUGGET'})
    t._cmd_list.setCurrentRow(1)

    t._insert_page_template('Counted')

    assert t._cmd_tuples[2] == ('handover', 'ITEM_NUGGET, 3')


def test_the_real_dialog_builds_and_ok_returns_the_preset(tab, monkeypatch):
    """The actual dialog: a picker per field, preset to the stored value."""
    from PyQt6.QtWidgets import QDialog
    t, _obj = tab
    monkeypatch.setattr(
        QDialog, 'exec', lambda self: QDialog.DialogCode.Accepted)
    fields = eet._template_param_fields(
        [tuple(c) for c in STORE['Hand Something Over']])

    out = t._run_template_param_dialog(
        'Hand Something Over', fields, 'Insert Template')

    assert out == {0: 'ITEM_POTION'}


# ── Apply (New Script -> My Templates) ───────────────────────────────────

def test_apply_asks_too_and_cancel_keeps_the_script(tab, monkeypatch):
    t, obj = tab
    _answer(monkeypatch, None)

    t._apply_page_template(obj, 'Cave_EventScript_Man', 'Hand Something Over')

    heads = [c[0] for c in obj['_pages'][0]['commands']]
    assert heads == ['lock', 'faceplayer', 'release', 'end']


def test_apply_writes_the_choice_into_the_page(tab, monkeypatch):
    t, obj = tab
    _answer(monkeypatch, {0: 'ITEM_NUGGET'})

    t._apply_page_template(obj, 'Cave_EventScript_Man', 'Hand Something Over')

    cmds = obj['_pages'][0]['commands']
    assert cmds[0] == ('handover', 'ITEM_NUGGET')
