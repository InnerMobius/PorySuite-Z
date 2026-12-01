"""The before-and-after file-integrity check must actually catch a change.

tests/conftest.py hashes (sha256) every file of the live game, the
read-only reference and the PorySuite app folder at the start and at the
end of every run, and fails the run if any differ. It is the last line of
defence: it does not depend on the write guard having SEEN the write, nor on
a file's size or timestamp changing.

Proven here the only honest way: run a real nested pytest whose single test
rewrites a file in a protected project SILENTLY — same size, original
timestamp put back, through the unguarded `open` (what a C extension or a
child process would do). The per-file size/time scan cannot see that. The
integrity check must, and must fail the run naming the file.

The protected project is a disposable copy in tmp_path, made protected for
the nested run through EVENTIDE_SWEEP_ROOT. Nothing real is touched.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import _write_guard as wg

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_a_content_snapshot_sees_what_size_and_time_cannot(tmp_path):
    root = tmp_path / 'proj'
    (root / 'data').mkdir(parents=True)
    f = root / 'data' / 'shared.inc'
    f.write_bytes(b'Gate::\n\tgoto_if_set FLAG_A, Done\n\tend\n')
    st = os.stat(f)
    quick, deep = wg.snapshot_tree(str(root)), wg.snapshot_tree(
        str(root), content=True)
    f.write_bytes(b'Gate::\n\tgoto_if_set FLAG_B, Done\n\tend\n')   # same size
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))                # old time
    assert wg.snapshot_tree(str(root)) == quick, (
        'premise: size+time cannot see this rewrite')
    assert wg.diff_snapshots({'p': deep},
                             {'p': wg.snapshot_tree(str(root), content=True)}
                             ) == [f'p: CHANGED {os.path.join("data", "shared.inc")}']


_NESTED_TEST = textwrap.dedent('''
    import builtins, os

    def test_silent_rewrite():
        root = os.environ['EVENTIDE_SWEEP_ROOT']
        path = os.path.join(root, 'data', 'shared.inc')
        st = os.stat(path)
        raw_open = builtins.open.__wrapped__      # around the guard
        with raw_open(path, 'r+b') as fh:
            data = fh.read()
            fh.seek(0)
            fh.write(data.replace(b'FLAG_A', b'FLAG_B'))
        raw_utime = os.utime.__wrapped__          # around the guard too
        raw_utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
''')


def test_a_silent_change_to_a_protected_project_fails_the_run(tmp_path):
    proj = tmp_path / 'protected_copy'
    (proj / 'data').mkdir(parents=True)
    (proj / 'data' / 'shared.inc').write_bytes(
        b'Gate::\n\tgoto_if_set FLAG_A, Done\n\tend\n')
    tests_dir = tmp_path / 'nested'
    tests_dir.mkdir()
    (tests_dir / 'test_silent.py').write_text(_NESTED_TEST, encoding='utf-8')
    env = dict(os.environ, EVENTIDE_SWEEP_ROOT=str(proj))
    env.pop('PORYSUITE_WRITE_GUARD', None)
    env.pop('PORYSUITE_WRITE_GUARD_LOG', None)
    r = subprocess.run(
        [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
         '--rootdir', _REPO, '-c', os.path.join(_REPO, 'pytest.ini'),
         '--confcutdir', os.path.join(_REPO, 'tests'),
         '-o', 'testpaths=', str(tests_dir / 'test_silent.py'),
         '-p', 'conftest'],
        cwd=os.path.join(_REPO, 'tests'), env=env, capture_output=True,
        text=True, timeout=600)
    out = r.stdout + r.stderr
    assert r.returncode != 0, 'the run PASSED although a protected file changed:\n' + out[-3000:]
    assert 'FILE INTEGRITY: FILES CHANGED BY THIS RUN' in out, out[-3000:]
    assert 'shared.inc' in out, out[-3000:]
    assert 'PROTECTED FILES CHANGED' not in out, (
        'premise: the size/time scan was not meant to see this one; only the '
        'content check can — otherwise this test proves nothing about it')
    assert '1 passed' in out, 'the nested test itself should pass; the RUN must fail:\n' + out[-3000:]


def test_the_manual_before_after_command_reports_a_change(tmp_path,
                                                          monkeypatch,
                                                          capsys):
    """`python tests/_write_guard.py before` / `after`, the same check by
    hand around anything outside the test suite."""
    proj = tmp_path / 'proj'
    (proj / 'data').mkdir(parents=True)
    f = proj / 'data' / 'shared.inc'
    f.write_bytes(b'Gate::\n\tgoto_if_set FLAG_A, Done\n\tend\n')
    monkeypatch.setitem(wg.PROTECTED, 'the project named for this test',
                        wg._canon(proj))
    snap = str(tmp_path / 'snap.json')
    assert wg._main(['x', 'before', snap]) == 0
    assert wg._main(['x', 'after', snap]) == 0
    assert 'unchanged' in capsys.readouterr().out
    import builtins
    with builtins.open.__wrapped__(f, 'wb') as fh:   # it is protected now
        fh.write(b'Gate::\n\tend\n')
    assert wg._main(['x', 'after', snap]) == 1
    out = capsys.readouterr().out
    assert 'CHANGED' in out and 'shared.inc' in out, out
