"""Phase 4: recognizing the tiles that start one scene — never merging.

docs/EVENTIDE_PAGES_REDESIGN_PLAN.md Phase 4 (limited). A walking scene in
FireRed often starts from several neighboring tiles; vanilla builds that as
one trigger row per tile, either all pointing at one script (Oak's Lab exit
row) or per-tile wrappers jumping into one shared body (Route 22, Pewter's
gym guide). EVENTide now SHOWS those relationships — "this scene can also
start from N other tiles", with click-through links — and distinguishes
confirmed relationships (same script, shared scene) from possible ones
(same lasting condition, nothing shared). It changes NOTHING: no merging,
no rewrites, no moved events, no invented links.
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


def _trig(x, y, var, value, script):
    return {'type': 'trigger', 'x': x, 'y': y, 'elevation': 3,
            'var': var, 'var_value': str(value), 'script': script}


SCRIPTS = (
    # One script shared by two tiles (the Oak's-Lab-row idiom).
    'Woods_EventScript_Blocker::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\tend\n'
    '\n'
    # Per-tile wrappers into one shared body (the Route 22 idiom).
    'Woods_EventScript_WrapLeft::\n'
    '\tlockall\n'
    '\tsetvar VAR_TEMP_1, 0\n'
    '\tgoto Woods_EventScript_SceneBody\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_WrapRight::\n'
    '\tlockall\n'
    '\tsetvar VAR_TEMP_1, 1\n'
    '\tgoto Woods_EventScript_SceneBody\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_SceneBody::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\treleaseall\n'
    '\tend\n'
    '\n'
    # Independent neighbors.
    'Woods_EventScript_SpaA::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_SpaB::\n'
    '\tsetflag FLAG_0x060\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_ArmedA::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_ArmedB::\n'
    '\tsetflag FLAG_0x061\n'
    '\tend\n'
)

MAP = {
    'name': 'Woods',
    'coord_events': [
        # same script, two tiles, lasting counter
        _trig(3, 3, 'VAR_0x40A0', 1, 'Woods_EventScript_Blocker'),
        _trig(4, 3, 'VAR_0x40A0', 1, 'Woods_EventScript_Blocker'),
        # wrappers into a shared body, temp gate (fires every visit)
        _trig(8, 5, 'VAR_TEMP_0', 0, 'Woods_EventScript_WrapLeft'),
        _trig(9, 5, 'VAR_TEMP_0', 0, 'Woods_EventScript_WrapRight'),
        # two INDEPENDENT always-run triggers sharing only the temp gate
        _trig(1, 9, 'VAR_TEMP_1', 0, 'Woods_EventScript_SpaA'),
        _trig(2, 9, 'VAR_TEMP_1', 0, 'Woods_EventScript_SpaB'),
        # same LASTING condition, nothing shared: possible, not confirmed
        _trig(12, 2, 'VAR_0x40A1', 2, 'Woods_EventScript_ArmedA'),
        _trig(15, 7, 'VAR_0x40A1', 2, 'Woods_EventScript_ArmedB'),
    ],
}


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None, scripts=None):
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
    (d / 'scripts.inc').write_text(scripts or SCRIPTS, encoding='utf-8',
                                   newline='\n')
    (d / 'text.inc').write_text(
        'Woods_Text_Hello::\n\t.string "Hi!$"\n', encoding='utf-8',
        newline='\n')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    mw = _StubMW()
    mw.project_dir = str(tmp_path)
    t = eet.EventEditorTab(mw)
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select_script(tab, script):
    for i, o in enumerate(tab._objects):
        if o.get('script') == script:
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return o
    raise AssertionError(f'{script} not found')


def _rel_kinds(tab, obj):
    return {(other.get('script'), kind)
            for _, other, kind in tab._related_triggers_of(obj)}


# ── 1. same script on several tiles: confirmed ───────────────────────────

def test_same_script_tiles_are_confirmed_related(qapp, tmp_path,
                                                 monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_Blocker')
    rel = tab._related_triggers_of(obj)
    assert [(o.get('x'), k) for _, o, k in rel] == [(4, 'same_script')] or \
           [(o.get('x'), k) for _, o, k in rel] == [(3, 'same_script')]
    assert not tab.related_info_lbl.isHidden()
    text = tab.related_info_lbl.text()
    assert 'can also start from 1 other tile' in text
    assert 'exact same script' in text
    assert '(4, 3)' in text or '(3, 3)' in text


# ── 2. wrappers into one body: confirmed shared scene ────────────────────

def test_wrapper_tiles_lead_to_a_shared_scene(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_WrapLeft')
    kinds = _rel_kinds(tab, obj)
    assert ('Woods_EventScript_WrapRight', 'shared_scene') in kinds
    assert 'shared scene' in tab.related_info_lbl.text()


# ── 3. unrelated neighbors stay unrelated ────────────────────────────────

def test_independent_always_run_neighbors_do_not_relate(qapp, tmp_path,
                                                        monkeypatch):
    """Two spa tiles both firing while VAR_TEMP_1 == 0 share nothing but
    the game's commonest gate — relating them would link half of vanilla."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_SpaA')
    assert tab._related_triggers_of(obj) == []
    assert tab.related_info_lbl.isHidden()


def test_wrappers_do_not_leak_onto_unrelated_temp_triggers(qapp, tmp_path,
                                                           monkeypatch):
    """The wrap tiles gate on VAR_TEMP_0; the spas on VAR_TEMP_1 — and
    neither pair may claim the other."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_WrapLeft')
    scripts = {o.get('script') for _, o, _ in tab._related_triggers_of(obj)}
    assert scripts == {'Woods_EventScript_WrapRight'}


# ── 5. same lasting condition, nothing shared: possible only ─────────────

def test_same_lasting_condition_is_only_a_possible_relation(qapp, tmp_path,
                                                            monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_ArmedA')
    kinds = _rel_kinds(tab, obj)
    assert kinds == {('Woods_EventScript_ArmedB', 'same_condition')}
    text = tab.related_info_lbl.text()
    assert 'possibly related' in text
    assert 'inspect before editing' in text
    assert 'can also start' not in text, (
        'a possible relation must not be announced as a confirmed scene')


# ── 4. stage pages on one tile are one event, not "related" ──────────────

def test_a_stage_stack_is_not_related_to_itself(qapp, tmp_path,
                                                monkeypatch):
    stacked = json.loads(json.dumps(MAP))
    stacked['coord_events'] += [
        _trig(20, 20, 'VAR_0x40B0', 0, 'Woods_EventScript_Blocker'),
        _trig(20, 20, 'VAR_0x40B0', 1, 'Woods_EventScript_SpaB'),
    ]
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=stacked)
    group = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(group)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    rel = tab._related_triggers_of(group)
    # The Blocker tiles share its stage-0 script — THAT relation is real;
    # the stack's own second stage must never appear as a sibling.
    assert all(o is not group for _, o, _ in rel)
    assert all((o.get('x'), o.get('y')) != (20, 20) for _, o, _ in rel)


# ── 6. navigation there and back ─────────────────────────────────────────

def test_clicking_a_related_tile_navigates_and_back(qapp, tmp_path,
                                                    monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_Blocker')
    start_idx = tab._current_obj_idx
    (other_idx, other, _k), = tab._related_triggers_of(obj)
    tab._on_related_clicked(f'relidx:{other_idx}')
    assert tab._current_obj_idx == other_idx
    # The sibling's banner links back to where we came from.
    back = tab._related_triggers_of(tab._objects[other_idx])
    assert any(i == start_idx for i, _, _ in back)
    tab._on_related_clicked(f'relidx:{start_idx}')
    assert tab._current_obj_idx == start_idx


# ── 7. adding / deleting a trigger refreshes the relationships ───────────

def test_relationships_follow_add_and_delete(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select_script(tab, 'Woods_EventScript_ArmedA')
    assert len(tab._related_triggers_of(obj)) == 1
    # A new trigger on the same lasting condition joins the relationship —
    # set its gate through the real Fires-while widgets.
    idx = tab._add_new_trigger(14, 14)
    new = tab._objects[idx]
    tab.trigger_var_picker.set_constant('VAR_0x40A1')
    tab.trigger_val_combo.set_value('2')
    assert (new['var'], new['var_value']) == ('VAR_0x40A1', '2')
    obj = _select_script(tab, 'Woods_EventScript_ArmedA')
    assert len(tab._related_triggers_of(obj)) == 2
    assert not tab.related_info_lbl.isHidden()
    # Deleting it takes it back out.
    i = tab._objects.index(new)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._on_delete_event()
    obj = _select_script(tab, 'Woods_EventScript_ArmedA')
    assert len(tab._related_triggers_of(obj)) == 1


# ── 9. recognition changes nothing on disk ───────────────────────────────

def test_viewing_relationships_saves_zero_bytes(qapp, tmp_path,
                                                monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before = {n: (d / n).read_bytes()
              for n in ('scripts.inc', 'text.inc', 'map.json')}
    for i, o in enumerate(tab._objects):
        if o.get('_event_type') == 'coord':
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
    tab._on_save()
    for n, b in before.items():
        assert (d / n).read_bytes() == b


# ── vanilla FireRed, real maps, disposable copies ────────────────────────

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
def test_pewter_gym_guide_row_is_recognized(qapp, tmp_path, monkeypatch, vanilla_mirror):
    """Four tiles, four wrapper scripts, one scene — the commonest vanilla
    idiom must show as confirmed related, not as four strangers."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror, 'PewterCity')
    obj = next(o for o in tab._objects if str(o.get('script', '')).startswith(
        'PewterCity_EventScript_GymGuideTrigger'))
    rel = tab._related_triggers_of(obj)
    guide = [(i, o, k) for i, o, k in rel
             if 'GymGuide' in str(o.get('script', ''))]
    assert len(guide) == 3, 'the other three tiles of the row'
    assert all(k in ('same_script', 'shared_scene') for _, _, k in guide)


@requires_vanilla
def test_oaks_lab_door_stacks_relate_across_tiles(qapp, tmp_path,
                                                  monkeypatch, vanilla_mirror):
    """Three staged door tiles: the don't-leave stage is ONE script on all
    three — confirmed same-script relation between the stacks."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror,
                           'PalletTown_ProfessorOaksLab')
    groups = [o for o in tab._objects if o.get('_stage_rows')]
    assert len(groups) == 3
    rel = tab._related_triggers_of(groups[0])
    others = {id(o) for _, o, _ in rel}
    assert {id(groups[1]), id(groups[2])} <= others
    assert all(k == 'same_script' for _, o, k in rel
               if id(o) in (id(groups[1]), id(groups[2])))


@requires_vanilla
def test_route22_columns_relate_and_survive_saving(qapp, tmp_path,
                                                   monkeypatch, vanilla_mirror):
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, vanilla_mirror, 'Route22')
    before = {n: (d / n).read_bytes()
              for n in ('scripts.inc', 'map.json') if (d / n).is_file()}
    groups = [o for o in tab._objects if o.get('_stage_rows')]
    assert groups, 'Route 22 stacks load as staged events'
    rel = tab._related_triggers_of(groups[0])
    assert rel, 'the neighboring columns of the same scenes'
    assert all(k in ('same_script', 'shared_scene') for _, _, k in rel)
    for i, o, _ in rel:
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
    tab._on_save()
    for n, b in before.items():
        assert (d / n).read_bytes() == b, (
            'recognizing and browsing relationships must change nothing')
