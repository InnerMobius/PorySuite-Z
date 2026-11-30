"""Phase 1: creating and duplicating real events inside EVENTide.

docs/EVENTIDE_PAGES_REDESIGN_PLAN.md Phase 1. Before this, EVENTide could
edit a walking trigger but not create one — triggers had to be placed in
Porymap and hand-wired. These tests drive the actual user flows end to end
through the real editor (load → create/duplicate/move/delete → save →
reload), on a disposable project copy, and hold the Phase 0 guarantees:
nothing existing is rewritten, renamed or lost along the way.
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


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'script': 'Woods_EventScript_Man', 'flag': '0'},
    ],
    'coord_events': [
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_TEMP_1', 'var_value': '0',
         'script': 'Woods_EventScript_Old'},
    ],
}

SCRIPTS = (
    'Woods_EventScript_Man::\n'
    '\tlock\n'
    '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Flagged\n'
    '\tsetflag FLAG_0x002\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man_Flagged::\n'
    '\tsetflag FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Old::\n'
    '\tsetvar VAR_TEMP_1, 1\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None, scripts=SCRIPTS,
              answer=QMessageBox.StandardButton.Yes):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: answer), raising=False)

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
    # indent=2 + trailing newline is the editor's own output format — the
    # fixture matches it so byte-identity checks compare content, not
    # formatting.
    (d / 'map.json').write_text(
        json.dumps(map_data or MAP, indent=2) + '\n', encoding='utf-8',
        newline='\n')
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


def _coords(d):
    return json.loads((d / 'map.json').read_text(encoding='utf-8')).get(
        'coord_events', [])


# ── Create a new walking trigger ─────────────────────────────────────────

def test_create_trigger_saves_a_real_coord_event(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    idx = tab._add_new_trigger(7, 9)
    assert idx >= 0
    obj = tab._objects[idx]
    assert obj['_event_type'] == 'coord'
    assert obj['script'] == 'Woods_EventScript_Trigger1'
    tab._on_save()

    coords = _coords(d)
    assert len(coords) == 2, 'the existing trigger must survive'
    assert coords[0]['script'] == 'Woods_EventScript_Old', 'order preserved'
    new = coords[1]
    assert new == {'type': 'trigger', 'x': 7, 'y': 9, 'elevation': 3,
                   'var': 'VAR_TEMP_1', 'var_value': '0',
                   'script': 'Woods_EventScript_Trigger1'}
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Trigger1::' in text


def test_new_trigger_survives_reopen_and_is_recognized(qapp, tmp_path,
                                                       monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    tab._add_new_trigger(7, 9)
    tab._on_save()
    tab._load_map(d)
    found = [o for o in tab._objects
             if o.get('script') == 'Woods_EventScript_Trigger1']
    assert len(found) == 1
    obj = found[0]
    assert (obj['x'], obj['y']) == (7, 9)
    assert obj['_pages'] and obj['_pages'][0]['commands'], (
        'the created script must parse back into an editable page')
    key = tab._object_identity(obj)
    assert tab._find_object_by_identity(key) == tab._objects.index(obj)


def test_new_trigger_commands_are_editable_and_save(qapp, tmp_path,
                                                    monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    idx = tab._add_new_trigger(7, 9)
    tab._display_object(idx)
    tab._loading = False
    tab._add_list_item(('setflag', 'FLAG_0x123'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x123' in text
    block = text.split('Woods_EventScript_Trigger1::')[1]
    assert block.index('setflag FLAG_0x123') < block.index('end'), (
        'an appended command must land BEFORE the script terminator — '
        'after `end` the game never runs it (2026-11-26 regression)')
    tab._load_map(d)
    obj = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Trigger1')
    flat = [c for p in obj['_pages'] for c in p['commands']]
    assert any('FLAG_0x123' in str(c) for c in flat)


def test_run_once_trigger_claims_a_variable(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(2, 2, run_once=True)
    obj = tab._objects[idx]
    assert obj['var'] == 'VAR_0x4055'
    assert obj['var_value'] == '0'
    flat = [c for p in obj['_pages'] for c in p['commands']]
    assert ('setvar', 'VAR_0x4055, 1') in flat, (
        'run-once must set its variable so it never fires again')
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setvar VAR_0x4055, 1' in text


def test_run_once_without_a_free_variable_creates_nothing(qapp, tmp_path,
                                                          monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: '')
    n = len(tab._objects)
    assert tab._add_new_trigger(2, 2, run_once=True) == -1
    assert len(tab._objects) == n


def test_trigger_names_never_overwrite_an_existing_script(qapp, tmp_path,
                                                          monkeypatch):
    scripts = SCRIPTS + (
        '\nWoods_EventScript_Trigger1::\n'
        '\tsetflag FLAG_0x050\n'
        '\tend\n')
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=scripts)
    idx = tab._add_new_trigger(7, 9)
    assert tab._objects[idx]['script'] == 'Woods_EventScript_Trigger2', (
        'a similar name exists — the new event must step around it')
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x050' in text, (
        'the pre-existing Trigger1 script must survive byte-for-byte')
    assert 'Woods_EventScript_Trigger2::' in text


# ── Moving a trigger ─────────────────────────────────────────────────────

def test_move_trigger_to_another_tile(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    scripts_before = (d / 'scripts.inc').read_bytes()
    _select(tab, 'Woods_EventScript_Old')
    assert tab.x_spin.isEnabled() and tab.y_spin.isEnabled(), (
        'a trigger\'s position must be editable without JSON surgery')
    tab.x_spin.setValue(12)
    tab.y_spin.setValue(4)
    tab._on_save()
    coords = _coords(d)
    assert (coords[0]['x'], coords[0]['y']) == (12, 4)
    assert (d / 'scripts.inc').read_bytes() == scripts_before, (
        'moving a trigger is a map.json edit only')
    tab._load_map(d)
    obj = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Old')
    assert (obj['x'], obj['y']) == (12, 4)


# ── Two triggers on one tile ─────────────────────────────────────────────

def test_two_triggers_can_share_a_tile(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    idx = tab._add_new_trigger(3, 3)  # same tile as the existing trigger
    # Same tile AND same condition → the editor asks; the stub says Yes.
    assert idx >= 0
    tab._on_save()
    coords = _coords(d)
    assert len(coords) == 2
    assert [(c['x'], c['y']) for c in coords] == [(3, 3), (3, 3)]
    tab._load_map(d)
    pair = [o for o in tab._objects if o.get('_event_type') == 'coord']
    assert len(pair) == 2
    assert tab._object_identity(pair[0]) != tab._object_identity(pair[1]), (
        'stacked triggers must keep distinct identities')


def test_identical_condition_clash_can_be_declined(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       answer=QMessageBox.StandardButton.No)
    n = len(tab._objects)
    assert tab._add_new_trigger(3, 3) == -1, (
        'same tile, same variable, same value — declining the warning '
        'must create nothing')
    assert len(tab._objects) == n


# ── Duplicate Event ──────────────────────────────────────────────────────

def test_duplicate_event_copies_script_under_a_new_name(qapp, tmp_path,
                                                        monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before_blocks = (d / 'scripts.inc').read_text(encoding='utf-8')
    _select(tab, 'Woods_EventScript_Man')
    tab._on_duplicate_event()
    tab._on_save()

    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Man_Copy::' in text
    assert 'Woods_EventScript_Man_Copy_Flagged::' in text, (
        'page labels must come along under the new name')
    assert ('goto_if_set FLAG_0x001, Woods_EventScript_Man_Copy_Flagged'
            in text), 'goto targets inside the copy must point at the copy'
    # The original blocks are not the copy's business.
    for block in before_blocks.split('\n\n'):
        assert block.strip() and block in text, (
            'duplicating must not rewrite or lose any original block')

    objs = json.loads((d / 'map.json').read_text(encoding='utf-8'))[
        'object_events']
    assert len(objs) == 2
    assert objs[1]['script'] == 'Woods_EventScript_Man_Copy'
    assert 'local_id' not in objs[1], (
        'a local id names ONE object — the copy must not steal it')


def test_duplicate_is_independent_of_the_original(qapp, tmp_path,
                                                  monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    tab._on_duplicate_event()
    tab._on_save()
    tab._load_map(d)
    idx = _select(tab, 'Woods_EventScript_Man_Copy')
    tab._add_list_item(('setflag', 'FLAG_0x777'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    man_block = text.split('Woods_EventScript_Man::')[1].split('\n\n')[0]
    assert 'FLAG_0x777' not in man_block, (
        'editing the copy must never change the original')


def test_duplicate_trigger_then_delete_original_keeps_the_copy(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Old')
    tab._on_duplicate_event()
    _select(tab, 'Woods_EventScript_Old')
    tab._on_delete_event()
    tab._on_save()
    coords = _coords(d)
    assert len(coords) == 1
    assert coords[0]['script'] == 'Woods_EventScript_Old_Copy'
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Old_Copy::' in text
    # The ORIGINAL's block stays on disk: the reference check is substring-
    # based and deliberately leans to keeping ("an orphan is harmless, a
    # dangling reference is not"), and `Woods_EventScript_Old_Copy` contains
    # the original's name. What matters is that the copy is whole and the
    # deleted event is out of map.json.
    assert 'setvar VAR_TEMP_1, 1' in text.split(
        'Woods_EventScript_Old_Copy::')[1], 'the copy keeps its commands'


def test_deleting_one_of_two_events_sharing_a_script_keeps_it(
        qapp, tmp_path, monkeypatch):
    shared_map = dict(MAP)
    shared_map['coord_events'] = [
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_TEMP_1', 'var_value': '0',
         'script': 'Woods_EventScript_Old'},
        {'type': 'trigger', 'x': 5, 'y': 5, 'elevation': 3,
         'var': 'VAR_TEMP_1', 'var_value': '0',
         'script': 'Woods_EventScript_Old'},
    ]
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=shared_map)
    coords = [i for i, o in enumerate(tab._objects)
              if o.get('_event_type') == 'coord']
    tab.obj_combo.setCurrentIndex(coords[0])
    tab._display_object(coords[0])
    tab._loading = False
    tab._on_delete_event()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Old::' in text, (
        'the script is still used by the other trigger — it must survive')
    assert len(_coords(d)) == 1


def test_duplicate_commands_still_works_independently(qapp, tmp_path,
                                                      monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    n = len(tab._cmd_tuples)
    assert n > 0
    tab._cmd_list.setCurrentRow(0)
    tab._on_duplicate()
    assert len(tab._cmd_tuples) == n + 1, (
        'Duplicate (commands) must keep duplicating one command')
    assert len(tab._objects) == len(json.loads(
        (d / 'map.json').read_text(encoding='utf-8'))['object_events']) + 1, (
        'Duplicate (commands) must NOT create an event')


def test_new_trigger_dialog_offers_the_essentials(qapp):
    dlg = eet._NewTriggerDialog(None, x=4, y=6, elevation=3)
    assert dlg.x_spin.value() == 4 and dlg.y_spin.value() == 6
    assert dlg.elev_spin.value() == 3
    assert not dlg.run_once.isChecked(), 'repeatable is the safe default'


def test_map_scripts_cannot_be_duplicated(qapp, tmp_path, monkeypatch):
    scripts = ('Woods_MapScripts::\n'
               '\tmap_script MAP_SCRIPT_ON_TRANSITION, Woods_OnTransition\n'
               '\t.byte 0\n'
               '\n'
               'Woods_OnTransition::\n'
               '\tend\n'
               '\n') + SCRIPTS
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=scripts)
    ms = [i for i, o in enumerate(tab._objects)
          if o.get('_event_type') == 'map_script']
    assert ms, 'the MapScripts table must appear as an event row'
    tab.obj_combo.setCurrentIndex(ms[0])
    tab._display_object(ms[0])
    tab._loading = False
    n = len(tab._objects)
    tab._on_duplicate_event()
    assert len(tab._objects) == n, 'a map runs ONE script table'


# ── Map switching and failure safety ─────────────────────────────────────

def test_created_trigger_does_not_leak_into_another_map(qapp, tmp_path,
                                                        monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    e = tmp_path / 'data' / 'maps' / 'Meadow'
    e.mkdir(parents=True, exist_ok=True)
    (e / 'map.json').write_text(json.dumps({
        'name': 'Meadow',
        'object_events': [
            {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 2, 'y': 2,
             'elevation': 3, 'script': 'Meadow_EventScript_Man',
             'flag': '0'}],
    }, indent=2) + '\n', encoding='utf-8', newline='\n')
    (e / 'scripts.inc').write_text(
        'Meadow_EventScript_Man::\n\trelease\n\tend\n',
        encoding='utf-8', newline='\n')
    (e / 'text.inc').write_text('', encoding='utf-8')

    tab._add_new_trigger(7, 9)
    tab._on_save()
    before = {n: (e / n).read_bytes()
              for n in ('scripts.inc', 'map.json', 'text.inc')}
    tab._load_map(e)
    tab._on_save()
    for n, b in before.items():
        assert (e / n).read_bytes() == b, (
            f'{n}: creating an event in one map leaked into another')


def test_failed_scripts_write_leaves_map_json_untouched(qapp, tmp_path,
                                                        monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before = (d / 'map.json').read_bytes()
    tab._add_new_trigger(7, 9)
    import eventide.backend.eventide_utils as eu
    monkeypatch.setattr(
        eu, 'write_scripts_inc',
        lambda *a, **k: (_ for _ in ()).throw(OSError('disk full')))
    tab._on_save()  # the error dialog is stubbed out
    assert (d / 'map.json').read_bytes() == before, (
        'scripts.inc failed to write — map.json must not reference a '
        'trigger whose script never landed')
    assert not (d / 'map.json.tmp').exists(), 'no half-written leftovers'
