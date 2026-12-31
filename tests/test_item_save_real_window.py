"""A failing item save in the REAL MainWindow: reported, and Save carries on.

THE DEFECT (2026-12-27). Every failure path of `_flush_items_for_save` called
`self.log_message`, which only the unified window has. The handler raised
AttributeError, `update_save` stopped before moves, trainers, abilities and
every header, and the user was shown the AttributeError instead of the reason.
The tests used stand-ins that HAD a `log_message`, so they all passed.

Behind it, a save that did finish ignored `_item_save_errors`: it cleared the
unsaved markers and the progress window said "Saved successfully".

So this file builds the shipping class (offscreen, in a child process because
a second full window in one process is not safe) and runs its real save.
"""
import json
import os
import subprocess
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytest.importorskip("PyQt6")

_CHILD = r'''
import json, os, sys
root, out = sys.argv[1:3]
sys.path[:0] = [root, os.path.join(root, "core"), os.path.join(root, "ui")]
from PyQt6.QtWidgets import QApplication, QLabel, QMessageBox
app = QApplication([])
boxes = []
for kind in ("warning", "critical", "information", "question"):
    setattr(QMessageBox, kind, staticmethod(
        lambda *a, **k: boxes.append(" ".join(str(x) for x in a[1:3]))))
from ui.mainwindow import MainWindow

w = MainWindow()

class Items:
    """No project is open, so the table check has nothing to refuse."""
    problem = None
    def pending_write_problem(self):
        return self.problem

class Source:
    def __init__(self):
        self.data = {"pokemon_items": Items()}

class Editor:
    icons = True
    def save_fling_changes(self):
        pass

    def save_icon_changes(self):
        if isinstance(self.icons, Exception):
            raise self.icons
        return self.icons

result = {}

def run(name, data_error=None, problem=None, icons=True):
    boxes.clear()
    log, later, cleared, titles = [], [], [], []
    w.items_editor = Editor()
    w.items_editor.icons = icons
    src = Source()
    src.data["pokemon_items"].problem = problem
    def save_items():
        if data_error:
            raise data_error
    w.save_items_table = save_items
    real_flush = MainWindow._flush_items_for_save
    def flush():
        # Only the Items flush needs a data source; the rest of the save
        # treats "no project" as nothing to write.
        w.source_data = src
        try:
            return real_flush(w)
        finally:
            w.source_data = None
    w._flush_items_for_save = flush
    w.save_abilities_editor = lambda: later.append("abilities")
    w._clear_all_dirty_markers = lambda: cleared.append(1)
    def make():
        dlg = MainWindow._make_save_dialog(w)
        real = dlg.finish
        def finish(*a, **k):
            real(*a, **k)
            titles.extend(l.text() for l in dlg.findChildren(QLabel))
        dlg.finish = finish
        return dlg
    w._make_save_dialog = make
    w.logSignal.connect(log.append)
    error = ""
    try:
        w.update_save()
    except Exception as e:
        error = repr(e)
    w.logSignal.disconnect(log.append)
    result[name] = dict(error=error, errors=list(w._item_save_errors),
                        log=log, later=later, cleared=len(cleared),
                        titles=titles, boxes=list(boxes),
                        shown=w.ui.logOutput.toPlainText())

run("clean")
run("data", data_error=OSError("disk full"))
run("table", problem="the item table would shrink from 5 entries to 3")
run("icons", icons=False)
run("icons_raise", icons=OSError("icon table is read-only"))

w._record_form_failure("Form Changes", "a file was locked")
result["form"] = w.ui.logOutput.toPlainText()

json.dump(result, open(out, "w"))
sys.stdout.flush()
os._exit(0)
'''


@pytest.fixture(scope="module")
def saves(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("item_save")
    child, out = tmp / "child.py", tmp / "out.json"
    child.write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PORYSUITE_STATE_DIR=str(tmp / "state"))
    r = subprocess.run([sys.executable, str(child), _ROOT, str(out)],
                       env=env, cwd=str(tmp), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert out.is_file(), (r.stdout + r.stderr)[-3000:]
    return json.loads(out.read_text())


_FAILING = {"data": "disk full", "table": "would shrink",
            "icons": "item_icon_table.h",
            "icons_raise": "icon table is read-only"}


@pytest.mark.parametrize("name", sorted(_FAILING))
def test_a_failing_item_save_does_not_stop_the_rest_of_save(saves, name):
    s = saves[name]
    assert s["error"] == ""
    assert "abilities" in s["later"], "the editors after Items were skipped"


@pytest.mark.parametrize("name", sorted(_FAILING))
def test_the_user_is_told_the_real_reason(saves, name):
    s, why = saves[name], _FAILING[name]
    assert any(why in e for e in s["errors"]), s["errors"]
    assert any(why in m for m in s["log"]), "nothing reached the log panel"
    assert why in s["shown"]
    assert any("NOT saved" in b and why in b for b in s["boxes"]), s["boxes"]


@pytest.mark.parametrize("name", sorted(_FAILING))
def test_a_failed_item_save_is_never_shown_as_saved(saves, name):
    s = saves[name]
    assert s["cleared"] == 0, "the unsaved markers were cleared"
    assert "Saved successfully" not in s["titles"], s["titles"]
    assert "Some changes were NOT saved" in s["titles"]


def test_a_clean_save_still_finishes_clean(saves):
    """THE CONTROL."""
    s = saves["clean"]
    assert (s["error"], s["errors"], s["boxes"]) == ("", [], [])
    assert s["cleared"] == 1
    assert "Saved successfully" in s["titles"]


def test_a_form_failure_reaches_the_log(saves):
    """`_record_form_failure` hid the same missing method behind a bare
    except, so its log line never appeared."""
    assert "Form Changes: a file was locked" in saves["form"]
