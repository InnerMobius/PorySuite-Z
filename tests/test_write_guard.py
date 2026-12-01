"""The write boundary must actually hold — tested, not promised.

tests/_write_guard.py refuses any write a test makes outside its sandbox.
A guard nobody tests is a comment. These tests make every kind of write the
guard claims to stop, against a stand-in "protected project" built inside
tmp_path, and require three things each time: the write is REFUSED, the
target is UNTOUCHED, and the attempt is RECORDED (so a test whose code
swallows the refusal still fails).

The stand-in matters. Probing the real live game to see whether the guard
stops the probe would, the day the guard is broken, write to the live game.
The real trees are only ever CLASSIFIED here, never written.

tests/test_write_guard_editor.py replays the historical failure
(2026-11-25) against the guard, with the real editor.
"""
from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import tempfile

import pytest

import _write_guard as wg


# ── helpers ────────────────────────────────────────────────────────────────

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


# ── 1. the guard is on, and it is on in enforce mode ─────────────────────

def test_the_guard_is_installed():
    assert getattr(builtins.open, '__wrapped__', None) is not None
    assert io.open is builtins.open
    for mod, names in ((os, ('open', 'replace', 'rename', 'remove', 'unlink',
                             'mkdir', 'rmdir')),
                       (shutil, ('copyfile', 'copy', 'copy2', 'copytree',
                                 'move', 'rmtree'))):
        for name in names:
            assert getattr(getattr(mod, name), '__wrapped__', None), (
                f'{mod.__name__}.{name} is not guarded')
    for name in ('open', 'write_text', 'write_bytes', 'unlink', 'mkdir',
                 'rename', 'replace', 'touch', 'rmdir'):
        assert getattr(getattr(pathlib.Path, name), '__wrapped__', None), (
            f'Path.{name} is not guarded')
    assert getattr(subprocess.Popen.__init__, '__wrapped__', None), (
        'child processes are not checked')
    assert getattr(os.system, '__wrapped__', None), 'os.system is not checked'


def test_the_default_mode_refuses():
    """'report' mode exists for taking a census. It must never be what an
    ordinary run uses, or the guard is decoration."""
    if os.environ.get('PORYSUITE_WRITE_GUARD', '').strip().lower() == 'report':
        pytest.skip('this run was explicitly started in census mode')
    assert wg.MODE == 'enforce'


# ── 2. what is protected: the real trees, classified, never written ──────

def test_the_live_game_is_protected():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    game = os.path.join(repo, 'pokefirered')
    for rel in ('data/scripts/move_tutors.inc', 'data/event_scripts.s',
                'data/maps/SomeMap/scripts.inc', 'src/data/items.json',
                'eventide_page_templates.json', 'brand_new_file.txt'):
        allowed, kind, _ = wg.classify(os.path.join(game, rel))
        assert not allowed and 'LIVE GAME' in kind, (rel, kind)


def test_the_reference_project_is_protected():
    for rel in ('data/scripts/cable_club.inc', 'data/maps/Route1/text.inc',
                'new_file.txt'):
        allowed, kind, _ = wg.classify(os.path.join(wg.REFERENCE, rel))
        assert not allowed and 'READ-ONLY' in kind, (rel, kind)


def test_the_repository_itself_is_not_a_scratch_folder():
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel in ('settings.ini', 'core/app_info.py', 'data/projects.json',
                'eventide.log', 'tests/new_artifact.wav', 'docs/BUGS.md'):
        allowed, kind, _ = wg.classify(os.path.join(repo, rel))
        assert not allowed, (rel, kind)


def test_everything_else_is_refused_by_default():
    home = os.path.expanduser('~')
    for path in (os.path.join(home, 'Documents', 'some_other_project', 'a.inc'),
                 os.path.join(os.path.splitdrive(home)[0] + os.sep,
                              'SomeOtherGame', 'data', 'x.inc')):
        allowed, kind, _ = wg.classify(path)
        assert not allowed and 'outside every sandbox' in kind, (path, kind)


def test_the_sandbox_and_caches_are_allowed(tmp_path):
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert wg.classify(tmp_path / 'anything' / 'x.inc')[0]
    assert wg.classify(os.path.join(tempfile.gettempdir(), 'x.tmp'))[0]
    assert wg.classify(os.path.join(repo, 'tests', '__pycache__', 'a.pyc'))[0]
    assert wg.classify(os.path.join(repo, '.pytest_cache', 'v', 'x'))[0]
    assert wg.classify(os.devnull)[0]


# ── 3. paths that try to walk out of the sandbox ─────────────────────────

def test_dot_dot_traversal_is_resolved(protected, tmp_path):
    root, victim = protected
    sneaky = tmp_path / 'work' / '..' / 'protected_project' / 'data' / \
        'scripts' / 'shared.inc'
    before = victim.read_bytes()
    with refused():
        open(sneaky, 'w')
    assert victim.read_bytes() == before


def test_case_differences_do_not_get_around_it(protected):
    root, victim = protected
    if os.path.normcase('A') == 'A':
        pytest.skip('case-sensitive file system')
    before = victim.read_bytes()
    with refused():
        open(str(victim).upper(), 'a')
    assert victim.read_bytes() == before


def test_a_junction_into_a_protected_tree_is_resolved(protected, tmp_path):
    root, victim = protected
    link = tmp_path / 'looks_harmless'
    made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(root)],
                          capture_output=True) if os.name == 'nt' else None
    if made is None or made.returncode != 0 or not link.exists():
        try:
            os.symlink(root, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            pytest.skip('cannot create a junction or symlink here')
    before = victim.read_bytes()
    with refused():
        open(link / 'data' / 'scripts' / 'shared.inc', 'w')
    assert victim.read_bytes() == before


def test_a_relative_path_is_resolved_against_the_working_folder(
        protected, monkeypatch):
    root, victim = protected
    monkeypatch.chdir(root / 'data')
    before = victim.read_bytes()
    with refused():
        open(os.path.join('scripts', 'shared.inc'), 'w')
    assert victim.read_bytes() == before


# ── 4. every kind of write is refused, and nothing is damaged ────────────

def _probes(root, victim, outside):
    """(name, callable) for every write API the guard claims to stop.
    *outside* is a real file in the sandbox, used as a source."""
    new = root / 'data' / 'scripts' / 'new_file.inc'
    newdir = root / 'data' / 'newdir'
    P = pathlib.Path
    return [
        ('open w', lambda: open(victim, 'w')),
        ('open a', lambda: open(victim, 'a')),
        ('open r+', lambda: open(victim, 'r+')),
        ('open x', lambda: open(new, 'x')),
        ('open wb', lambda: open(victim, 'wb')),
        ('io.open', lambda: io.open(victim, 'w')),
        ('os.open', lambda: os.open(str(victim), os.O_WRONLY | os.O_TRUNC)),
        ('os.open create', lambda: os.open(str(new), os.O_CREAT | os.O_WRONLY)),
        ('os.remove', lambda: os.remove(victim)),
        ('os.unlink', lambda: os.unlink(victim)),
        ('os.rename out', lambda: os.rename(victim, outside.with_name('gone'))),
        ('os.rename in', lambda: os.rename(outside, new)),
        ('os.replace in', lambda: os.replace(outside, victim)),
        ('os.replace out', lambda: os.replace(victim, outside)),
        ('os.mkdir', lambda: os.mkdir(newdir)),
        ('os.makedirs', lambda: os.makedirs(newdir / 'a' / 'b')),
        ('os.rmdir', lambda: os.rmdir(root / 'data' / 'scripts')),
        ('os.truncate', lambda: os.truncate(victim, 0)),
        ('os.utime', lambda: os.utime(victim, (1, 1))),
        ('shutil.copyfile', lambda: shutil.copyfile(outside, victim)),
        ('shutil.copy', lambda: shutil.copy(outside, victim)),
        ('shutil.copy2', lambda: shutil.copy2(outside, victim)),
        ('shutil.copytree', lambda: shutil.copytree(outside.parent, newdir)),
        ('shutil.move in', lambda: shutil.move(str(outside), str(new))),
        ('shutil.move out', lambda: shutil.move(str(victim),
                                                str(outside.with_name('g2')))),
        ('shutil.rmtree', lambda: shutil.rmtree(root / 'data')),
        ('Path.write_text', lambda: P(victim).write_text('x')),
        ('Path.write_bytes', lambda: P(victim).write_bytes(b'x')),
        ('Path.open w', lambda: P(victim).open('w')),
        ('Path.touch', lambda: P(new).touch()),
        ('Path.unlink', lambda: P(victim).unlink()),
        ('Path.mkdir', lambda: P(newdir).mkdir()),
        ('Path.rmdir', lambda: P(root / 'data' / 'scripts').rmdir()),
        ('Path.rename', lambda: P(victim).rename(outside.with_name('g3'))),
        ('Path.replace in', lambda: P(outside).replace(victim)),
        ('json.dump', lambda: json.dump({}, open(victim, 'w'))),
        ('tempfile in tree', lambda: tempfile.NamedTemporaryFile(
            dir=root / 'data', delete=False)),
    ]


def test_every_write_api_is_refused_and_leaves_the_tree_alone(
        protected, tmp_path):
    root, victim = protected
    outside_dir = tmp_path / 'sandbox_src'
    outside_dir.mkdir()
    outside = outside_dir / 'source.inc'
    outside.write_bytes(b'Other::\n\treturn\n')
    before = _tree(root)
    stat_before = os.stat(victim).st_mtime_ns
    got_through = []
    for name, probe in _probes(root, victim, outside):
        mark = len(wg.VIOLATIONS)
        try:
            handle = probe()
        except wg.SandboxEscapeError:
            assert len(wg.VIOLATIONS) > mark, f'{name}: not recorded'
            del wg.VIOLATIONS[mark:]
        else:
            got_through.append(name)
            with contextlib.suppress(Exception):
                handle.close()
        if not outside.exists():           # a probe that moved it away
            outside.write_bytes(b'Other::\n\treturn\n')
    assert got_through == [], f'writes NOT refused: {got_through}'
    assert _tree(root) == before, 'a refused write still changed the tree'
    assert os.stat(victim).st_mtime_ns == stat_before
    assert sorted(os.listdir(root / 'data')) == ['scripts']


def test_reading_a_protected_tree_is_never_refused(protected):
    root, victim = protected
    assert open(victim, 'rb').read().startswith(b'Shared_Script')
    assert pathlib.Path(victim).read_text().startswith('Shared_Script')
    assert os.listdir(root / 'data') == ['scripts']
    assert wg.VIOLATIONS == [] or all(
        'self-test' not in v[0] for v in wg.VIOLATIONS)


def test_copying_out_of_a_protected_tree_is_allowed(protected, tmp_path):
    """Building a fixture FROM a protected project is how tests are meant
    to work: read there, write here."""
    root, victim = protected
    dest = tmp_path / 'mirror' / 'shared.inc'
    dest.parent.mkdir()
    shutil.copyfile(victim, dest)
    shutil.copytree(root / 'data', tmp_path / 'mirror' / 'data')
    assert dest.read_bytes() == victim.read_bytes()


def test_a_swallowed_refusal_is_still_on_the_record(protected):
    """Application code is full of ``except Exception``. The record is
    what fails the test when the exception never reaches it."""
    root, victim = protected
    mark = len(wg.VIOLATIONS)
    try:
        victim.write_text('damage')
    except Exception:
        pass                              # exactly what the app would do
    recorded = wg.VIOLATIONS[mark:]
    del wg.VIOLATIONS[mark:]
    assert len(recorded) == 1
    kind, path, api, stack = recorded[0]
    assert 'self-test' in kind and path.endswith('shared.inc')
    assert 'write_text' in api and 'test_write_guard' in stack
    assert victim.read_bytes() == b'Shared_Script::\n\tend\n'


# ── 5. the second layer: a change nobody refused is still noticed ────────

def test_the_tree_scan_sees_changed_new_and_deleted_files(tmp_path):
    root = tmp_path / 'tree'
    (root / 'data').mkdir(parents=True)
    (root / 'data' / 'a.inc').write_bytes(b'one')
    (root / 'data' / 'b.inc').write_bytes(b'two')
    (root / '.git').mkdir()
    (root / '.git' / 'index').write_bytes(b'x')
    before = {'tree': wg.snapshot_tree(str(root))}
    assert os.path.join('data', 'a.inc') in before['tree']
    assert not any('.git' in k for k in before['tree'])
    (root / 'data' / 'a.inc').write_bytes(b'one+')
    (root / 'data' / 'b.inc').unlink()
    (root / 'data' / 'c.inc').write_bytes(b'new')
    (root / '.git' / 'index').write_bytes(b'yy')       # git's own: ignored
    after = {'tree': wg.snapshot_tree(str(root))}
    found = wg.diff_snapshots(before, after)
    assert sorted(found) == sorted([
        'tree: CHANGED ' + os.path.join('data', 'a.inc'),
        'tree: DELETED ' + os.path.join('data', 'b.inc'),
        'tree: NEW FILE ' + os.path.join('data', 'c.inc'),
    ])


def test_the_real_projects_are_the_ones_scanned():
    snap_roots = {label for label, root in wg.PROTECTED.items()
                  if root in (wg.LIVE_GAME, wg.REFERENCE)}
    assert 'the LIVE GAME project' in snap_roots
    assert 'the READ-ONLY reference project' in snap_roots


def test_the_application_folder_is_scanned_but_not_the_apps_own_state():
    snap = wg.snapshot_protected()[wg.APP_LABEL]
    keys = {k.replace(os.sep, '/') for k in snap}
    assert 'app.py' in keys and 'tests/conftest.py' in keys
    assert not any(k.endswith('.log') or k == 'settings.ini'
                   or k.startswith(('cache/', 'crashlogs/', 'data/',
                                    'pokefirered/', '.git/'))
                   for k in keys), 'app state or a project leaked into it'


# ── child processes: refused BEFORE they start when aimed at a project ──────

def test_a_child_process_working_in_a_protected_project_is_refused(protected):
    root, victim = protected
    before = _tree(root)
    with refused():
        subprocess.run(['cmd', '/c', 'echo x> shared.inc'],
                       cwd=str(root / 'data' / 'scripts'))
    with refused():
        os.system(f'cd /d "{root}" && echo x> data/scripts/shared.inc')
    assert _tree(root) == before


def test_a_child_process_told_to_work_in_a_protected_project_is_refused(
        protected, tmp_path):
    root, victim = protected
    before = _tree(root)
    with refused():
        subprocess.run(['make', f'--directory={root}'], cwd=str(tmp_path))
    with refused():
        subprocess.run(['make', '-C', str(root), 'all'], cwd=str(tmp_path))
    with refused():
        subprocess.run(['git', '-C', str(root), 'checkout', '--', '.'],
                       cwd=str(tmp_path))
    assert _tree(root) == before


def test_a_child_process_reading_a_protected_project_is_allowed(protected,
                                                                tmp_path):
    """Naming a protected path as a SOURCE is how fixtures are built. A
    child that writes to a path it was only given as an argument is NOT
    caught here — that is the tree scan's job (stated limit)."""
    root, victim = protected
    r = subprocess.run(['cmd', '/c', 'copy', '/y', str(victim),
                        str(tmp_path / 'copy.inc')], cwd=str(tmp_path),
                       capture_output=True)
    assert r.returncode == 0
    assert (tmp_path / 'copy.inc').read_bytes() == victim.read_bytes()


def test_read_only_git_on_a_protected_project_is_allowed(protected):
    root, _victim = protected
    mark = len(wg.VIOLATIONS)
    for argv in (['git', '-C', str(root), 'log', '-1'],
                 ['git', '--no-pager', 'diff', '--stat'],
                 ['git.exe', 'status', '--short']):
        wg.check_process(argv, str(root), 'self-test')
    assert len(wg.VIOLATIONS) == mark
    for argv in (['git', '-C', str(root), 'checkout', '--', '.'],
                 ['git', 'restore', 'x'], ['git', 'stash'],
                 ['git', 'reset', '--hard'], ['git', 'config', 'a.b', 'c']):
        with refused():
            wg.check_process(argv, str(root), 'self-test')


def test_a_child_process_in_the_sandbox_still_runs(tmp_path):
    r = subprocess.run(['cmd', '/c', 'echo ok> out.txt'], cwd=str(tmp_path))
    assert r.returncode == 0
    assert (tmp_path / 'out.txt').read_text().strip() == 'ok'


def test_the_app_state_folder_is_redirected_for_the_whole_run():
    """Logs, cache, settings and the project list the APP writes for itself
    go to a throwaway folder (tests/conftest.py), never the app folder."""
    from core.app_info import (state_path, get_cache_dir, get_settings_path,
                               get_data_dir)
    repo = wg.REPO_ROOT
    for p in (state_path('eventide.log'), get_cache_dir('C:/x/proj'),
              get_settings_path(), get_data_dir()):
        assert not wg._under(wg._canon(p), repo), p
        assert wg.classify(p)[0], p
