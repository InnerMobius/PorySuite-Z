"""Phase 3: Raw Pages — scripts the editor can't rebuild stay as written.

docs/EVENTIDE_PAGES_REDESIGN_PLAN.md Phase 3. Detection is empirical: an
event whose normally-built pages would save differently from the file
becomes a Raw Page (in vanilla FireRed that was 61 of 2572 events when this
was written; 18 from 2026-11-30, when scripts another map owns started
loading as ordinary events instead of as empty Raw Pages; and 8 since
2026-12-15, when a script that merely SHOWS another map's message — the
harbor sailors — stopped counting as one). A Raw Page shows the ON-DISK script text with a plain-English
explanation; the only edit path is the validating Raw Code editor, whose
accepted text is spliced into scripts.inc byte-for-byte as typed.

The core promise, pinned throughout: EVENTide never destroys or rewrites
code it does not understand.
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
        {'graphics_id': 'OBJ_EVENT_GFX_WOMAN', 'x': 2, 'y': 2,
         'elevation': 3, 'script': 'Woods_EventScript_Woman', 'flag': '0'},
    ],
}

# The inline guard chain: the page pipeline restructures this shape into
# _When labels on re-render, so it loads as a Raw Page. Odd spacing and a
# comment are part of what must survive.
RAW_SHAPE = (
    'Woods_EventScript_Man::\n'
    '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Done\n'
    '\tgoto_if_set FLAG_0x002, Woods_EventScript_Man_Done\n'
    '@ hand-written comment that must survive\n'
    '\tsetflag  FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Woods_EventScript_Man_Done::\n'
    '\trelease\n'
    '\tend\n'
)

ORDINARY = (
    '\nWoods_EventScript_Woman::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\trelease\n'
    '\tend\n'
)


def _make_tab(qapp, tmp_path, monkeypatch, *, scripts=None, map_data=None):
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
    (d / 'scripts.inc').write_text(scripts or (RAW_SHAPE + ORDINARY),
                                   encoding='utf-8', newline='\n')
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


def _select(tab, script):
    for i, o in enumerate(tab._objects):
        if o.get('script') == script:
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return o
    raise AssertionError(f'{script} not found')


# ── 1. nothing is lost, the real text is shown ───────────────────────────

def test_a_raw_event_shows_its_exact_on_disk_text(qapp, tmp_path,
                                                  monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    assert obj.get('_raw_mode')
    shown = tab._raw_view.toPlainText()
    assert 'hand-written comment that must survive' in shown
    assert 'setflag  FLAG_0x003' in shown, 'odd spacing shown as-is'
    assert 'Woods_EventScript_Man_Done::' in shown, 'sub-labels included'
    assert any('preserved' in m for m in tab._mw.logs), (
        'the load announces the preserved script in plain English')


def test_an_ordinary_event_is_never_forced_raw(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Woman')
    assert not obj.get('_raw_mode')
    assert tab._right_stack.currentIndex() == 0, 'normal command list'


def test_unknown_commands_in_an_ordinary_shape_stay_visual(qapp, tmp_path,
                                                           monkeypatch):
    """A command EVENTide has never heard of is DATA, not damage: in a
    round-trippable script it stays a visual (generic) command and saves
    byte-identically."""
    scripts = (RAW_SHAPE + ORDINARY).replace(
        '\tmsgbox Woods_Text_Hello\n',
        '\tmsgbox Woods_Text_Hello\n\tmycustomcmd 1, 2, SOME_CONST\n')
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=scripts)
    before = (d / 'scripts.inc').read_bytes()
    obj = _select(tab, 'Woods_EventScript_Woman')
    assert not obj.get('_raw_mode')
    flat = [str(c) for p in obj['_pages'] for c in p['commands']]
    assert any('mycustomcmd' in s for s in flat), 'the command is kept'
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before


# ── 2./3. untouched raw pages never change; neighbors can't touch them ───

def test_untouched_raw_page_saves_zero_bytes(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before


def test_editing_another_event_leaves_the_raw_page_alone(qapp, tmp_path,
                                                         monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')      # view the raw page first
    _select(tab, 'Woods_EventScript_Woman')    # then edit the NPC
    tab._add_list_item(('setflag', 'FLAG_0x123'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x123' in text, 'the NPC edit lands'
    raw_block = text.split('Woods_EventScript_Man::')[1].split(
        'Woods_EventScript_Woman::')[0]
    assert 'hand-written comment that must survive' in raw_block
    assert 'setflag  FLAG_0x003' in raw_block, (
        'the raw page survived a neighbor\'s edit byte-for-byte')


def test_adding_a_page_elsewhere_does_not_destroy_raw_content(qapp, tmp_path,
                                                              monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Woman')
    tab._on_add_page()
    tab._add_list_item(('setflag', 'FLAG_0x404'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'hand-written comment that must survive' in text
    assert 'goto_if_set FLAG_0x002, Woods_EventScript_Man_Done' in text


# ── 4./5. raw edits apply exactly as typed, or not at all ────────────────

def test_a_valid_raw_edit_saves_exactly_as_typed(qapp, tmp_path,
                                                 monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    edited = (
        'Woods_EventScript_Man::\n'
        '\tgoto_if_set FLAG_0x001, Woods_EventScript_Man_Done\n'
        '@ my new comment, my own spacing below\n'
        '\tsetflag   FLAG_0x777\n'
        '\trelease\n'
        '\tend\n'
        '\n'
        'Woods_EventScript_Man_Done::\n'
        '\trelease\n'
        '\tend\n'
    )
    assert tab._apply_raw_edit(obj, 'Woods_EventScript_Man', edited)
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert '@ my new comment, my own spacing below' in text, (
        'comments in the edited text are kept')
    assert 'setflag   FLAG_0x777' in text, (
        'the user\'s exact spacing is what reaches disk')
    assert 'FLAG_0x002' not in text.split('Woods_EventScript_Man::')[1]\
        .split('Woods_EventScript_Man_Done::')[0], 'the removed line is gone'
    # Reopen: still a coherent event.
    tab._load_map(d)
    obj = _select(tab, 'Woods_EventScript_Man')
    assert 'setflag   FLAG_0x777' in tab._raw_view.toPlainText()


def test_an_unparseable_raw_edit_is_refused_without_damage(qapp, tmp_path,
                                                           monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    before_edits = dict(obj.get('_raw_edits') or {})
    bad = 'this is not a script at all\nno label anywhere\n'
    assert not tab._apply_raw_edit(obj, 'Woods_EventScript_Man', bad)
    assert (obj.get('_raw_edits') or {}) == before_edits
    file_before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == file_before


def test_dropping_the_main_label_is_refused(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    bad = 'Woods_EventScript_Renamed::\n\tend\n'
    assert not tab._apply_raw_edit(obj, 'Woods_EventScript_Man', bad)
    assert not (obj.get('_raw_edits') or {})


def test_removing_an_unused_block_asks_first_then_really_deletes(
        qapp, tmp_path, monkeypatch):
    """The user removes a block nothing else uses: the editor states the
    deletion in a dialog BEFORE applying, and on Yes the block genuinely
    leaves the file — never a quiet 'kept it anyway'."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    asked = []
    real_answer = QMessageBox.StandardButton.Yes

    def spy_question(parent, title, body, *a, **k):
        asked.append((title, body))
        return real_answer

    monkeypatch.setattr(eet.QMessageBox, 'question',
                        staticmethod(spy_question), raising=False)
    edited = ('Woods_EventScript_Man::\n'
              '\tsetflag FLAG_0x777\n'
              '\tend\n')      # the _Done block is gone from the text
    assert tab._apply_raw_edit(obj, 'Woods_EventScript_Man', edited)
    assert asked, 'the deletion decision must be VISIBLE, not a log line'
    title, body = asked[0]
    assert 'Woods_EventScript_Man_Done' in body
    assert 'removed from the file' in body
    assert 'Woods_EventScript_Man_Done' not in tab._raw_view.toPlainText(), (
        'the view must not keep showing a block the user chose to delete')
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Man_Done::' not in text, (
        'nothing uses the block — the confirmed deletion must be real')
    assert 'setflag FLAG_0x777' in text


def test_cancelling_the_deletion_question_changes_nothing(qapp, tmp_path,
                                                          monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Cancel),
        raising=False)
    before_view = tab._raw_view.toPlainText()
    before_file = (d / 'scripts.inc').read_bytes()
    edited = ('Woods_EventScript_Man::\n'
              '\tsetflag FLAG_0x777\n'
              '\tend\n')
    assert not tab._apply_raw_edit(obj, 'Woods_EventScript_Man', edited)
    assert not (obj.get('_raw_edits') or {})
    tab._refresh_raw_panel(obj)
    assert tab._raw_view.toPlainText() == before_view
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before_file


def test_a_block_another_map_uses_is_kept_and_said_so(qapp, tmp_path,
                                                      monkeypatch):
    """The user removes a block ANOTHER MAP still jumps to: the dialog
    says it cannot be deleted, the block stays on disk AND stays visible
    in the raw view — nothing ever looks deleted while it is not."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    e = tmp_path / 'data' / 'maps' / 'Meadow'
    e.mkdir(parents=True, exist_ok=True)
    (e / 'scripts.inc').write_text(
        'Meadow_EventScript_Visitor::\n'
        '\tgoto_if_set FLAG_0x050, Woods_EventScript_Man_Done\n'
        '\tend\n', encoding='utf-8', newline='\n')
    obj = _select(tab, 'Woods_EventScript_Man')
    asked = []

    def spy_question(parent, title, body, *a, **k):
        asked.append(body)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(eet.QMessageBox, 'question',
                        staticmethod(spy_question), raising=False)
    edited = ('Woods_EventScript_Man::\n'
              '\tsetflag FLAG_0x777\n'
              '\tend\n')
    assert tab._apply_raw_edit(obj, 'Woods_EventScript_Man', edited)
    assert asked and 'CANNOT be deleted' in asked[0]
    assert 'Woods_EventScript_Man_Done' in tab._raw_view.toPlainText(), (
        'a kept block stays VISIBLE — honest, not quietly preserved')
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_EventScript_Man_Done::' in text, (
        'the other event still jumps to it — it must survive')
    assert any('kept on disk' in m for m in tab._mw.logs)


# ── structural operations are off, with a reason ─────────────────────────

def test_page_operations_are_disabled_on_raw_events(qapp, tmp_path,
                                                    monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    obj = _select(tab, 'Woods_EventScript_Man')
    n_pages = len(obj['_pages'])
    n_objs = len(tab._objects)
    tab._on_add_page()
    tab._on_del_page()
    tab._on_duplicate_event()
    assert len(obj['_pages']) == n_pages
    assert len(tab._objects) == n_objs
    assert '_stage_rows' not in obj


# ── 6. shared scripts are identified ─────────────────────────────────────

def test_a_shared_script_names_its_other_users(qapp, tmp_path, monkeypatch):
    shared_map = json.loads(json.dumps(MAP))
    shared_map['object_events'][1]['script'] = 'Woods_EventScript_Man'
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=shared_map)
    _select(tab, 'Woods_EventScript_Man')
    assert not tab.shared_info_lbl.isHidden()
    assert 'Shared script' in tab.shared_info_lbl.text()
    assert 'change them too' in tab.shared_info_lbl.text()


def test_an_unshared_script_shows_no_sharing_banner(qapp, tmp_path,
                                                    monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Woman')
    assert tab.shared_info_lbl.isHidden()


# ── cross-map sharing is identified when you're about to modify ─────────

def _add_meadow_reference(tmp_path, label='Woods_EventScript_Woman'):
    e = tmp_path / 'data' / 'maps' / 'Meadow'
    e.mkdir(parents=True, exist_ok=True)
    (e / 'scripts.inc').write_text(
        f'Meadow_EventScript_Visitor::\n'
        f'\tgoto_if_set FLAG_0x050, {label}\n'
        f'\tend\n', encoding='utf-8', newline='\n')


def test_first_edit_warns_about_other_maps(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _add_meadow_reference(tmp_path)
    _select(tab, 'Woods_EventScript_Woman')
    assert tab.shared_info_lbl.isHidden(), (
        'browsing alone must not trigger a project scan or a warning')
    tab._add_list_item(('setflag', 'FLAG_0x123'), -1)
    tab._mark_dirty()
    assert not tab.shared_info_lbl.isHidden()
    text = tab.shared_info_lbl.text()
    assert 'OTHER maps' in text and 'Meadow' in text
    assert 'changes it there too' in text
    assert any('Meadow' in m for m in tab._mw.logs)


def test_browsing_never_scans_the_project(qapp, tmp_path, monkeypatch):
    """Selections and page switches must stay free of project scans."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _add_meadow_reference(tmp_path)
    calls = []
    monkeypatch.setattr(
        eet, '_label_reference_sites',
        lambda *a, **k: calls.append(1) or {})
    _select(tab, 'Woods_EventScript_Woman')
    _select(tab, 'Woods_EventScript_Man')
    _select(tab, 'Woods_EventScript_Woman')
    assert not calls, 'no scan on browsing'
    tab._add_list_item(('setflag', 'FLAG_0x123'), -1)
    tab._mark_dirty()
    tab._mark_dirty()
    tab._mark_dirty()
    assert len(calls) == 1, 'one scan at first modification, then cached'


def test_the_scan_is_cached_per_label_set(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _add_meadow_reference(tmp_path)
    obj = _select(tab, 'Woods_EventScript_Woman')
    labels = tab._event_all_labels(obj)
    r1 = tab._cross_map_script_users(labels)
    calls = []
    monkeypatch.setattr(
        eet, '_label_reference_sites',
        lambda *a, **k: calls.append(1) or {})
    r2 = tab._cross_map_script_users(labels)
    assert r2 == r1 and not calls, 'second ask answers from the cache'
    assert 'Woods_EventScript_Woman' in r1
    assert any('Meadow' in s for s in r1['Woods_EventScript_Woman'])


# ── vanilla FireRed, real maps, disposable copies ────────────────────────
#
# ISOLATION: the editor's project root must NEVER be the live reference
# tree. _root_dir is where load-time resolution reads shared scripts and
# texts from — and where _on_save's shared-script/text write-back WRITES.
# Pointing it at the real tree let `test_vanilla_raw_events_survive_
# selection_and_save` quietly rewrite data/scripts/*.inc, event_scripts.s
# and other maps' text.inc inside the read-only reference (found 2026-11-28
# as mysteriously "modified" vanilla files failing the sailor test). The
# tests now mirror the project's text surface once per module — exactly
# like the untouched-save sweep — and everything, including any
# write-back, happens inside the mirror.

_VANILLA_ISO: dict = {}


@pytest.fixture(scope='module', autouse=True)
def _vanilla_iso_factory(tmp_path_factory):
    """Hand the mirror builder pytest's own temp factory: its folders are
    pruned by pytest after a few runs. A bare tempfile.mkdtemp here leaked a
    full reference copy into the temp folder on every run (25 of them,
    206 MB, found 2026-11-30)."""
    _VANILLA_ISO.clear()
    _VANILLA_ISO['factory'] = tmp_path_factory
    yield
    _VANILLA_ISO.clear()


def _vanilla_iso_root():
    """The module's private mirror of the reference, built on first use."""
    if 'root' not in _VANILLA_ISO:
        from _project_mirror import mirror_project
        _VANILLA_ISO['root'] = mirror_project(
            _VANILLA, _VANILLA_ISO['factory'].mktemp('vanilla_iso'))
    return _VANILLA_ISO['root']


def _load_vanilla(qapp, tmp_path, monkeypatch, map_name):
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

    from pathlib import Path as _P
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    iso = _vanilla_iso_root()
    src = iso / 'data' / 'maps' / map_name
    dest = tmp_path / map_name
    shutil.copytree(src, dest)
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = _P(iso)
    t._load_map(dest)
    return t, dest


@requires_vanilla
def test_vanilla_harbor_sailor_is_an_ordinary_event(qapp, tmp_path,
                                                    monkeypatch):
    """Was a Raw Page until 2026-12-15 only because its goodbye line is a
    message another map owns. Nothing in it is beyond the command list."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, 'OneIsland_Harbor')
    obj = next(o for o in tab._objects
               if o.get('script') == 'OneIsland_Harbor_EventScript_Sailor')
    assert not obj.get('_raw_mode')


@requires_vanilla
def test_vanilla_door_guard_is_an_ordinary_event(qapp, tmp_path,
                                                 monkeypatch):
    """Was a Raw Page until 2026-12-19: its second page opens with a text
    colour the first page does not set, and a save used to drop it. Editing
    the event now keeps that line."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, 'SaffronCity')
    obj = next(o for o in tab._objects
               if o.get('script') == 'SaffronCity_EventScript_DoorGuardGrunt')
    assert not obj.get('_raw_mode')
    asleep = obj['_pages'][1]['commands']
    assert asleep[0] == ('textcolor', 'NPC_TEXT_COLOR_NEUTRAL')
    before = (d / 'scripts.inc').read_text('utf-8')
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._rebuild_cmd_list([*tab._cmd_tuples[:-1], ('closemessage',),
                           tab._cmd_tuples[-1]])
    tab._mark_dirty()
    tab._on_save()
    after = (d / 'scripts.inc').read_text('utf-8')
    assert after != before
    label = 'SaffronCity_EventScript_DoorGuardAsleep::'
    assert after.split(label)[1].split('::')[0] == \
        before.split(label)[1].split('::')[0]


@requires_vanilla
def test_a_vanilla_event_beyond_the_pipeline_is_a_raw_page(
        qapp, tmp_path, monkeypatch):
    """One of the vanilla events the pipeline still can't round-trip."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch,
                           'PewterCity_Museum_1F')
    obj = next(o for o in tab._objects if o.get('_raw_mode'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    assert tab._right_stack.currentIndex() == 2
    assert f"{obj['script']}::" in tab._raw_view.toPlainText()


@requires_vanilla
def test_vanilla_trainer_tower_sharing_is_identified(qapp, tmp_path,
                                                     monkeypatch):
    """Trainer Tower's trainer scripts are shared across all its floors —
    the classic cross-map case. Touching one must name the other floors."""
    tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, 'TrainerTower_2F')
    obj = next(o for o in tab._objects
               if o.get('script') == 'TrainerTower_EventScript_Owner')
    refs = tab._cross_map_script_users(tab._event_all_labels(obj))
    assert refs, 'the owner script is used well beyond this floor'
    places = [p for sites in refs.values() for p in sites]
    assert any('TrainerTower' in p and '2F' not in p for p in places), (
        f'other floors should be named, got: {places[:6]}')


@requires_vanilla
def test_vanilla_raw_events_survive_selection_and_save(qapp, tmp_path,
                                                       monkeypatch):
    """Select every raw event on real fragile maps, then save: zero bytes
    change. Looking at what the editor can't rebuild never rewrites it.

    Since 2026-11-30 two of these maps (Dotted Hole B1F, Trainer Tower 2F)
    have no Raw Pages any more: their events run scripts ANOTHER MAP owns,
    which used to open as Raw Pages with an EMPTY box and now load as
    ordinary events. They stay in this test on purpose — an event whose
    script lives in someone else's file is exactly the ground where a save
    must not write — so the events selected here are the raw ones AND the
    ones whose script another file owns."""
    iso = _vanilla_iso_root()
    # The whole shared surface a save's write-back can reach: shared
    # script files, the common script blob, and every other map's own
    # files. Viewing raw pages must leave ALL of it alone — this is the
    # assertion that was missing while the write-back quietly rewrote
    # the live reference tree.
    def _shared_state():
        out = {}
        for f in (iso / 'data' / 'scripts').glob('*.inc'):
            out[str(f)] = f.read_bytes()
        es = iso / 'data' / 'event_scripts.s'
        if es.is_file():
            out[str(es)] = es.read_bytes()
        for f in (iso / 'data' / 'maps').glob('*/text.inc'):
            out[str(f)] = f.read_bytes()
        # Borrowed scripts are written back to the map that owns them.
        for f in (iso / 'data' / 'maps').glob('*/scripts.inc'):
            out[str(f)] = f.read_bytes()
        return out

    shared_before = _shared_state()
    for map_name in ('SaffronCity', 'SixIsland_DottedHole_B1F',
                     'TrainerTower_2F', 'ViridianCity'):
        tab, d = _load_vanilla(qapp, tmp_path, monkeypatch, map_name)
        before = {n: (d / n).read_bytes()
                  for n in ('scripts.inc', 'text.inc', 'map.json')
                  if (d / n).is_file()}
        raw_seen = 0
        for i, o in enumerate(tab._objects):
            if (o.get('_raw_mode')
                    or o.get('script') in tab._external_script_labels):
                tab.obj_combo.setCurrentIndex(i)
                tab._display_object(i)
                tab._loading = False
                raw_seen += 1
        assert raw_seen, (
            f'{map_name} should have raw or borrowed-script events')
        tab._on_save()
        for n, b in before.items():
            assert (d / n).read_bytes() == b, (
                f'{map_name}/{n}: viewing raw pages changed bytes')
    shared_after = _shared_state()
    rewritten = [p for p, b in shared_before.items()
                 if shared_after.get(p) != b]
    assert not rewritten, (
        'an untouched save rewrote shared project files: '
        + ', '.join(os.path.basename(p) for p in rewritten[:10]))
