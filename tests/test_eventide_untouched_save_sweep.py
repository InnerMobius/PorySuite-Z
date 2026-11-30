"""Open and save EVERY map untouched: not one byte may change.

Phase 0 acceptance test (docs/EVENTIDE_PAGES_REDESIGN_PLAN.md,
verbatim-unless-edited). The earlier whole-project test in
test_eventide_script_roundtrip.py compares whitespace-normalized command
multisets through the parser/writer pair alone; this one drives the REAL
editor — EventEditorTab._load_map → _on_save — over every map in the tree
and requires scripts.inc, text.inc and map.json to come back byte-identical.

The tree swept is the bundled test project at porysuite/pokefirered (skip
when absent). Set EVENTIDE_SWEEP_ROOT to sweep a different compatible
project — e.g. a vanilla FireRed decomp — without editing this file.

ISOLATION (Phase 4 finding): the sweep used to copy each map out but leave
the editor's project root pointing at the LIVE tree for shared/external
script resolution. That tree is shared with the running application and
other sessions, so anything touching it mid-run could flip a result — one
sweep failed inside a larger run and passed in the identical order ever
since, which rules out order dependence and leaves exactly that shared
root as the varying factor. Now the project's text files (scripts, maps,
headers, macros) are mirrored ONCE into a disposable root and the whole
sweep — reads, writes, resolution — happens inside it. Nothing outside the
mirror can influence a result, and nothing in the real tree can be touched
even by a future bug. On failure, the message now carries the first
differing lines, so a one-off result is never undiagnosable again.
"""
from __future__ import annotations

import difflib
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PROJECT = os.environ.get(
    'EVENTIDE_SWEEP_ROOT', os.path.join(_ROOT, 'pokefirered'))
_MAPS = os.path.join(_PROJECT, 'data', 'maps')

requires_project = pytest.mark.skipif(
    not os.path.isdir(_MAPS),
    reason='needs a project tree (porysuite/pokefirered or '
           'EVENTIDE_SWEEP_ROOT)')

_FILES = ('scripts.inc', 'text.inc', 'map.json')

# Everything the editor reads during load/save resolution: script and map
# sources, constants headers, assembler macros. Graphics and binaries are
# never read by the event editor and stay out of the mirror.
_MIRROR = (('data', {'.inc', '.json', '.s', '.pory'}),
           ('include', {'.h'}),
           ('asm', {'.inc', '.s'}))


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope='module')
def iso_root(tmp_path_factory):
    """A disposable mirror of the project's text files — the sweep's whole
    world. Built once per run; the live tree is never read after this."""
    src = Path(_PROJECT)
    if not (src / 'data' / 'maps').is_dir():
        pytest.skip('no project tree to mirror')
    dst = tmp_path_factory.mktemp('sweep_iso_project')
    for sub, exts in _MIRROR:
        base = src / sub
        if not base.is_dir():
            continue
        for p in base.rglob('*'):
            if p.is_file() and p.suffix.lower() in exts:
                q = dst / p.relative_to(src)
                q.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, q)
    return dst


class _StubMW:
    def __init__(self):
        self.logs: list[str] = []

    def log_message(self, msg, *a, **k):
        self.logs.append(str(msg))

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


def _first_diff(before: bytes, after: bytes, limit=6) -> str:
    a = before.decode('utf-8', errors='replace').splitlines()
    b = after.decode('utf-8', errors='replace').splitlines()
    out = []
    for line in difflib.unified_diff(a, b, lineterm='', n=0):
        if line.startswith(('---', '+++')):
            continue
        out.append(line)
        if len(out) >= limit:
            out.append('...')
            break
    return ' | '.join(out)


@requires_project
def test_every_map_saves_byte_identically_untouched(qapp, iso_root,
                                                    monkeypatch):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    from eventide.backend.macro_params import clear_cache
    clear_cache()

    map_dirs = sorted(
        p for p in (iso_root / 'data' / 'maps').iterdir()
        if (p / 'scripts.inc').is_file())
    assert map_dirs, 'no maps found to sweep'

    mw = _StubMW()
    tab = eet.EventEditorTab(mw)
    tab._root_dir = iso_root

    broken: list[str] = []
    for dest in map_dirs:
        before = {n: (dest / n).read_bytes()
                  for n in _FILES if (dest / n).is_file()}
        try:
            tab._load_map(dest)
            tab._on_save()
        except Exception as e:  # a crash is a failure, not a skip
            broken.append(f'{dest.name}: load/save raised {e!r}')
            continue
        # No tolerance of any kind: repairs of pre-existing damage are
        # opt-in (the Repair button), never a side effect of saving, so an
        # untouched save may not change one byte — damaged maps included.
        for n, b in before.items():
            after = (dest / n).read_bytes()
            if after != b:
                broken.append(
                    f'{dest.name}/{n}: changed on an untouched save — '
                    f'{_first_diff(b, after)}')

    assert not broken, (
        f'{len(broken)} file(s) changed when every map was opened and saved '
        'without edits:\n  ' + '\n  '.join(broken[:40]))
