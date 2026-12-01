"""The write boundary against the real editor, and Qt's own writers.

Companion to tests/test_write_guard.py (read that first). This file needs
the real Qt, so — like every other test file that does — it imports Qt at
the top, into its own import world (see tests/conftest.py).

THE HISTORICAL FAILURE, REPLAYED (2026-11-25). A test copied each map
folder to a temp dir and left the editor's project root on the maintainer's
live game. The editor's shared-script write-back then rewrote real project
files. Here the same shape is built against a stand-in protected project
inside tmp_path: the write must be REFUSED, the project must be
byte-identical afterwards, and the attempt must be on the record.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6 import QtGui  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402

import _write_guard as wg  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def protected(tmp_path, monkeypatch):
    """A stand-in protected project inside tmp_path, with one file in it."""
    root = tmp_path / 'protected_project'
    (root / 'data' / 'scripts').mkdir(parents=True)
    victim = root / 'data' / 'scripts' / 'shared.inc'
    victim.write_bytes(b'Shared_Script::\n\tend\n')
    monkeypatch.setitem(wg.PROTECTED, 'a protected project (self-test)',
                        wg._canon(root))
    return root, victim


@contextlib.contextmanager
def refused():
    """The block must be refused, and the refusal must have been recorded.
    The record is then removed, so this file's own probes do not fail it."""
    mark = len(wg.VIOLATIONS)
    with pytest.raises(wg.SandboxEscapeError):
        yield
    assert len(wg.VIOLATIONS) > mark, 'the refusal was not recorded'
    del wg.VIOLATIONS[mark:]


def _tree(root) -> dict:
    out = {}
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, 'rb') as fh:
                out[os.path.relpath(p, root)] = fh.read()
    return out


# ── 1. Qt's own image writers ────────────────────────────────────────────

def test_qt_image_saves_are_refused(qapp, protected):
    wg.install_qt()
    root, _victim = protected
    target = root / 'data' / 'sprite.png'
    img = QtGui.QImage(4, 4, QtGui.QImage.Format.Format_ARGB32)
    with refused():
        img.save(str(target))
    pix = QtGui.QPixmap(4, 4)
    with refused():
        pix.save(str(target))
    assert not target.exists()


def test_qt_image_saves_inside_the_sandbox_still_work(qapp, tmp_path):
    wg.install_qt()
    img = QtGui.QImage(4, 4, QtGui.QImage.Format.Format_ARGB32)
    assert img.save(str(tmp_path / 'ok.png'))
    assert (tmp_path / 'ok.png').is_file()


# ── 2. the historical failure, replayed against the guard ────────────────

SHARED = (
    'Tutor_EventScript_Guide::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tgoto_if_set FLAG_GOT_PRIZE, Tutor_EventScript_GuideDone\n'
    '\tmsgbox Tutor_Text_Offer\n'
    '\tsetflag FLAG_GOT_PRIZE\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Tutor_EventScript_GuideDone::\n'
    '\tmsgbox Tutor_Text_Done\n'
    '\trelease\n'
    '\tend\n'
)


def _protected_project(root):
    def w(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf-8'))
    w(root / 'asm' / 'macros' / 'event.inc',
      '\t.macro msgbox text:req, type=0\n\t.endm\n')
    plaza = root / 'data' / 'maps' / 'Plaza'
    w(plaza / 'map.json', json.dumps({
        'name': 'Plaza',
        'object_events': [{
            'type': 'object', 'graphics_id': 'OBJ_EVENT_GFX_MAN',
            'x': 1, 'y': 1, 'elevation': 3,
            'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': 'Tutor_EventScript_Guide', 'flag': '0'}],
        'warp_events': [], 'coord_events': [], 'bg_events': []}, indent=2))
    w(plaza / 'scripts.inc', 'Plaza_MapScripts::\n\t.byte 0\n')
    w(plaza / 'text.inc', '\n')
    w(root / 'data' / 'scripts' / 'tutors.inc', SHARED)
    w(root / 'data' / 'text' / 'tutors.inc',
      'Tutor_Text_Offer::\n\t.string "Shall I teach you?$"\n\n'
      'Tutor_Text_Done::\n\t.string "I taught you already.$"\n')
    return plaza


def test_an_editor_rooted_at_a_protected_project_cannot_write_it(
        qapp, tmp_path, monkeypatch):
    """The 2026-11-25 shape exactly: the MAP is a temp copy, the PROJECT
    ROOT is a protected tree. An edit to a shared script makes the editor
    write the shared file back. That write must be refused, the shared
    file must be byte-identical afterwards, and the attempt must be on the
    record."""
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    project = tmp_path / 'protected_project'
    plaza = _protected_project(project)
    work = tmp_path / 'work' / 'Plaza'          # "copied to a temp dir"
    shutil.copytree(plaza, work)
    monkeypatch.setitem(wg.PROTECTED, 'a protected project (self-test)',
                        wg._canon(project))
    before = _tree(project)

    class MW:
        def log_message(self, *a, **k):
            pass

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    tab = eet.EventEditorTab(MW())
    tab._root_dir = project                     # the root left behind
    tab._load_map(work)
    idx = next(i for i, o in enumerate(tab._objects)
               if o.get('script') == 'Tutor_EventScript_Guide')
    tab.obj_combo.setCurrentIndex(idx)
    tab._display_object(idx)
    tab._loading = False
    page = tab._objects[idx]['_pages'][0]
    cmds = list(page['commands'])
    end = next(i for i, c in enumerate(cmds) if c and c[0] == 'end')
    cmds.insert(end, ('setvar', 'VAR_0x8004, 77'))
    page['commands'] = cmds
    tab._display_object(idx)
    tab._loading = False
    tab._mark_dirty()

    mark = len(wg.VIOLATIONS)
    tab._on_save()
    attempts = wg.VIOLATIONS[mark:]
    del wg.VIOLATIONS[mark:]

    assert _tree(project) == before, (
        'the protected project was written through the editor root')
    assert attempts, 'the editor never tried — this test proves nothing'
    shared_dir = wg._canon(project / 'data' / 'scripts')
    assert any(path == shared_dir or path.startswith(shared_dir + os.sep)
               for _kind, path, _api, _stack in attempts), (
        'the refused write was not the shared-script write-back: '
        + ', '.join(sorted({p for _k, p, _a, _s in attempts})))
    assert all('self-test' in kind for kind, _p, _a, _s in attempts)
