"""The hard write boundary for automated tests.

WHY THIS EXISTS. On 2026-11-25 a test that "copied each map to a temp dir"
left the editor's project root pointing at the maintainer's LIVE game. The
editor's shared-script write-back then rewrote files in the real project,
deleting 19 condition lines that were later committed as if they were work.
The same pattern damaged the read-only reference project. Nothing failed.
Every test passed.

A test is not isolated because its primary files are temporary. It is
isolated when it CANNOT write anywhere else. This module enforces that
with two independent layers, and a third file tests them.

LAYER 1 — refuse the write. While pytest runs, Python's file-writing entry
points are wrapped. A write whose real, canonical target is not inside an
allowed scratch root raises ``SandboxEscapeError`` BEFORE anything is
written, so a protected file is never left damaged, and the attempt is
recorded so the test fails even when the application swallows the
exception (application code is full of ``except Exception``).

    allowed    the system temp folder (pytest's own tmp_path lives there),
               bytecode/pytest caches inside the repository, and anything
               listed in PORYSUITE_TEST_WRITE_ROOTS
    protected  the live game, the read-only reference project and its
               parent folder: named explicitly so the failure says which
    refused    EVERYTHING ELSE. Default deny. The repository itself, the
               user's home, any other project on the machine.

LAYER 2 — notice anything layer 1 could not see. Layer 1 only sees Python.
A write made by Qt's C++ file classes, by a child process, or by a C
extension goes around it. So the protected trees AND the application folder
(minus the app's own logs/cache/settings, which a running PorySuite writes)
are also scanned (size and modification time of every file, new and deleted
files included) at the start of the run and again at every test-file
boundary. A difference fails
the run and names the test file it happened in.

LAYER 3 — prove it at the end. The same trees are hashed (sha256 of every
file's bytes) when the run starts and again when it ends, and any file
that is new, gone or different fails the run, listed by name. This is the
before-and-after integrity check: it does not depend on the wrappers having
seen the write, nor on sizes or timestamps changing, so it catches what
layers 1 and 2 cannot (a C extension, a child process, a same-size rewrite
with its old timestamp put back). It costs about 4 s at each end.
It still DETECTS rather than prevents, and it cannot tell a test's change
from one made by something else during the run (the running app, another
session, a build) — those are reported too, and that is the safe direction.

LIMITS — stated, not hidden.
* Layer 2 DETECTS, it cannot PREVENT. A write that bypasses layer 1 has
  already happened when it is reported. Nothing here restores the file.
* Layer 2 compares size and mtime, not content, so a same-size rewrite that
  also restores the old timestamp is missed THERE — layer 3 catches it, but
  only at the end of the run, not at the test file that did it.
* A change made to a protected tree by something ELSE during the run (the
  running application, another session) is reported too. That is noise in
  the safe direction.
* Of Qt's writers only ``QImage.save`` and ``QPixmap.save`` are wrapped.
  ``QFile``/``QSaveFile``/``QSettings`` files and every other C++ writer
  are layer 2's job: detected after the fact, not prevented.
* The Windows registry (default QSettings) is not a file and is not
  covered. (The app's own QSettings use an INI file built from
  ``get_settings_path()``, which tests redirect via PORYSUITE_STATE_DIR.)
* Child processes are checked only for WHERE they are pointed (working
  folder, -C/--directory/--work-tree, protected paths in a shell string).
  One started in the sandbox that writes to a protected path it was merely
  GIVEN as an argument is not refused; layer 2 detects it afterwards.
* Code that bound a writer before this module was installed
  (``from os import replace`` at import time) holds the unguarded original.
  None existed in core/ui/eventide/tests on 2026-11-30 (checked by grep).
* This is active ONLY inside pytest. The application never imports it.
"""
from __future__ import annotations

import builtins
import hashlib
import io
import os
import pathlib
import shutil
import sys
import tempfile
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))


def _canon(path) -> str:
    """The real target of *path*: absolute, symlinks/junctions and ``..``
    resolved, Windows short names expanded, case folded where the file
    system folds it."""
    p = os.fspath(path)
    if isinstance(p, bytes):
        p = os.fsdecode(p)
    return os.path.normcase(os.path.realpath(p))


REPO_ROOT = _canon(os.path.dirname(_HERE))
LIVE_GAME = _canon(os.path.join(REPO_ROOT, 'pokefirered'))
REFERENCE = _canon(os.environ.get(
    'EVENTIDE_VANILLA_ROOT', r'C:\GBA\READONLYREFERENCE\pokefirered'))

#: label -> root. Named so a failure says WHICH protected tree was hit.
PROTECTED: dict = {
    'the LIVE GAME project': LIVE_GAME,
    'the READ-ONLY reference project': REFERENCE,
}
# The reference's parent folder exists only to hold read-only material.
if os.path.basename(os.path.dirname(REFERENCE)).upper().startswith('READONLY'):
    PROTECTED['the READ-ONLY reference folder'] = _canon(
        os.path.dirname(REFERENCE))
_sweep = os.environ.get('EVENTIDE_SWEEP_ROOT')
if _sweep:
    PROTECTED['the project named by EVENTIDE_SWEEP_ROOT'] = _canon(_sweep)

ALLOWED_ROOTS: list = [_canon(tempfile.gettempdir())]
for _extra in os.environ.get('PORYSUITE_TEST_WRITE_ROOTS', '').split(
        os.pathsep):
    if _extra.strip():
        ALLOWED_ROOTS.append(_canon(_extra.strip()))

#: Folder names that are caches wherever they sit inside the repository.
_CACHE_DIR_NAMES = frozenset({'__pycache__', '.pytest_cache'})

#: Every refused write, in order: (kind, canonical path, api, stack).
VIOLATIONS: list = []

#: 'enforce' refuses and records. 'report' only records (for a census).
MODE = os.environ.get('PORYSUITE_WRITE_GUARD', 'enforce').strip().lower()


class SandboxEscapeError(PermissionError):
    """A test tried to write outside its sandbox. Raised BEFORE the write."""


def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip('\\/') + os.sep)


def _is_device(path: str) -> bool:
    name = os.path.basename(path).lower()
    return (name in ('nul', 'con', 'null')
            or path.lower() in ('\\\\.\\nul', '/dev/null', '\\\\.\\con'))


def classify(path) -> tuple:
    """``(allowed, kind, canonical)`` for a would-be write to *path*."""
    try:
        c = _canon(path)
    except (TypeError, ValueError, OSError):
        return True, 'unresolvable', str(path)
    if _is_device(c):
        return True, 'device', c
    for label, root in PROTECTED.items():
        if _under(c, root):
            return False, label, c
    for root in ALLOWED_ROOTS:
        if _under(c, root):
            return True, 'scratch', c
    if _under(c, REPO_ROOT):
        rel = c[len(REPO_ROOT):].strip('\\/')
        if _CACHE_DIR_NAMES & set(rel.replace('\\', '/').split('/')):
            return True, 'cache', c
        return False, 'the PorySuite repository itself', c
    return False, 'a location outside every sandbox', c


def check(path, api: str) -> None:
    """Refuse a write to *path* unless it is inside the sandbox."""
    if isinstance(path, int):          # an already-open descriptor
        return
    allowed, kind, canon = classify(path)
    if allowed:
        return
    stack = ''.join(traceback.format_stack(limit=14)[:-2])
    VIOLATIONS.append((kind, canon, api, stack))
    if MODE == 'report':
        return
    raise SandboxEscapeError(
        f'TEST SANDBOX ESCAPE: {api} would write to {canon} '
        f'— that is {kind}. Automated tests may write only inside the '
        f'system temp folder. Point the code under test at a project you '
        f'built in tmp_path (ALL of its roots, shared files included).')


# ───────────────────────── layer 1: the wrappers ─────────────────────────

_WRITE_CHARS = frozenset('wax+')
_installed = False
_originals: dict = {}


def _writes(mode) -> bool:
    return bool(_WRITE_CHARS & set(str(mode or 'r')))


def _wrap_open(real):
    def guarded_open(file, mode='r', *args, **kwargs):
        if _writes(mode):
            check(file, f'open(mode={mode!r})')
        return real(file, mode, *args, **kwargs)
    guarded_open.__wrapped__ = real
    return guarded_open


def _wrap_os_open(real):
    write_bits = (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
                  | os.O_APPEND)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & write_bits:
            check(path, 'os.open(write)')
        return real(path, flags, *args, **kwargs)
    guarded_os_open.__wrapped__ = real
    return guarded_os_open


def _wrap_paths(real, api, positions):
    """Wrap a function whose path arguments sit at *positions*."""
    names = {0: ('path', 'src', 'file', 'name', 'target'),
             1: ('dst', 'dest', 'link_name')}

    def guarded(*args, **kwargs):
        for pos in positions:
            if pos < len(args):
                check(args[pos], api)
            else:
                for key in names.get(pos, ()):
                    if key in kwargs:
                        check(kwargs[key], api)
                        break
        return real(*args, **kwargs)
    guarded.__wrapped__ = real
    guarded.__name__ = getattr(real, '__name__', api)
    return guarded


def _wrap_method(cls, name, api, also_arg=False):
    """Wrap ``cls.name`` so the path object itself (and optionally its
    first argument, a destination) is checked."""
    real = getattr(cls, name, None)
    if real is None:
        return
    _originals[(cls, name)] = real

    def guarded(self, *args, **kwargs):
        if name == 'open':
            mode = args[0] if args else kwargs.get('mode', 'r')
            if _writes(mode):
                check(self, f'Path.open(mode={mode!r})')
        else:
            check(self, api)
            if also_arg and args:
                check(args[0], api)
        return real(self, *args, **kwargs)
    guarded.__wrapped__ = real
    guarded.__name__ = name
    setattr(cls, name, guarded)


def install() -> None:
    """Wrap Python's writers. Idempotent."""
    global _installed
    if _installed:
        return
    _installed = True

    _originals['open'] = builtins.open
    guarded = _wrap_open(builtins.open)
    builtins.open = guarded
    io.open = guarded

    for name, positions in (
            ('remove', (0,)), ('unlink', (0,)), ('rmdir', (0,)),
            ('mkdir', (0,)), ('truncate', (0,)), ('utime', (0,)),
            ('rename', (0, 1)), ('replace', (0, 1)), ('renames', (0, 1)),
            ('link', (1,)), ('symlink', (1,))):
        real = getattr(os, name, None)
        if real is not None:
            _originals[('os', name)] = real
            setattr(os, name, _wrap_paths(real, f'os.{name}', positions))
    _originals[('os', 'open')] = os.open
    os.open = _wrap_os_open(os.open)

    for name, positions in (
            ('copyfile', (1,)), ('copy', (1,)), ('copy2', (1,)),
            ('copytree', (1,)), ('move', (0, 1)), ('rmtree', (0,))):
        real = getattr(shutil, name)
        _originals[('shutil', name)] = real
        setattr(shutil, name, _wrap_paths(real, f'shutil.{name}', positions))

    P = pathlib.Path
    _wrap_method(P, 'open', 'Path.open')
    for name in ('write_text', 'write_bytes', 'touch', 'unlink', 'mkdir',
                 'rmdir'):
        _wrap_method(P, name, f'Path.{name}')
    for name in ('rename', 'replace', 'symlink_to', 'hardlink_to',
                 'move', 'move_into', 'copy', 'copy_into'):
        _wrap_method(P, name, f'Path.{name}', also_arg=True)

    _install_subprocess()


# ───────────────────── layer 1b: child processes ─────────────────────
#
# A child process (make, sh, git, a .bat) writes with its own C runtime, so
# none of the wrappers above can see it. What CAN be checked before it starts
# is WHERE it is pointed: its working folder and every absolute path in its
# arguments. A child aimed at a protected project is refused unless it is a
# read-only git command. Child processes aimed at the repository or at tools
# elsewhere on the machine are allowed (tests run make.exe, git log on the
# repository...); what such a child writes is layer 2's job.

#: git subcommands that do not modify the work tree. (`status` may refresh
#: `.git/index`; `.git` is outside what this guard protects.)
_READONLY_GIT = frozenset({
    'log', 'show', 'diff', 'status', 'ls-files', 'ls-tree', 'rev-parse',
    'cat-file', 'grep', 'blame', 'describe', 'rev-list', 'merge-base',
    'check-ignore', 'version', '--version', 'shortlog', 'name-rev'})
_GIT_OPTS_WITH_VALUE = frozenset({'-C', '-c', '--git-dir', '--work-tree',
                                  '--namespace'})


def protected_label(path):
    """The label of the protected tree *path* is in, else ``None``."""
    try:
        c = _canon(path)
    except (TypeError, ValueError, OSError):
        return None
    for label, root in PROTECTED.items():
        if _under(c, root):
            return label
    return None


def _is_readonly_git(argv: list) -> bool:
    if not argv or os.path.splitext(os.path.basename(
            str(argv[0])))[0].lower() != 'git':
        return False
    i = 1
    while i < len(argv):
        a = str(argv[i])
        if a in _GIT_OPTS_WITH_VALUE:
            i += 2
        elif a.startswith('-') and a != '--version':
            i += 1
        else:
            break
    return i < len(argv) and str(argv[i]) in _READONLY_GIT


#: Options that move where a tool WORKS (make -C, git -C, --work-tree).
_WORKDIR_OPTS = frozenset({'-C', '--directory', '--work-tree', '--git-dir'})


def check_process(args, cwd, api: str) -> None:
    """Refuse to START a child process that would WORK inside a protected
    project: its working folder, or a ``-C``/``--directory``/``--work-tree``
    option, is there. A path merely NAMED in an argument list (a copy
    source, a link target, a file to read) is not refused: it cannot be told
    apart from a read, and building a fixture FROM a project is legitimate.
    A shell STRING cannot be parsed, so any protected path in one is
    refused."""
    targets = [cwd if cwd is not None else os.getcwd()]
    if isinstance(args, (str, bytes)):
        text = os.fsdecode(args)
        argv = text.split()
        targets.extend(root for root in PROTECTED.values()
                       if root in os.path.normcase(text))
    else:
        argv = [os.fsdecode(a) if isinstance(a, bytes) else str(a)
                for a in (args or [])]
        for i, a in enumerate(argv[1:], 1):
            if a in _WORKDIR_OPTS and i + 1 < len(argv):
                targets.append(argv[i + 1])
            elif '=' in a and a.split('=', 1)[0] in _WORKDIR_OPTS:
                targets.append(a.split('=', 1)[1])
    for t in targets:
        label = protected_label(t)
        if label is None or _is_readonly_git(argv):
            continue
        stack = ''.join(traceback.format_stack(limit=14)[:-2])
        VIOLATIONS.append((label, _canon(t), api, stack))
        if MODE == 'report':
            return
        raise SandboxEscapeError(
            f'TEST SANDBOX ESCAPE: {api} would start {argv[:3]} aimed at '
            f'{_canon(t)} — that is {label}. A child process cannot be '
            f'watched once it runs. Point it at a copy in tmp_path.')


def _install_subprocess() -> None:
    import subprocess
    real_init = subprocess.Popen.__init__
    _originals[('subprocess', 'Popen.__init__')] = real_init

    def guarded_init(self, args, *a, **kw):
        cwd = kw.get('cwd')
        if cwd is None and len(a) >= 9:      # positional cwd (rare)
            cwd = a[8]
        check_process(args, cwd, 'subprocess.Popen')
        return real_init(self, args, *a, **kw)
    guarded_init.__wrapped__ = real_init
    subprocess.Popen.__init__ = guarded_init

    real_system = os.system
    _originals[('os', 'system')] = real_system

    def guarded_system(command):
        check_process(command, None, 'os.system')
        return real_system(command)
    guarded_system.__wrapped__ = real_system
    os.system = guarded_system


def install_qt() -> None:
    """Wrap the Qt image writers of whichever REAL Qt is loaded. Called
    before each test: Qt may be imported late, and some test files run on
    a stand-in Qt that has nothing to wrap.

    Only plain (non-virtual) methods are wrapped. ``QFile.open`` was tried
    and removed: it is a C++ virtual, so replacing it on the class made Qt
    route its OWN internal file opens through the Python wrapper, and the
    process aborted. Qt's file classes are therefore layer 2's job."""
    gui = sys.modules.get('PyQt6.QtGui')
    for mod, cls_name, meth in ((gui, 'QImage', 'save'),
                                (gui, 'QPixmap', 'save')):
        cls = getattr(mod, cls_name, None) if mod is not None else None
        real = getattr(cls, meth, None) if cls is not None else None
        if real is None or getattr(real, '_write_guard', False):
            continue
        if not getattr(mod, '__file__', None):
            continue                      # a stand-in, not real Qt

        def guarded(self, *args, _real=real, _api=f'{cls_name}.{meth}',
                    **kwargs):
            if args and isinstance(args[0], (str, os.PathLike)):
                check(args[0], _api)
            return _real(self, *args, **kwargs)
        guarded._write_guard = True
        try:
            setattr(cls, meth, guarded)
        except (TypeError, AttributeError):
            pass


# ─────────────────────── layer 2: the tree snapshots ───────────────────────

#: Folders never scanned: git's own bookkeeping and build output.
_SNAPSHOT_SKIP_DIRS = frozenset({'.git', 'build'})


#: In the APPLICATION folder, also skipped: what a running PorySuite writes
#: for itself (a user's open app must not fail the run), the large tool and
#: environment folders, and the two project trees scanned on their own.
#: Tests write none of these: app state goes to PORYSUITE_STATE_DIR.
_APP_SKIP_DIRS = frozenset({
    '.git', '.venv', 'venv', 'cleanenv', 'qt_sdk', 'porymap', 'porymap_src',
    'pokefirered', 'cache', 'crashlogs', 'data', '__pycache__',
    '.pytest_cache', 'build'})
_APP_SKIP_FILES = frozenset({'settings.ini'})
_APP_SKIP_SUFFIXES = ('.log', '.log.1')

APP_LABEL = 'the PorySuite application folder'


def snapshot_tree(root: str, skip_dirs=_SNAPSHOT_SKIP_DIRS,
                  keep=None, content: bool = False) -> dict:
    """``{relative path: (size, mtime_ns)}`` for every file under *root* —
    or, with *content*, ``{relative path: sha256 of its bytes}``."""
    out: dict = {}
    if not os.path.isdir(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for name in filenames:
            if keep is not None and not keep(name):
                continue
            full = os.path.join(dirpath, name)
            try:
                if content:
                    with open(full, 'rb') as fh:
                        value = hashlib.sha256(fh.read()).hexdigest()
                else:
                    st = os.stat(full)
                    value = (st.st_size, st.st_mtime_ns)
            except OSError as exc:
                value = f'unreadable: {exc.__class__.__name__}'
            out[os.path.relpath(full, root)] = value
    return out


def _app_file(name: str) -> bool:
    return (name not in _APP_SKIP_FILES
            and not name.lower().endswith(_APP_SKIP_SUFFIXES))


def snapshot_protected(content: bool = False) -> dict:
    """One snapshot per protected PROJECT tree (the two real projects), plus
    the application folder (code, docs, tests — not the app's own state).
    *content* hashes every file's bytes instead of reading size and time."""
    snaps = {label: snapshot_tree(root, content=content)
             for label, root in PROTECTED.items()
             if root in (LIVE_GAME, REFERENCE)
             or label.startswith('the project named')}
    snaps[APP_LABEL] = snapshot_tree(REPO_ROOT, _APP_SKIP_DIRS, _app_file,
                                     content=content)
    return snaps


def diff_snapshots(before: dict, after: dict) -> list:
    """Human-readable differences between two ``snapshot_protected()``."""
    out = []
    for label in before:
        b, a = before[label], after.get(label, {})
        for rel in sorted(set(b) | set(a)):
            if rel not in a:
                out.append(f'{label}: DELETED {rel}')
            elif rel not in b:
                out.append(f'{label}: NEW FILE {rel}')
            elif b[rel] != a[rel]:
                out.append(f'{label}: CHANGED {rel}')
    return out


# ─────────────────── the integrity check, by hand ───────────────────
#
# The test suite runs the before-and-after check on its own. The same check
# can be run around ANYTHING else — using the app, a build, another
# session's work — from a terminal in the PorySuite folder:
#
#     python tests/_write_guard.py before
#     ... do the thing ...
#     python tests/_write_guard.py after
#
# `after` lists every file in the live game, the reference and the app
# folder that is new, gone or different (sha256), and exits 1 if any.
# Nothing is written except the snapshot file itself (system temp folder,
# or a path given as a second argument).

def _main(argv) -> int:
    import json
    if len(argv) < 2 or argv[1] not in ('before', 'after'):
        print('usage: python tests/_write_guard.py before|after [snapshot.json]')
        return 2
    path = argv[2] if len(argv) > 2 else os.path.join(
        tempfile.gettempdir(), 'porysuite_integrity_snapshot.json')
    now = snapshot_protected(content=True)
    total = sum(len(v) for v in now.values())
    if argv[1] == 'before':
        with open(path, 'w', encoding='utf-8') as fh:
            json.dump(now, fh)
        print(f'Snapshot of {total} files saved to {path}')
        return 0
    try:
        with open(path, encoding='utf-8') as fh:
            before = json.load(fh)
    except OSError:
        print(f'No snapshot at {path}: run "before" first.')
        return 2
    changes = diff_snapshots(before, now)
    for c in changes:
        print(c)
    print(f'{len(changes)} file(s) changed out of {total} checked.'
          if changes else f'All {total} files unchanged.')
    return 1 if changes else 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv))
