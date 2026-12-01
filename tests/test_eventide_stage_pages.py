"""Phase 2: RPG Maker-style stage pages for walking triggers.

docs/EVENTIDE_PAGES_REDESIGN_PLAN.md Phase 2. A trigger's pages are now
STAGES: each page is its own stacked coord event on the same tile, armed
by a different value of one counter variable — the engine's native staging
mechanism (Oak's Lab and Route 22 ship this exact shape). The editor owns
the stacking; the user sees Page 1 / Page 2.

These tests drive the real widgets and handlers (page_tabs, the New Page
button's handler, the After-this-page selector, obj_combo), on disposable
map copies — including copies of REAL vanilla maps for the display rules.
"""
from __future__ import annotations

import json
import os
import shutil

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402

_VANILLA = os.environ.get(
    'EVENTIDE_VANILLA_ROOT', r'C:\GBA\READONLYREFERENCE\pokefirered')

requires_vanilla = pytest.mark.skipif(
    not os.path.isdir(os.path.join(_VANILLA, 'data', 'maps')),
    reason='needs the vanilla FireRed reference tree')


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'script': 'Woods_EventScript_Man', 'flag': '0'},
    ],
}

SCRIPTS = (
    'Woods_EventScript_Man::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\trelease\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None, scripts=SCRIPTS,
              answers=None):
    """answers: list consumed by QMessageBox.question, Yes by default."""
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    queue = list(answers or [])

    def _question(*a, **k):
        return queue.pop(0) if queue else QMessageBox.StandardButton.Yes

    monkeypatch.setattr(eet.QMessageBox, 'question',
                        staticmethod(_question), raising=False)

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
    # A real project root, so deleted-label stripping runs its genuine
    # reference scan instead of conservatively keeping every block.
    mw.project_dir = str(tmp_path)
    t = eet.EventEditorTab(mw)
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _two_stage_tab(qapp, tmp_path, monkeypatch, **kw):
    """The complete user workflow, through the real handlers:
    New Event → run-once walking trigger → give Page 1 a command →
    New Page (stage 2) → give Page 2 a different command."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, **kw)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    # Page 1's action: the letter, so to speak.
    tab._add_list_item(('setflag', 'FLAG_0x101'), -1)
    tab._mark_dirty()
    # New Page — the button's own handler. Run-once already retires to 1,
    # so stage 2 arms at 1 and no questions are needed.
    page_idx = tab._on_add_page()
    obj = tab._objects[tab._current_obj_idx]
    assert tab.page_tabs.currentIndex() == len(obj['_pages']) - 1
    # Page 2's action.
    tab._add_list_item(('setflag', 'FLAG_0x202'), -1)
    tab._mark_dirty()
    return tab, d, obj


def _coords(d):
    return json.loads((d / 'map.json').read_text(encoding='utf-8')).get(
        'coord_events', [])


# ── 1-5: the two-stage workflow, end to end ──────────────────────────────

def test_a_new_trigger_can_grow_a_second_stage(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    rows = obj['_stage_rows']
    assert len(rows) == 2
    assert [r['var'] for r in rows] == ['VAR_0x4055', 'VAR_0x4055']
    assert [r['var_value'] for r in rows] == ['0', '1'], (
        'page 1 fires on the fresh counter; page 2 on the value page 1 '
        'sets — the progression chains with no questions asked')
    assert '(2 stages)' in tab.obj_combo.currentText()


def test_both_stages_save_as_rows_on_the_same_tile(qapp, tmp_path,
                                                   monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    coords = _coords(d)
    assert len(coords) == 2
    assert [(c['x'], c['y']) for c in coords] == [(7, 9), (7, 9)]
    assert sorted(c['var_value'] for c in coords) == ['0', '1']
    assert len({c['script'] for c in coords}) == 2, 'two scripts, not one'


def test_each_stage_keeps_its_own_script(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    s1, s2 = (r['script'] for r in obj['_stage_rows'])
    b1 = text.split(f'{s1}::')[1].split('::')[0]
    b2 = text.split(f'{s2}::')[1].split('::')[0]
    assert 'FLAG_0x101' in b1 and 'FLAG_0x101' not in b2
    assert 'FLAG_0x202' in b2 and 'FLAG_0x202' not in b1
    assert 'setvar VAR_0x4055, 1' in b1, (
        'page 1 must hand over at its successful completion')


def test_the_workflow_survives_save_and_reopen(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    tab._load_map(d)
    groups = [o for o in tab._objects if o.get('_stage_rows')]
    assert len(groups) == 1
    obj = groups[0]
    rows = obj['_stage_rows']
    assert [r['var_value'] for r in rows] == ['0', '1']
    pages = obj['_pages']
    assert len(pages) == 2
    flat1 = [str(c) for c in pages[0]['commands']]
    flat2 = [str(c) for c in pages[1]['commands']]
    assert any('FLAG_0x101' in s for s in flat1)
    assert any('FLAG_0x202' in s for s in flat2)
    # And the After selector reads the progression back.
    tab.obj_combo.setCurrentIndex(tab._objects.index(obj))
    tab._display_object(tab._objects.index(obj))
    tab._loading = False
    tab._refresh_stage_header()
    d0 = tab._after_combo.itemData(tab._after_combo.currentIndex())
    assert d0 and d0[0] == 'advance' and d0[1] == 1


def test_the_stage_header_explains_each_page(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    pages = obj['_pages']
    tab.page_tabs.setCurrentIndex(0)
    assert 'VAR_0x4055 = 0' in tab._stage_lbl.text()
    assert 'stage 1 of 2' in tab._stage_lbl.text()
    tab.page_tabs.setCurrentIndex(1)
    assert 'VAR_0x4055 = 1' in tab._stage_lbl.text()
    assert not tab._stage_box.isHidden()


# ── 6: editing page 2 never touches page 1 ───────────────────────────────

def test_editing_page_2_cannot_overwrite_page_1(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    text1 = (d / 'scripts.inc').read_text(encoding='utf-8')
    s1 = obj['_stage_rows'][0]['script']
    block1 = text1.split(f'{s1}::')[1].split('\n\n')[0]
    # Reopen, edit ONLY page 2, save.
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab.page_tabs.setCurrentIndex(1)
    tab._add_list_item(('setflag', 'FLAG_0x303'), -1)
    tab._mark_dirty()
    tab._on_save()
    text2 = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert block1 in text2, 'page 1\'s block must survive byte-for-byte'
    assert 'FLAG_0x303' in text2


# ── 7: deleting a stage page is surgical ─────────────────────────────────

def test_deleting_page_2_keeps_page_1_whole(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_save()
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    s1, s2 = (r['script'] for r in obj['_stage_rows'])
    tab.page_tabs.setCurrentIndex(1)
    tab._on_del_page()      # confirm stub says Yes
    tab._on_save()
    coords = _coords(d)
    assert len(coords) == 1 and coords[0]['script'] == s1
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert f'{s1}::' in text
    assert 'FLAG_0x101' in text
    assert f'{s2}::' not in text, 'the deleted stage\'s own script goes'


def test_deleting_a_stage_never_deletes_a_shared_script(qapp, tmp_path,
                                                        monkeypatch):
    """Two stacked stages pointing at ONE script (hand-built): deleting
    one page must keep the script — the other stage still runs it."""
    shared = dict(MAP)
    shared = json.loads(json.dumps(MAP))
    shared['coord_events'] = [
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_0x40F1', 'var_value': '0',
         'script': 'Woods_EventScript_Shared'},
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_0x40F1', 'var_value': '1',
         'script': 'Woods_EventScript_Shared'},
    ]
    scripts = SCRIPTS + (
        '\nWoods_EventScript_Shared::\n'
        '\tsetflag FLAG_0x404\n'
        '\tend\n')
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=shared,
                       scripts=scripts)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab.page_tabs.setCurrentIndex(1)
    tab._on_del_page()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Shared::' in text, (
        'the surviving stage still uses it')
    assert len(_coords(d)) == 1


# ── 8: armed elsewhere ───────────────────────────────────────────────────

def test_a_stage_can_be_left_for_another_event_to_arm(qapp, tmp_path,
                                                      monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    # Page 1: change "advance" to "another event decides".
    tab.page_tabs.setCurrentIndex(0)
    tab._refresh_stage_header()
    combo = tab._after_combo
    for j in range(combo.count()):
        if combo.itemData(j)[0] == 'elsewhere':
            combo.setCurrentIndex(j)
            break
    assert not any(c[0] == 'setvar' and 'VAR_0x4055' in str(c)
                   for c in tab._cmd_tuples), 'the handover write is gone'
    # The scanner points it out as a note, not an error.
    notes = [p for p in tab.scan_problems()
             if p['severity'] == 'note' and 'arms' in p['text']]
    assert notes, 'the armed-elsewhere stage deserves a pointer'


# ── 11: NPCs keep condition pages ────────────────────────────────────────

def test_new_page_on_an_npc_is_still_a_condition_page(qapp, tmp_path,
                                                      monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Woods_EventScript_Man')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._on_add_page()
    obj = tab._objects[i]
    assert '_stage_rows' not in obj, 'an NPC never grows stacked rows'
    assert len(obj['_pages']) == 2
    # The unified header: an NPC page gets the same "Active when" sentence
    # a trigger page gets — but NEVER the trigger-only machinery (the gate
    # editor and the After-this-page progression box).
    assert not tab._stage_box.isHidden(), (
        'the Active-when header shows on NPC pages too')
    assert tab._after_box.isHidden(), 'no progression box on an NPC'
    assert tab.trigger_row.isHidden(), 'no gate editor on an NPC'


# ── 14: no conflicting stage values ──────────────────────────────────────

def test_added_stages_never_collide_on_values(qapp, tmp_path, monkeypatch):
    tab, d, obj = _two_stage_tab(qapp, tmp_path, monkeypatch)
    tab._on_add_page()      # stage 3
    values = [r['var_value'] for r in obj['_stage_rows']]
    assert len(set(values)) == len(values) == 3
    assert '99' not in values


def _fresh_default_trigger(qapp, tmp_path, monkeypatch, **kw):
    """A plain New Event trigger: temporary variable, fires every time."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, **kw)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4066')
    idx = tab._add_new_trigger(4, 4)
    assert idx >= 0
    return tab, d, tab._objects[idx]


def test_add_page_offers_to_leave_a_temp_variable(qapp, tmp_path,
                                                  monkeypatch):
    """Question answered No: the temporary counter is KEPT — the editor
    never force-converts."""
    yes, no = (QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No)
    # Q1: switch to a saved variable? -> No.  Q2: advance? -> Yes.
    tab, d, obj = _fresh_default_trigger(qapp, tmp_path, monkeypatch,
                                         answers=[no, yes])
    tab._on_add_page()
    rows = obj['_stage_rows']
    assert [r['var'] for r in rows] == ['VAR_TEMP_1', 'VAR_TEMP_1']


def test_add_page_switches_a_temp_variable_on_yes(qapp, tmp_path,
                                                  monkeypatch):
    tab, d, obj = _fresh_default_trigger(qapp, tmp_path, monkeypatch)
    tab._on_add_page()      # both questions answered Yes by the stub
    rows = obj['_stage_rows']
    assert [r['var'] for r in rows] == ['VAR_0x4066', 'VAR_0x4066']
    assert ('setvar', 'VAR_0x4066, 1') in tab._objects[
        tab._current_obj_idx]['_pages'][0]['commands'], (
        'saying yes to the advance question adds the handover to page 1')


def test_declining_the_advance_leaves_page_1_alone(qapp, tmp_path,
                                                   monkeypatch):
    yes, no = (QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No)
    # Q1 (switch var): Yes.  Q2 (advance): No.
    tab, d, obj = _fresh_default_trigger(qapp, tmp_path, monkeypatch,
                                         answers=[yes, no])
    page1_before = [tuple(c) for c in obj['_pages'][0]['commands']]
    tab._on_add_page()
    page1_after = [tuple(c)
                   for c in obj['_pages'][0]['commands']]
    assert page1_after == page1_before, (
        'No means no: page 1\'s script is not touched')


def test_boulder_pads_show_their_nature_and_refuse_stages(qapp, tmp_path,
                                                          monkeypatch):
    pad_map = json.loads(json.dumps(MAP))
    pad_map['coord_events'] = [
        {'type': 'trigger', 'x': 6, 'y': 6, 'elevation': 3,
         'var': 'VAR_TEMP_4', 'var_value': '99',
         'script': 'Woods_EventScript_Pad'}]
    scripts = SCRIPTS + '\nWoods_EventScript_Pad::\n\tend\n'
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=pad_map,
                       scripts=scripts)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('_event_type') == 'coord')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._refresh_stage_header()
    assert 'Boulder switch' in tab._stage_lbl.text()
    assert tab._after_combo.isHidden()
    n = len(tab._objects[i].get('_pages') or [])
    tab._on_add_page()
    assert len(tab._objects[i].get('_pages') or []) == n, (
        'no stage pages on a boulder pad — walking never fires it')


# ── 9/10/12/13: vanilla staged triggers (real maps, disposable copies) ───

def _load_vanilla(qapp, tmp_path, monkeypatch, root, map_name):
    """Load *map_name* from a copy, with the editor ROOTED at *root* — a
    private copy of the reference (the `vanilla_mirror` fixture). Rooting
    it at the reference itself let a save write there (2026-11-25 shape)."""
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

    from pathlib import Path
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    src = Path(root) / 'data' / 'maps' / map_name
    dest = tmp_path / map_name
    shutil.copytree(src, dest)
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = Path(root)
    t._load_map(dest)
    return t, dest


@requires_vanilla
def test_oaks_lab_exit_row_loads_as_three_staged_events(qapp, tmp_path,
                                                        monkeypatch, vanilla_mirror):
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror,
                           'PalletTown_ProfessorOaksLab')
    groups = [o for o in tab._objects if o.get('_stage_rows')]
    assert len(groups) == 3, 'one staged event per door tile'
    for g in groups:
        values = [r['var_value'] for r in g['_stage_rows']]
        assert values == ['2', '3'], (
            'the gap and the exact vanilla values are shown as-is — '
            'never renumbered')


@requires_vanilla
def test_oaks_lab_shared_dont_leave_script_locks_the_selector(
        qapp, tmp_path, monkeypatch, vanilla_mirror):
    """The value-2 script is ONE script shared by all three door tiles —
    the selector must refuse to rewrite its tail from one tile."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror,
                           'PalletTown_ProfessorOaksLab')
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    # Page 1 is the value-2 stage (sorted by value).
    first_stage_pages = [p for p in obj['_pages']
                         if p.get('_stage') == 0]
    tab.page_tabs.setCurrentIndex(obj['_pages'].index(
        first_stage_pages[0]))
    tab._refresh_stage_header()
    assert not tab._after_combo.isEnabled()
    assert 'shared' in tab._stage_note_lbl.text().lower()


@requires_vanilla
def test_vanilla_staged_maps_survive_browsing_untouched(qapp, tmp_path,
                                                        monkeypatch, vanilla_mirror):
    """Open, browse every page of every staged event, save: byte-identical.
    Looking at vanilla's staging must never convert or rewrite it."""
    for map_name in ('PalletTown_ProfessorOaksLab', 'Route22'):
        tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror, map_name)
        before = {n: (d / n).read_bytes()
                  for n in ('scripts.inc', 'text.inc', 'map.json')
                  if (d / n).is_file()}
        for i, o in enumerate(tab._objects):
            if not o.get('_stage_rows'):
                continue
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            for pi in range(tab.page_tabs.count()):
                tab.page_tabs.setCurrentIndex(pi)
        tab._on_save()
        for n, b in before.items():
            assert (d / n).read_bytes() == b, (
                f'{map_name}/{n}: browsing stage pages changed bytes')


@requires_vanilla
def test_route22_stacks_group_per_tile_only(qapp, tmp_path, monkeypatch, vanilla_mirror):
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror, 'Route22')
    groups = [o for o in tab._objects if o.get('_stage_rows')]
    assert groups, 'Route 22\'s per-tile stacks must group'
    for g in groups:
        rows = g['_stage_rows']
        assert len({(r['x'], r['y']) for r in rows}) == 1, (
            'adjacent tiles never merge — only true same-tile stacks')
        assert [r['var_value'] for r in rows] == ['1', '3']
