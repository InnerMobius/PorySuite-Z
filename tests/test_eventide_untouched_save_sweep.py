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

Each map is copied to a temp dir before loading, so the swept tree is never
written. The editor's project root stays the real tree so shared/external
script resolution behaves exactly as in the app.
"""
from __future__ import annotations

import os
import shutil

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


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


class _StubMW:
    def __init__(self):
        self.logs: list[str] = []

    def log_message(self, msg, *a, **k):
        self.logs.append(str(msg))

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


@requires_project
def test_every_map_saves_byte_identically_untouched(qapp, tmp_path,
                                                    monkeypatch):
    from pathlib import Path
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
        raising=False)

    from eventide.backend.macro_params import clear_cache
    clear_cache()

    real_root = Path(_PROJECT)
    map_dirs = sorted(
        p for p in (real_root / 'data' / 'maps').iterdir()
        if (p / 'scripts.inc').is_file())
    assert map_dirs, 'no maps found to sweep'

    mw = _StubMW()
    tab = eet.EventEditorTab(mw)
    tab._root_dir = real_root

    broken: list[str] = []
    for src in map_dirs:
        dest = tmp_path / src.name
        shutil.copytree(src, dest)
        before = {n: (dest / n).read_bytes()
                  for n in _FILES if (dest / n).is_file()}
        try:
            tab._load_map(dest)
            tab._on_save()
        except Exception as e:  # a crash is a failure, not a skip
            broken.append(f'{src.name}: load/save raised {e!r}')
            continue
        # No tolerance of any kind: repairs of pre-existing damage are
        # opt-in (the Repair button), never a side effect of saving, so an
        # untouched save may not change one byte — damaged maps included.
        for n, b in before.items():
            if (dest / n).read_bytes() != b:
                broken.append(
                    f'{src.name}/{n}: changed on an untouched save')

    assert not broken, (
        f'{len(broken)} file(s) changed when every map was opened and saved '
        'without edits:\n  ' + '\n  '.join(broken[:40]))
