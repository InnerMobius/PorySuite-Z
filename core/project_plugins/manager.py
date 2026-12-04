"""Loading, saving and unloading a project's plugins.

Qt-free on purpose: the window side is a small *ui_host* object (see
``ui/project_plugin_host.py``) and every decision about trust goes through an
*ask* callback, so the whole lifecycle can be tested without a window.

Failure rule: nothing a plugin does may take the app down or cost the user
work in another editor. Every call into plugin code is wrapped; a plugin that
fails while loading is removed completely (pages, constants, modules) and
reported, and the rest of the app carries on.
"""

from __future__ import annotations

import importlib.util
import logging
import os
import re
import sys
import traceback
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from core.project_plugins import trust
from core.project_plugins.api import PluginContext
from core.project_plugins.discovery import discover, fingerprint
from core.project_plugins.manifest import PluginManifest

# Plugin states, as the Project Plugins window shows them.
LOADED = "loaded"
NOT_APPROVED = "not approved"     # the user said no, or not yet
INCOMPATIBLE = "incompatible"
INVALID = "invalid"               # its plugin.json is broken
FAILED = "failed"                 # its code raised while loading

_log = logging.getLogger("PorySuite.ProjectPlugins")
_log_file_ready = False


def _ensure_log_file() -> None:
    """Send this module's log to state_path('project_plugins.log')."""
    global _log_file_ready
    if _log_file_ready:
        return
    _log_file_ready = True
    try:
        from core.app_info import state_path
        handler = logging.FileHandler(state_path("project_plugins.log"),
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s"))
        _log.addHandler(handler)
        _log.setLevel(logging.DEBUG)
    except OSError:
        pass


@dataclass
class EditorRecord:
    """One editor page a plugin added."""
    state: "PluginState"
    editor_id: str
    title: str
    factory: Callable
    icon: str = ""
    tooltip: str = ""
    widget: object = None
    dirty: bool = False

    @property
    def key(self) -> str:
        """Unique page name inside the window."""
        return f"plugin:{self.state.manifest.id}:{self.editor_id}"

    @property
    def label(self) -> str:
        """How Save All and the unsaved-changes prompt name it."""
        return f"{self.title} (project plugin)"

    @property
    def icon_path(self) -> str:
        if not self.icon:
            return ""
        path = os.path.normpath(os.path.join(self.state.manifest.folder,
                                             self.icon))
        return path if os.path.isfile(path) else ""


@dataclass
class PluginState:
    manifest: PluginManifest
    status: str = NOT_APPROVED
    message: str = ""
    fingerprint: str = ""
    module_name: str = ""
    context: Optional[PluginContext] = None
    editors: List[EditorRecord] = field(default_factory=list)
    providers: List[tuple] = field(default_factory=list)  # (prefix, fn)
    command_actions: List[tuple] = field(default_factory=list)  # (macros, label, cb)

    @property
    def id(self) -> str:
        return self.manifest.id


class PluginManager:
    """The plugins of the project that is open right now (one at a time)."""

    _counter = 0          # makes every load's module names unique

    def __init__(self, app_version: str, *, ui_host=None,
                 ask: Optional[Callable] = None,
                 log: Optional[Callable[[str], None]] = None) -> None:
        self.app_version = app_version
        self.ui_host = ui_host
        #: ask(manifest) -> trust.ALLOW / trust.DENY / None ("not now").
        self.ask = ask
        self._log_cb = log
        self.project_dir = ""
        self.states: List[PluginState] = []
        _ensure_log_file()

    # ── logging ────────────────────────────────────────────────────────────

    def log(self, msg: str, *, error: bool = False) -> None:
        (_log.error if error else _log.info)(msg)
        if self._log_cb:
            try:
                self._log_cb(msg)
            except Exception:
                pass

    # ── load / unload ──────────────────────────────────────────────────────

    def load_project(self, project_dir: str) -> List[PluginState]:
        """Unload whatever is loaded, then find and load *project_dir*'s
        plugins. Only approved, compatible plugins run."""
        self.unload()
        self.project_dir = os.path.abspath(project_dir) if project_dir else ""
        self.states = []
        if not self.project_dir:
            return []
        for manifest in discover(self.project_dir):
            st = PluginState(manifest=manifest)
            self.states.append(st)
            self._load_one(st)
        if self.states:
            loaded = sum(1 for s in self.states if s.status == LOADED)
            self.log(f"Project plugins: {loaded} of {len(self.states)} loaded.")
        return self.states

    def reload(self) -> List[PluginState]:
        """Unload and load the same project again (F5)."""
        return self.load_project(self.project_dir)

    def unload(self) -> None:
        """Remove every plugin: pages, constants, modules. Never raises."""
        for st in list(self.states):
            self._teardown(st)
        self.states = []

    def _load_one(self, st: PluginState) -> None:
        m = st.manifest
        if m.errors:
            st.status, st.message = INVALID, "; ".join(m.errors)
            self.log(f"Plugin {m.label}: not loaded, {st.message}", error=True)
            return
        reason = m.compatibility(self.app_version)
        if reason:
            st.status, st.message = INCOMPATIBLE, reason
            self.log(f"Plugin {m.label}: not loaded, {reason}", error=True)
            return
        st.fingerprint = fingerprint(m.folder, self.project_dir,
                                     m.uses_project_code)
        answer = trust.decision(self.project_dir, m.id, st.fingerprint)
        if answer is None and self.ask is not None:
            try:
                answer = self.ask(m)
            except Exception as e:
                self.log(f"Plugin {m.label}: approval question failed: {e}",
                         error=True)
                answer = None
            if answer in (trust.ALLOW, trust.DENY, trust.ALWAYS):
                trust.remember(self.project_dir, m.id, st.fingerprint,
                               answer, m.name)
            if answer == trust.ALWAYS:
                answer = trust.ALLOW
        elif answer == trust.ALLOW and trust.code_changed_since(
                self.project_dir, m.id, st.fingerprint):
            self.log(f"Plugin {m.label}: its code changed since you approved "
                     f"it; running it without asking, as you chose.")
        if answer != trust.ALLOW:
            st.status = NOT_APPROVED
            st.message = ("you chose not to run it" if answer == trust.DENY
                          else "waiting for your approval")
            self.log(f"Plugin {m.label}: not run ({st.message}).")
            return
        self._run(st)

    def _run(self, st: PluginState) -> None:
        """Import the plugin, call register(), build and load its editors."""
        m = st.manifest
        PluginManager._counter += 1
        safe = re.sub(r"\W", "_", m.id)
        st.module_name = f"_porysuite_project_plugin_{safe}_{PluginManager._counter}"
        st.context = PluginContext(plugin_id=m.id, plugin_dir=m.folder,
                                   project_dir=self.project_dir,
                                   app_version=self.app_version, host=self)
        try:
            spec = importlib.util.spec_from_file_location(
                st.module_name, m.entry_path,
                submodule_search_locations=[m.folder])
            if spec is None or spec.loader is None:
                raise ImportError(f"cannot import {m.entry_path}")
            module = importlib.util.module_from_spec(spec)
            sys.modules[st.module_name] = module
            # Never leave __pycache__ folders in someone's project.
            was = sys.dont_write_bytecode
            sys.dont_write_bytecode = True
            try:
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = was
            register = getattr(module, "register", None)
            if not callable(register):
                raise TypeError("its entry file has no register(ctx) function")
            st.status = "registering"
            register(st.context)
            for rec in st.editors:
                rec.widget = rec.factory(None)
                if rec.widget is None:
                    raise TypeError(f"editor {rec.editor_id!r}: the factory "
                                    f"returned nothing")
                for name in ("load", "has_unsaved_changes", "save"):
                    if not callable(getattr(rec.widget, name, None)):
                        raise TypeError(f"editor {rec.editor_id!r} has no "
                                        f"{name}() method")
                rec.widget.load()
        except Exception as e:
            st.status = FAILED
            st.message = f"{type(e).__name__}: {e}"
            self.log(f"Plugin {m.label} failed to load: {st.message}",
                     error=True)
            _log.error(traceback.format_exc())
            self._teardown(st, keep_state=True)
            return
        st.status, st.message = LOADED, ""
        for prefix, fn in st.providers:
            self._register_provider(st, prefix, fn)
        for macros, label, cb in st.command_actions:
            self._register_command_action(st, macros, label, cb)
        if self.ui_host is not None:
            for rec in st.editors:
                try:
                    self.ui_host.add_page(rec)
                except Exception as e:
                    self.log(f"Plugin {m.label}: could not add page "
                             f"{rec.title}: {e}", error=True)
        self.log(f"Plugin {m.label} {m.version} loaded "
                 f"({len(st.editors)} editor(s)).")

    def _teardown(self, st: PluginState, keep_state: bool = False) -> None:
        for rec in st.editors:
            if rec.widget is not None:
                shutdown = getattr(rec.widget, "shutdown", None)
                if callable(shutdown):
                    try:
                        shutdown()
                    except Exception as e:
                        self.log(f"{rec.label}: shutdown raised {e}",
                                 error=True)
                if self.ui_host is not None:
                    try:
                        self.ui_host.remove_page(rec)
                    except Exception as e:
                        self.log(f"{rec.label}: page removal raised {e}",
                                 error=True)
                rec.widget = None
        st.editors = []
        self._unregister_providers(st)
        st.providers = []
        self._unregister_command_actions(st)
        st.command_actions = []
        if st.module_name:
            for name in [n for n in sys.modules
                         if n == st.module_name
                         or n.startswith(st.module_name + ".")]:
                sys.modules.pop(name, None)
        st.context = None
        if not keep_state and st.status == LOADED:
            st.status, st.message = NOT_APPROVED, "unloaded"

    # ── trust changes from the Project Plugins window ──────────────────────

    def set_approval(self, plugin_id: str, allow: bool) -> Optional[PluginState]:
        """Approve (and load) or refuse (and unload) one plugin."""
        st = self.state(plugin_id)
        if st is None or st.manifest.errors:
            return st
        fp = st.fingerprint or fingerprint(
            st.manifest.folder, self.project_dir,
            st.manifest.uses_project_code)
        st.fingerprint = fp
        # "Run It" keeps a "don't ask again" the user already chose; "Stop
        # Running It" (DENY) ends it.
        trust.remember(self.project_dir, plugin_id, fp,
                       trust.ALLOW if allow else trust.DENY, st.manifest.name,
                       always=allow and trust.is_always(self.project_dir,
                                                        plugin_id))
        if allow and st.status != LOADED:
            self._teardown(st, keep_state=True)
            self._load_one(st)
        elif not allow and st.status == LOADED:
            self._teardown(st, keep_state=True)
            st.status, st.message = NOT_APPROVED, "you chose not to run it"
        return st

    def set_always(self, plugin_id: str, on: bool) -> Optional[PluginState]:
        """Turn "don't ask again" on (approving and loading the plugin) or
        off (it stays approved for its current code only)."""
        st = self.state(plugin_id)
        if st is None or st.manifest.errors:
            return st
        fp = st.fingerprint or fingerprint(
            st.manifest.folder, self.project_dir,
            st.manifest.uses_project_code)
        st.fingerprint = fp
        if on:
            trust.remember(self.project_dir, plugin_id, fp, trust.ALLOW,
                           st.manifest.name, always=True)
            if st.status != LOADED:
                self._teardown(st, keep_state=True)
                self._load_one(st)
        elif trust.is_always(self.project_dir, plugin_id):
            trust.remember(self.project_dir, plugin_id, fp, trust.ALLOW,
                           st.manifest.name)
        return st

    def state(self, plugin_id: str) -> Optional[PluginState]:
        return next((s for s in self.states if s.id == plugin_id), None)

    # ── the PluginContext host side ────────────────────────────────────────

    def add_editor(self, ctx, editor_id, title, factory, *, icon="",
                   tooltip="") -> None:
        st = self._state_for(ctx)
        if st.status != "registering":
            raise RuntimeError("add_editor() may only be called from register()")
        if not re.match(r"^[A-Za-z0-9_.-]+$", str(editor_id or "")):
            raise ValueError("editor_id may use only letters, digits, . _ -")
        if any(r.editor_id == editor_id for r in st.editors):
            raise ValueError(f"editor_id {editor_id!r} is used twice")
        if not callable(factory):
            raise TypeError("factory must be callable")
        st.editors.append(EditorRecord(state=st, editor_id=editor_id,
                                       title=str(title or editor_id),
                                       factory=factory, icon=icon,
                                       tooltip=tooltip))

    def provide_constants(self, ctx, prefix, names) -> None:
        st = self._state_for(ctx)
        if not callable(names):
            raise TypeError("names must be callable")
        if not prefix or not isinstance(prefix, str):
            raise ValueError("prefix must be text such as 'ITEM_'")
        st.providers.append((prefix, names))
        if st.status == LOADED:
            self._register_provider(st, prefix, names)

    def add_command_action(self, ctx, macros, label, callback) -> None:
        st = self._state_for(ctx)
        if st.status != "registering":
            raise RuntimeError("add_command_action() may only be called from "
                               "register()")
        if isinstance(macros, str):
            macros = [macros]
        names = [str(m).strip() for m in (macros or []) if str(m).strip()]
        if not names:
            raise ValueError("name at least one command macro, e.g. ['giveitem']")
        if not (isinstance(label, str) and label.strip()) and not callable(label):
            raise TypeError("label must be text or a function returning text")
        if not callable(callback):
            raise TypeError("callback must be callable")
        st.command_actions.append((tuple(names), label, callback))

    def show_editor(self, ctx, editor_id) -> bool:
        st = self._state_for(ctx)
        rec = next((r for r in st.editors if r.editor_id == editor_id), None)
        if rec is None or rec.widget is None or self.ui_host is None:
            return False
        try:
            return bool(self.ui_host.show_page(rec))
        except Exception as e:
            self.log(f"{rec.label}: could not be shown: {e}", error=True)
            return False

    def open_script_location(self, ctx, path, line) -> bool:
        st = self._state_for(ctx)
        full = os.path.abspath(os.path.join(self.project_dir, str(path or "")))
        inside = os.path.normcase(full).startswith(
            os.path.normcase(os.path.join(self.project_dir, "")))
        try:
            line = int(line)
        except (TypeError, ValueError):
            line = 0
        if not inside or line < 1:
            self.log(f"Plugin {st.manifest.label}: cannot open {path}:{line} "
                     f"(not a line inside the project)", error=True)
            return False
        if self.ui_host is None:
            return False
        try:
            return bool(self.ui_host.open_script_location(full, line))
        except Exception as e:
            self.log(f"Plugin {st.manifest.label}: opening {path}:{line} "
                     f"failed: {e}", error=True)
            return False

    def set_dirty(self, ctx, editor_id, dirty) -> None:
        st = self._state_for(ctx)
        rec = next((r for r in st.editors if r.editor_id == editor_id), None)
        if rec is None:
            return
        rec.dirty = bool(dirty)
        if self.ui_host is not None and st.status == LOADED:
            try:
                self.ui_host.set_dirty(rec, rec.dirty)
            except Exception as e:
                self.log(f"{rec.label}: could not show unsaved marker: {e}",
                         error=True)

    def plugin_log(self, ctx, message) -> None:
        st = self._state_for(ctx)
        self.log(f"[{st.manifest.label}] {message}")

    def notify_file_saved(self, ctx, path) -> None:
        if self.ui_host is not None:
            try:
                self.ui_host.notify_file_saved(path)
            except Exception:
                pass

    def _state_for(self, ctx) -> PluginState:
        st = next((s for s in self.states if s.context is ctx), None)
        if st is None:
            raise RuntimeError("this plugin is no longer loaded")
        return st

    def _owner(self, st: PluginState) -> str:
        return st.module_name or st.id

    def _register_provider(self, st, prefix, fn) -> None:
        try:
            from eventide.backend.constants_manager import ConstantsManager
            ConstantsManager.add_provider(self._owner(st), prefix, fn)
        except Exception as e:
            self.log(f"Plugin {st.manifest.label}: could not offer {prefix} "
                     f"constants: {e}", error=True)

    def _unregister_providers(self, st) -> None:
        try:
            from eventide.backend.constants_manager import ConstantsManager
            ConstantsManager.remove_providers(self._owner(st))
        except Exception:
            pass

    def _register_command_action(self, st, macros, label, cb) -> None:
        def run(command, cb=cb, st=st):
            try:
                cb(command)
            except Exception as e:
                self.log(f"Plugin {st.manifest.label}: command action "
                         f"failed: {type(e).__name__}: {e}", error=True)
                _log.error(traceback.format_exc())
        try:
            from eventide.backend import command_actions
            command_actions.add(self._owner(st), macros, label, run)
        except Exception as e:
            self.log(f"Plugin {st.manifest.label}: could not add a command "
                     f"action: {e}", error=True)

    def _unregister_command_actions(self, st) -> None:
        try:
            from eventide.backend import command_actions
            command_actions.remove(self._owner(st))
        except Exception:
            pass

    # ── save / unsaved changes ─────────────────────────────────────────────

    def editors(self) -> List[EditorRecord]:
        return [r for s in self.states if s.status == LOADED
                for r in s.editors if r.widget is not None]

    def has_unsaved_changes(self) -> bool:
        """True when any loaded editor holds unsaved work. An editor that
        cannot answer counts as having some: asking is safer than losing."""
        for rec in self.editors():
            try:
                if rec.widget.has_unsaved_changes():
                    return True
            except Exception as e:
                self.log(f"{rec.label}: could not check for unsaved changes: "
                         f"{e}", error=True)
                return True
        return False

    def save_all(self, outcome, editor_dirty: Callable,
                 confirm_saved: Callable) -> None:
        """Save every dirty plugin editor into one Save All *outcome*.

        *editor_dirty(label, probe, outcome)* and *confirm_saved(label,
        probe, outcome)* are the main window's own helpers, so a plugin is
        held to exactly the rules every built-in editor is.
        """
        for rec in self.editors():
            probe = rec.widget.has_unsaved_changes
            dirty = editor_dirty(rec.label, probe, outcome)
            if dirty:
                try:
                    ok = rec.widget.save()
                except Exception as e:
                    outcome.failed(rec.label, f"{type(e).__name__}: {e}")
                    self.log(f"{rec.label}: save raised {e}", error=True)
                    _log.error(traceback.format_exc())
                    continue
                if ok is False:
                    outcome.failed(rec.label, "the plugin reported that it "
                                              "could not save")
                    continue
                confirm_saved(rec.label, probe, outcome)
            elif dirty is False:
                outcome.nothing_to_save(rec.label)
            if outcome.may_clear_dirty(rec.label):
                rec.dirty = False
                if self.ui_host is not None:
                    try:
                        self.ui_host.set_dirty(rec, False)
                    except Exception:
                        pass
