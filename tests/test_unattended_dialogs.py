"""The suite never waits for a click (tests/conftest.py).

Runs small throwaway test files in a child pytest that uses this suite's own
conftest, because what is checked is how a RUN ends.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

HEAD = """
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
from PyQt6.QtCore import QFileSystemWatcher, Qt, QTimer
app = QApplication.instance() or QApplication([])
"""


def _run(tmp_path, **files):
    """Run *files* as test modules with the real dialog and window hooks."""
    (tmp_path / "conftest.py").write_text(
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {HERE!r})\n"
        "spec = importlib.util.spec_from_file_location('real_conftest', "
        f"{os.path.join(HERE, 'conftest.py')!r})\n"
        "c = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(c)\n"
        "c.DIALOG_LIMIT_SECONDS = 2\n"
        "_no_waiting_dialog = c._no_waiting_dialog\n"
        "pytest_pycollect_makemodule = c.pytest_pycollect_makemodule\n"
        "pytest_runtest_protocol = c.pytest_runtest_protocol\n",
        encoding="utf-8")
    for name, text in files.items():
        (tmp_path / f"{name}.py").write_text(HEAD + text, encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p",
         "no:cacheprovider", "--rootdir", str(tmp_path), str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=90)


def test_an_unanswered_dialog_fails_its_test_and_the_run_goes_on(tmp_path):
    out = _run(tmp_path, test_a="""
def test_waits():
    QMessageBox.question(None, "Title here", "Reload it here?")

def test_next():
    pass

def test_answered_in_time():
    QTimer.singleShot(100, lambda: QApplication.activeModalWidget().accept())
    QMessageBox.question(None, "Fine", "Answered")
""").stdout
    assert "Reload it here?" in out and "Title here" in out, out
    assert "3 passed, 1 error" in out, out


def test_a_left_over_window_does_not_reach_the_next_file(tmp_path):
    out = _run(tmp_path, test_a="""
import builtins, tempfile
def test_leaves_a_window():
    win = QWidget()
    watcher = QFileSystemWatcher(win)
    builtins.left_over = win
    # windows it owns go with it, before or after it in Qt's list
    builtins.owned = [QWidget(win, Qt.WindowType.Window) for _ in range(20)]
    plain = builtins.plain = QWidget()
""", test_b="""
import builtins
from PyQt6 import sip
def test_it_is_gone():
    assert sip.isdeleted(builtins.left_over)
    assert not sip.isdeleted(builtins.plain)
""").stdout
    assert "2 passed" in out, out
