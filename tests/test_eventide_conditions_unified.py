"""The unified Conditions interface: every page type answers "when does
this page run?" in the same place, with the same sentence shape.

Before this, a walking trigger showed an "Active when" header, an
After-this-page selector and a SECOND copy of its activation variable
down in Event Properties ("Fires while"), while an NPC showed only bare
Flag/Variable rows with no sentence at all. Now:

- every page (NPC, sign, trigger) gets a bold "Active when" header at the
  top of the Conditions box, built from what actually gates it;
- a trigger's gate is edited in ONE place — the Fires-while row directly
  under the header it edits — and a footnote explains how the gate
  differs from the extra Flag/Variable conditions below it;
- progression ("After this page") moved OUT of Conditions into its own
  box, because what happens after a page runs is not a condition;
- NPCs never grow trigger machinery: no gate row, no progression box, no
  automatic story-variable writes.

All tests drive the real widgets on disposable map copies.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


# Tabs left alive at interpreter shutdown are collected in arbitrary
# order against a dying QApplication — with eight of them this module
# segfaulted AFTER all tests passed. Reap each test's tab deliberately.
_LIVE_TABS: list = []


@pytest.fixture(autouse=True)
def _reap_tabs(qapp):
    yield
    while _LIVE_TABS:
        _LIVE_TABS.pop().deleteLater()
    qapp.processEvents()


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'script': 'Woods_EventScript_Man', 'flag': '0'},
    ],
    'bg_events': [
        {'type': 'sign', 'x': 3, 'y': 3, 'elevation': 0,
         'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
         'script': 'Woods_EventScript_Sign'},
    ],
}

SCRIPTS = (
    'Woods_EventScript_Man::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Sign::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None, scripts=SCRIPTS):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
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
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(
        json.dumps(map_data or MAP, indent=2) + '\n', encoding='utf-8',
        newline='\n')
    (d / 'scripts.inc').write_text(scripts, encoding='utf-8', newline='\n')
    (d / 'text.inc').write_text(
        'Woods_Text_Hello::\n\t.string "Hi!$"\n', encoding='utf-8',
        newline='\n')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    mw = _StubMW()
    mw.project_dir = str(tmp_path)
    t = eet.EventEditorTab(mw)
    _LIVE_TABS.append(t)
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select(tab, script):
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == script)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab._objects[i]


def _is_inside(widget, ancestor) -> bool:
    p = widget.parent()
    while p is not None:
        if p is ancestor:
            return True
        p = p.parent()
    return False


# ── the four displays the redesign is judged on ──────────────────────────

def test_npc_with_no_conditions_reads_default_page(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    assert not tab._stage_box.isHidden()
    # Never "Always active" — the unconditioned page is the FALLBACK and
    # loses to any condition page, so it is named for what it is.
    assert tab._stage_lbl.text().startswith('Default page')
    assert 'only page' in tab._stage_lbl.text()
    assert 'talks to this NPC' in tab._cond_note_lbl.text()
    assert 'tab order' in tab._stage_box.toolTip()
    # No trigger machinery leaks onto an NPC.
    assert tab._after_box.isHidden()
    assert tab.trigger_row.isHidden()
    assert tab.trigger_warn_lbl.isHidden()


def test_npc_that_speaks_differently_by_variable(qapp, tmp_path,
                                                 monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    assert len(obj['_pages']) == 2
    assert tab.page_tabs.currentIndex() == 1

    # Give page 2 its condition through the real widgets.
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(1)

    # The header reads the condition back, immediately — same sentence
    # shape as a trigger page, same spot on screen.
    head = tab._stage_lbl.text()
    assert head.startswith('Active when:')
    # Friendly names, same vocabulary as the dropdowns and the banner.
    assert '0x4050' in head and 'is exactly 1' in head
    assert 'page 2 of 2' in head
    assert 'talks to this NPC' in tab._cond_note_lbl.text()
    assert 'checked in tab order' in tab._cond_note_lbl.text()

    # Page 1 is the fallback, and says so with the honest name.
    tab.page_tabs.setCurrentIndex(0)
    head = tab._stage_lbl.text()
    assert head.startswith('Default page')
    assert 'runs when no other page matches' in head
    assert 'page 1 of 2' in head
    assert 'checked first' in tab._cond_note_lbl.text()

    # Progression stays trigger-only on both pages.
    assert tab._after_box.isHidden()
    assert tab.trigger_row.isHidden()


def test_two_stage_trigger_header_and_single_gate_location(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    tab._add_list_item(('setflag', 'FLAG_0x101'), -1)
    tab._mark_dirty()
    tab._on_add_page()

    assert 'VAR_0x4055 = 1' in tab._stage_lbl.text()
    assert 'stage 2 of 2' in tab._stage_lbl.text()
    # The gate is edited in exactly one place: the Fires-while row inside
    # the Conditions box, right under the sentence it edits. Event
    # Properties no longer carries a second copy.
    assert not tab.trigger_row.isHidden()
    assert _is_inside(tab.trigger_row, tab._conditions_box)
    assert _is_inside(tab.trigger_warn_lbl, tab._conditions_box)
    # Progression is its own box, OUTSIDE Conditions.
    assert not tab._after_box.isHidden()
    assert tab._after_box.title() == 'After this page'
    assert not _is_inside(tab._after_box, tab._conditions_box)
    assert _is_inside(tab._after_combo, tab._after_box)
    # The selector offers the full progression menu for this new, still
    # empty stage (it has no counter write yet, so "another event
    # decides" is the honest reading of it).
    kinds = {tab._after_combo.itemData(j)[0]
             for j in range(tab._after_combo.count())}
    assert {'advance', 'repeat', 'retire', 'elsewhere'} <= kinds
    cur = tab._after_combo.itemData(tab._after_combo.currentIndex())
    assert cur[0] == 'elsewhere'


def test_trigger_with_an_extra_flag_condition(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    # The footnote explains the two kinds of requirement BEFORE the user
    # adds one, because the distinction is exactly what was confusing:
    # the gate is the engine's own switch, the rows are script checks.
    note = tab._cond_note_lbl.text()
    assert 'engine checks this before the script runs' in note
    assert 'Flag and Variable below' in note

    # Add the extra condition through the real widgets; the gate header
    # must NOT change — the flag is on top of the gate, not instead of it.
    head_before = tab._stage_lbl.text()
    tab._cond_flag_check.setChecked(True)
    tab._cond_flag_picker.setEditText('FLAG_0x0F0')
    assert tab._stage_lbl.text() == head_before
    assert 'VAR_0x4055 = 0' in tab._stage_lbl.text()
    obj = tab._objects[tab._current_obj_idx]
    conds = tab._page_conditions(obj['_pages'][0])
    assert conds and conds[0][0] == 'goto_if_set'
    assert conds[0][1] == 'FLAG_0x0F0'


# ── unification details ──────────────────────────────────────────────────

def test_sign_header_uses_interact_wording(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Sign')
    assert not tab._stage_box.isHidden()
    assert tab._stage_lbl.text().startswith('Default page')
    assert 'interacts with this event' in tab._cond_note_lbl.text()
    assert tab.trigger_row.isHidden()
    assert tab._after_box.isHidden()


def test_raw_trigger_keeps_a_live_gate_without_condition_rows(
        qapp, tmp_path, monkeypatch):
    # The inline guard chain re-renders restructured, so this trigger
    # loads as a Raw Page — its script is untouchable, but its gate is
    # map.json data and must stay editable, in the same spot as always.
    raw = (
        'Woods_EventScript_Pad::\n'
        '\tgoto_if_set FLAG_0x001, Woods_EventScript_Pad_Done\n'
        '\tgoto_if_set FLAG_0x002, Woods_EventScript_Pad_Done\n'
        '@ hand-written comment that must survive\n'
        '\tsetflag  FLAG_0x003\n'
        '\treleaseall\n'
        '\tend\n'
        '\n'
        'Woods_EventScript_Pad_Done::\n'
        '\treleaseall\n'
        '\tend\n'
    )
    map_data = {
        'name': 'Woods',
        'coord_events': [
            {'type': 'trigger', 'x': 7, 'y': 7, 'elevation': 3,
             'var': 'VAR_0x4091', 'var_value': '0',
             'script': 'Woods_EventScript_Pad'},
        ],
    }
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       map_data=map_data, scripts=raw)
    obj = _select(tab, 'Woods_EventScript_Pad')
    assert obj.get('_raw_mode'), 'fixture must load as a Raw Page'
    assert not tab._conditions_box.isHidden()
    assert not tab._stage_box.isHidden()
    assert 'VAR_0x4091 = 0' in tab._stage_lbl.text()
    assert not tab.trigger_row.isHidden()
    # The parsed-page machinery is honestly absent: no condition rows to
    # edit a script the editor does not rebuild, no progression selector.
    assert tab._cond_rows_box.isHidden()
    assert tab._after_box.isHidden()


def test_condition_edits_never_write_story_variables(qapp, tmp_path,
                                                     monkeypatch):
    """Setting a variable CONDITION on an NPC page must only ever read
    that variable in the saved script — never set it."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(1)
    tab._add_list_item(('msgbox', 'Woods_Text_Hello, MSGBOX_DEFAULT'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'goto_if_eq VAR_0x4050, 1' in text
    assert 'setvar VAR_0x4050' not in text, (
        'an NPC page condition is a check, never an automatic advance')


def test_looking_at_the_new_headers_changes_no_bytes(qapp, tmp_path,
                                                     monkeypatch):
    """Browsing every event and page under the unified interface, then
    saving, reproduces both files byte for byte."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before_s = (d / 'scripts.inc').read_bytes()
    before_m = (d / 'map.json').read_bytes()
    for i in range(tab.obj_combo.count()):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
        for p in range(tab.page_tabs.count()):
            tab.page_tabs.setCurrentIndex(p)
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before_s
    assert (d / 'map.json').read_bytes() == before_m


# ── NPC page priority: the saved script's behavior, not the labels ──────
#
# The tab order puts the unconditional page FIRST, but the saved script
# puts the condition checks first: the entry is
#     preamble → one goto_if_* per condition page (tab order) → default
#     body
# so the engine tries every condition page before the "always active"
# page ever runs. These tests execute the ACTUAL saved script with a
# tiny engine-faithful interpreter to pin that down — a priority bug
# here would show pages that can never run.

def _run_saved_npc(d, entry, variables=None, flags=None,
                   max_steps=500) -> list[str]:
    """Walk a saved scripts.inc from *entry* like the engine does:
    evaluate goto_if_* against the given state, follow goto, collect the
    msgbox text labels reached, stop at end/return."""
    import re
    from eventide.backend.eventide_utils import split_label_blocks
    variables = dict(variables or {})
    flags = set(flags or ())
    blocks = split_label_blocks(
        (d / 'scripts.inc').read_text(encoding='utf-8'))
    bodies = {}
    for label, text in blocks.items():
        lines = []
        for ln in text.splitlines():
            ln = ln.strip()
            if ln and not ln.startswith('@') and not ln.endswith('::'):
                lines.append(ln)
        bodies[label] = lines

    def _val(tok):
        tok = tok.strip()
        try:
            return int(tok, 0)
        except ValueError:
            return variables.get(tok, 0)

    seen: list[str] = []
    pc_label, pc = entry, 0
    for _ in range(max_steps):
        lines = bodies.get(pc_label, [])
        if pc >= len(lines):
            return seen
        line = lines[pc]
        pc += 1
        m = re.match(r'goto_if_(\w+)\s+(.*)', line)
        if m:
            op, rest = m.group(1), [a.strip()
                                    for a in m.group(2).split(',')]
            if op in ('set', 'unset'):
                flag, target = rest
                hit = (flag in flags) == (op == 'set')
            else:
                var, value, target = rest
                a, b = variables.get(var, 0), _val(value)
                hit = {'eq': a == b, 'ne': a != b, 'lt': a < b,
                       'ge': a >= b, 'le': a <= b, 'gt': a > b}[op]
            if hit:
                pc_label, pc = target, 0
            continue
        if line.startswith('goto '):
            pc_label, pc = line.split(None, 1)[1].strip(), 0
            continue
        if line.startswith('msgbox'):
            seen.append(line.split(None, 1)[1].split(',')[0].strip())
            continue
        if line in ('end', 'return'):
            return seen
    raise AssertionError('script did not terminate')


def test_unconditional_page_one_never_shadows_page_two(qapp, tmp_path,
                                                       monkeypatch):
    """The brief case: Page 1 always active, Page 2 when a variable is 1.
    Page 2 must win at 1; Page 1 runs at 0 and 2."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(1)
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._mark_dirty()
    tab._on_save()

    entry = 'Woods_EventScript_Man'
    for var_value, expect in [(0, 'Woods_Text_Hello'),
                              (1, 'Woods_Text_Busy'),
                              (2, 'Woods_Text_Hello')]:
        seen = _run_saved_npc(d, entry,
                              variables={'VAR_0x4050': var_value})
        assert seen == [expect], (
            f'VAR=={var_value}: ran {seen}, expected [{expect}] — the '
            f'unconditional page must be the FALLBACK, not a shadow')


def test_condition_pages_check_in_tab_order_first_match_wins(
        qapp, tmp_path, monkeypatch):
    """Two overlapping condition pages: tab order is check order, so the
    earlier tab wins where both match — exactly what the header's note
    ("the first page whose conditions match runs") promises."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    # Page 2: VAR >= 1 ("is at least").
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_op.setCurrentIndex(3)   # is at least
    tab._cond_var_val.setValue(1)
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    # Page 3: VAR == 2 — never reachable when page 2 also matches? No:
    # page 2 requires >= 1, so page 3 (== 2) is fully shadowed. That IS
    # the engine's rule, and the saved script must show it plainly.
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(2)
    tab._add_list_item(('msgbox', 'Woods_Text_Later, MSGBOX_DEFAULT'), -1)
    tab._mark_dirty()
    tab._on_save()

    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    entry_block = text.split('Woods_EventScript_Man::', 1)[1]
    assert (entry_block.index('goto_if_ge VAR_0x4050, 1')
            < entry_block.index('goto_if_eq VAR_0x4050, 2')), (
        'checks must be emitted in tab order')

    entry = 'Woods_EventScript_Man'
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 0}) == \
        ['Woods_Text_Hello']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 1}) == \
        ['Woods_Text_Busy']
    # Both pages match at 2 — the earlier tab (page 2) wins.
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 2}) == \
        ['Woods_Text_Busy']


# ── honest fallback naming, check-order tooltips, dead-page warnings ────

def test_cond_implies_is_sound(qapp):
    """Pure implication units: only provable coverage counts."""
    from eventide.backend.eventide_utils import (cond_implies,
                                                 page_shadowed_by)
    ge1 = ('goto_if_ge', 'VAR_A', '1')
    eq2 = ('goto_if_eq', 'VAR_A', '2')
    eq1 = ('goto_if_eq', 'VAR_A', '1')
    ne0 = ('goto_if_ne', 'VAR_A', '0')
    flag = ('goto_if_set', 'FLAG_X')
    assert cond_implies(ge1, eq2), 'exactly 2 guarantees at least 1'
    assert not cond_implies(eq2, ge1), 'at least 1 does NOT pin 2'
    assert cond_implies(ne0, eq2), 'exactly 2 guarantees not-0'
    assert not cond_implies(eq1, eq2)
    assert cond_implies(flag, flag), 'identical conditions'
    assert not cond_implies(flag, eq2), 'flags vs variables: unknown'
    other = ('goto_if_eq', 'VAR_B', '2')
    assert not cond_implies(ge1, other), 'different variables: unknown'
    # Page-level: every earlier condition must be covered.
    assert page_shadowed_by([ge1], [eq2])
    assert not page_shadowed_by([ge1, flag], [eq2])
    assert page_shadowed_by([ge1, flag], [eq2, flag])
    assert not page_shadowed_by([], [eq2]), 'a default page never shadows'


def test_warns_when_an_earlier_page_shadows_a_later_one(qapp, tmp_path,
                                                        monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    # Page 2: at least 1 — broad.
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_op.setCurrentIndex(3)   # is at least
    tab._cond_var_val.setValue(1)
    assert tab._page_shadow_lbl.isHidden(), 'the broad page itself is fine'
    # Page 3: exactly 2 — provably covered by page 2.
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(2)
    warn = tab._page_shadow_lbl.text()
    assert not tab._page_shadow_lbl.isHidden()
    assert 'can never run' in warn and 'page 2' in warn
    assert 'earlier tab' in warn, 'the warning says what to DO about it'
    # The warning follows the page, not the event.
    tab.page_tabs.setCurrentIndex(1)
    assert tab._page_shadow_lbl.isHidden()
    tab.page_tabs.setCurrentIndex(0)
    assert tab._page_shadow_lbl.isHidden(), 'the default page never warns'


def test_no_warning_when_overlap_is_not_provable(qapp, tmp_path,
                                                 monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    # Page 2: exactly 1. Page 3: exactly 2 — disjoint, both reachable.
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(1)
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(2)
    assert tab._page_shadow_lbl.isHidden()
    # A flag page after a variable page: no relation is provable either.
    tab._on_add_page()
    tab._cond_flag_check.setChecked(True)
    tab._cond_flag_picker.setEditText('FLAG_0x0F0')
    assert tab._page_shadow_lbl.isHidden()


def test_trigger_tooltip_is_not_the_npc_tooltip(qapp, tmp_path,
                                                monkeypatch):
    """Switching NPC → trigger must not leave the NPC's page-order
    tooltip (or a stale shadow warning) on the trigger's header."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    assert 'tab order' in tab._stage_box.toolTip()
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    tip = tab._stage_box.toolTip()
    assert 'counter' in tip and 'tab order' not in tip
    assert tab._page_shadow_lbl.isHidden()


# ── drag-to-reorder: tab order IS check order, so it must be settable ───
#
# The shadow warning says "move this page to an earlier tab"; these tests
# pin that dragging a tab (tabBar().moveTab is the same code path the
# mouse drag drives) really changes check priority, survives
# save/reopen, and never mixes pages up. Triggers and Raw Pages stay
# fixed, and the default page is pinned to the first slot: a move that
# would displace it is undone before the page data is touched.

def _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch):
    """Page 2: VAR >= 1 (broad). Page 3: VAR == 2 (shadowed by page 2)."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_op.setCurrentIndex(3)   # is at least
    tab._cond_var_val.setValue(1)
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(2)
    tab._add_list_item(('msgbox', 'Woods_Text_Later, MSGBOX_DEFAULT'), -1)
    return tab, d


def test_dragging_a_tab_changes_check_priority(qapp, tmp_path,
                                               monkeypatch):
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    assert not tab._page_shadow_lbl.isHidden(), 'page 3 starts shadowed'
    # Follow the warning's own advice: drag page 3 one tab earlier.
    tab.page_tabs.tabBar().moveTab(2, 1)
    obj = tab._objects[tab._current_obj_idx]
    conds = [tab._page_conditions(p) for p in obj['_pages']]
    assert conds[1] and conds[1][0][0] == 'goto_if_eq', 'the == 2 page moved up'
    assert conds[2] and conds[2][0][0] == 'goto_if_ge'
    # The current page followed its tab, the display shows ITS commands,
    # and the warning is gone — "exactly 2" is now checked first.
    assert tab._current_page_idx == tab.page_tabs.currentIndex() == 1
    assert ('msgbox', 'Woods_Text_Later, MSGBOX_DEFAULT') in tab._cmd_tuples
    assert tab._page_shadow_lbl.isHidden()

    tab._on_save()
    entry = 'Woods_EventScript_Man'
    # The saved script now checks == 2 first: both pages reachable.
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 2}) == \
        ['Woods_Text_Later']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 1}) == \
        ['Woods_Text_Busy']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 0}) == \
        ['Woods_Text_Hello']


def test_the_dragged_order_survives_reopening(qapp, tmp_path,
                                              monkeypatch):
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    tab.page_tabs.tabBar().moveTab(2, 1)
    tab._on_save()
    tab._load_map(d)
    obj = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Man')
    conds = [tab._page_conditions(p) for p in obj['_pages']]
    assert [c[0][0] if c else None for c in conds] == \
        [None, 'goto_if_eq', 'goto_if_ge'], 'tab order == check order, kept'
    # Each page kept its own dialogue.
    cmds = [p.get('commands') or [] for p in obj['_pages']]
    assert any('Woods_Text_Later' in str(c) for c in cmds[1])
    assert any('Woods_Text_Busy' in str(c) for c in cmds[2])
    assert any('Woods_Text_Hello' in str(c) for c in cmds[0])


def test_drag_there_and_back_saves_identical_bytes(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    tab._on_save()
    before_s = (d / 'scripts.inc').read_bytes()
    before_m = (d / 'map.json').read_bytes()
    tab.page_tabs.tabBar().moveTab(2, 1)
    tab.page_tabs.tabBar().moveTab(1, 2)
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before_s
    assert (d / 'map.json').read_bytes() == before_m


def test_the_default_tab_cannot_be_dragged_away(qapp, tmp_path,
                                                monkeypatch):
    """The default page is pinned to the first slot: dragging its tab is
    undone on the spot, the page data never changes, and saving
    afterwards writes the same bytes."""
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    tab._on_save()
    before_s = (d / 'scripts.inc').read_bytes()
    before_m = (d / 'map.json').read_bytes()
    obj = tab._objects[tab._current_obj_idx]
    order_before = [tab._page_conditions(p) for p in obj['_pages']]
    tab.page_tabs.setCurrentIndex(0)
    tab.page_tabs.tabBar().moveTab(0, 2)
    assert [tab._page_conditions(p) for p in obj['_pages']] == order_before
    bar = tab.page_tabs.tabBar()
    assert [bar.tabText(i) for i in range(3)] == ['1 (default)', '2', '3']
    assert tab.page_tabs.currentIndex() == 0 == tab._current_page_idx
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before_s
    assert (d / 'map.json').read_bytes() == before_m


def test_a_condition_page_cannot_displace_the_default(qapp, tmp_path,
                                                      monkeypatch):
    """Dropping a condition tab into slot 0 is undone; dragged to the
    far left it settles in slot 1 — first CHECKED, still after the
    pinned default. The second half emulates a real mouse drag, which
    crosses one slot at a time."""
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    obj = tab._objects[tab._current_obj_idx]
    order_before = [tab._page_conditions(p) for p in obj['_pages']]
    # One programmatic jump straight into slot 0: fully undone.
    tab.page_tabs.tabBar().moveTab(2, 0)
    assert [tab._page_conditions(p) for p in obj['_pages']] == order_before
    assert not tab._page_conditions(obj['_pages'][0]), 'default kept slot 0'
    # A drag of the == 2 page to the far left: (2,1) lands, (1,0) is
    # undone — the page settles at slot 1 with the default untouched.
    tab.page_tabs.setCurrentIndex(2)
    tab.page_tabs.tabBar().moveTab(2, 1)
    tab.page_tabs.tabBar().moveTab(1, 0)
    conds = [tab._page_conditions(p) for p in obj['_pages']]
    assert [c[0][0] if c else None for c in conds] == \
        [None, 'goto_if_eq', 'goto_if_ge']
    assert tab._current_page_idx == tab.page_tabs.currentIndex() == 1
    assert ('msgbox', 'Woods_Text_Later, MSGBOX_DEFAULT') in tab._cmd_tuples
    tab._on_save()
    # Saved behavior: == 2 checked first, default still the fallback.
    entry = 'Woods_EventScript_Man'
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 2}) == \
        ['Woods_Text_Later']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 1}) == \
        ['Woods_Text_Busy']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 0}) == \
        ['Woods_Text_Hello']


def test_the_default_tab_is_visually_marked(qapp, tmp_path, monkeypatch):
    """The pinned default wears its role on the tab itself; condition
    tabs stay plain numbers, and a trigger's stage tabs are untouched."""
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    bar = tab.page_tabs.tabBar()
    assert [bar.tabText(i) for i in range(3)] == ['1 (default)', '2', '3']
    assert 'Pinned' in tab.page_tabs.tabToolTip(0)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    assert tab.page_tabs.tabBar().tabText(0) == '1', (
        'trigger stages are not "default" pages')


def test_pressing_the_default_tab_stops_the_drag_before_it_starts(
        qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    bar = tab.page_tabs.tabBar()
    assert bar.isMovable()
    QTest.mousePress(bar, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     bar.tabRect(0).center())
    assert not bar.isMovable(), 'dragging is off while the default is held'
    QTest.mouseRelease(bar, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier,
                       bar.tabRect(0).center())
    assert bar.isMovable(), 'and back on at release'
    # Pressing a condition tab leaves dragging on.
    QTest.mousePress(bar, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier,
                     bar.tabRect(1).center())
    assert bar.isMovable()
    QTest.mouseRelease(bar, Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier,
                       bar.tabRect(1).center())


def test_a_bare_hex_variable_saves_as_its_constant(qapp, tmp_path,
                                                   monkeypatch):
    """Typing '402C' into the Variable box must save ``VAR_0x402C``, not
    the raw text — ``goto_if_eq 402C, 1, ...`` broke the GAME build
    ("junk at end of line, first unrecognized character is `C'")."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('402C')
    tab._cond_var_val.setValue(1)
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'VAR_0x402C' in text
    import re
    assert not re.search(r'goto_if_\w+ 402C\b', text), (
        'the raw typed text must never reach the script')
    # And the page still behaves: the simulated engine reaches it.
    entry = 'Woods_EventScript_Man'
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 1}) == \
        ['Woods_Text_Busy']
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 0}) == \
        ['Woods_Text_Hello']


def test_pinning_follows_the_default_not_the_slot(qapp, tmp_path,
                                                  monkeypatch):
    """Give page 1 a condition and the first slot no longer holds the
    default — the pin disengages, the '(default)' label goes with it,
    and slot 0 can move again."""
    tab, d = _npc_with_two_condition_pages(qapp, tmp_path, monkeypatch)
    tab.page_tabs.setCurrentIndex(0)
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4051')
    tab._cond_var_val.setValue(1)
    assert not tab._default_tab_pinned()
    assert tab.page_tabs.tabBar().tabText(0) == '1'
    obj = tab._objects[tab._current_obj_idx]
    first = tab._page_conditions(obj['_pages'][0])
    assert first, 'page 1 is a condition page now'
    tab.page_tabs.tabBar().moveTab(0, 1)
    assert tab._page_conditions(obj['_pages'][1]) == first


def test_trigger_and_raw_tabs_are_not_movable(qapp, tmp_path,
                                              monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    assert tab.page_tabs.tabBar().isMovable(), 'NPC pages drag'
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    assert not tab.page_tabs.tabBar().isMovable(), (
        'stage order belongs to the counter values')


# ── a New Page saved before its condition is set must NOT vanish ────────
#
# The page body is written to scripts.inc under its {entry}_N label, but
# with no condition nothing references it — and the loader used to drop
# it, silently losing whatever the user typed on it. The loader now
# re-adopts the editor's own unreferenced numbered labels as pages, and
# the Conditions header says plainly that the page needs a condition
# before it can run.

def test_a_new_page_without_a_condition_survives_reopening(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._on_save()
    first_save = (d / 'scripts.inc').read_bytes()
    tab._load_map(d)
    obj = _select(tab, 'Woods_EventScript_Man')
    pages = obj['_pages']
    assert len(pages) == 2, 'the unconditioned page came back'
    assert any('Woods_Text_Busy' in str(c)
               for c in pages[1].get('commands') or [])
    # The editor says what this page is: not a second "default", a page
    # waiting for its condition — and warns it cannot run yet.
    tab.page_tabs.setCurrentIndex(1)
    assert tab._stage_lbl.text().startswith('No conditions yet')
    assert 'can never run' in tab._page_shadow_lbl.text()
    assert not tab._page_shadow_lbl.isHidden()
    assert 'No conditions yet' in tab.page_tabs.tabToolTip(1)
    # The real default keeps its pinned slot and its name.
    assert tab.page_tabs.tabBar().tabText(0) == '1 (default)'
    # Saving again is byte-stable: adoption invents nothing.
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == first_save


def test_an_adopted_page_runs_once_it_gets_its_condition(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._on_save()
    tab._load_map(d)
    _select(tab, 'Woods_EventScript_Man')
    tab.page_tabs.setCurrentIndex(1)
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('VAR_0x4050')
    tab._cond_var_val.setValue(1)
    assert tab._page_shadow_lbl.isHidden(), 'warning clears with the condition'
    tab._on_save()
    entry = 'Woods_EventScript_Man'
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 1}) == \
        ['Woods_Text_Busy']
    assert _run_saved_npc(d, entry, variables={'VAR_0x4050': 0}) == \
        ['Woods_Text_Hello']


def test_deleting_an_adopted_page_removes_its_block(qapp, tmp_path,
                                                    monkeypatch):
    """Delete Page on an adopted page must strip its block from
    scripts.inc on save. Before, the block stayed as an unreferenced
    orphan — and, being shaped like a page label, was re-ADOPTED on the
    next reload, which made the page undeletable."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    before = (d / 'scripts.inc').read_text(encoding='utf-8')
    tab._on_add_page()
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab._on_save()
    assert 'Woods_EventScript_Man_2' in (d / 'scripts.inc').read_text(
        encoding='utf-8')
    tab._load_map(d)
    _select(tab, 'Woods_EventScript_Man')
    assert len(tab._objects[tab._current_obj_idx]['_pages']) == 2
    tab.page_tabs.setCurrentIndex(1)
    tab._on_del_page()
    tab._on_save()
    after = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Man_2' not in after, (
        'deleting the page must remove its block, not leave trash')
    # Content is back to the original (the block stripper may leave a
    # trailing blank line — whitespace, not trash).
    assert after.rstrip('\n') == before.rstrip('\n')
    # And the deletion STICKS: reloading must not resurrect the page.
    tab._load_map(d)
    obj = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Man')
    assert len(obj.get('_pages') or []) == 1


def test_conditioning_the_default_page_never_corrupts_the_entry(
        qapp, tmp_path, monkeypatch):
    """THE user-reported data-eater: tick Variable while tab 1 (the
    default) is selected, with another condition-less page present.
    The ex-default kept the ENTRY label while the other page was
    promoted to default under the same name — the save then wrote
    `goto_if_eq VAR, 0, <entry>` (an in-game self-loop) and the
    promoted page's body REPLACED the original default dialogue."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._add_list_item(('msgbox', 'Woods_Text_Busy, MSGBOX_DEFAULT'), -1)
    tab.page_tabs.setCurrentIndex(0)          # back on the default tab
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('402C')
    tab._cond_var_val.setValue(0)
    tab._on_save()
    saved = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'goto_if_eq VAR_0x402C, 0, Woods_EventScript_Man\n' not in \
        saved, 'a selector must never jump to the entry itself'
    entry = 'Woods_EventScript_Man'
    # The user's intent runs: ==0 plays the ORIGINAL default dialogue;
    # anything else falls through to the promoted page.
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 0}) == \
        ['Woods_Text_Hello']
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 1}) == \
        ['Woods_Text_Busy']
    # Reload: unique labels, the condition intact.
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('script') == entry)
    labels = [p.get('_label') for p in obj['_pages']]
    assert len(set(labels)) == len(labels), labels
    assert [('goto_if_eq', 'VAR_0x402C', '0')] in \
        [tab._page_conditions(p) for p in obj['_pages']]


def test_conditioning_the_only_page_is_safe(qapp, tmp_path, monkeypatch):
    """Same collision without any second page: conditioning an event's
    ONLY page synthesized a new empty default under the entry label the
    conditioned page still held."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('402C')
    tab._cond_var_val.setValue(0)
    tab._on_save()
    saved = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'goto_if_eq VAR_0x402C, 0, Woods_EventScript_Man\n' not in saved
    entry = 'Woods_EventScript_Man'
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 0}) == \
        ['Woods_Text_Hello']
    assert _run_saved_npc(d, entry, variables={'VAR_0x402C': 1}) == []
    # Reload + resave: stable, condition intact.
    bytes_1 = (d / 'scripts.inc').read_bytes()
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('script') == entry)
    assert [('goto_if_eq', 'VAR_0x402C', '0')] in \
        [tab._page_conditions(p) for p in obj['_pages']]
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == bytes_1


def test_invalid_variable_text_warns_instead_of_failing_silently(
        qapp, tmp_path, monkeypatch):
    """Garbage in the variable box must produce a visible in-editor
    error naming the field — not a quiet save that breaks the game
    build hours later. The entered text itself is preserved."""
    import eventide.backend.constants_manager as cm
    monkeypatch.setattr(cm.ConstantsManager, 'VARS_ALL', ['VAR_0x402C'])
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_add_page()
    tab._cond_var_check.setChecked(True)
    tab._cond_var_picker.setEditText('not a var!!')
    warn = tab._page_shadow_lbl.text()
    assert not tab._page_shadow_lbl.isHidden()
    assert 'not a usable variable name' in warn
    assert 'hex id' in warn, 'the warning says how to fix it'
    assert tab._cond_var_picker.currentText() == 'not a var!!', (
        'the entered value is preserved, not discarded')
    # An identifier the project does not define gets the softer warning.
    tab._cond_var_picker.setEditText('bob')
    warn = tab._page_shadow_lbl.text()
    assert 'not a known variable' in warn
    # A real constant clears it.
    tab._cond_var_picker.setEditText('402C')
    assert tab._page_shadow_lbl.isHidden()


def test_adoption_never_steals_another_events_script(qapp, tmp_path,
                                                     monkeypatch):
    """An event whose own script happens to be named like a page label
    of another event (Man vs Man_2) keeps it."""
    map_data = {
        'name': 'Woods',
        'object_events': [
            {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
             'elevation': 3, 'script': 'Woods_EventScript_Man',
             'flag': '0'},
            {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 2, 'y': 2,
             'elevation': 3, 'script': 'Woods_EventScript_Man_2',
             'flag': '0'},
        ],
        'bg_events': [],
    }
    scripts = (
        'Woods_EventScript_Man::\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\tend\n'
        '\n'
        'Woods_EventScript_Man_2::\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\tend\n'
    )
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=map_data,
                       scripts=scripts)
    man = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Man')
    assert len(man.get('_pages') or []) == 1, (
        'the second NPC\'s script is not Man\'s page 2')
    other = next(o for o in tab._objects
                 if o.get('script') == 'Woods_EventScript_Man_2')
    assert len(other.get('_pages') or []) == 1
