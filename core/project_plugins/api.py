"""What a project plugin may use. This file is the plugin contract.

A plugin's entry module defines one function::

    def register(ctx):          # ctx is a PluginContext
        ctx.add_editor("main", "My Editor", lambda parent: MyEditor(ctx, parent))

An editor is any QWidget with these methods:

    load()                  read everything from disk again and drop every
                            unsaved edit, visually too (F5 calls it)
    has_unsaved_changes()   True while it holds edits not yet on disk
    save()                  write them; return True on success. Returning
                            False or raising means "not saved": the edits
                            stay, the dirty marker stays, Save All says so.
    shutdown()  (optional)  release anything it holds; called on unload

The editor calls ``ctx.set_dirty(editor_id, True)`` when the user edits
something and ``ctx.set_dirty(editor_id, False)`` after a successful save or
load. PorySuite-Z asks ``has_unsaved_changes()`` again after every save, so a
save that quietly failed can never be reported as saved.

Compatibility: a plugin states the ``api_version`` it was written for in its
plugin.json. PorySuite-Z loads it only when that number is one of
``SUPPORTED_API_VERSIONS``. The number changes only when something in this
file changes in a way that would break an existing plugin.
"""

from __future__ import annotations

import os
from typing import Callable, Iterable, Optional

#: The plugin contract this PorySuite-Z provides.
PLUGIN_API_VERSION = 1
#: Every contract version this PorySuite-Z can still load.
SUPPORTED_API_VERSIONS = frozenset({1})

#: The folder, at the top of a project, that holds its plugins.
PLUGINS_DIR_NAME = "porysuite_plugins"
#: The manifest file inside each plugin's folder.
MANIFEST_NAME = "plugin.json"


class PluginContext:
    """Everything PorySuite-Z hands a plugin. One per loaded plugin.

    The host (``core/project_plugins/manager.py``) fills in the callbacks; a
    plugin only ever calls the public methods below.
    """

    def __init__(self, *, plugin_id: str, plugin_dir: str, project_dir: str,
                 app_version: str, host) -> None:
        #: The plugin's id from its plugin.json.
        self.plugin_id = plugin_id
        #: The plugin's own folder (inside the project).
        self.plugin_dir = plugin_dir
        #: The open project's top folder.
        self.project_dir = project_dir
        #: The running PorySuite-Z version, e.g. "0.1.57b".
        self.app_version = app_version
        #: The contract version this PorySuite-Z provides.
        self.api_version = PLUGIN_API_VERSION
        self._host = host

    # ── registration ───────────────────────────────────────────────────────

    def add_editor(self, editor_id: str, title: str,
                   factory: Callable, *, icon: str = "",
                   tooltip: str = "") -> None:
        """Add an editor page. *factory(parent)* returns the QWidget.

        *icon* is a PNG path relative to the plugin folder (optional; a
        lettered icon is drawn otherwise). Call only from ``register``.
        """
        self._host.add_editor(self, editor_id, title, factory,
                              icon=icon, tooltip=tooltip)

    def provide_constants(self, prefix: str,
                          names: Callable[[], Iterable[str]]) -> None:
        """Offer extra constant names with *prefix* to EVENTide's pickers.

        ``names()`` is called every time a picker for that prefix opens, so
        something the plugin creates is choosable at once, before the game is
        rebuilt. Names the project's headers already define are not
        duplicated. Removed automatically when the plugin unloads.
        """
        self._host.provide_constants(self, prefix, names)

    def add_command_action(self, macros: Iterable[str], label,
                           callback: Callable[[dict], None]) -> None:
        """Add an entry to EVENTide's command right-click menu, shown only on
        commands whose macro is one of *macros* (e.g. ``["giveitem"]``).

        *label* is the menu text, or a function ``label(command)`` returning
        it (return "" to leave the entry out for that command).
        *callback(command)* runs when it is chosen. *command* is a dict:
        ``macro`` (str), ``args`` (list of str, split at commas), ``text``
        (the arguments as written) and ``map`` (the open map's folder name, or
        ""). Removed automatically when the plugin unloads. Call only from
        ``register``.
        """
        self._host.add_command_action(self, macros, label, callback)

    # ── navigation ─────────────────────────────────────────────────────────

    def show_editor(self, editor_id: str) -> bool:
        """Bring one of this plugin's pages to the front. False if it has no
        such page (or the page is hidden in Settings → Tabs)."""
        return bool(self._host.show_editor(self, editor_id))

    def open_script_location(self, path: str, line: int) -> bool:
        """Open a script line in EVENTide: switch to it, open the map and
        event that own the line, and select that command.

        *path* is relative to the project (``data/maps/Route1/scripts.inc``)
        or absolute inside it; *line* counts from 1. EVENTide's own
        unsaved-changes question is asked before it changes map, and the map
        already open is never reloaded. Returns False (and tells the user
        why) when the line cannot be shown: the file or label is gone, no
        event uses it, or the user cancelled.
        """
        return bool(self._host.open_script_location(self, path, line))

    # ── while running ──────────────────────────────────────────────────────

    def set_dirty(self, editor_id: str, dirty: bool) -> None:
        """Light or clear the editor's unsaved-changes marker."""
        self._host.set_dirty(self, editor_id, dirty)

    def log(self, message: str) -> None:
        """Write a line to PorySuite-Z's log panel and the plugin log file."""
        self._host.plugin_log(self, message)

    def notify_file_saved(self, path: str) -> None:
        """Tell the rest of the app a file was written (absolute path)."""
        self._host.notify_file_saved(self, path)

    def project_path(self, *parts: str) -> str:
        """An absolute path inside the open project."""
        return os.path.join(self.project_dir, *parts)

    def plugin_path(self, *parts: str) -> str:
        """An absolute path inside this plugin's own folder."""
        return os.path.join(self.plugin_dir, *parts)

    # ── shared helpers (read the open project, never a fixed game) ─────────

    def load_game_font(self, key: str = "Normal"):
        """The project's own in-game font (``core.gba_font.GbaFont``) or None."""
        from core.gba_font import load_gba_font
        return load_gba_font(self.project_dir, key)

    def text_metrics(self):
        """Pixel widths with the project's own charmap and glyph widths
        (``core.gba_text_metrics.GbaTextMetrics``)."""
        from core.gba_text_metrics import load_text_metrics
        return load_text_metrics(self.project_dir)

    def constants_with_prefix(self, prefix: str) -> list:
        """Every constant with *prefix* EVENTide knows for this project."""
        try:
            from eventide.backend.constants_manager import ConstantsManager
            if not ConstantsManager.is_loaded():
                return []
            return ConstantsManager.with_prefix(prefix)
        except Exception:
            return []


def parse_version(text: str) -> Optional[tuple]:
    """'0.1.57b' -> (0, 1, 57). None if it holds no number."""
    import re
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums) if nums else None
