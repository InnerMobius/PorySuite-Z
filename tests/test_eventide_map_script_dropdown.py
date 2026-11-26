"""The event dropdown shows each map script ONCE — and only the table hides.

Regression guard for the 2026-11-25 report ("why are there 2 doing the same
thing? not very user friendly"): a map with an On Transition script listed
BOTH "[MapScript] Script Table (On Transition)" and "[MapScript] On
Transition: …", and the table's page even rendered the hook's body inline,
so the same script sat in the picker twice.

The Script Table row is plumbing — Add Map Script, the delete flow and the
save path all build on its object, and the combo's rows must stay 1:1 with
`_objects` — so the object stays; only its presentation is hidden (zero size
hint + disabled flag ON THE ITEM, so the hiding travels with it when rows
above shift), and only while everything it holds is represented by a hook
entry of its own. A table holding anything unrepresented (a row whose target
script is missing, an exotic command) stays visible so nothing on disk ever
becomes unreachable, and the row is never hidden while it is the current
selection.

The owner's acceptance bar, verbatim: "a map containing multiple different
map scripts still displays each one separately, and adding or deleting one
updates the dropdown correctly." Both are pinned below, through the real
Add Map Script and Delete Event flows.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'script': 'Woods_EventScript_Man'},
    ],
}

SCRIPTS_ONE = (
    'Woods_MapScripts::\n'
    '\tmap_script MAP_SCRIPT_ON_TRANSITION, Woods_OnTransition\n'
    '\t.byte 0\n'
    '\n'
    'Woods_OnTransition::\n'
    '\tsetflag FLAG_0x001\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man::\n'
    '\tend\n'
)

SCRIPTS_THREE = (
    'Woods_MapScripts::\n'
    '\tmap_script MAP_SCRIPT_ON_TRANSITION, Woods_OnTransition\n'
    '\tmap_script MAP_SCRIPT_ON_RESUME, Woods_OnResume\n'
    '\tmap_script MAP_SCRIPT_ON_LOAD, Woods_OnLoad\n'
    '\t.byte 0\n'
    '\n'
    'Woods_OnTransition::\n'
    '\tsetflag FLAG_0x001\n'
    '\tend\n'
    '\n'
    'Woods_OnResume::\n'
    '\tend\n'
    '\n'
    'Woods_OnLoad::\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man::\n'
    '\tend\n'
)

# The table names a target that exists nowhere — only the table row can
# show it, so the table must stay visible.
SCRIPTS_DANGLING = (
    'Woods_MapScripts::\n'
    '\tmap_script MAP_SCRIPT_ON_TRANSITION, Woods_OnTransition\n'
    '\tmap_script MAP_SCRIPT_ON_RESUME, Woods_MissingScript\n'
    '\t.byte 0\n'
    '\n'
    'Woods_OnTransition::\n'
    '\tsetflag FLAG_0x001\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man::\n'
    '\tend\n'
)

# What eventide.backend.map_script_types reads to offer moments (the Add
# flow needs it). Same shape as tests/test_map_script_creation.py uses.
HEADER = """\
#define MAP_SCRIPT_ON_LOAD                 1
#define MAP_SCRIPT_ON_FRAME_TABLE          2
#define MAP_SCRIPT_ON_TRANSITION           3
#define MAP_SCRIPT_ON_RESUME               5
"""
SCRIPT_C = """\
u8 *GetMapFrameScript(void) { return MapHeaderCheckScriptTable(MAP_SCRIPT_ON_FRAME_TABLE); }
"""


def _make_tab(qapp, tmp_path, scripts_text, monkeypatch=None):
    if monkeypatch is not None:
        for name in ('information', 'warning', 'critical'):
            monkeypatch.setattr(eet.QMessageBox, name,
                                staticmethod(lambda *a, **k: None),
                                raising=False)
        # Confirmations (Delete Event asks one) answer Yes, or the flow
        # under test silently aborts and the assertions test nothing.
        monkeypatch.setattr(
            eet.QMessageBox, 'question',
            staticmethod(
                lambda *a, **k: eet.QMessageBox.StandardButton.Yes),
            raising=False)

    class _StubMW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    inc = tmp_path / 'include' / 'constants'
    inc.mkdir(parents=True, exist_ok=True)
    (inc / 'map_scripts.h').write_text(HEADER, encoding='utf-8')
    (tmp_path / 'src').mkdir(exist_ok=True)
    (tmp_path / 'src' / 'script.c').write_text(SCRIPT_C, encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text(scripts_text, encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t


def _mapscript_rows(tab):
    rows = {}
    for i in range(tab.obj_combo.count()):
        txt = tab.obj_combo.itemText(i)
        if txt.startswith('[MapScript]'):
            item = tab.obj_combo.model().item(i)
            rows[txt] = {
                'idx': i,
                # Hidden state is ON THE ITEM: zero-height size hint plus
                # disabled flag. Positional view hiding would follow the
                # index, not the entry, when rows above shift.
                'hidden': item.sizeHint().height() == 0,
                'enabled': bool(item.flags() & Qt.ItemFlag.ItemIsEnabled),
            }
    return rows


def _add(tab, const):
    """Drive the real Add Map Script flow, stubbing only the chooser."""
    moments = {t.const: t for t in tab._map_script_moments()}
    chosen = moments[const]

    class _Dlg:
        def __init__(self, *a, **k):
            pass

        def exec(self):
            return eet.QDialog.DialogCode.Accepted

        def chosen(self):
            return chosen

        def condition(self):
            return ('', 0)

    old = eet._AddMapScriptDialog
    eet._AddMapScriptDialog = _Dlg
    try:
        tab._on_add_map_script()
    finally:
        eet._AddMapScriptDialog = old


def _select(tab, label):
    for i, o in enumerate(tab._objects):
        if o.get('script') == label:
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            return i
    raise AssertionError(f'{label} not in dropdown objects')


# ── one hook: listed once ────────────────────────────────────────────────

def test_each_map_script_is_listed_once(qapp, tmp_path):
    """The hook has a row; the table's row is hidden and unselectable."""
    tab = _make_tab(qapp, tmp_path, SCRIPTS_ONE)
    rows = _mapscript_rows(tab)
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    hook = next(v for k, v in rows.items() if 'Script Table' not in k)
    assert table['hidden'] and not table['enabled']
    assert not hook['hidden'] and hook['enabled']


def test_the_table_object_and_mapping_survive(qapp, tmp_path):
    """Hiding is presentation only: _objects still holds the table at the
    combo's index, and selecting the hook's row reaches the hook."""
    tab = _make_tab(qapp, tmp_path, SCRIPTS_ONE)
    rows = _mapscript_rows(tab)
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    hook = next(v for k, v in rows.items() if 'Script Table' not in k)
    assert tab._objects[table['idx']].get('script') == 'Woods_MapScripts'
    tab._display_object(hook['idx'])
    assert tab._objects[hook['idx']].get('script') == 'Woods_OnTransition'


# ── several hooks: each listed separately (owner's first condition) ──────

def test_multiple_map_scripts_each_get_their_own_visible_row(qapp, tmp_path):
    tab = _make_tab(qapp, tmp_path, SCRIPTS_THREE)
    rows = _mapscript_rows(tab)
    hooks = {k: v for k, v in rows.items() if 'Script Table' not in k}
    assert len(hooks) == 3, f'expected 3 hook rows, got: {sorted(rows)}'
    assert all(not v['hidden'] and v['enabled'] for v in hooks.values())
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    assert table['hidden'] and not table['enabled']


# ── the safety valves ────────────────────────────────────────────────────

def test_a_dangling_table_row_keeps_the_table_visible(qapp, tmp_path):
    """A row pointing at a missing script is only reachable via the table —
    hiding it would make that row uneditable from the editor."""
    tab = _make_tab(qapp, tmp_path, SCRIPTS_DANGLING)
    rows = _mapscript_rows(tab)
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    assert not table['hidden'] and table['enabled']


def test_the_current_selection_is_never_hidden(qapp, tmp_path):
    """The view the user is looking at must not vanish under them."""
    tab = _make_tab(qapp, tmp_path, SCRIPTS_ONE)
    rows = _mapscript_rows(tab)
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    tab.obj_combo.setCurrentIndex(table['idx'])
    tab._display_object(table['idx'])
    tbl_obj = tab._objects[table['idx']]
    tab._refresh_map_script_table_caption(tbl_obj)
    assert not _mapscript_rows(tab)[
        '[MapScript] Script Table (On Transition)']['hidden']


# ── adding and deleting update the dropdown (owner's second condition) ───

def test_adding_a_map_script_adds_a_visible_row(qapp, tmp_path, monkeypatch):
    tab = _make_tab(qapp, tmp_path, SCRIPTS_ONE, monkeypatch)
    before = {k for k in _mapscript_rows(tab) if 'Script Table' not in k}
    _add(tab, 'MAP_SCRIPT_ON_RESUME')
    after = _mapscript_rows(tab)
    # Compare hook rows only: the table's caption legitimately changes
    # ("(On Transition)" -> "(On Transition, On Resume)").
    new = [k for k in after
           if 'Script Table' not in k and k not in before]
    assert new == ['[MapScript] On Resume: OnResume'], new
    assert not after[new[0]]['hidden'] and after[new[0]]['enabled']
    table = next(v for k, v in after.items() if 'Script Table' in k)
    assert table['hidden'], 'table must stay hidden — the new hook has a row'


def test_deleting_a_map_script_removes_its_row(qapp, tmp_path, monkeypatch):
    tab = _make_tab(qapp, tmp_path, SCRIPTS_THREE, monkeypatch)
    _select(tab, 'Woods_OnResume')
    tab._on_delete_event()
    rows = _mapscript_rows(tab)
    assert not any('OnResume' in k for k in rows), sorted(rows)
    hooks = {k: v for k, v in rows.items() if 'Script Table' not in k}
    assert len(hooks) == 2
    assert all(not v['hidden'] and v['enabled'] for v in hooks.values())


def test_hiding_follows_the_item_when_rows_above_shift(qapp, tmp_path,
                                                       monkeypatch):
    """THE index-shift case: deleting an event listed ABOVE the map scripts
    moves every later row up one. Positional hiding would now hide a hook;
    item-attached hiding stays on the table."""
    tab = _make_tab(qapp, tmp_path, SCRIPTS_ONE, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_delete_event()
    rows = _mapscript_rows(tab)
    table = next(v for k, v in rows.items() if 'Script Table' in k)
    hook = next(v for k, v in rows.items() if 'Script Table' not in k)
    assert table['hidden'] and not table['enabled']
    assert not hook['hidden'] and hook['enabled']
    # And the popup's view agrees row-for-row with the item state: no row
    # is view-hidden at a stale index.
    view = tab.obj_combo.view()
    for i in range(tab.obj_combo.count()):
        assert not view.isRowHidden(i)
