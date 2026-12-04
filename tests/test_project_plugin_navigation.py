"""Plugin navigation API: ctx.show_editor, ctx.open_script_location and
ctx.add_command_action (core/project_plugins/api.py).

Two layers, both on throwaway projects:
* the plugin manager: what a plugin registers, routes and loses on unload;
* EVENTide's side (eventide/backend/command_actions.py and
  EventEditorTab.open_script_location / the command right-click menu), with
  the editor rooted at a private copy of the vanilla reference
  (vanilla_mirror). Nothing reads or writes a real project.
"""
from __future__ import annotations

import json
import os
import re
import sys
import textwrap

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.project_plugins import trust  # noqa: E402
from core.project_plugins.api import PLUGIN_API_VERSION, PLUGINS_DIR_NAME  # noqa: E402
from core.project_plugins.manager import FAILED, LOADED, PluginManager  # noqa: E402
from eventide.backend import command_actions  # noqa: E402

VERSION = "0.1.57b"


@pytest.fixture(autouse=True)
def _clean(tmp_path, monkeypatch):
    monkeypatch.setenv("PORYSUITE_STATE_DIR", str(tmp_path / "state"))
    os.makedirs(tmp_path / "state", exist_ok=True)
    command_actions.clear()
    _purge()
    yield
    command_actions.clear()
    _purge()


def _purge():
    for n in [n for n in sys.modules if n.startswith("_porysuite_project_plugin_")]:
        del sys.modules[n]


def _allow(_m):
    return trust.ALLOW


def _plugin(project, code, folder="nav"):
    d = os.path.join(project, PLUGINS_DIR_NAME, folder)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "plugin.json"), "w", encoding="utf-8") as f:
        json.dump({"id": f"test.{folder}", "name": folder, "version": "1",
                   "api_version": PLUGIN_API_VERSION}, f)
    with open(os.path.join(d, "plugin.py"), "w", encoding="utf-8") as f:
        f.write(textwrap.dedent(code))
    return d


_NAV = '''
from PyQt6.QtWidgets import QWidget
CALLS = []

def register(ctx):
    ctx.add_editor("main", "Nav", lambda parent: Ed(ctx, parent))
    ctx.add_command_action(["giveitem"], "Fixed label", CALLS.append)
    ctx.add_command_action(("msgbox", "message"),
                           lambda c: "Label for " + c["args"][0] if c["args"] else "",
                           CALLS.append)
    ctx.add_command_action(["setflag"], "Broken", lambda c: 1 / 0)

class Ed(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
    def load(self): pass
    def has_unsaved_changes(self): return False
    def save(self): return True
'''


class _Host:
    """The manager's ui_host, recording navigation calls."""

    def __init__(self, ok=True):
        self.ok, self.shown, self.opened = ok, [], []

    def add_page(self, rec): pass
    def remove_page(self, rec): pass
    def set_dirty(self, rec, d): pass
    def notify_file_saved(self, p): pass

    def show_page(self, rec):
        self.shown.append(rec.key)
        return self.ok

    def open_script_location(self, path, line):
        self.opened.append((path, line))
        return self.ok


def _loaded(tmp_path, code=_NAV, name="proj", host=None):
    proj = str(tmp_path / name)
    os.makedirs(os.path.join(proj, "data", "maps", "PalletTown"))
    _plugin(proj, code)
    host = host or _Host()
    mgr = PluginManager(VERSION, ask=_allow, ui_host=host)
    (st,) = mgr.load_project(proj)
    assert st.status == LOADED, st.message
    return proj, mgr, st, host


# ════════════════════════════════════════════════════════════════════════════
# command actions through the manager
# ════════════════════════════════════════════════════════════════════════════

def test_command_actions_appear_only_for_their_macros(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    acts = command_actions.actions_for(("giveitem", "ITEM_POTION, 1"), "PalletTown")
    assert [t for t, _ in acts] == ["Fixed label"]
    acts[0][1]()
    mod = sys.modules[st.module_name]
    assert mod.CALLS[-1] == {"macro": "giveitem", "args": ["ITEM_POTION", "1"],
                             "text": "ITEM_POTION, 1", "map": "PalletTown"}
    assert [t for t, _ in command_actions.actions_for(
        ("msgbox", "PalletTown_Text_Sign, MSGBOX_SIGN"))] == [
        "Label for PalletTown_Text_Sign"]
    assert command_actions.actions_for(("msgbox", "")) == [], \
        "a label function returning '' leaves the entry out"
    assert command_actions.actions_for(("lock",)) == []
    assert command_actions.actions_for(None) == []


def test_a_failing_action_is_logged_not_raised(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    logged = []
    mgr._log_cb = logged.append
    (text, run), = command_actions.actions_for(("setflag", "FLAG_X"))
    run()                                     # must not raise
    assert any("command action failed" in m and "ZeroDivisionError" in m
               for m in logged), logged


def test_actions_go_on_unload_and_on_project_switch(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    assert command_actions._entries
    mgr.unload()
    assert command_actions._entries == {}
    assert command_actions.actions_for(("giveitem", "ITEM_POTION")) == []
    mgr.load_project(proj)
    assert command_actions.actions_for(("giveitem", "ITEM_POTION"))
    other = str(tmp_path / "other")
    os.makedirs(other)
    mgr.load_project(other)                   # a project without plugins
    assert command_actions._entries == {}


def test_actions_of_a_plugin_that_fails_later_are_not_left_behind(tmp_path):
    code = _NAV.replace("def load(self): pass",
                        "def load(self): raise RuntimeError('no')")
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    _plugin(proj, code)
    mgr = PluginManager(VERSION, ask=_allow, ui_host=_Host())
    (st,) = mgr.load_project(proj)
    assert st.status == FAILED
    assert command_actions._entries == {}


@pytest.mark.parametrize("call,err", [
    ('ctx.add_command_action([], "x", print)', "at least one"),
    ('ctx.add_command_action(["lock"], "", print)', "label"),
    ('ctx.add_command_action(["lock"], "x", "not callable")', "callable"),
])
def test_bad_command_actions_fail_the_plugin(tmp_path, call, err):
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    _plugin(proj, f"def register(ctx):\n    {call}\n")
    mgr = PluginManager(VERSION, ask=_allow)
    (st,) = mgr.load_project(proj)
    assert st.status == FAILED and err in st.message, st.message
    assert command_actions._entries == {}


def test_command_actions_only_from_register(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    with pytest.raises(RuntimeError, match="register"):
        st.context.add_command_action(["lock"], "late", print)


# ════════════════════════════════════════════════════════════════════════════
# show_editor / open_script_location through the manager
# ════════════════════════════════════════════════════════════════════════════

def test_show_editor_routes_to_the_host(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    assert st.context.show_editor("main") is True
    assert host.shown == ["plugin:test.nav:main"]
    assert st.context.show_editor("nope") is False
    host.ok = False
    assert st.context.show_editor("main") is False


def test_open_script_location_paths(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    rel = "data/maps/PalletTown/scripts.inc"
    assert st.context.open_script_location(rel, 3) is True
    assert host.opened == [(os.path.abspath(os.path.join(proj, rel)), 3)]
    host.opened.clear()
    assert st.context.open_script_location(os.path.join(proj, rel), "4") is True
    assert host.opened[-1][1] == 4
    host.opened.clear()
    for bad in [("../outside.inc", 1), (rel, 0), (rel, "x"),
                (os.path.join(str(tmp_path), "elsewhere.inc"), 1)]:
        assert st.context.open_script_location(*bad) is False
    assert host.opened == [], "nothing outside the project reaches the host"


def test_navigation_after_unload_is_refused(tmp_path):
    proj, mgr, st, host = _loaded(tmp_path)
    ctx = st.context
    mgr.unload()
    with pytest.raises(RuntimeError, match="no longer loaded"):
        ctx.show_editor("main")
    with pytest.raises(RuntimeError, match="no longer loaded"):
        ctx.open_script_location("data/x.inc", 1)
    assert host.shown == [] and host.opened == []


# ════════════════════════════════════════════════════════════════════════════
# EVENTide's side, on a copy of the vanilla reference
# ════════════════════════════════════════════════════════════════════════════

class _StubMW:
    def __init__(self):
        self.logs, self.modified = [], False

    def log_message(self, msg, *a, **k):
        self.logs.append(str(msg))

    def isWindowModified(self):
        return self.modified

    def setWindowModified(self, v=True):
        self.modified = bool(v)


@pytest.fixture
def tab(vanilla_mirror, monkeypatch):
    import eventide.ui.event_editor_tab as eet
    told = []
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: told.append(a[2] if len(a) > 2 else "")),
                            raising=False)
    monkeypatch.setattr(eet.QMessageBox, "question",
                        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
                        raising=False)
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = vanilla_mirror
    t._told = told
    return t


def _owned_command_line(root, map_name, want_repeat=False):
    """(scripts.inc path, line, label) of a command under a label an event of
    *map_name* runs. With *want_repeat*, a line whose command text occurs
    earlier under the same label too (so the right occurrence must be found)."""
    mdir = root / "data" / "maps" / map_name
    events = json.loads((mdir / "map.json").read_text(encoding="utf-8"))
    owned = {e.get("script") for e in events.get("object_events", [])}
    lines = (mdir / "scripts.inc").read_text(encoding="utf-8").splitlines()
    label, seen = None, set()
    for n, raw in enumerate(lines, 1):
        m = re.match(r"^(\w+)::?\s*$", raw)
        if m:
            label, seen = m.group(1), set()
            continue
        code = raw.split("@")[0].strip()
        if not label or label not in owned or not code or code.startswith("."):
            continue
        if code in ("end", "return", "release", "releaseall"):
            continue
        if not want_repeat and n > 3:
            return mdir / "scripts.inc", n, label
        if want_repeat and code in seen:
            return mdir / "scripts.inc", n, label
        seen.add(code)
    return None


def _selected(tab):
    row = tab._cmd_list.currentRow()
    return tab._cmd_tuples[row] if 0 <= row < len(tab._cmd_tuples) else None


def _key(text):
    code = text.split("@")[0].strip()
    parts = code.split(None, 1)
    return parts[0], re.sub(r"\s*,\s*", ", ", parts[1].strip()) if len(parts) > 1 else ""


def _tuple_key(cmd):
    return str(cmd[0]), re.sub(r"\s*,\s*", ", ",
                               " ".join(str(p) for p in cmd[1:] if p is not None).strip())


def _find_map(root, want_repeat=False):
    for name in ("PalletTown", "ViridianCity", "PewterCity", "CeruleanCity",
                 "Route1", "Route2", "LavenderTown", "VermilionCity",
                 "CeladonCity", "FuchsiaCity", "SaffronCity", "CinnabarIsland"):
        if (root / "data" / "maps" / name / "map.json").is_file():
            hit = _owned_command_line(root, name, want_repeat)
            if hit:
                return name, hit
    return None, None


def test_open_script_location_selects_the_command(tab, vanilla_mirror):
    name, hit = _find_map(vanilla_mirror)
    assert hit, "the vanilla copy has a map script to open"
    path, line, label = hit
    want = _key(path.read_text(encoding="utf-8").splitlines()[line - 1])
    assert tab.open_script_location(path, line) is True
    assert tab._current_map == name
    assert _selected(tab) is not None and _tuple_key(_selected(tab)) == want


def test_open_script_location_finds_the_right_one_of_repeated_commands(tab, vanilla_mirror):
    name, hit = _find_map(vanilla_mirror, want_repeat=True)
    if not hit:
        pytest.skip("no repeated command under an event label in these maps")
    path, line, label = hit
    lines = path.read_text(encoding="utf-8").splitlines()
    want = _key(lines[line - 1])
    start = next(n for n in range(line - 1, 0, -1)
                 if re.match(r"^" + re.escape(label) + r"::?", lines[n - 1]))
    nth = sum(1 for n in range(start + 1, line)
              if lines[n - 1].split("@")[0].strip() and _key(lines[n - 1]) == want)
    assert nth >= 1
    assert tab.open_script_location(path, line) is True
    row = tab._cmd_list.currentRow()
    same = [i for i, c in enumerate(tab._cmd_tuples) if c and _tuple_key(c) == want]
    assert len(same) > nth and row == same[nth], (row, same, nth)


def test_the_open_map_is_never_reloaded(tab, vanilla_mirror, monkeypatch):
    name, (path, line, label) = _find_map(vanilla_mirror)
    assert tab.open_script_location(path, line)
    objects = tab._objects
    asked = []
    monkeypatch.setattr(tab, "_check_unsaved_before_map_switch",
                        lambda: asked.append(1) or False)
    loads = []
    real = tab._load_map
    monkeypatch.setattr(tab, "_load_map", lambda d: loads.append(d) or real(d))
    tab._mw.modified = True                    # unsaved EVENTide edits
    assert tab.open_script_location(path, line) is True
    assert asked == [] and loads == [] and tab._objects is objects, \
        "the same map is not reloaded and nothing is asked"


def test_changing_map_asks_first_and_cancel_stays(tab, vanilla_mirror, monkeypatch):
    first, (p1, l1, _) = _find_map(vanilla_mirror)
    assert tab.open_script_location(p1, l1)
    other = next(n for n in ("Route1", "ViridianCity", "PewterCity", "Route2")
                 if n != first and _owned_command_line(vanilla_mirror, n))
    p2, l2, _ = _owned_command_line(vanilla_mirror, other)
    asked = []
    monkeypatch.setattr(tab, "_check_unsaved_before_map_switch",
                        lambda: asked.append(1) or False)      # Cancel
    assert tab.open_script_location(p2, l2) is False
    assert asked == [1] and tab._current_map == first
    monkeypatch.setattr(tab, "_check_unsaved_before_map_switch", lambda: True)
    assert tab.open_script_location(p2, l2) is True
    assert tab._current_map == other


def test_lines_that_cannot_be_shown_say_why(tab, vanilla_mirror, tmp_path):
    name, (path, line, label) = _find_map(vanilla_mirror)
    n = len(path.read_text(encoding="utf-8").splitlines())
    assert tab.open_script_location(path, n + 50) is False
    assert tab.open_script_location(vanilla_mirror / "data" / "nope.inc", 1) is False
    lonely = vanilla_mirror / "data" / "scripts" / "zz_nav_test_unused.inc"
    lonely.parent.mkdir(parents=True, exist_ok=True)
    lonely.write_text("ZzNavTest_Unused::\n\tlock\n\tend\n", encoding="utf-8")
    try:
        assert tab.open_script_location(lonely, 2) is False
    finally:
        lonely.unlink()
    assert len(tab._told) == 3 and all(tab._told), tab._told


def _menu_texts(tab, monkeypatch, pick=None):
    """Open the command right-click menu; return its entries' texts and,
    with *pick*, choose the entry with that text."""
    seen = []

    def fake_exec(menu, *a, **k):
        acts = [a for a in menu.actions()]
        seen.extend(a.text() for a in acts)
        return next((a for a in acts if a.text() == pick), None)

    monkeypatch.setattr(QMenu, "exec", fake_exec)
    # Right-click ON the selected row, as the user does: the menu selects the
    # row under the mouse.
    item = tab._cmd_list.item(tab._cmd_list.currentRow())
    tab._cmd_list.scrollToItem(item)
    tab._on_cmd_context_menu(tab._cmd_list.visualItemRect(item).center())
    return seen


def test_menu_is_unchanged_without_plugin_actions(tab, vanilla_mirror, monkeypatch):
    name, (path, line, label) = _find_map(vanilla_mirror)
    assert tab.open_script_location(path, line)
    macro = str(_selected(tab)[0])
    base = _menu_texts(tab, monkeypatch)
    command_actions.add("someone", ["zz_not_this_macro"], "Other", print)
    assert _menu_texts(tab, monkeypatch) == base, \
        "an entry for another macro changes nothing"
    command_actions.clear()
    got = []
    command_actions.add("someone", [macro], lambda c: "Plugin: " + c["macro"], got.append)
    with_plugin = _menu_texts(tab, monkeypatch, pick="Plugin: " + macro)
    assert with_plugin[:len(base)] == base
    assert with_plugin[len(base):] == ["", "Plugin: " + macro], with_plugin[len(base):]
    assert got and got[0]["macro"] == macro and got[0]["map"] == name
