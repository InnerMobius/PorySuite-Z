"""Project plugins: discovery, compatibility, trust, loading, saving, unloading.

Every project here is built inside the test sandbox (``tmp_path``); map
folders come from a COPY of the read-only vanilla reference
(``vanilla_mirror``). Nothing reads or writes a real project. The plugins are
the public example (docs/examples/map_notes, copied in) and small throwaway
plugins written by the tests, including deliberately broken ones: a plugin
that fails in any way must be reported and removed, never take the app down,
and never cost another editor its save.
"""

import json
import os
import shutil
import sys
import textwrap

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

try:
    from PyQt6.QtCore import pyqtSignal
    from PyQt6.QtGui import QAction
    from PyQt6.QtWidgets import (
        QApplication, QButtonGroup, QMenu, QMessageBox, QStackedWidget,
        QToolBar, QVBoxLayout, QWidget)
    _QT = True
except Exception:                                      # pragma: no cover
    _QT = False

pytestmark = pytest.mark.skipif(not _QT, reason="PyQt6 not available")

if _QT:
    _APP = QApplication.instance() or QApplication([])

from core.project_plugins import trust  # noqa: E402
from core.project_plugins.api import (  # noqa: E402
    PLUGIN_API_VERSION, PLUGINS_DIR_NAME)
from core.project_plugins.discovery import discover, fingerprint  # noqa: E402
from core.project_plugins.manager import (  # noqa: E402
    FAILED, INCOMPATIBLE, INVALID, LOADED, NOT_APPROVED, PluginManager)

EXAMPLE = os.path.join(_ROOT, "docs", "examples", "map_notes")
VERSION = "0.1.57b"


# ════════════════════════════════════════════════════════════════════════════
# helpers
# ════════════════════════════════════════════════════════════════════════════

@pytest.fixture(autouse=True)
def _fresh_trust_store(tmp_path, monkeypatch):
    """Each test gets its own approval store (an app-owned file)."""
    monkeypatch.setenv("PORYSUITE_STATE_DIR", str(tmp_path / "state"))
    os.makedirs(tmp_path / "state", exist_ok=True)
    from eventide.backend.constants_manager import ConstantsManager
    ConstantsManager._providers = {}
    _purge_plugin_modules()          # a test that never unloaded its manager
    yield
    ConstantsManager._providers = {}
    _purge_plugin_modules()


def _purge_plugin_modules():
    for n in [n for n in sys.modules
              if n.startswith("_porysuite_project_plugin_")]:
        del sys.modules[n]


def _project(tmp_path, name="proj", maps=("PalletTown", "Route1")):
    root = tmp_path / name
    for m in maps:
        os.makedirs(root / "data" / "maps" / m, exist_ok=True)
    return str(root)


def _add_example(project):
    dst = os.path.join(project, PLUGINS_DIR_NAME, "map_notes")
    shutil.copytree(EXAMPLE, dst)
    return dst


def _add_plugin(project, folder, code, **manifest):
    d = os.path.join(project, PLUGINS_DIR_NAME, folder)
    os.makedirs(d, exist_ok=True)
    m = {"id": f"test.{folder}", "name": folder.title(), "version": "1.0",
         "api_version": PLUGIN_API_VERSION}
    m.update(manifest)
    with open(os.path.join(d, "plugin.json"), "w", encoding="utf-8") as f:
        json.dump(m, f)
    with open(os.path.join(d, "plugin.py"), "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(code))
    return d


# A minimal well-behaved editor, parameterised by what should go wrong.
_EDITOR = '''
from PyQt6.QtWidgets import QWidget

FAIL = {fail!r}

def register(ctx):
    if FAIL == "register":
        raise RuntimeError("register blew up")
    ctx.add_editor("main", "Test Editor", lambda parent: Ed(ctx, parent))
    ctx.provide_constants("TESTCONST_", lambda: ["TESTCONST_FROM_PLUGIN"])

class Ed(QWidget):
    def __init__(self, ctx, parent=None):
        if FAIL == "factory":
            raise ValueError("factory blew up")
        super().__init__(parent)
        self.ctx = ctx
        self.dirty = False
        self.saved = 0
    def load(self):
        if FAIL == "load":
            raise OSError("load blew up")
        self.dirty = False
    def has_unsaved_changes(self):
        if FAIL == "probe":
            raise RuntimeError("probe blew up")
        return self.dirty
    def edit(self):
        self.dirty = True
        self.ctx.set_dirty("main", True)
    def save(self):
        if FAIL == "save_raises":
            raise IOError("disk full")
        if FAIL == "save_false":
            return False
        if FAIL == "save_lies":
            return True          # says yes, keeps the edit: must be caught
        self.saved += 1
        self.dirty = False
        self.ctx.set_dirty("main", False)
        return True
'''


def _editor_plugin(project, folder="good", fail=None, **manifest):
    return _add_plugin(project, folder, _EDITOR.format(fail=fail), **manifest)


def _allow(_m):
    return trust.ALLOW


class _RecordingHost:
    """The manager's ui_host interface, recording every call."""

    def __init__(self):
        self.pages, self.dirty, self.saved_paths = [], {}, []

    def add_page(self, rec):
        self.pages.append(rec.key)

    def remove_page(self, rec):
        self.pages.remove(rec.key)

    def set_dirty(self, rec, d):
        self.dirty[rec.key] = d

    def notify_file_saved(self, path):
        self.saved_paths.append(path)


def _plugin_modules():
    return [n for n in sys.modules if n.startswith("_porysuite_project_plugin_")]


# ════════════════════════════════════════════════════════════════════════════
# discovery, manifest, compatibility
# ════════════════════════════════════════════════════════════════════════════

def test_a_project_without_plugins_gets_nothing(tmp_path):
    proj = _project(tmp_path)
    mgr = PluginManager(VERSION, ask=_allow)
    assert mgr.load_project(proj) == []
    assert mgr.editors() == []
    assert not mgr.has_unsaved_changes()


def test_discovery_reads_every_plugin_folder_without_running_it(tmp_path):
    proj = _project(tmp_path)
    _add_example(proj)
    _add_plugin(proj, "boom", "raise SystemExit('must never run')")
    found = discover(proj)
    assert [m.id for m in found] == ["test.boom", "example.map_notes"] or \
        sorted(m.id for m in found) == ["example.map_notes", "test.boom"]
    assert all(not m.errors for m in found)


@pytest.mark.parametrize("manifest,expect", [
    ({"id": ""}, '"id" is required'),
    ({"id": "bad id!"}, '"id" may use only'),
    ({"api_version": None}, None),          # reported by compatibility
    ({"entry": "../outside.py"}, '"entry" must be'),
    ({"entry": "missing.py"}, "does not exist"),
    ({"uses_project_code": ["../../x.py"]}, "inside the project"),
])
def test_a_broken_manifest_is_reported_not_loaded(tmp_path, manifest, expect):
    proj = _project(tmp_path)
    _editor_plugin(proj, **manifest)
    mgr = PluginManager(VERSION, ask=_allow)
    (st,) = mgr.load_project(proj)
    if expect is None:
        assert st.status == INCOMPATIBLE
    else:
        assert st.status == INVALID and expect in st.message
    assert mgr.editors() == [] and _plugin_modules() == []


def test_unreadable_manifest_json(tmp_path):
    proj = _project(tmp_path)
    d = _editor_plugin(proj)
    with open(os.path.join(d, "plugin.json"), "w") as f:
        f.write("{ not json")
    (st,) = PluginManager(VERSION, ask=_allow).load_project(proj)
    assert st.status == INVALID and "could not be read" in st.message


@pytest.mark.parametrize("manifest,why", [
    ({"api_version": PLUGIN_API_VERSION + 1}, "plugin API version"),
    ({"api_version": "1"}, "plugin API version"),
    ({"min_porysuite": "9.0.0"}, "or newer"),
    ({"max_porysuite": "0.0.1"}, "up to"),
])
def test_incompatible_plugins_never_run_and_never_ask(tmp_path, manifest, why):
    proj = _project(tmp_path)
    _editor_plugin(proj, **manifest)
    asked = []
    mgr = PluginManager(VERSION, ask=lambda m: asked.append(m) or trust.ALLOW)
    (st,) = mgr.load_project(proj)
    assert st.status == INCOMPATIBLE and why in st.message
    assert asked == [] and _plugin_modules() == []


def test_version_window_that_includes_this_version_loads(tmp_path):
    proj = _project(tmp_path)
    _editor_plugin(proj, min_porysuite="0.1.0", max_porysuite="0.9.99")
    (st,) = PluginManager(VERSION, ask=_allow).load_project(proj)
    assert st.status == LOADED


# ════════════════════════════════════════════════════════════════════════════
# trust
# ════════════════════════════════════════════════════════════════════════════

def test_plugin_code_does_not_run_until_approved(tmp_path):
    proj = _project(tmp_path)
    marker = tmp_path / "ran.txt"
    _add_plugin(proj, "spy", f"""
        open({str(marker)!r}, "w").write("ran")
        def register(ctx):
            pass
    """)
    mgr = PluginManager(VERSION, ask=lambda m: None)      # "Ask Me Later"
    (st,) = mgr.load_project(proj)
    assert st.status == NOT_APPROVED and not marker.exists()
    mgr = PluginManager(VERSION, ask=lambda m: trust.DENY)
    (st,) = mgr.load_project(proj)
    assert st.status == NOT_APPROVED and not marker.exists()
    # Refused is remembered: not asked again, still not run.
    asked = []
    mgr = PluginManager(VERSION, ask=lambda m: asked.append(1))
    (st,) = mgr.load_project(proj)
    assert asked == [] and st.status == NOT_APPROVED and not marker.exists()


def test_approval_is_remembered_per_project(tmp_path):
    a, b = _project(tmp_path, "a"), _project(tmp_path, "b")
    _editor_plugin(a)
    _editor_plugin(b)
    PluginManager(VERSION, ask=_allow).load_project(a)
    asked = []
    mgr = PluginManager(VERSION, ask=lambda m: asked.append(m.id))
    assert mgr.load_project(a)[0].status == LOADED and asked == []
    mgr.unload()
    # The same plugin in ANOTHER project is a separate question.
    assert mgr.load_project(b)[0].status == NOT_APPROVED
    assert asked == ["test.good"]


def test_changed_code_asks_again(tmp_path):
    proj = _project(tmp_path)
    d = _editor_plugin(proj)
    PluginManager(VERSION, ask=_allow).load_project(proj)
    with open(os.path.join(d, "plugin.py"), "a", encoding="utf-8") as f:
        f.write("\n# a teammate's change\n")
    asked = []
    (st,) = PluginManager(VERSION, ask=lambda m: asked.append(1)).load_project(proj)
    assert asked == [1] and st.status == NOT_APPROVED


def test_project_code_the_plugin_uses_is_part_of_the_approval(tmp_path):
    proj = _project(tmp_path)
    os.makedirs(os.path.join(proj, "tools"))
    helper = os.path.join(proj, "tools", "helper.py")
    with open(helper, "w") as f:
        f.write("X = 1\n")
    d = _editor_plugin(proj, uses_project_code=["tools/helper.py"])
    before = fingerprint(d, proj, ("tools/helper.py",))
    with open(helper, "w") as f:
        f.write("X = 2\n")
    assert fingerprint(d, proj, ("tools/helper.py",)) != before


def test_line_endings_and_plugin_data_files_do_not_void_approval(tmp_path):
    proj = _project(tmp_path)
    d = _editor_plugin(proj)
    before = fingerprint(d)
    path = os.path.join(d, "plugin.py")
    lf = open(path, "rb").read().replace(bytes([13, 10]), bytes([10]))
    open(path, "wb").write(lf)
    assert fingerprint(d) == before
    open(path, "wb").write(lf.replace(bytes([10]), bytes([13, 10])))
    with open(os.path.join(d, "notes.json"), "w") as f:
        f.write("{}")
    assert fingerprint(d) == before


def test_trust_store_is_an_app_file_not_a_project_file(tmp_path):
    proj = _project(tmp_path)
    _editor_plugin(proj)
    PluginManager(VERSION, ask=_allow).load_project(proj)
    store = tmp_path / "state" / "data" / "project_plugin_trust.json"
    assert store.is_file()
    for dirpath, _d, files in os.walk(proj):
        assert "project_plugin_trust.json" not in files


def _touch_code(d):
    with open(os.path.join(d, "plugin.py"), "a", encoding="utf-8") as f:
        f.write("\n# a teammate's change\n")


def test_dont_ask_again_survives_code_changes(tmp_path):
    proj = _project(tmp_path)
    d = _editor_plugin(proj)
    (st,) = PluginManager(VERSION, ask=lambda m: trust.ALWAYS).load_project(proj)
    assert st.status == LOADED
    assert trust.is_always(proj, "test.good")
    _touch_code(d)
    asked, logged = [], []
    mgr = PluginManager(VERSION, ask=lambda m: asked.append(1),
                        log=logged.append)
    (st,) = mgr.load_project(proj)
    assert asked == [] and st.status == LOADED, "not asked, still runs"
    assert any("code changed since you approved" in m for m in logged), logged
    mgr.unload()
    # Only for THIS project.
    other = _project(tmp_path, "other")
    _editor_plugin(other)
    (st,) = PluginManager(VERSION, ask=lambda m: asked.append(1)).load_project(other)
    assert asked == [1] and st.status == NOT_APPROVED


def test_dont_ask_again_can_be_turned_off_and_ends_on_stop(tmp_path):
    proj = _project(tmp_path)
    d = _editor_plugin(proj)
    mgr = PluginManager(VERSION, ask=lambda m: None)
    mgr.load_project(proj)
    mgr.set_always("test.good", True)            # Tools -> Project Plugins
    assert mgr.state("test.good").status == LOADED and trust.is_always(proj, "test.good")
    mgr.set_approval("test.good", True)          # "Run It" keeps it
    assert trust.is_always(proj, "test.good")
    mgr.set_always("test.good", False)
    assert not trust.is_always(proj, "test.good")
    assert mgr.state("test.good").status == LOADED, "unticking does not stop it"
    _touch_code(d)
    asked = []
    (st,) = PluginManager(VERSION, ask=lambda m: asked.append(1)).load_project(proj)
    assert asked == [1], "unticked: a code change asks again"
    mgr = PluginManager(VERSION, ask=lambda m: trust.ALWAYS)
    mgr.load_project(proj)
    mgr.set_approval("test.good", False)         # "Stop Running It"
    assert not trust.is_always(proj, "test.good")
    assert mgr.state("test.good").status == NOT_APPROVED
    asked = []
    (st,) = PluginManager(VERSION, ask=lambda m: asked.append(1)).load_project(proj)
    assert asked == [] and st.status == NOT_APPROVED, "refused stays refused"


def test_the_question_offers_dont_ask_again(monkeypatch):
    from ui import project_plugin_host as hostmod

    class Fake:
        window = None
    m = type("M", (), {"name": "N", "version": "1", "author": "",
                       "description": "", "folder": "f"})()
    for tick, button, want in [(True, "Run It", trust.ALWAYS),
                               (False, "Run It", trust.ALLOW),
                               (True, "Don't Run It", trust.DENY),
                               (True, "Ask Me Later", None)]:
        def fake_exec(box, tick=tick, button=button):
            box.checkBox().setChecked(tick)
            next(b for b in box.buttons() if b.text() == button).click()
        monkeypatch.setattr(QMessageBox, "exec", fake_exec)
        assert hostmod.ProjectPluginHost._ask(Fake(), m) == want, (tick, button)


def test_set_approval_loads_and_unloads(tmp_path):
    proj = _project(tmp_path)
    _editor_plugin(proj)
    host = _RecordingHost()
    mgr = PluginManager(VERSION, ask=lambda m: None, ui_host=host)
    mgr.load_project(proj)
    assert host.pages == []
    mgr.set_approval("test.good", True)
    assert mgr.state("test.good").status == LOADED
    assert host.pages == ["plugin:test.good:main"]
    mgr.set_approval("test.good", False)
    assert mgr.state("test.good").status == NOT_APPROVED
    assert host.pages == [] and _plugin_modules() == []


# ════════════════════════════════════════════════════════════════════════════
# failure isolation: a broken plugin never takes the app down
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("fail", ["register", "factory", "load"])
def test_a_plugin_that_raises_while_loading_is_removed_completely(tmp_path, fail):
    proj = _project(tmp_path)
    _editor_plugin(proj, "bad", fail=fail)
    _editor_plugin(proj, "good")
    host = _RecordingHost()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    states = {s.id: s for s in mgr.load_project(proj)}
    assert states["test.bad"].status == FAILED
    assert "blew up" in states["test.bad"].message
    assert states["test.good"].status == LOADED
    assert host.pages == ["plugin:test.good:main"]
    from eventide.backend.constants_manager import ConstantsManager
    owners = list(ConstantsManager._providers)
    assert len(owners) == 1 and "good" in owners[0]
    assert all("bad" not in n for n in _plugin_modules())


def test_import_error_and_missing_register(tmp_path):
    proj = _project(tmp_path)
    _add_plugin(proj, "syntax", "def register(ctx)\n    pass\n")
    _add_plugin(proj, "noreg", "X = 1\n")
    states = {s.id: s for s in
              PluginManager(VERSION, ask=_allow).load_project(proj)}
    assert states["test.syntax"].status == FAILED
    assert "SyntaxError" in states["test.syntax"].message
    assert states["test.noreg"].status == FAILED
    assert "register" in states["test.noreg"].message
    assert _plugin_modules() == []


def test_an_editor_missing_a_required_method_fails_cleanly(tmp_path):
    proj = _project(tmp_path)
    _add_plugin(proj, "half", """
        from PyQt6.QtWidgets import QWidget
        def register(ctx):
            ctx.add_editor("x", "Half", lambda p: QWidget(p))
    """)
    (st,) = PluginManager(VERSION, ask=_allow).load_project(proj)
    assert st.status == FAILED and "load()" in st.message


def test_add_editor_outside_register_is_refused(tmp_path):
    proj = _project(tmp_path)
    _editor_plugin(proj)
    mgr = PluginManager(VERSION, ask=_allow)
    (st,) = mgr.load_project(proj)
    with pytest.raises(RuntimeError):
        st.context.add_editor("late", "Late", lambda p: None)


def test_plugin_log_and_no_bytecode_left_in_the_project(tmp_path):
    proj = _project(tmp_path)
    d = _add_plugin(proj, "pkg", """
        from . import helper
        def register(ctx):
            ctx.log("hello from " + helper.NAME)
    """)
    with open(os.path.join(d, "helper.py"), "w") as f:
        f.write("NAME = 'the helper'")
    lines = []
    mgr = PluginManager(VERSION, ask=_allow, log=lines.append)
    (st,) = mgr.load_project(proj)
    assert st.status == LOADED, st.message
    assert any("hello from the helper" in x and "Pkg" in x for x in lines)
    assert not os.path.isdir(os.path.join(d, "__pycache__"))


# ════════════════════════════════════════════════════════════════════════════
# unsaved changes and saving
# ════════════════════════════════════════════════════════════════════════════

class _Status:
    def __init__(self):
        self.msg = ""

    def showMessage(self, m, t=0):
        self.msg = m


def _save_stand():
    """The SHIPPING Save All, _editor_dirty and _confirm_saved bound to a
    minimal window with no other editors."""
    import ui.unified_mainwindow as um
    U = um.UnifiedMainWindow

    class Stand(QWidget):
        _on_save_all = U._on_save_all
        _editor_dirty = U._editor_dirty
        _confirm_saved = U._confirm_saved
        _report_save_outcome = U._report_save_outcome
        _has_unsaved_changes = U._has_unsaved_changes

        def __init__(self):
            super().__init__()
            self.logs = []
            self._st = _Status()
            self._porysuite_window = None
            self._eventide_window = None
            self.dots = {}

        def log_message(self, m):
            self.logs.append(m)

        def statusBar(self):
            return self._st

        def set_page_dirty(self, key, d):
            self.dots[key] = d

    return Stand()


@pytest.fixture
def yes_to_save(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    warned = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warned.append(a)))
    return warned


def _loaded_with_stand(tmp_path, fail=None):
    from ui.project_plugin_host import ProjectPluginHost
    proj = _project(tmp_path)
    _editor_plugin(proj, fail=fail)
    stand = _save_stand()

    class Host(_RecordingHost):
        def save_all(self, outcome):
            mgr.save_all(outcome, stand._editor_dirty, stand._confirm_saved)

        def has_unsaved_changes(self):
            return mgr.has_unsaved_changes()

    host = Host()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    mgr.load_project(proj)
    stand._plugin_host = host
    (rec,) = mgr.editors()
    assert ProjectPluginHost.save_all       # the real host has the same API
    return stand, mgr, rec, host


def test_an_edit_lights_the_marker_and_the_unsaved_prompt(tmp_path):
    stand, mgr, rec, host = _loaded_with_stand(tmp_path)
    assert not stand._has_unsaved_changes()
    rec.widget.edit()
    assert host.dirty[rec.key] is True
    assert mgr.has_unsaved_changes() and stand._has_unsaved_changes()


def test_save_all_saves_a_dirty_plugin_editor(tmp_path, yes_to_save):
    stand, mgr, rec, host = _loaded_with_stand(tmp_path)
    rec.widget.edit()
    assert stand._on_save_all() is True
    assert rec.widget.saved == 1 and not mgr.has_unsaved_changes()
    assert host.dirty[rec.key] is False
    assert yes_to_save == []


def test_save_all_with_nothing_to_save_does_not_call_save(tmp_path, yes_to_save):
    stand, mgr, rec, host = _loaded_with_stand(tmp_path)
    assert stand._on_save_all() is True
    assert rec.widget.saved == 0


@pytest.mark.parametrize("fail", ["save_raises", "save_false", "save_lies",
                                  "probe"])
def test_a_failed_plugin_save_is_reported_and_stays_dirty(tmp_path, yes_to_save,
                                                         fail):
    stand, mgr, rec, host = _loaded_with_stand(tmp_path, fail=fail)
    if fail != "probe":
        rec.widget.edit()
    assert stand._on_save_all() is False          # a close/F5 must not proceed
    assert yes_to_save, "the user must be told the save did not happen"
    assert host.dirty.get(rec.key) is not False
    assert stand._has_unsaved_changes()


# ════════════════════════════════════════════════════════════════════════════
# unloading and switching projects
# ════════════════════════════════════════════════════════════════════════════

def test_switching_projects_unloads_everything(tmp_path):
    a = _project(tmp_path, "a")
    b = _project(tmp_path, "b")
    _editor_plugin(a)
    host = _RecordingHost()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    mgr.load_project(a)
    assert host.pages and _plugin_modules()
    from eventide.backend.constants_manager import ConstantsManager
    assert ConstantsManager._providers
    mgr.load_project(b)                    # a project with no plugins
    assert host.pages == [] and mgr.editors() == []
    assert _plugin_modules() == [] and ConstantsManager._providers == {}


def test_unload_calls_shutdown_and_survives_one_that_raises(tmp_path):
    proj = _project(tmp_path)
    log = tmp_path / "shutdown.txt"
    _add_plugin(proj, "sd", f"""
        from PyQt6.QtWidgets import QWidget
        def register(ctx):
            ctx.add_editor("a", "A", lambda p: Ed(p))
            ctx.add_editor("b", "B", lambda p: Ed(p))
        class Ed(QWidget):
            def load(self): pass
            def has_unsaved_changes(self): return False
            def save(self): return True
            def shutdown(self):
                with open({str(log)!r}, "a") as f:
                    f.write("x")
                raise RuntimeError("shutdown blew up")
    """)
    host = _RecordingHost()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    mgr.load_project(proj)
    assert len(host.pages) == 2
    mgr.unload()
    assert log.read_text() == "xx" and host.pages == []


def test_reload_picks_up_a_new_plugin(tmp_path):
    proj = _project(tmp_path)
    mgr = PluginManager(VERSION, ask=_allow)
    assert mgr.load_project(proj) == []
    _editor_plugin(proj)
    assert [s.status for s in mgr.reload()] == [LOADED]


# ════════════════════════════════════════════════════════════════════════════
# EVENTide sees plugin-provided constants at once (generic hook)
# ════════════════════════════════════════════════════════════════════════════

def test_provided_constants_reach_eventide_pickers_live(tmp_path, vanilla_mirror):
    from eventide.backend.constants_manager import ConstantsManager
    ConstantsManager.load(str(vanilla_mirror))
    assert ConstantsManager.with_prefix("TESTCONST_") == []
    proj = _project(tmp_path)
    names = ["TESTCONST_ONE"]
    _add_plugin(proj, "consts", """
        NAMES = []
        def register(ctx):
            ctx.provide_constants("TESTCONST_", lambda: list(NAMES))
    """)
    mgr = PluginManager(VERSION, ask=_allow)
    mgr.load_project(proj)
    mod = sys.modules[mgr.states[0].module_name]
    mod.NAMES.extend(names)
    assert ConstantsManager.with_prefix("TESTCONST_") == ["TESTCONST_ONE"]
    mod.NAMES.append("TESTCONST_TWO")      # created later: visible at once
    assert ConstantsManager.with_prefix("TESTCONST_") == [
        "TESTCONST_ONE", "TESTCONST_TWO"]
    # Header names are never duplicated, and families keep their order.
    items = ConstantsManager.with_prefix("ITEM_")
    assert len(items) == len(set(items))
    mgr.unload()
    assert ConstantsManager.with_prefix("TESTCONST_") == []


def test_a_provider_that_raises_loses_only_itself(tmp_path):
    from eventide.backend.constants_manager import ConstantsManager
    ConstantsManager.add_provider("bad", "ZZ_", lambda: 1 / 0)
    ConstantsManager.add_provider("good", "ZZ_", lambda: ["ZZ_A", "nope"])
    assert ConstantsManager._with_provided("ZZ_", []) == ["ZZ_A"]


# ════════════════════════════════════════════════════════════════════════════
# the public example plugin, end to end, against a copy of vanilla's maps
# ════════════════════════════════════════════════════════════════════════════

def test_example_plugin_on_a_vanilla_copy(tmp_path, vanilla_mirror):
    maps = sorted(os.listdir(os.path.join(vanilla_mirror, "data", "maps")))
    maps = [m for m in maps if os.path.isdir(
        os.path.join(vanilla_mirror, "data", "maps", m))][:5]
    proj = _project(tmp_path, maps=maps)
    _add_example(proj)
    host = _RecordingHost()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    (st,) = mgr.load_project(proj)
    assert st.status == LOADED, st.message
    (rec,) = mgr.editors()
    ed = rec.widget
    assert ed.maps.count() == len(maps)
    ed.maps.setCurrentRow(0)
    ed.text.setPlainText("Starting town.")
    assert ed.has_unsaved_changes() and host.dirty[rec.key] is True
    assert ed.save() is True and not ed.has_unsaved_changes()
    notes = os.path.join(proj, PLUGINS_DIR_NAME, "map_notes", "notes.json")
    assert json.load(open(notes, encoding="utf-8")) == {maps[0]: "Starting town."}
    assert host.saved_paths == [notes]
    ed.text.setPlainText("changed, then F5")
    ed.load()                                # F5: edits gone, marker off
    assert not ed.has_unsaved_changes() and host.dirty[rec.key] is False


# ════════════════════════════════════════════════════════════════════════════
# the window side: pages appear and disappear like built-in pages
# ════════════════════════════════════════════════════════════════════════════

def _page_stand():
    import ui.unified_mainwindow as um
    U = um.UnifiedMainWindow

    class Stand(QWidget):
        file_saved = pyqtSignal(str)
        set_page_dirty = U.set_page_dirty
        _icon_with_dirty_dot = U._icon_with_dirty_dot
        _switch_page = U._switch_page

        def __init__(self):
            super().__init__()
            lay = QVBoxLayout(self)
            self.stack = QStackedWidget()
            lay.addWidget(self.stack)
            self._toolbar2 = QToolBar()
            lay.addWidget(self._toolbar2)
            self._play_action = QAction("Play", self)
            self._toolbar2.addAction(self._play_action)
            self._page_button_group = QButtonGroup(self)
            self._view_menu = QMenu(self)
            self._view_actions = {}
            self._page_indices = {"pokemon": self.stack.addWidget(QWidget())}
            self._page_buttons, self._page_base_icons = {}, {}
            self._page_button_actions, self._page_labels = {}, {}
            self._page_dirty_counts, self._section_to_page = {}, {}
            self._current_page_name = "pokemon"
            self.logs = []

        def _load_hidden_tabs(self):
            return set()

        def _switch_to_page(self, name):
            self._switch_page(name)

        def log_message(self, m):
            self.logs.append(m)

    return Stand()


def test_host_adds_and_removes_pages_cleanly(tmp_path):
    from ui.project_plugin_host import ProjectPluginHost
    win = _page_stand()
    host = ProjectPluginHost(win)
    host.manager.ask = _allow
    proj = _project(tmp_path)
    _editor_plugin(proj, "one")
    _editor_plugin(proj, "two")
    host.load_project(proj)
    keys = ["plugin:test.one:main", "plugin:test.two:main"]
    for k in keys:
        assert k in win._page_indices and k in win._page_buttons
        assert k in win._page_button_actions and k in win._view_actions
        assert win._section_to_page[k] == k
    # The toolbar buttons sit before Play.
    acts = win._toolbar2.actions()
    assert acts[-1] is win._play_action
    # Pages switch, and an edit lights the button's dot and the window flag.
    win._switch_page(keys[1])
    assert win.stack.currentIndex() == win._page_indices[keys[1]]
    rec = host.manager.editors()[1]
    rec.widget.edit()
    assert win._page_dirty_counts[keys[1]] == 1 and win.isWindowModified()
    # Unloading the FIRST plugin must keep the second one's index right.
    host.manager.set_approval("test.one", False)
    assert keys[0] not in win._page_indices
    assert win.stack.widget(win._page_indices[keys[1]]) is rec.widget
    assert win.stack.widget(win._page_indices["pokemon"]) is not None
    host.unload()
    for k in keys:
        for d in (win._page_indices, win._page_buttons, win._page_labels,
                  win._page_button_actions, win._view_actions,
                  win._section_to_page, win._page_base_icons):
            assert k not in d
    assert win._toolbar2.actions() == [win._play_action]
    assert win._view_menu.actions() == []
    assert win.stack.count() == 1
