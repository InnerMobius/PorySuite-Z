"""Project plugins inside the REAL main window class.

test_project_plugins.py proves the lifecycle with stand-ins. This file builds
the real ``UnifiedMainWindow`` (offscreen, in a child process of its own,
because a second full window beside another one in the same process is not
safe) and drives it the way a user does: the plugin's page and toolbar
button appear, an edit lights the marker and the unsaved-changes prompt,
Save All saves it, a failing plugin save blocks a close, F5 reloads, close
unloads, switching projects removes the old project's pages, and a broken
plugin leaves the window working.

The project is built in the test sandbox; the child's app-owned files go to
a throwaway state folder. Nothing reads or writes a real project.
"""

import json
import os
import subprocess
import sys
import textwrap

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

try:
    import PyQt6  # noqa: F401
    _QT = True
except Exception:                                      # pragma: no cover
    _QT = False

pytestmark = pytest.mark.skipif(not _QT, reason="PyQt6 not available")

_PLUGIN = '''
from PyQt6.QtWidgets import QWidget

def register(ctx):
    ctx.add_editor("main", "Window Test", lambda parent: Ed(ctx, parent))
    ctx.add_command_action(["giveitem"], "Window Test action", lambda c: None)

class Ed(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.dirty = False
        self.fail = False
        self.path = ctx.plugin_path("saved.txt")
    def load(self):
        self.dirty = False
        self.ctx.set_dirty("main", False)
    def has_unsaved_changes(self):
        return self.dirty
    def edit(self):
        self.dirty = True
        self.ctx.set_dirty("main", True)
    def save(self):
        if self.fail:
            raise IOError("disk full")
        with open(self.path, "w") as f:
            f.write("saved")
        self.dirty = False
        self.ctx.set_dirty("main", False)
        return True
'''

_CHILD = r'''
import json, os, sys
root, proj, other, out = sys.argv[1:5]
sys.path[:0] = [root, os.path.join(root, "core"), os.path.join(root, "ui")]
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication([])
import app_util
import ui.unified_mainwindow as um
from ui import project_plugin_host as hostmod
from core.project_plugins import trust

checks = []
def check(cond, what):
    checks.append([bool(cond), what])

hostmod.ProjectPluginHost._ask = lambda self, m: trust.ALLOW
QMessageBox.question = staticmethod(
    lambda *a, **k: QMessageBox.StandardButton.Yes)
warned = []
QMessageBox.warning = staticmethod(lambda *a, **k: warned.append(a[1]))
answer = {"v": QMessageBox.StandardButton.Cancel}
app_util.create_unsaved_changes_dialog = lambda *a, **k: answer["v"]

w = um.UnifiedMainWindow()
w.project_info = {"dir": proj, "name": "t"}
w._load_project_plugins(proj)
key = "plugin:test.window:main"
check(key in w._page_indices, "the plugin page is in the window")
check(w.stack.widget(w._page_indices[key]) is not None, "its widget is a stack page")
acts = w._toolbar2.actions()
check(acts.index(w._page_button_actions[key]) == acts.index(w._play_action) - 1,
      "its toolbar button sits just before Play")
check(w._page_button_actions[key].isVisible(), "its toolbar button is shown")
check(key in w._view_actions, "it has a View menu entry")
names = [s.id + ":" + s.status for s in w._plugin_host.manager.states]
check("test.broken:failed" in names, "a broken plugin is reported as failed: %s" % names)
check("test.window:loaded" in names, "the good plugin loads beside it")

w._switch_page(key)
check(w.stack.currentIndex() == w._page_indices[key], "the page can be opened")

from eventide.backend import command_actions
ctx = w._plugin_host.manager.editors()[0].widget.ctx
# Before a project is open the window has no built-in pages: add a plain one
# to start from.
from PyQt6.QtWidgets import QWidget
start = "test_start_page"
w._page_indices[start] = w.stack.addWidget(QWidget())
w._switch_page(start)
def on_screen():
    return next((n for n, i in w._page_indices.items()
                 if i == w.stack.currentIndex()), "")
check(on_screen() == start, "the test starts from another page (%s)" % start)
check(ctx.show_editor("main") is True and on_screen() == key,
      "ctx.show_editor brings the plugin's page to the front")
check(ctx.show_editor("missing") is False, "an unknown editor id is refused")
infos = []
QMessageBox.information = staticmethod(lambda *a, **k: infos.append(a[1]))
check(ctx.open_script_location("data/maps/PalletTown/scripts.inc", 1) is False
      and on_screen() == key,
      "opening a line EVENTide cannot show returns to the page you were on")
check([t for t, _ in command_actions.actions_for(("giveitem", "ITEM_POTION"))]
      == ["Window Test action"], "the plugin's command action is registered")

ed = w._plugin_host.manager.editors()[0].widget
check(not w._has_unsaved_changes(), "clean after loading")
ed.edit()
check(w.isWindowModified(), "an edit marks the window modified")
check(w._page_dirty_counts.get(key) == 1, "an edit lights the toolbar dot")
check(w._has_unsaved_changes(), "the unsaved-changes prompt would appear")

check(w._on_save_all() is True, "Save All succeeds")
check(os.path.isfile(ed.path), "Save All wrote the plugin's file")
check(w._page_dirty_counts.get(key) == 0, "the dot is cleared after saving")
check(not w._has_unsaved_changes(), "nothing unsaved after saving")

ed.fail = True
ed.edit()
check(w._on_save_all() is False, "a failing plugin save makes Save All say so")
check(warned, "the user is told which editor did not save")
check(w._page_dirty_counts.get(key) == 1, "the dot stays after a failed save")

class Ev:
    accepted = None
    def accept(self): self.accepted = True
    def ignore(self): self.accepted = False

answer["v"] = QMessageBox.StandardButton.Save
ev = Ev(); w.closeEvent(ev)
check(ev.accepted is False, "close is blocked when the plugin save failed")
check(w._plugin_host.manager.editors(), "the plugin is still loaded after a blocked close")
answer["v"] = QMessageBox.StandardButton.Cancel
ev = Ev(); w.closeEvent(ev)
check(ev.accepted is False, "Cancel keeps the window open")

ed.fail = False
answer["v"] = QMessageBox.StandardButton.Discard
w._refresh_project()
ed2 = w._plugin_host.manager.editors()[0].widget
check(ed2 is not ed, "F5 loads the plugin again")
check(not w._has_unsaved_changes(), "F5 discards the plugin's unsaved edit")
check(key in w._page_indices, "the page is back after F5")

ed2.edit()
w._load_project_plugins(other)
check(key not in w._page_indices and key not in w._page_buttons,
      "switching to a project without plugins removes the page")
check(not [n for n in sys.modules if n.startswith("_porysuite_project_plugin_")],
      "and unloads the plugin's code")
check(w.stack.count() == 1, "no plugin page is left in the stack")
check(command_actions._entries == {},
      "a project without plugins has no command actions")

w._load_project_plugins(proj)
dlg = hostmod.ProjectPluginsDialog(w._plugin_host, w)
rows = [dlg.list.item(i).text() for i in range(dlg.list.count())]
check(len(rows) == 2 and any("failed" in r for r in rows),
      "the Project Plugins window lists both plugins: %s" % rows)
dlg.list.setCurrentRow(next(i for i, r in enumerate(rows) if "loaded" in r))
check(not dlg.always_box.isChecked() and dlg.always_box.isEnabled(),
      "the don't-ask-again box shows the stored choice (off)")
dlg.always_box.setChecked(True)
check(trust.is_always(proj, "test.window"), "ticking it is remembered")
dlg.list.setCurrentRow(next(i for i, r in enumerate(rows) if "failed" in r))
dlg.list.setCurrentRow(next(i for i, r in enumerate(rows) if "loaded" in r))
check(dlg.always_box.isChecked(), "and shown again for that plugin")
dlg.always_box.setChecked(False)
check(not trust.is_always(proj, "test.window"), "unticking is remembered")
dlg.deleteLater()
w._plugin_host.manager.editors()[0].widget.edit()
answer["v"] = QMessageBox.StandardButton.Discard
ev = Ev(); w.closeEvent(ev)
check(ev.accepted is True, "Discard closes")
check(not w._plugin_host.manager.editors() and key not in w._page_indices,
      "closing unloads the plugins")
check(command_actions._entries == {}, "closing removes the command actions")

json.dump(checks, open(out, "w"))
'''


def _write_plugin(project, folder, code, pid):
    d = os.path.join(project, "porysuite_plugins", folder)
    os.makedirs(d)
    with open(os.path.join(d, "plugin.json"), "w") as f:
        json.dump({"id": pid, "name": folder, "version": "1",
                   "api_version": 1}, f)
    with open(os.path.join(d, "plugin.py"), "w") as f:
        f.write(textwrap.dedent(code))


def test_plugins_in_the_real_window(tmp_path):
    proj = tmp_path / "proj"
    other = tmp_path / "other"
    other.mkdir()
    _write_plugin(str(proj), "window", _PLUGIN, "test.window")
    _write_plugin(str(proj), "broken", "def register(ctx):\n    raise "
                  "RuntimeError('broken on purpose')\n", "test.broken")
    state = tmp_path / "state"
    state.mkdir()
    out = tmp_path / "result.json"
    script = tmp_path / "child.py"
    script.write_text(_CHILD, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
               PORYSUITE_STATE_DIR=str(state), PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([sys.executable, str(script), _ROOT, str(proj),
                        str(other), str(out)], cwd=str(tmp_path), env=env,
                       capture_output=True, text=True, timeout=300)
    assert out.is_file(), f"the window child failed:\n{r.stdout}\n{r.stderr}"
    checks = json.loads(out.read_text())
    failed = [what for ok, what in checks if not ok]
    assert not failed, failed
    assert len(checks) >= 30
