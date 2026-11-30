"""Phase 2 save-safety audit: a failed save must never break the game.

The save touches up to three files (text.inc, scripts.inc, map.json) plus
surgical cleanup. The invariants pinned here, in failure order:

1. No write may TRUNCATE in place: every full-file write goes through
   ``write_file_atomically`` (render to .tmp, swap). Before this, a
   simulated disk-full halfway through writing scripts.inc erased every
   event block after the failure point (probe, 2026-11-26).
2. Write ORDER leaves only harmless orphans, never dangling references:
   text.inc before scripts.inc (a script naming text that never landed
   stops the build), scripts.inc before map.json (a map row naming a
   script that never landed stops the build), cleanup last and swallowed.
3. Progression settings are descriptions read FROM the script — viewing
   them, or flipping between the two choices that save identically, must
   not mark anything edited or re-render an untouched script.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.backend.eventide_utils as eu  # noqa: E402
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
}

SCRIPTS = (
    'Woods_EventScript_Man::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\trelease\n'
    '\tend\n'
)

TEXTS = 'Woods_Text_Hello::\n\t.string "Hi!$"\n'


def _make_tab(qapp, tmp_path, monkeypatch, *, map_data=None):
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
            self.modified = []

        def log_message(self, msg, *a, **k):
            self.logs.append(str(msg))

        def isWindowModified(self):
            return False

        def setWindowModified(self, v):
            self.modified.append(v)

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(
        json.dumps(map_data or MAP, indent=2) + '\n', encoding='utf-8',
        newline='\n')
    (d / 'scripts.inc').write_text(SCRIPTS, encoding='utf-8', newline='\n')
    (d / 'text.inc').write_text(TEXTS, encoding='utf-8', newline='\n')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    mw = _StubMW()
    mw.project_dir = str(tmp_path)
    t = eet.EventEditorTab(mw)
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _files(d):
    return {n: (d / n).read_bytes()
            for n in ('scripts.inc', 'text.inc', 'map.json')}


def _referenced_scripts_exist(d):
    """Every script a map.json row names is defined in scripts.inc."""
    data = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    rows = (data.get('object_events', []) + data.get('coord_events', [])
            + data.get('bg_events', []))
    for row in rows:
        s = str(row.get('script', '') or '')
        if s and s not in ('NULL', '0', '0x0'):
            assert f'{s}::' in text, (
                f'map.json names {s} but scripts.inc does not define it — '
                f'the project cannot link')


# ── 1. nothing truncates in place ────────────────────────────────────────

def test_atomic_write_survives_a_failed_swap(tmp_path):
    p = tmp_path / 'scripts.inc'
    p.write_text('ORIGINAL', encoding='utf-8')
    real = os.replace

    def boom(src, dst):
        raise OSError(28, 'No space left on device')

    try:
        eu.os.replace = boom
        with pytest.raises(OSError):
            eu.write_file_atomically(p, 'NEW CONTENT')
    finally:
        eu.os.replace = real
    assert p.read_text(encoding='utf-8') == 'ORIGINAL'
    assert not (tmp_path / 'scripts.inc.tmp').exists(), 'no leftovers'


def test_disk_full_mid_write_cannot_truncate_scripts(qapp, tmp_path,
                                                     monkeypatch):
    """The 2026-11-26 probe as a regression test: before atomic writes,
    this exact failure erased every event block after the failure point."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before = _files(d)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Woods_EventScript_Man')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._add_list_item(('setflag', 'FLAG_0x123'), -1)
    tab._mark_dirty()

    from pathlib import Path
    real_open = Path.open

    def failing_open(self, mode='r', *a, **k):
        fh = real_open(self, mode, *a, **k)
        if self.name.endswith('.tmp') and 'w' in mode:
            class _F:
                def write(s, data):
                    fh.write(data[:len(data) // 2])
                    fh.flush()
                    raise OSError(28, 'No space left on device')

                def __enter__(s):
                    return s

                def __exit__(s, *aa):
                    fh.close()
                    return False

                def __getattr__(s, name):
                    return getattr(fh, name)
            return _F()
        return fh

    monkeypatch.setattr(Path, 'open', failing_open)
    tab._on_save()      # the error dialog is stubbed out
    monkeypatch.setattr(Path, 'open', real_open)
    assert _files(d) == before, (
        'a disk-full partway through the save changed bytes on disk — '
        'the write was not atomic')
    _referenced_scripts_exist(d)


# ── 2. failure order: orphans, never dangling references ────────────────

def test_mapjson_failure_leaves_no_dangling_reference(qapp, tmp_path,
                                                      monkeypatch):
    """scripts.inc lands, map.json fails: the new script is an orphan
    (harmless); every script map.json still names must exist."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    map_before = (d / 'map.json').read_bytes()
    assert tab._add_new_trigger(7, 9) >= 0

    real = os.replace

    def failing_replace(src, dst):
        if str(dst).endswith('map.json'):
            raise OSError(28, 'No space left on device')
        return real(src, dst)

    monkeypatch.setattr(eet.os, 'replace', failing_replace)
    tab._on_save()
    monkeypatch.setattr(eet.os, 'replace', real)
    assert (d / 'map.json').read_bytes() == map_before, (
        'map.json must be all-or-nothing')
    _referenced_scripts_exist(d)
    # The editor still holds the new trigger, so a retry can succeed.
    assert any(o.get('script') == 'Woods_EventScript_Trigger1'
               for o in tab._objects)
    tab._on_save()
    assert len(json.loads((d / 'map.json').read_text(
        encoding='utf-8'))['coord_events']) == 1, 'the retry lands it'


def test_text_failure_stops_the_save_before_scripts(qapp, tmp_path,
                                                    monkeypatch):
    """A new script referencing new text: if text.inc cannot be written,
    scripts.inc must not be either — a script naming text that never
    landed is an undefined reference that stops the build. (text.inc is
    written FIRST for exactly this reason.)"""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    before = _files(d)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Woods_EventScript_Man')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._register_text('Woods_Text_New', 'Fresh words!$')
    tab._add_list_item(('msgbox', 'Woods_Text_New'), -1)
    tab._mark_dirty()

    def boom(*a, **k):
        raise OSError(13, 'Permission denied')

    monkeypatch.setattr(eu, 'write_text_inc', boom)
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before['scripts.inc'], (
        'scripts.inc referenced Woods_Text_New while text.inc failed — '
        'dangling text reference, build stops')
    assert (d / 'map.json').read_bytes() == before['map.json']


def test_new_stage_script_failure_keeps_map_json_clean(qapp, tmp_path,
                                                       monkeypatch):
    """Creating Page 2 adds a trigger row + a script: if the script write
    fails, the row must not land either."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    assert tab._add_new_trigger(7, 9, run_once=True) >= 0
    tab._on_save()
    before = _files(d)
    tab._on_add_page()      # stage 2

    def boom(*a, **k):
        raise OSError(28, 'No space left on device')

    monkeypatch.setattr(eu, 'write_scripts_inc', boom)
    tab._on_save()
    assert _files(d) == before, (
        'the stage-2 trigger row or script reached disk without the other')
    _referenced_scripts_exist(d)


def test_cleanup_failure_leaves_an_orphan_not_a_crash(qapp, tmp_path,
                                                      monkeypatch):
    """Deleting a stage whose script strip fails: the save still completes
    (map.json row gone), the block stays as a harmless orphan, no error."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    tab._add_new_trigger(7, 9, run_once=True)
    tab._on_add_page()
    tab._on_save()
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    s2 = obj['_stage_rows'][1]['script']
    tab.page_tabs.setCurrentIndex(len(obj['_pages']) - 1)
    tab._on_del_page()

    real = eu.write_file_atomically

    def failing(path, text, newline='\n'):
        if str(path).endswith('scripts.inc') and f'{s2}::' not in text:
            # the strip's rewrite (block removed) — fail it
            raise OSError(13, 'Permission denied')
        return real(path, text, newline=newline)

    monkeypatch.setattr(eu, 'write_file_atomically', failing)
    tab._on_save()
    monkeypatch.setattr(eu, 'write_file_atomically', real)
    coords = json.loads((d / 'map.json').read_text(
        encoding='utf-8'))['coord_events']
    assert len(coords) == 1, 'the deletion itself must land'
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert f'{s2}::' in text, 'the unstripped block stays as an orphan'
    _referenced_scripts_exist(d)


def test_deleting_an_event_keeps_line_endings(qapp, tmp_path, monkeypatch):
    """The strip rewrite used to run every line through newline
    translation, turning the whole file CRLF on Windows."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    tab._add_new_trigger(7, 9)
    tab._on_save()
    tab._load_map(d)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Woods_EventScript_Trigger1')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._on_delete_event()
    tab._on_save()
    raw = (d / 'scripts.inc').read_bytes()
    assert b'\r' not in raw, 'the strip CRLF-translated the whole file'
    assert b'Woods_EventScript_Trigger1::' not in raw


# ── 3. progression settings are read, never invented ────────────────────

def test_flipping_the_two_no_write_choices_edits_nothing(qapp, tmp_path,
                                                         monkeypatch):
    """'Run again' and 'Another event decides' save identically; choosing
    one over the other must not mark the map dirty or rewrite the script."""
    armed_elsewhere = json.loads(json.dumps(MAP))
    armed_elsewhere['coord_events'] = [
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_0x40C1', 'var_value': '2',
         'script': 'Woods_EventScript_Armed'}]
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       map_data=armed_elsewhere)
    (d / 'scripts.inc').write_text(
        SCRIPTS + '\nWoods_EventScript_Armed::\n\tmsgbox '
        'Woods_Text_Hello\n\tend\n',
        encoding='utf-8', newline='\n')
    tab._load_map(d)
    before = _files(d)
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == 'Woods_EventScript_Armed')
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab._refresh_stage_header()
    cur = tab._after_combo.itemData(tab._after_combo.currentIndex())
    assert cur[0] == 'elsewhere', 'a lasting counter nothing writes'
    assert 'identically' in tab._stage_note_lbl.text(), (
        'the ambiguity is stated, not papered over')
    touched_before = set(tab._touched_labels)
    fired = []
    tab.data_changed.connect(lambda: fired.append(1))
    for j in range(tab._after_combo.count()):
        if tab._after_combo.itemData(j)[0] == 'repeat':
            tab._after_combo.setCurrentIndex(j)
            break
    assert not fired, 'a no-write flip must not mark the map edited'
    assert set(tab._touched_labels) == touched_before
    tab._on_save()
    assert _files(d) == before, 'and the save stays byte-identical'


def test_changing_page_2_progression_touches_only_page_2(qapp, tmp_path,
                                                         monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    tab._add_new_trigger(7, 9, run_once=True)
    tab._add_list_item(('setflag', 'FLAG_0x101'), -1)
    tab._mark_dirty()
    tab._on_add_page()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    s1 = obj['_stage_rows'][0]['script']
    block1 = text.split(f'{s1}::')[1].split('\n\n')[0]
    # Reopen; change ONLY page 2's After setting to Never run again.
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    tab.page_tabs.setCurrentIndex(len(obj['_pages']) - 1)
    tab._refresh_stage_header()
    for j in range(tab._after_combo.count()):
        if tab._after_combo.itemData(j)[0] == 'retire':
            tab._after_combo.setCurrentIndex(j)
            break
    assert any(c[0] == 'setvar' and 'VAR_0x4055, 2' in str(c)
               for c in tab._cmd_tuples), 'page 2 retires to value 2'
    tab._on_save()
    text2 = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert block1 in text2, (
        'changing page 2\'s progression rewrote page 1\'s block')
    s2 = obj['_stage_rows'][1]['script']
    assert 'setvar VAR_0x4055, 2' in text2.split(f'{s2}::')[1]


def test_viewing_pages_never_changes_progression(qapp, tmp_path,
                                                 monkeypatch):
    """Open, look at every page of a two-stage event, save: identical."""
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    tab._add_new_trigger(7, 9, run_once=True)
    tab._on_add_page()
    tab._on_save()
    before = _files(d)
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('_stage_rows'))
    i = tab._objects.index(obj)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    for pi in range(tab.page_tabs.count()):
        tab.page_tabs.setCurrentIndex(pi)
        tab._refresh_stage_header()
    tab._on_save()
    assert _files(d) == before
