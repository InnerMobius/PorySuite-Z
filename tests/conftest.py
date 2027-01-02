"""Stop one test file's fake modules reaching the next one.

Eleven files in here import GUI code without a Qt runtime by putting
hand-built stand-ins into ``sys.modules`` — not just ``PyQt6`` but the whole
``ui`` package, ``mainwindow``, and several dialog modules. Twenty-five other
files need the REAL PyQt6.

That works a file at a time and cannot work in one shared process. pytest
imports every test module during collection, before running anything, so by
the time the first test runs ``sys.modules`` holds whatever the last-collected
file left there. Files wanting real Qt get a stand-in; files wanting the
stand-in sometimes get another file's. Measured before this existed:
``pytest tests`` reported 169 failures and 135 errors, while the same tests run
one file at a time were 981 passed, 0 failed.

The stubs are installed with ``setdefault``, so they are deliberately polite —
they only fill a gap. The problem is purely that the gap stays filled.

So: snapshot the sensitive parts of ``sys.modules`` around each test module's
import, and put them back afterwards. Anything the module added is removed and
anything it replaced is restored, which leaves the next module to import into
the same clean state it would have had on its own. The test module itself
keeps direct references to whatever it imported, so its own tests are
unaffected by the cleanup.

This is not as thorough as a process per file (``pytest-forked``, or
``pytest-xdist --dist loadfile``), which is the usual answer. It needs no
plugin, which is why it is here.
"""

import importlib.util
import os
import sys

import pytest


def _path_for_the_run() -> str:
    """PATH as every test file and every test is given it.

    `PyQt6/__init__.py` puts its own Qt folder at the front of PATH each time
    it is imported. The isolation below makes many files import it afresh, so
    PATH grew all through a full run until it passed the 32767 characters
    Windows allows a variable; after that no child process (mid2agb, make,
    git) could start and PyQt6 itself could not be imported (2026-12-15).

    So PATH gets that folder once, here, and is put back to exactly this
    after every import and every test. `find_spec` only locates the package;
    it does not import it.
    """
    path = os.environ.get('PATH', '')
    try:
        spec = importlib.util.find_spec('PyQt6')
    except (ImportError, ValueError):
        spec = None
    if spec is not None and spec.origin:
        qt = os.path.join(os.path.dirname(spec.origin), 'Qt6', 'bin')
        if (os.path.isfile(os.path.join(qt, 'Qt6Core.dll'))
                and qt not in path.split(os.pathsep)):
            path = qt + os.pathsep + path
    return path


_RUN_PATH = _path_for_the_run()
os.environ['PATH'] = _RUN_PATH


def _restore_path() -> None:
    if os.environ.get('PATH') != _RUN_PATH:
        os.environ['PATH'] = _RUN_PATH


class _SharedDllDirectory:
    """What `os.add_dll_directory` returns here: the folder is shared by the
    whole run, so closing one caller's handle leaves it in place."""

    def __init__(self, path):
        self.path = path

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def _add_each_dll_directory_once() -> None:
    """The same leak's second half. That same PyQt6 code also registers the
    folder with Windows' DLL search on every import, and Windows caps that
    list too: with PATH fixed, a full run got a little further and then every
    fresh PyQt6 import failed with WinError 206. A folder already registered
    does not need registering again."""
    real = getattr(os, 'add_dll_directory', None)
    if real is None:                      # not Windows
        return
    added = set()

    def add_dll_directory(path):
        key = os.path.normcase(os.path.abspath(path))
        if key not in added:
            real(path)
            added.add(key)
        return _SharedDllDirectory(path)

    os.add_dll_directory = add_dll_directory


_add_each_dll_directory_once()


#: Exactly the namespaces the stub files stand in for, and nothing else.
#:
#: Scope matters in both directions. Too little and a stub survives into the
#: next file. Too much and modules nobody faked get evicted and re-imported
#: with fresh class-level state, so a test reading what another file set up
#: finds an empty list — 10 tests failed that way when `eventide` was in here,
#: and `eventide` is never faked by anything.
_VOLATILE_PREFIXES = (
    'PyQt6',
    'ui',
    'core',
)

#: Bare module names the stub files inject, which belong to the same problem
#: but do not sit under a package prefix.
_VOLATILE_NAMES = frozenset({
    'mainwindow',
    'app_util',
    'newproject',
    'exportingwindow',
    'plugininfodialog',
    'local_env',
    'git_push_errors',
    'battle_anim_data',
    'battle_anim_script',
    'battle_anim_tasks',
    'battle_anim_vm',
    'battle_mon_ref',
    # Imported bare (`import suppress_dialog`) by the app; a stub-world file
    # left a copy bound to the fake QSettings, and a real-Qt file then failed
    # on `QSettings.sync()` (2 full-suite errors, 2026-12-04).
    'suppress_dialog',
})


def _is_volatile(name: str) -> bool:
    if name in _VOLATILE_NAMES:
        return True
    return any(name == p or name.startswith(p + '.')
               for p in _VOLATILE_PREFIXES)


def _snapshot() -> tuple:
    """Everything a test module can change that another one would feel.

    `sys.meta_path` matters as much as `sys.modules` here: the stub helper
    installs an import finder that MANUFACTURES any `PyQt6.Qt*` module on
    demand. Clearing sys.modules alone achieves nothing while that finder is
    still in place — the next `from PyQt6.QtWidgets import ...` simply has
    another fake made for it. That is why cleaning only sys.modules left a
    real-Qt file still holding a stand-in QApplication.
    """
    return ({k: v for k, v in sys.modules.items() if _is_volatile(k)},
            list(sys.meta_path))


def _restore(before: tuple) -> None:
    """Undo this module's additions and replacements, leave everything else."""
    mods, meta = before
    for name in [k for k in sys.modules if _is_volatile(k)]:
        if name not in mods:
            del sys.modules[name]                 # it added this
        elif sys.modules[name] is not mods[name]:
            sys.modules[name] = mods[name]        # it replaced this
    for name, mod in mods.items():                # it deleted this
        sys.modules.setdefault(name, mod)
    if sys.meta_path != meta:
        sys.meta_path[:] = meta


#: Module node id -> the volatile world that module created while importing.
_ENVS: dict = {}


class _IsolatedModule(pytest.Module):
    """A test module that imports into its own world and gives it back.

    `_getobj` is where pytest actually imports the file. It was
    `_importtestmodule` in older pytest; overriding that name silently does
    nothing here, which looks exactly like the isolation not working.

    The import is bracketed rather than just cleaned up afterwards. Clearing
    the stubs straight after the import is not enough, because the module's
    TESTS run later — pytest imports everything during collection and only
    then starts running — so a file would find the stubs it set up gone by the
    time it needed them. Five tests failed that way, including when run alone.

    So the state each module creates is kept, and swapped back in around that
    module's own tests.
    """

    def _getobj(self):
        before = _snapshot()
        try:
            return super()._getobj()
        finally:
            _ENVS[self.nodeid] = _snapshot()
            _restore(before)
            _restore_path()


def pytest_pycollect_makemodule(module_path, parent):
    return _IsolatedModule.from_parent(parent, path=module_path)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    """Run each test in the world its own file imported into."""
    module = item.getparent(pytest.Module)
    env = _ENVS.get(module.nodeid) if module is not None else None
    if env is None:
        try:
            yield
        finally:
            _restore_path()
        return
    saved = _snapshot()
    _restore(env)
    try:
        yield
        if nextitem is None or nextitem.getparent(pytest.Module) is not module:
            _drop_watching_windows()
    finally:
        _restore(saved)
        _restore_path()


# ═══════════════════════════════════════════════════════════════════════════
# The write boundary — tests cannot write outside their sandbox.
# ═══════════════════════════════════════════════════════════════════════════
#
# Read tests/_write_guard.py for the why (a "copied each map to a temp dir"
# test rewrote the maintainer's LIVE game through the editor's shared-file
# write-back) and for what each layer can and cannot see.
#
# Installed at import, before pytest collects anything: a test file that
# writes while it is being IMPORTED is refused too.

import os as _os

try:
    import _write_guard
except ImportError:                       # run from an unusual rootdir
    sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import _write_guard

_write_guard.install()

# Every file the APP writes for itself — module logs (eventide.log,
# sound_editor.log, ...), the per-project cache, settings.ini, the project
# list — goes to a throwaway folder for the whole run (core/app_info.py
# `state_path`). Set before any test module imports the app: several logs
# are opened at import time, two of them in overwrite mode, and used to
# append to — or wipe — the log of the app the user had open. Forced, not
# defaulted: a test run must never use the real app's state.
import tempfile as _tempfile

# ONE temp folder per run holds everything the tests make with `tempfile`
# (mkdtemp, NamedTemporaryFile, ...) and is removed when the run ends. Tests
# that cleaned up after themselves with rmtree(ignore_errors=True) were
# silently leaving folders behind (a child process still holding one, git's
# read-only object files): 2000+ porysuite_sync_ folders, 25 full reference
# copies, ~560 MB, found 2026-11-30. The write guard's allowed root is the
# SYSTEM temp folder, captured before this line, so this changes nothing
# about what is allowed.
_RUN_TMP = _tempfile.mkdtemp(prefix='porysuite-tests-')
_tempfile.tempdir = _RUN_TMP
_STATE_DIR = _tempfile.mkdtemp(prefix='app-state-')
_os.environ['PORYSUITE_STATE_DIR'] = _STATE_DIR
# A real "Saved <map>." box would wait for a click that never comes. Tests
# start with it hidden ("Don't show again"), in the throwaway settings only;
# tests/test_eventide_saved_message.py turns it back on to test it.
with open(_os.path.join(_STATE_DIR, 'settings.ini'), 'w',
          encoding='utf-8') as _fh:
    _fh.write('[suppress]\neventide_map_saved=true\n')

#: Protected-tree differences found at a test-file boundary:
#: (test file, [differences]).
_TREE_CHANGES: list = []
_tree_state: dict = {}


#: The before-and-after file-integrity check (layer 3, tests/_write_guard.py):
#: sha256 of every file in the live game, the reference and the app folder,
#: taken when the run starts and again when it ends. ALWAYS ON, on purpose —
#: it is the check that answers "did this run touch anything nobody told it
#: to?", which is how the 2026-11 damage to the game went unnoticed.
_INTEGRITY: dict = {}


def pytest_sessionstart(session):
    _tree_state['snap'] = _write_guard.snapshot_protected()
    _tree_state['seen'] = 0
    _INTEGRITY['before'] = _write_guard.snapshot_protected(content=True)


def _format_violations(items) -> str:
    lines = []
    for kind, path, api, stack in items:
        lines.append(f'  {api} -> {path}\n      ({kind})')
        tail = [l for l in stack.strip().splitlines() if l.strip()][-6:]
        lines.extend('      ' + l for l in tail)
    return '\n'.join(lines)


@pytest.fixture(autouse=True)
def _write_boundary():
    """Every test: fail it if it tried to write outside the sandbox, even
    when the code under test swallowed the refusal."""
    _write_guard.install_qt()
    mark = len(_write_guard.VIOLATIONS)
    yield
    new = _write_guard.VIOLATIONS[mark:]
    if new and _write_guard.MODE != 'report':
        pytest.fail(
            f'{len(new)} write(s) outside the test sandbox were refused:\n'
            + _format_violations(new), pytrace=False)


# ── nothing may wait for a click ───────────────────────────────────────────
# A full run stood still for hours on 2027-01-01: a Piano Roll window
# one file had left open noticed, during ANOTHER file's tests, that its song
# folder was gone, and asked "Reload it here?" with nobody to answer.

def _real_qt(name):
    """The loaded PyQt6.<name>, or None (not loaded, or a stand-in)."""
    mod = sys.modules.get('PyQt6.' + name)
    return mod if getattr(mod, '__file__', None) else None


#: How long a dialog may wait for an answer before the test fails.
DIALOG_LIMIT_SECONDS = 20


@pytest.fixture(autouse=True)
def _no_waiting_dialog():
    """Every test: a dialog nobody answers is dismissed, and fails the test
    with the dialog's text instead of stopping the run."""
    import time
    core, widgets = _real_qt('QtCore'), _real_qt('QtWidgets')
    app = widgets.QApplication.instance() if core and widgets else None
    if app is None:
        yield
        return
    stuck, seen = [], [None, 0.0]

    def look():
        try:
            box = widgets.QApplication.activeModalWidget()
            if box is None or box is not seen[0]:
                seen[:] = [box, time.monotonic()]
            elif time.monotonic() - seen[1] > DIALOG_LIMIT_SECONDS:
                text = box.text() if hasattr(box, 'text') else ''
                stuck.append(f'{type(box).__name__} "{box.windowTitle()}" '
                             f'{text}'.strip())
                seen[:] = [None, 0.0]
                box.done(0) if hasattr(box, 'done') else box.close()
        except RuntimeError:              # the dialog is already gone
            seen[:] = [None, 0.0]

    timer = core.QTimer()
    timer.timeout.connect(look)
    timer.start(1000)
    yield
    timer.stop()
    if stuck:
        pytest.fail('a dialog waited for an answer nobody could give (it may '
                    'belong to a window an earlier test left open):\n  '
                    + '\n  '.join(stuck), pytrace=False)


def _drop_watching_windows():
    """Destroy the windows a test file left behind that watch a folder."""
    core, widgets = _real_qt('QtCore'), _real_qt('QtWidgets')
    if not core or not widgets or widgets.QApplication.instance() is None:
        return
    for win in widgets.QApplication.topLevelWidgets():
        try:
            if not win.findChildren(core.QFileSystemWatcher):
                continue
            win.deleteLater()
            core.QCoreApplication.sendPostedEvents(
                win, core.QEvent.Type.DeferredDelete.value)
        except RuntimeError:
            continue                      # went with the window that owned it


def pytest_runtest_teardown(item, nextitem):
    """At each test-FILE boundary, re-scan the protected project trees.

    This is the layer that sees what the Python wrappers cannot: Qt's C++
    writers, child processes, C extensions. It detects; it cannot prevent.
    """
    this = item.getparent(pytest.Module)
    nxt = nextitem.getparent(pytest.Module) if nextitem is not None else None
    if nxt is not None and this is not None and nxt.nodeid == this.nodeid:
        return
    before = _tree_state.get('snap')
    if before is None:
        return
    after = _write_guard.snapshot_protected()
    changes = _write_guard.diff_snapshots(before, after)
    _tree_state['snap'] = after
    if changes:
        where = this.nodeid if this is not None else item.nodeid
        _TREE_CHANGES.append((where, changes))
        if _write_guard.MODE != 'report':
            pytest.fail(
                f'PROTECTED FILES CHANGED while {where} ran (by one of its '
                f'tests, or by something else running at the same time):\n  '
                + '\n  '.join(changes[:40]), pytrace=False)


def pytest_sessionfinish(session, exitstatus):
    """Violations outside any single test (import time, shared fixtures)
    still fail the run."""
    import logging as _logging
    import shutil as _shutil
    # The app's module logs still hold their files open, and Windows will not
    # delete an open file: close every handler writing into the state folder
    # first, so each run leaves nothing behind in the temp folder.
    _prefix = _os.path.normcase(_os.path.abspath(_STATE_DIR))
    for _lg in [_logging.getLogger()] + [
            l for l in _logging.Logger.manager.loggerDict.values()
            if isinstance(l, _logging.Logger)]:
        for _h in list(_lg.handlers):
            _f = getattr(_h, 'baseFilename', None)
            if _f and _os.path.normcase(_f).startswith(_prefix):
                _lg.removeHandler(_h)
                _h.close()

    def _force(func, path, _exc):
        # git marks its object files read-only; Windows refuses to delete
        # those until the bit is cleared.
        try:
            _os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass
    _shutil.rmtree(_RUN_TMP, onexc=_force)

    before = _INTEGRITY.get('before')
    if before is not None:
        after = _write_guard.snapshot_protected(content=True)
        _INTEGRITY['changes'] = _write_guard.diff_snapshots(before, after)
        _INTEGRITY['counts'] = {label: len(files)
                                for label, files in after.items()}
        # Fails the run in EVERY mode, census included: a changed protected
        # file is the outcome this whole guard exists to rule out.
        if _INTEGRITY['changes'] and session.exitstatus == 0:
            session.exitstatus = 1

    log = _os.environ.get('PORYSUITE_WRITE_GUARD_LOG')
    if log:
        import json as _json
        with open(log, 'w', encoding='utf-8') as fh:
            _json.dump({'violations': _write_guard.VIOLATIONS,
                        'tree_changes': _TREE_CHANGES,
                        'integrity_changes': _INTEGRITY.get('changes', []),
                        'integrity_counts': _INTEGRITY.get('counts', {})},
                       fh, indent=1)
    if _write_guard.MODE == 'report':
        return
    if (_write_guard.VIOLATIONS or _TREE_CHANGES) and session.exitstatus == 0:
        session.exitstatus = 1


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    tr = terminalreporter
    v = _write_guard.VIOLATIONS
    if v:
        tr.section('WRITES OUTSIDE THE TEST SANDBOX', sep='!', red=True,
                   bold=True)
        tr.write_line(
            f'{len(v)} attempt(s). Mode: {_write_guard.MODE} '
            f'({"refused" if _write_guard.MODE != "report" else "RECORDED ONLY, NOT REFUSED"}).')
        seen: dict = {}
        for kind, path, api, _stack in v:
            seen.setdefault((kind, path), []).append(api)
        for (kind, path), apis in sorted(seen.items()):
            tr.write_line(f'  {path}  [{kind}]  x{len(apis)}  via {apis[0]}')
    if _TREE_CHANGES:
        tr.section('PROTECTED PROJECT FILES CHANGED DURING THE RUN', sep='!',
                   red=True, bold=True)
        for where, changes in _TREE_CHANGES:
            tr.write_line(f'  during {where}:')
            for c in changes[:40]:
                tr.write_line(f'      {c}')

    # Printed on EVERY run, pass or fail, so its absence is noticeable.
    changes = _INTEGRITY.get('changes')
    counts = _INTEGRITY.get('counts', {})
    if changes is None:
        return
    total = sum(counts.values())
    if changes:
        tr.section('FILE INTEGRITY: FILES CHANGED BY THIS RUN', sep='!',
                   red=True, bold=True)
        tr.write_line(
            f'{len(changes)} file(s) differ between the start and the end of '
            f'the run (sha256 of every byte). Something this run started — or '
            f'something running at the same time (the app, a build, another '
            f'session) — changed them:')
        for c in changes[:200]:
            tr.write_line(f'  {c}')
        if len(changes) > 200:
            tr.write_line(f'  ... and {len(changes) - 200} more')
    else:
        tr.write_line(
            f'FILE INTEGRITY: {total} files hashed before and after the run '
            f'(' + ', '.join(f'{label} {n}' for label, n in counts.items())
            + ') - none changed.', green=True, bold=True)


@pytest.fixture(scope='module')
def vanilla_mirror(tmp_path_factory):
    """A private, writable copy of the read-only reference's script surface
    (tests/_project_mirror.py). One per test module. An editor under test
    is rooted HERE, never at the reference itself."""
    import _project_mirror as pm
    if not pm.has_vanilla():
        pytest.skip('needs the vanilla FireRed reference tree')
    return pm.mirror_project(pm.VANILLA,
                             tmp_path_factory.mktemp('vanilla_mirror'))
