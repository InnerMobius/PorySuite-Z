"""PATH must not grow while the suite runs.

Importing PyQt6 puts its Qt folder at the front of PATH, every time. The
per-file isolation in conftest.py makes many files import it afresh, so a
full run used to pass Windows' 32767-character limit for a variable near its
end: 31 tests and 4 fixtures failed there and passed on their own
(2026-12-15). conftest.py now puts PATH back after every file import and
every test. PyQt6 registers the same folder with Windows' DLL search each
time as well, and that list has a limit of its own.

This file does on purpose what used to leak: once while it is being
imported, and once inside a test.
"""
import importlib.util
import os

import pytest

pytest.importorskip('PyQt6.QtCore', reason='needs PyQt6')


_SPEC = importlib.util.find_spec('PyQt6')
_QT = os.path.join(os.path.dirname(_SPEC.origin), 'Qt6', 'bin')

pytestmark = pytest.mark.skipif(
    not os.path.isfile(os.path.join(_QT, 'Qt6Core.dll')),
    reason='only a PyQt6 that ships its own Qt DLLs touches PATH')


def _run_pyqt6_init():
    """Run the package's __init__ again, without disturbing sys.modules."""
    _SPEC.loader.exec_module(importlib.util.module_from_spec(_SPEC))


def _times_on_path():
    return os.environ['PATH'].split(os.pathsep).count(_QT)


if os.path.isfile(os.path.join(_QT, 'Qt6Core.dll')):
    _run_pyqt6_init()
    _run_pyqt6_init()
_at_import = _times_on_path()

_seen = {}


def test_growth_while_a_file_is_imported_does_not_reach_the_tests():
    """And Qt's own folder is still there, once: putting PATH back must not
    take it away either."""
    assert _at_import > 1, 'PyQt6 no longer grows PATH; this proves nothing'
    assert _times_on_path() == 1


def test_a_test_can_make_path_grow():
    """Sets up the next test; the growth has to be real for it to mean much."""
    _seen['before'] = os.environ['PATH']
    _run_pyqt6_init()
    assert os.environ['PATH'] != _seen['before']


def test_growth_inside_one_test_does_not_reach_the_next():
    if 'before' not in _seen:
        pytest.skip('runs after test_a_test_can_make_path_grow')
    assert os.environ['PATH'] == _seen['before']


def test_hundreds_of_fresh_imports_do_not_fill_the_dll_search_list():
    """A full run makes several hundred. Past the limit every later one
    failed with WinError 206."""
    path = os.environ['PATH']
    for _ in range(1000):
        _run_pyqt6_init()
        os.environ['PATH'] = path
