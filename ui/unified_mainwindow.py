# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# Some functions in this module are part of PorySuite-Z's protected music architecture (sections 2,
#   5, 6, 7, 15, 16 of docs/MUSIC_ARCHITECTURE.md); each one carries its own "PROTECTED MUSIC
#   BEHAVIOR" warning. Behaviour in them that looks redundant or backwards is intentional. A general
#   bug-fix, audit, data-preservation or clean-up request does NOT authorize changing them;
#   tests/test_music_architecture_contract.py checks them. The rest of this module is not covered by
#   that protection.
# ==================================================================================================
"""
Unified Main Window for PorySuite-Z

Single window containing all PorySuite (data editing) and EVENTide (map/script
editing) editors, accessible via an RPG Maker XP-style icon toolbar.

Phase 1: shell only — existing editors are hosted as-is in a QStackedWidget.
No shared data layer yet; each side loads independently from disk.
"""

import os
import sys

from PyQt6.QtCore import Qt, pyqtSignal, QSize, QSettings
from PyQt6.QtGui import (QAction, QBrush, QColor, QFont, QIcon, QKeySequence,
                         QPainter, QPixmap, QShortcut)
from PyQt6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QSplitter,
    QTextEdit,
    QLabel,
    QMessageBox,
    QStatusBar,
    QButtonGroup,
    QSizePolicy,
    QFrame,
)

from app_info import get_settings_path
from suppress_dialog import maybe_exec
from porymap_bridge.porymap_launcher import (
    is_porymap_installed, launch_porymap, inject_bridge_script,
    ensure_bridge_gitignored,
    _send_command,
    is_porymap_patched,
    porymap_supports,
    porymap_missing_features,
    get_installed_porymap_info,
    check_porymap_update_available,
    verify_patches_intact,
)
from porymap_bridge.bridge_watcher import BridgeWatcher
from porymap_bridge.shared_file_watcher import SharedFileWatcher


# ─── Icon path helper ────────────────────────────────────────────────────────

def _icon(name: str) -> QIcon:
    """Return a QIcon for a toolbar placeholder icon."""
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "res", "icons", "toolbar", f"{name}.png")
    if os.path.isfile(path):
        return QIcon(path)
    return QIcon()


# ─── Toolbar separator helper ────────────────────────────────────────────────

def _add_separator(toolbar: QToolBar):
    """Add a thin vertical separator line to the toolbar."""
    sep = QFrame()
    sep.setFrameShape(QFrame.Shape.VLine)
    sep.setFrameShadow(QFrame.Shadow.Sunken)
    sep.setFixedWidth(2)
    sep.setFixedHeight(28)
    toolbar.addWidget(sep)


class UnifiedMainWindow(QMainWindow):
    """Single window containing all PorySuite + EVENTide editors."""

    # Signals (kept for compatibility with App cross-launch wiring)
    open_in_eventide_signal = pyqtSignal(dict)
    open_in_porysuite_signal = pyqtSignal(dict)

    # App-wide signal: a file was just written to disk by some tab. Any
    # tab whose visuals depend on files written by other tabs should
    # subscribe and refresh its caches if the saved path matches something
    # it displays. Emitted with the absolute path of the saved file.
    # Subscribers must be cheap — this fires on every save, including
    # fast/unrelated ones.
    file_saved = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        from core.app_info import VERSION
        self.setWindowTitle(f"PorySuite-Z {VERSION}[*]")
        self.setMinimumSize(1024, 768)
        self.project_info = None
        # Set to True by the "Quit to Launcher" menu action so closeEvent
        # spawns a fresh app process after the dirty-save prompt clears.
        self._return_to_launcher = False

        # ── Internal references to child windows ─────────────────────────────
        self._porysuite_window = None   # The original MainWindow (used as a widget)
        self._eventide_window = None    # The original EventideMainWindow (used as a widget)

        # ── Porymap bridge ──────────────────────────────────────────────────
        self._bridge_watcher = None     # BridgeWatcher instance (created on project load)
        self._shared_file_watcher = None  # SharedFileWatcher (created on project load)
        self._porymap_initiated_load = False  # Suppress sync-back when Porymap triggered the load
        self._last_porymap_sync_map = ''      # Last map we sent to Porymap — skip echo
        # [map, time sent, time Porymap confirmed it or None, kind] for the
        # last command WE sent ("open" / "select"; _porymap_answering_our_open).
        self._porymap_open_echo = None
        # The command for Porymap being put together this moment (an openMap,
        # plus the event a jump selects right after the load); sent once by
        # _flush_porymap_command. There is one command file, so two quick
        # writes would lose the first.
        self._porymap_out = None
        self._porymap_select_hint_shown = False

        # ── Central layout: splitter with stacked content + log panel ────────
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Vertical)
        root_layout.addWidget(splitter)

        # ── Stacked widget: one page per editor section ──────────────────────
        self.stack = QStackedWidget()
        splitter.addWidget(self.stack)

        # ── Log panel (hidden by default — toggle via View menu) ────────────
        self.log_panel = QTextEdit()
        self.log_panel.setReadOnly(True)
        self.log_panel.setMaximumHeight(160)
        self.log_panel.setFont(QFont("Courier New", 9))
        self.log_panel.setPlaceholderText("Log output will appear here...")
        splitter.addWidget(self.log_panel)

        # Restore log panel visibility from settings (default: hidden)
        _s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
        self.log_panel.setVisible(
            _s.value("ui/show_log_panel", False, type=bool)
        )

        splitter.setStretchFactor(0, 5)
        splitter.setStretchFactor(1, 1)

        # ── Page index tracking ──────────────────────────────────────────────
        # Maps page name -> stack index.  Filled by _setup_pages().
        self._page_indices: dict[str, int] = {}
        self._page_buttons: dict[str, QToolButton] = {}
        # Base (clean) QIcon for each toolbar button — used to repaint the
        # amber dirty-dot overlay on top without losing the original art.
        self._page_base_icons: dict[str, QIcon] = {}
        # The QWidgetAction QToolBar.addWidget() returns for each page button.
        # Visibility must be toggled through this, not through the button.
        self._page_button_actions: dict = {}
        # icon_name -> human label, for the Settings → Tabs checkbox list.
        self._page_labels: dict = {}
        # Tabs the user has hidden (persisted). Loaded lazily in
        # _load_hidden_tabs(); the defaults live on the class, below.
        self._hidden_tabs = None
        # Per-page dirty section count.  Multiple logical sections share a
        # single toolbar button (e.g. "species" + "pokedex" → "pokemon").
        self._page_dirty_counts: dict[str, int] = {}
        # Section-name → toolbar-button-name mapping.
        self._section_to_page: dict[str, str] = {
            "species": "pokemon",
            "pokedex": "pokedex",
            "moves": "moves",
            "items": "items",
            "abilities": "abilities",
            "trainers": "trainers",
            "starters": "starters",
            "credits": "credits",
            "title": "settings",
            "sound": "sound",
            "overworld": "overworld",
            "battle_anim": "battle_anim",
            "fame_checker": "fame_checker",
            "encounters": "encounters",
            "trainer_graphics": "trainers",
            "events":    "events",
            "maps":      "maps",
            "regionmap": "regionmap",
            "tilesets":  "tilesets",
            "shops":     "shops",
            "maptransfer": "maptransfer",
            "ui":        "ui",
            "config":    "config",
            "labels":    "labels",
        }

        # ── Build toolbar and menus ──────────────────────────────────────────
        self._build_toolbar()
        self._build_menus()
        # Apply the saved tab-visibility choices (defaults hide Wild Encounters,
        # Fame Checker, and Label Manager) now that all buttons + menu entries
        # exist.
        self._apply_tab_visibility()

        # ── Status bar ───────────────────────────────────────────────────────
        self._git_bar_label = QLabel("")
        self._git_bar_label.setObjectName("git_status_bar")
        self._git_bar_label.setStyleSheet(
            "#git_status_bar { color: #888; margin-right: 8px; }")
        self._git_bar_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self._git_bar_label.mousePressEvent = lambda _e: self._open_git_panel()
        self.statusBar().addPermanentWidget(self._git_bar_label)

    # ═════════════════════════════════════════════════════════════════════════
    # Toolbar
    # ═════════════════════════════════════════════════════════════════════════

    def _build_toolbar(self):
        tb = QToolBar("Main Toolbar")
        tb.setMovable(False)
        tb.setIconSize(QSize(32, 32))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        tb.setStyleSheet("""
            QToolBar { spacing: 4px; padding: 4px; }
            QToolButton { padding: 4px; border-radius: 4px; }
            QToolButton:hover { background: palette(midlight); }
            QToolButton:checked { background: palette(highlight);
                                  color: palette(highlighted-text); }
        """)
        self.addToolBar(tb)
        self._toolbar = tb

        # ── Action buttons (Save, Make, Make Modern) ─────────────────────────
        self._save_action = QAction(_icon("save"), "Save All", self)
        self._save_action.setShortcut("Ctrl+S")
        self._save_action.setToolTip("Save all changes (Ctrl+S)")
        self._save_action.triggered.connect(lambda _checked=False: self._on_save_all())
        tb.addAction(self._save_action)

        self._make_action = QAction(_icon("make"), "Make", self)
        self._make_action.setShortcut("Ctrl+M")
        self._make_action.setToolTip("Build ROM with 'make' (Ctrl+M)")
        self._make_action.triggered.connect(lambda: self._on_make([]))
        tb.addAction(self._make_action)

        self._make_modern_action = QAction(_icon("make_modern"), "Make Modern", self)
        self._make_modern_action.setShortcut("Ctrl+Shift+M")
        self._make_modern_action.setToolTip("Build ROM with 'make modern' (Ctrl+Shift+M)")
        self._make_modern_action.triggered.connect(lambda: self._on_make(["MODERN=1"]))
        tb.addAction(self._make_modern_action)

        _add_separator(tb)

        # ── PorySuite data editor pages ──────────────────────────────────────
        self._page_button_group = QButtonGroup(self)
        self._page_button_group.setExclusive(True)

        porysuite_pages = [
            ("pokemon",    "Pokemon"),
            ("pokedex",    "Pokedex"),
            ("moves",      "Moves"),
            ("items",      "Items"),
            ("abilities",  "Abilities"),
            ("trainers",   "Trainers"),
            ("starters",   "Starters"),
            ("overworld",  "Overworld Graphics"),
            ("shops",      "Shop Editor"),
            ("fame_checker", "Fame Checker"),
            ("encounters", "Wild Encounters"),
            ("credits",    "Credits"),
            ("sound",      "Sound Editor"),
        ]
        for icon_name, tooltip in porysuite_pages:
            self._add_page_button(tb, icon_name, tooltip)
        # Initial visibility (hidden set + support gating) is applied centrally
        # by _apply_tab_visibility() once the toolbar and View menu exist.

        # ── SECOND ROW ───────────────────────────────────────────────────────
        # The single row overflowed (icons clipped behind the ">>" extension) on a
        # non-maximized window. Split the nav across two rows: addToolBarBreak()
        # drops the next toolbar onto its own line below the first. Row 1 is the
        # PorySuite data editors; row 2 is EVENTide + tools + settings + Play.
        self.addToolBarBreak()
        tb2 = QToolBar("Main Toolbar Row 2")
        tb2.setMovable(False)
        tb2.setIconSize(QSize(32, 32))
        tb2.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        tb2.setStyleSheet(tb.styleSheet())
        self.addToolBar(tb2)
        self._toolbar2 = tb2

        # ── EVENTide map/script editor pages ─────────────────────────────────
        eventide_pages = [
            ("events",    "EVENTide"),
            ("maps",      "Maps"),
            ("regionmap", "Region Map"),
            ("labels",    "Label Manager"),
        ]
        for icon_name, tooltip in eventide_pages:
            self._add_page_button(tb2, icon_name, tooltip)

        _add_separator(tb2)

        # ── Tilemap Editor, then Battle Animations right after it ────────────
        self._add_page_button(tb2, "tilesets", "Tilemap Editor")
        self._add_page_button(tb2, "battle_anim", "Battle Animations")

        # ── Map Transfer ─────────────────────────────────────────────────────
        self._add_page_button(tb2, "maptransfer", "Map Transfer")

        _add_separator(tb2)

        # ── Settings / Info pages ────────────────────────────────────────────
        settings_pages = [
            ("diagnostics", "ROM Diagnostics"),
            ("ui",          "Text Editor"),
            ("config",      "Config"),
        ]
        for icon_name, tooltip in settings_pages:
            self._add_page_button(tb2, icon_name, tooltip)

        _add_separator(tb2)

        # ── Play button (last in line) ──────────────────────────────────────
        self._play_action = QAction(_icon("play"), "Play", self)
        self._play_action.setShortcut("F9")
        self._play_action.setToolTip("Launch ROM in emulator (F9)")
        self._play_action.triggered.connect(self._on_play)
        tb2.addAction(self._play_action)

        # ── Keyboard shortcut to jump to Sound Editor ──────────────────────
        _sound_shortcut = QShortcut(QKeySequence("F8"), self)
        _sound_shortcut.activated.connect(lambda: self._switch_page("sound"))
        # Update the tooltip so the user knows about the shortcut
        if "sound" in self._page_buttons:
            self._page_buttons["sound"].setToolTip("Sound Editor (F8)")

    def _make_page_button(self, icon_name: str, tooltip: str) -> QToolButton:
        """Create a checkable toolbar button that switches the stacked widget."""
        btn = QToolButton()
        base = _icon(icon_name)
        btn.setIcon(base)
        btn.setToolTip(tooltip)
        btn.setCheckable(True)
        btn.setIconSize(QSize(32, 32))
        btn.setFixedSize(40, 40)
        self._page_button_group.addButton(btn)
        self._page_buttons[icon_name] = btn
        self._page_base_icons[icon_name] = base
        btn.clicked.connect(lambda checked, name=icon_name: self._switch_page(name))
        return btn

    def _add_page_button(self, toolbar, icon_name: str, tooltip: str):
        """Create a page button, add it to `toolbar`, and STORE its action so
        its visibility can be toggled (hiding the button alone doesn't stick —
        the toolbar re-shows it through the action)."""
        btn = self._make_page_button(icon_name, tooltip)
        self._page_button_actions[icon_name] = toolbar.addWidget(btn)
        self._page_labels[icon_name] = tooltip
        return btn

    # ── tab show/hide (Settings → Tabs) ─────────────────────────────────────

    # Hidden on first run, because both are gated on project support.
    # "labels" (Variables & Flags) used to be in this list too — swept in with
    # the two new editors when tab show/hide shipped in v0.1.47b — which
    # quietly took the Flag Manager's toolbar icon away for everyone.
    _default_hidden_tabs = ("encounters", "fame_checker")

    # Tabs that were hidden by an old default rather than by the user's own
    # choice, and the settings key recording that we have already put each one
    # back. The correction runs once per tab: hide it again afterwards and it
    # stays hidden.
    _UNHIDE_ONCE = {"labels": "tabs/unhidden_labels_once"}

    def _load_hidden_tabs(self) -> set:
        if self._hidden_tabs is None:
            s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
            val = s.value("tabs/hidden", None)
            if val is None:                       # first run → sensible defaults
                self._hidden_tabs = set(self._default_hidden_tabs)
            elif isinstance(val, str):            # single-item INI list
                self._hidden_tabs = {val} if val else set()
            else:
                self._hidden_tabs = set(val)
            self._apply_unhide_once(s)
        return self._hidden_tabs

    def _apply_unhide_once(self, settings) -> None:
        """Undo a tab that an old release hid by default, exactly once."""
        changed = False
        for name, key in self._UNHIDE_ONCE.items():
            if settings.value(key, False, type=bool):
                continue
            settings.setValue(key, True)
            if name in self._hidden_tabs:
                self._hidden_tabs.discard(name)
                changed = True
        if changed:
            settings.setValue("tabs/hidden", sorted(self._hidden_tabs))
            settings.sync()

    def _tab_supported(self, name: str) -> bool:
        """A gated tab is only ever shown when the project actually has it."""
        ps = self._porysuite_window
        if name == "fame_checker":
            return bool(getattr(ps, "fame_checker_supported", False))
        if name == "encounters":
            return bool(getattr(ps, "encounters_supported", False))
        return True

    def _apply_tab_visibility(self) -> None:
        """Reflect the hidden set (and support gating) on every page button and
        its View-menu entry."""
        hidden = self._load_hidden_tabs()
        for name, act in self._page_button_actions.items():
            if act is not None:
                act.setVisible(name not in hidden and self._tab_supported(name))
        for name, act in getattr(self, "_view_actions", {}).items():
            act.setVisible(name not in hidden and self._tab_supported(name))
        # If the user is standing on a page that just got hidden, move off it.
        cur = getattr(self, "_current_page_name", "")
        if cur in hidden or (cur and not self._tab_supported(cur)):
            self._switch_page("pokemon")

    def _tab_defs(self) -> list:
        """[(icon_name, label), …] for the Settings → Tabs checkbox list, in
        toolbar order."""
        return [(name, self._page_labels.get(name, name))
                for name in self._page_button_actions]

    def _icon_with_dirty_dot(self, base: QIcon) -> QIcon:
        """Return a 32×32 QIcon with an amber 8×8 dot in the bottom-right."""
        pm = base.pixmap(32, 32)
        if pm.isNull():
            pm = QPixmap(32, 32)
            pm.fill(Qt.GlobalColor.transparent)
        else:
            pm = pm.copy()
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(QBrush(QColor("#ffb74d")))
        painter.setPen(QColor("#000000"))
        # Bottom-right 8×8 dot.
        painter.drawEllipse(22, 22, 8, 8)
        painter.end()
        return QIcon(pm)

    def set_page_dirty(self, section: str, dirty: bool):
        """Slot for porysuite_main.sectionDirtyChanged.

        Tracks per-page dirty counts (multiple sections may map to the same
        toolbar button) and toggles the amber dot overlay accordingly.
        """
        page = self._section_to_page.get(section)
        if not page:
            return
        btn = self._page_buttons.get(page)
        base = self._page_base_icons.get(page)
        if btn is None or base is None:
            return
        prev = self._page_dirty_counts.get(section, 0)
        new = 1 if dirty else 0
        if new == prev:
            return
        self._page_dirty_counts[section] = new
        # Recompute whether ANY section sharing this page is dirty.
        any_dirty = any(
            self._page_dirty_counts.get(s, 0) > 0
            for s, p in self._section_to_page.items() if p == page)
        btn.setIcon(self._icon_with_dirty_dot(base) if any_dirty else base)

    def _switch_page(self, name: str):
        """Switch the stacked widget to the page identified by name. Also
        syncs the sidebar button check-state — without this, programmatic
        page switches (cross-tab nav like Open in Tilemap Editor / Open
        in Sound Editor / Open in Overworld Graphics) leave the sidebar
        highlighting the previous page."""
        idx = self._page_indices.get(name, -1)
        if idx >= 0:
            self.stack.setCurrentIndex(idx)
            btn = self._page_buttons.get(name)
            if btn is not None and not btn.isChecked():
                # blockSignals so we don't re-fire the clicked handler
                btn.blockSignals(True)
                btn.setChecked(True)
                btn.blockSignals(False)
            # Lazy loading is handled by _on_stack_page_changed

    # ═════════════════════════════════════════════════════════════════════════
    # Menu bar
    # ═════════════════════════════════════════════════════════════════════════

    def _build_menus(self):
        menubar = self.menuBar()

        # ── File ─────────────────────────────────────────────────────────────
        file_menu = menubar.addMenu("&File")

        save_action = QAction("Save All", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(lambda _checked=False: self._on_save_all())
        file_menu.addAction(save_action)

        file_menu.addSeparator()

        refresh_action = QAction("Refresh", self)
        refresh_action.setShortcut("F5")
        refresh_action.setToolTip(
            "Reload all data from disk — PorySuite data, EVENTide scripts, "
            "sprite caches, everything. Use this after saving to verify changes persisted.")
        refresh_action.triggered.connect(self._refresh_project)
        file_menu.addAction(refresh_action)

        file_menu.addSeparator()

        open_folder_action = QAction("Open Project Folder", self)
        open_folder_action.triggered.connect(self._open_project_folder)
        file_menu.addAction(open_folder_action)

        file_menu.addSeparator()

        # Quit to Launcher — closes this window, prompts to save unsaved
        # changes, then restarts the app from the project selector.
        # Useful for jumping between two projects (e.g. two different
        # pokefirered checkouts in different folders) without having to
        # exit and click the shortcut again.
        quit_to_launcher_action = QAction("Quit to Launcher", self)
        quit_to_launcher_action.setToolTip(
            "Close this project and return to the project selector")
        quit_to_launcher_action.triggered.connect(self._quit_to_launcher)
        file_menu.addAction(quit_to_launcher_action)

        quit_action = QAction("Quit", self)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        # ── Edit ─────────────────────────────────────────────────────────────
        edit_menu = menubar.addMenu("&Edit")

        rename_action = QAction("Rename Entity...", self)
        rename_action.triggered.connect(self._rename_entity)
        edit_menu.addAction(rename_action)

        edit_menu.addSeparator()

        decapitalize_action = QAction("Name Decapitalizer...", self)
        decapitalize_action.setToolTip(
            "Batch-convert ALL-CAPS display names (species, moves, items, "
            "trainers, trainer classes, abilities, UI labels) to Smart "
            "Title Case. Preview every change before applying.")
        decapitalize_action.triggered.connect(self._open_name_decapitalizer)
        edit_menu.addAction(decapitalize_action)

        # ── View ─────────────────────────────────────────────────────────────
        view_menu = menubar.addMenu("&View")
        # Kept so project plugins can add their pages' entries
        # (ui/project_plugin_host.py).
        self._view_menu = view_menu
        self._view_actions = {}

        def _view_group(pairs):
            for icon_name, label in pairs:
                act = QAction(label, self)
                act.triggered.connect(
                    lambda checked, n=icon_name: self._switch_to_page(n))
                view_menu.addAction(act)
                self._view_actions[icon_name] = act

        # Data editors (Shop Editor now sits with them; Battle Animations moved
        # next to the Tilemap Editor).
        _view_group([
            ("pokemon", "Pokemon"), ("pokedex", "Pokedex"), ("moves", "Moves"),
            ("items", "Items"), ("trainers", "Trainers"), ("starters", "Starters"),
            ("overworld", "Overworld Graphics"), ("shops", "Shop Editor"),
            ("fame_checker", "Fame Checker"),
            ("encounters", "Wild Encounters"),
        ])
        self._fame_checker_action = self._view_actions.get("fame_checker")
        self._encounters_action = self._view_actions.get("encounters")

        view_menu.addSeparator()

        _view_group([
            ("events", "EVENTide"), ("maps", "Maps"),
            ("regionmap", "Region Map"), ("labels", "Label Manager"),
            ("tilesets", "Tilemap Editor"), ("battle_anim", "Battle Animations"),
        ])

        view_menu.addSeparator()

        _view_group([("ui", "Text Editor"), ("config", "Config")])

        view_menu.addSeparator()

        self._toggle_log_action = QAction("Show Log Panel", self)
        self._toggle_log_action.setCheckable(True)
        self._toggle_log_action.setChecked(self.log_panel.isVisible())
        self._toggle_log_action.triggered.connect(self._toggle_log_panel)
        view_menu.addAction(self._toggle_log_action)

        # ── Tools ────────────────────────────────────────────────────────────
        tools_menu = menubar.addMenu("&Tools")

        make_action = QAction("Make", self)
        make_action.setShortcut("Ctrl+M")
        make_action.triggered.connect(lambda: self._on_make([]))
        tools_menu.addAction(make_action)

        make_modern_action = QAction("Make Modern", self)
        make_modern_action.setShortcut("Ctrl+Shift+M")
        make_modern_action.triggered.connect(lambda: self._on_make(["MODERN=1"]))
        tools_menu.addAction(make_modern_action)

        play_action = QAction("Play", self)
        play_action.setShortcut("F9")
        play_action.triggered.connect(self._on_play)
        tools_menu.addAction(play_action)

        tools_menu.addSeparator()

        # ONE entry for every engine patch. Each of these used to have its own
        # "Install X…" menu item, and the list only grew as features needed
        # engine support — the menu was turning into a wall of setup buttons
        # with the real tools buried among them. The window reads its list
        # from `core.engine_patches` and explains each patch in place.
        engine_patches_action = QAction("Engine Patches…", self)
        engine_patches_action.setToolTip(
            "Everything PorySuite patches into your game's source so its\n"
            "features work — what each change is, whether it's installed,\n"
            "and an undo where one is safe. Opening the window changes\n"
            "nothing.")
        engine_patches_action.triggered.connect(self._on_engine_patches)
        tools_menu.addAction(engine_patches_action)

        cleanup_sound_action = QAction("Clean Up Sound Files...", self)
        cleanup_sound_action.setToolTip(
            "Scan for orphaned samples, song files, and voicegroups that\n"
            "are no longer used but still compiled into every ROM build.")
        cleanup_sound_action.triggered.connect(self._on_cleanup_sound)
        tools_menu.addAction(cleanup_sound_action)

        vars_flags_action = QAction("Variables && Flags...", self)
        vars_flags_action.setToolTip(
            "Name and reuse the game's variable and flag slots, RPG-Maker\n"
            "style. Create new ones or repurpose the vanilla ones you don't\n"
            "need — no file editing.")
        vars_flags_action.triggered.connect(self._open_var_flag_manager)
        tools_menu.addAction(vars_flags_action)

        heal_loc_action = QAction("Heal Locations…", self)
        heal_loc_action.setToolTip(
            "Set where the player heals and respawns after a blackout —\n"
            "trigger map + coordinates, respawn map, and respawn NPC.\n"
            "Flags entries that point at a renamed/missing map.")
        heal_loc_action.triggered.connect(self._open_heal_locations)
        tools_menu.addAction(heal_loc_action)

        fulldex_action = QAction("Export Full Dex Sheet…", self)
        fulldex_action.setToolTip(
            "Write one big PNG to the project folder showing every species —\n"
            "front sprite, back sprite, menu icon and type badges — in a grid\n"
            "that reads left to right in dex order. Asks how many species\n"
            "to put in each row before it builds the sheet.")
        fulldex_action.triggered.connect(self._on_export_fulldex)
        tools_menu.addAction(fulldex_action)

        species_export_action = QAction("Export Species Data (JSON)…", self)
        species_export_action.setToolTip(
            "Write species data — stats, types, abilities, evolutions,\n"
            "learnsets, breeding, Pokédex text — for one species, its\n"
            "family, a selection or the whole roster to a JSON file, with reference\n"
            "tables of moves, abilities, items and types. Unsaved edits\n"
            "are included; the project is not changed.")
        species_export_action.triggered.connect(
            lambda: self._species_json("export_species_json"))
        tools_menu.addAction(species_export_action)

        species_import_action = QAction("Import Species Data (JSON)…", self)
        species_import_action.setToolTip(
            "Read a species data JSON file, check every value against this\n"
            "project, preview the changes and apply the ones you pick to\n"
            "the Pokémon editor as unsaved edits. File > Save writes them;\n"
            "F5 discards them.")
        species_import_action.triggered.connect(
            lambda: self._species_json("import_species_json"))
        tools_menu.addAction(species_import_action)

        dex_reports_action = QAction("Dex Overview and Reports…", self)
        dex_reports_action.setToolTip(
            "Every species in one table you can sort and filter, what\n"
            "changed between two species data exports, and which trainers'\n"
            "automatic movesets a learnset edit alters. Changes nothing.")
        dex_reports_action.triggered.connect(
            lambda: self._species_json("open_dex_reports"))
        tools_menu.addAction(dex_reports_action)

        # ONE entry for every repair. Each of these used to have its own menu
        # item, and the list only grows as older bugs get repairs — the menu
        # was turning into a list of repairs with the real tools buried among
        # them. The window reads its list from `core.repairs`.
        repair_action = QAction("Repair…", self)
        repair_action.setToolTip(
            "Fix problems in your game files that earlier versions of\n"
            "PorySuite-Z may have created — damaged map scripts, dialogue\n"
            "that does not fit the text box. Shows what it found and asks\n"
            "before changing anything.")
        repair_action.triggered.connect(self._open_repair_dialog)
        tools_menu.addAction(repair_action)

        project_plugins_action = QAction("Project Plugins…", self)
        project_plugins_action.setToolTip(
            "Editor plugins that belong to the open project (its\n"
            "porysuite_plugins folder): what each one is, whether it runs,\n"
            "and your approval for it.")
        project_plugins_action.triggered.connect(self._open_project_plugins)
        tools_menu.addAction(project_plugins_action)

        tools_menu.addSeparator()

        open_terminal_action = QAction("Open Terminal", self)
        open_terminal_action.setShortcut("Ctrl+T")
        open_terminal_action.triggered.connect(self._open_terminal)
        tools_menu.addAction(open_terminal_action)

        tools_menu.addSeparator()

        settings_action = QAction("Settings...", self)
        settings_action.triggered.connect(self._open_settings)
        tools_menu.addAction(settings_action)

        tools_menu.addSeparator()

        # ── Porymap integration ──────────────────────────────────────────────
        pm_info = get_installed_porymap_info()
        install_label, install_tip = self._porymap_install_label(pm_info)
        self._install_porymap_action = QAction(install_label, self)
        self._install_porymap_action.setToolTip(install_tip)
        self._install_porymap_action.triggered.connect(self._install_porymap)
        tools_menu.addAction(self._install_porymap_action)

        self._open_porymap_action = QAction("Open in Porymap", self)
        self._open_porymap_action.setShortcut("Ctrl+F7")
        self._open_porymap_action.triggered.connect(self._open_in_porymap)
        self._open_porymap_action.setEnabled(pm_info["installed"])
        if not pm_info["installed"]:
            self._open_porymap_action.setToolTip("Install Porymap first (Tools → Install/Update Porymap)")
        tools_menu.addAction(self._open_porymap_action)

        self._check_porymap_update_action = QAction("Check for Porymap Updates", self)
        self._check_porymap_update_action.setEnabled(pm_info["installed"])
        self._check_porymap_update_action.triggered.connect(self._check_porymap_updates)
        tools_menu.addAction(self._check_porymap_update_action)

        # ── Git ──────────────────────────────────────────────────────────────
        self._git_menu = menubar.addMenu("&Git")

        self._git_panel_action = QAction("Git Panel...", self)
        self._git_panel_action.setShortcut("Ctrl+Shift+G")
        self._git_panel_action.setToolTip(
            "Open the Git panel — pull, push, commit, branches, stash, history,\n"
            "and remote configuration, all in one window with full descriptions."
        )
        self._git_panel_action.setEnabled(False)
        self._git_panel_action.triggered.connect(self._open_git_panel)
        self._git_menu.addAction(self._git_panel_action)

        self._git_menu.addSeparator()

        self._pull_upstream_action = QAction("Pull from Upstream", self)
        self._pull_upstream_action.setShortcut("Ctrl+Shift+L")
        self._pull_upstream_action.setEnabled(False)
        self._pull_upstream_action.triggered.connect(
            lambda: self._git_pull(use_upstream=True))
        self._git_menu.addAction(self._pull_upstream_action)

        self._pull_origin_action = QAction("Pull from origin", self)
        self._pull_origin_action.setEnabled(False)
        self._pull_origin_action.triggered.connect(self._git_pull)
        self._git_menu.addAction(self._pull_origin_action)

        self._push_action = QAction("Push to origin", self)
        self._push_action.setShortcut("Ctrl+Shift+U")
        self._push_action.setEnabled(False)
        self._push_action.triggered.connect(self._git_push)
        self._git_menu.addAction(self._push_action)

        self._git_commit_action = QAction("Commit...", self)
        self._git_commit_action.setShortcut("Ctrl+Shift+K")
        self._git_commit_action.setEnabled(False)
        self._git_commit_action.triggered.connect(self._git_commit)
        self._git_menu.addAction(self._git_commit_action)

        self._git_menu.addSeparator()

        self._git_configure_remotes_action = QAction("Configure Remotes…", self)
        self._git_configure_remotes_action.setToolTip(
            "Set origin and upstream URLs, manage saved remotes.")
        self._git_configure_remotes_action.setEnabled(False)
        self._git_configure_remotes_action.triggered.connect(
            lambda: self._open_git_panel(page="remotes"))
        self._git_menu.addAction(self._git_configure_remotes_action)

        # Stubs for _git_set_all_enabled compatibility
        self._git_configure_action = QAction("", self)
        self._git_status_action = QAction("", self)
        self._git_new_branch_action = QAction("", self)
        self._git_stash_action = QAction("", self)
        self._git_pop_stash_action = QAction("", self)
        self._git_log_action = QAction("", self)
        from PyQt6.QtWidgets import QMenu
        self._pull_menu = QMenu("", self)

        # ── Help ─────────────────────────────────────────────────────────────
        help_menu = menubar.addMenu("&Help")

        update_action = QAction("Check for Updates...", self)
        update_action.triggered.connect(self._check_for_updates)
        help_menu.addAction(update_action)

        help_menu.addSeparator()

        about_action = QAction("About", self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    # ═════════════════════════════════════════════════════════════════════════
    # Page setup — called after both child windows are created
    # ═════════════════════════════════════════════════════════════════════════

    def setup_pages(self, porysuite_main, eventide_main):
        """
        Extract editor widgets from the existing PorySuite and EVENTide windows
        and add them as pages in our stacked widget.

        This is called from app.py after both windows have been created and
        their data has been loaded.
        """
        self._porysuite_window = porysuite_main
        self._eventide_window = eventide_main

        # ── PorySuite pages ──────────────────────────────────────────────────
        # The PorySuite MainWindow has a tab widget (self.ui.mainTabs) with
        # several tabs.  We pull each tab's widget out and add it as a page.

        ps_ui = porysuite_main.ui

        # Map: our page name -> (tab widget reference, original tab label)
        porysuite_tabs = [
            ("pokemon",  ps_ui.tab_pokemon),
            ("pokedex",  ps_ui.tab_pokedex),
            ("items",    ps_ui.tab_items),
            ("starters", ps_ui.tab_starters),
            ("trainers", ps_ui.tab_trainers),
            ("ui",       ps_ui.tab_ui),
            ("config",   ps_ui.tab_config),
        ]

        # The Moves tab was dynamically added by MainWindow.__init__
        if hasattr(ps_ui, 'moves_widget'):
            porysuite_tabs.insert(2, ("moves", ps_ui.moves_widget))

        for name, widget in porysuite_tabs:
            idx = self.stack.addWidget(widget)
            self._page_indices[name] = idx

        # ── Abilities editor (standalone page) ──────────────────────────────
        if hasattr(porysuite_main, "abilities_tab"):
            idx = self.stack.addWidget(porysuite_main.abilities_tab)
            self._page_indices["abilities"] = idx

        # ── Overworld Graphics (standalone page pulled from MainWindow) ──────
        if hasattr(porysuite_main, "overworld_graphics_tab"):
            ow_widget = porysuite_main.overworld_graphics_tab
            idx = self.stack.addWidget(ow_widget)
            self._page_indices["overworld"] = idx

        # ── Battle Animations (standalone page pulled from MainWindow) ──────
        if hasattr(porysuite_main, "battle_anim_tab"):
            ba_widget = porysuite_main.battle_anim_tab
            idx = self.stack.addWidget(ba_widget)
            self._page_indices["battle_anim"] = idx

        # ── Fame Checker (standalone page pulled from MainWindow) ────────────
        if getattr(porysuite_main, "fame_checker_tab", None) is not None:
            idx = self.stack.addWidget(porysuite_main.fame_checker_tab)
            self._page_indices["fame_checker"] = idx

        # ── Wild Encounters (standalone page pulled from MainWindow) ─────────
        if getattr(porysuite_main, "encounters_tab", None) is not None:
            idx = self.stack.addWidget(porysuite_main.encounters_tab)
            self._page_indices["encounters"] = idx

        # ── Credits editor (standalone page) ─────────────────────────────────
        try:
            from credits_editor import CreditsEditorWidget
            self._credits_editor = CreditsEditorWidget()
            idx = self.stack.addWidget(self._credits_editor)
            self._page_indices["credits"] = idx
            # Wire dirty signals to the unified dirty system.
            ps = self._porysuite_window
            if ps is not None:
                self._credits_editor.modified.connect(
                    lambda: (
                        ps.setWindowModified(True),
                        ps.sectionDirtyChanged.emit("credits", True),
                    )
                )
                self._credits_editor.saved.connect(
                    lambda: ps.sectionDirtyChanged.emit("credits", False)
                )
        except Exception as e:
            print(f"[CreditsEditor] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── Sound Editor (standalone page) ───────────────────────────────────
        try:
            from ui.sound_editor_tab import SoundEditorTab
            self._sound_editor = SoundEditorTab()
            idx = self.stack.addWidget(self._sound_editor)
            self._page_indices["sound"] = idx
            self._sound_editor.modified.connect(
                lambda: (self.set_page_dirty("sound", True),
                         self.setWindowModified(True)))
        except Exception as e:
            print(f"[SoundEditor] Failed to load: {e}")
            import traceback
            traceback.print_exc()

        # ── EVENTide pages ───────────────────────────────────────────────────
        eventide_tabs = [
            ("events",    eventide_main.event_editor_tab),
            ("maps",      eventide_main.maps_tab),
            ("regionmap", eventide_main.region_map_tab),
        ]

        for name, widget in eventide_tabs:
            idx = self.stack.addWidget(widget)
            self._page_indices[name] = idx

        # Wire EVENTide tab dirty dots.
        eventide_main.event_editor_tab.data_changed.connect(
            lambda: (self.set_page_dirty("events", True),
                     self.setWindowModified(True)))
        eventide_main.maps_tab.data_changed.connect(
            lambda: (self.set_page_dirty("maps", True),
                     self.setWindowModified(True)))
        # Finding 0c: staged Maps edits (a section reassignment, a new region
        # map entry) are held in memory until Save. They used to emit nothing,
        # so this window never knew they existed — the close prompt did not
        # ask, and the work was lost without warning. `staged_changed` is a
        # separate signal precisely because `data_changed` also triggers
        # reloads of the Region Map and Layouts tabs, which would discard
        # THEIR pending edits as a side effect of reporting ours.
        if hasattr(eventide_main.maps_tab, "staged_changed"):
            eventide_main.maps_tab.staged_changed.connect(
                lambda: (self.set_page_dirty(
                             "maps", eventide_main.maps_tab._has_pending()),
                         self.setWindowModified(True)
                         if eventide_main.maps_tab._has_pending() else None))
        # Region Map subscribes to app-wide file_saved so it refreshes its
        # background when (e.g.) the Tilemap Editor writes a new .bin.
        rm_tab = eventide_main.region_map_tab
        if hasattr(rm_tab, 'on_file_saved'):
            self.file_saved.connect(rm_tab.on_file_saved)
        eventide_main.region_map_tab.data_changed.connect(
            lambda: (self.set_page_dirty("regionmap", True),
                     self.setWindowModified(True)))

        # ── Label Manager (standalone page) ─────────────────────────────────
        try:
            from label_manager import LabelManagerWidget
            self._label_manager = LabelManagerWidget()
            idx = self.stack.addWidget(self._label_manager)
            self._page_indices["labels"] = idx
            self._label_manager.modified.connect(
                lambda: (self.set_page_dirty("labels", True),
                         self.setWindowModified(True)))
            self._label_manager.labels_changed.connect(
                lambda: self.set_page_dirty("labels", False))
        except Exception as e:
            print(f"[LabelManager] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── ROM Diagnostics ─────────────────────────────────────────────────
        try:
            from ui.diagnostics_tab import DiagnosticsTab
            self._diagnostics_tab = DiagnosticsTab()
            idx = self.stack.addWidget(self._diagnostics_tab)
            self._page_indices["diagnostics"] = idx
        except Exception as e:
            print(f"[Diagnostics] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── Tilemap Editor ──────────────────────────────────────────────────
        try:
            from ui.tilemap_editor_tab import TilemapEditorTab
            self._tilemap_editor = TilemapEditorTab()
            idx = self.stack.addWidget(self._tilemap_editor)
            self._page_indices["tilesets"] = idx
            # Connect tilemap + tile animation editor modified signals to window dirty
            self._tilemap_editor.modified.connect(
                lambda: (self.set_page_dirty("tilesets", True),
                         self.setWindowModified(True)))
            # Fan-out save events through the app-wide file_saved signal.
            # Any tab whose visuals depend on a file the Tilemap Editor
            # writes can subscribe to file_saved and refresh.
            self._tilemap_editor.tilemap_saved.connect(self.file_saved.emit)
            # Saving via the tab's own Save button must ALSO clear the page's
            # dirty dot — otherwise a successful save looks like a no-op (the
            # dot stays lit). Only clear when nothing else under this page is
            # still unsaved (the palette baker tracks its own dirty state).
            self._tilemap_editor.tilemap_saved.connect(
                lambda *_a: self.set_page_dirty("tilesets", False)
                if not self._tilemap_editor.has_unsaved_changes() else None)
            anim_ed = getattr(self._tilemap_editor, '_anim_viewer', None)
            if anim_ed and hasattr(anim_ed, 'modified'):
                anim_ed.modified.connect(
                    lambda: (self.set_page_dirty("tilesets", True),
                             self.setWindowModified(True)))
            # Palette Baker — same dirty wiring as its siblings.
            pal_baker = getattr(
                self._tilemap_editor, '_palette_baker', None)
            if pal_baker and hasattr(pal_baker, 'modified'):
                pal_baker.modified.connect(
                    lambda: (self.set_page_dirty("tilesets", True),
                             self.setWindowModified(True)))
        except Exception as e:
            print(f"[TilemapEditor] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── Shop Editor ─────────────────────────────────────────────────────
        try:
            from ui.shop_editor_tab import ShopEditorTab
            self._shop_editor = ShopEditorTab()
            idx = self.stack.addWidget(self._shop_editor)
            self._page_indices["shops"] = idx
            self._shop_editor.modified.connect(
                lambda: (self.set_page_dirty("shops", True),
                         self.setWindowModified(True)))
            self._shop_editor.jump_to_script_requested.connect(
                self._on_jump_to_shop_script)
        except Exception as e:
            print(f"[ShopEditor] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── Map Transfer ─────────────────────────────────────────────────────
        try:
            from ui.map_transfer_tab import MapTransferTab
            self._map_transfer = MapTransferTab()
            idx = self.stack.addWidget(self._map_transfer)
            self._page_indices["maptransfer"] = idx
            # An import writes new maps/layouts/tilesets straight to disk. Mark
            # the window modified only in the sense that other tabs should be
            # refreshed (F5) to see the new data — Map Transfer has no unsaved
            # buffer of its own.
            self._map_transfer.project_changed.connect(
                lambda: self.log_message(
                    "Map Transfer: import complete — press F5 in Maps/Tilesets "
                    "to see the new data."))
        except Exception as e:
            print(f"[MapTransfer] Failed to load: {e}")
            import traceback; traceback.print_exc()

        # ── Disconnect PorySuite's own tab-change handler ────────────────────
        # Pages have been reparented out of mainTabs, so PorySuite's
        # on_main_tab_changed would fire spuriously and set dirty flags.
        try:
            ps_ui.mainTabs.currentChanged.disconnect(
                porysuite_main.on_main_tab_changed)
        except (TypeError, RuntimeError):
            pass  # already disconnected or never connected

        # ── Wrap PorySuite's internal navigation handlers with dirty suppression.
        # These methods populate UI fields which trigger widget signals connected
        # to setWindowModified(True), but they aren't real user edits.
        # Because Qt signals hold direct references to the original methods,
        # setattr wrappers don't intercept signal-triggered calls.  Instead we
        # install suppression directly on the signal connections.
        porysuite_main._ps_suppress_dirty = False

        # Pokemon sub-tab switches — disconnect ALL slots, reconnect wrapped.
        # PyQt6 bound-method identity can prevent targeted disconnect, so
        # we disconnect everything and re-wire with suppression wrappers.
        try:
            ps_ui.tab_pokemon_data.currentChanged.disconnect()
        except (TypeError, RuntimeError):
            pass
        def _wrapped_pokemon_tab_changed(index):
            porysuite_main._ps_suppress_dirty = True
            try:
                porysuite_main.on_pokemon_tab_changed(index)
                porysuite_main.refresh_current_species(index)
            finally:
                porysuite_main._ps_suppress_dirty = False
        ps_ui.tab_pokemon_data.currentChanged.connect(_wrapped_pokemon_tab_changed)

        # Species tree selection changes
        try:
            ps_ui.tree_pokemon.itemSelectionChanged.disconnect()
        except (TypeError, RuntimeError):
            pass
        def _wrapped_species_changed():
            porysuite_main._ps_suppress_dirty = True
            try:
                porysuite_main.update_tree_pokemon()
            finally:
                porysuite_main._ps_suppress_dirty = False
            # The disconnect above also drops the cry-on-select listener.
            porysuite_main._on_species_picked()
        ps_ui.tree_pokemon.itemSelectionChanged.connect(_wrapped_species_changed)

        # ── Wire stacked widget page changes to PorySuite's save/load logic ──
        self._current_page_name = "pokemon"
        self.stack.currentChanged.connect(self._on_stack_page_changed)

        # ── Default to the Pokemon page ──────────────────────────────────────
        if "pokemon" in self._page_indices:
            self.stack.setCurrentIndex(self._page_indices["pokemon"])
            btn = self._page_buttons.get("pokemon")
            if btn:
                btn.setChecked(True)

        # ── Shared data layer ────────────────────────────────────────────────
        from shared_data import ProjectData
        self.project_data = ProjectData(
            porysuite_main.project_info or {}, parent=self)
        if porysuite_main.source_data:
            self.project_data.attach_source_data(porysuite_main.source_data)
        try:
            from eventide.backend.constants_manager import ConstantsManager
            self.project_data.attach_constants_manager(ConstantsManager)
        except Exception:
            pass
        self.project_data.attach_event_editor(eventide_main.event_editor_tab)

        # ── Wire change signals: PorySuite → EVENTide ────────────────────────
        # When trainers are saved in PorySuite, tell EVENTide to refresh its
        # trainer dropdown so the new trainer shows up immediately.
        self.project_data.trainers_changed.connect(
            self._refresh_eventide_constants)
        self.project_data.items_changed.connect(
            self._refresh_eventide_constants)
        self.project_data.species_changed.connect(
            self._refresh_eventide_constants)
        self.project_data.constants_changed.connect(
            self._refresh_eventide_constants)

        # ── Overworld → EVENTide GFX constant sync ────────────────────────
        if hasattr(porysuite_main, "overworld_graphics_tab"):
            porysuite_main.overworld_graphics_tab.gfx_constants_changed.connect(
                self._refresh_eventide_constants)

        # ── Populate Event Editor display names ─────────────────────────────
        self._update_event_editor_display_names()

        # Wire label manager changes to refresh display names
        if hasattr(self, '_label_manager'):
            self._label_manager.labels_changed.connect(
                self._update_event_editor_display_names)

        # ── Phase 3: Cross-editor navigation ────────────────────────────────
        # Trainer tab → Event Editor ("Set up battle script")
        if hasattr(porysuite_main, 'trainers_editor'):
            porysuite_main.trainers_editor.setup_battle_requested.connect(
                self._on_jump_to_event_editor)
            porysuite_main.trainers_editor.add_battle_dialogue_requested.connect(
                self._on_add_trainer_battle)
        # Event Editor → Trainer tab (right-click "Edit Trainer Party")
        eventide_main.event_editor_tab.jump_to_trainer.connect(
            self._on_jump_to_trainer)
        # Event Editor → Items tab (right-click "Edit Item")
        eventide_main.event_editor_tab.jump_to_item.connect(
            self._on_jump_to_item)
        # Event Editor → Label Manager (right-click "Edit Label")
        eventide_main.event_editor_tab.jump_to_label.connect(
            self._on_jump_to_label)
        # Text Editor → EVENTide ("Open in EVENTide" button)
        self.open_in_eventide_signal.connect(self._on_open_in_eventide)
        # Maps tab → Event Editor (double-click a map to open it)
        eventide_main.maps_tab.map_selected.connect(
            self._on_map_selected)
        # Event Editor map loaded → auto-sync to Porymap if running
        eventide_main.event_editor_tab.map_loaded.connect(
            self._on_map_loaded_sync_porymap)
        # ...and when a jump selects an event, Porymap selects it too
        eventide_main.event_editor_tab.event_shown.connect(
            self._on_eventide_event_shown)

        # ── Sound Editor ↔ EVENTide integration ─────────────────────────────
        # Wire preview / open-in-editor callbacks so playbgm/playse/playfanfare
        # command widgets can talk to the Sound Editor.
        try:
            import eventide.ui.event_editor_tab as _eet_mod
            if hasattr(self, '_sound_editor'):
                _eet_mod._preview_song_cb = self._sound_preview_song
                _eet_mod._open_in_sound_editor_cb = self._sound_open_song
                _eet_mod._stop_preview_cb = self._sound_stop_preview
            _eet_mod._open_ow_sprite_cb = self._open_ow_sprite
            # EVENTide "Variables & Flags" button / "＋" pickers → Label Manager
            _eet_mod._open_label_manager_cb = self._open_label_manager_page
        except Exception:
            pass

        # ── Label Manager ↔ EVENTide integration ────────────────────────────
        try:
            import ui.label_manager as _lm_mod
            _lm_mod.set_open_event_editor_cb(self._open_event_editor_page)
            if hasattr(self, '_label_manager'):
                # A code rename changes the actual constants — refresh EVENTide's
                # pickers and display names so the new names show up at once.
                self._label_manager.constants_changed.connect(
                    self._on_constants_changed)
        except Exception:
            pass

        # ── Sound Editor ↔ Battle Anims integration ─────────────────────────
        # The Battle Anims timeline sound-edit dialog previews SE_* the same
        # way EVENTide's playse ▶ does — through the Sound Editor.
        try:
            import ui.battle_anim_tab as _ba_mod
            if hasattr(self, '_sound_editor'):
                # Battle Anims plays SEs through the FAST path (cached PCM +
                # overlapping players) so a move's sounds stay in sync with the
                # animation instead of trailing the per-call M4A render.
                _ba_mod._preview_sound_cb = self._sound_editor.play_se_fast
                _ba_mod._preview_sound_prepare_cb = self._sound_editor.prepare_se
                # On-demand audition for the timeline's ▶ Sound button (renders +
                # plays even when not pre-cached); play_se_fast stays for the rapid
                # in-sync move playback.
                _ba_mod._preview_sound_ondemand_cb = self._sound_editor.play_se_ondemand
                _ba_mod._stop_sound_cb = self._sound_stop_preview
            # Cry moves (Growl / Howl / Hyper Voice …) play the selected mon's
            # cry in the preview — reuse the Pokemon tab's cry player.
            def _play_cry(species_const):
                try:
                    from ui.audio_player import get_audio_player
                    return get_audio_player().play_cry(species_const)
                except Exception:
                    return False
            _ba_mod._preview_cry_cb = _play_cry
        except Exception:
            pass

        # ── Region Map → Tilemap Editor nav ────────────────────────────────
        try:
            import eventide.ui.region_map_tab as _rmt_mod
            _rmt_mod._open_tilemap_cb = self._open_tilemap_for_region
        except Exception:
            pass

        # ── Connect dirty tracking from both windows ─────────────────────────
        # _suppress_dirty blocks dirty propagation during flush/load operations
        # that save in-memory state but aren't genuine user edits.
        self._suppress_dirty = False

        # When either child marks itself as modified, we reflect it here.
        porysuite_main.windowModified = self._on_child_modified
        # For EVENTide, listen to its data_changed signals
        eventide_main.event_editor_tab.data_changed.connect(
            lambda: self.setWindowModified(True) if not self._suppress_dirty else None)

        # ── Connect PorySuite's log signal to our log panel ──────────────────
        porysuite_main.logSignal.connect(self.log_message)

        # ── Forward PorySuite dirty tracking ─────────────────────────────────
        # Override PorySuite's setWindowModified to also update ours.
        _original_set_modified = porysuite_main.setWindowModified
        def _unified_set_modified(modified):
            # Respect every suppression signal from the child window so the
            # unified title bar can't light up while the child's own override
            # is correctly blocking a spurious dirty mark (loading, flushing,
            # bulk combo population, etc.).
            if modified and (self._suppress_dirty
                             or getattr(porysuite_main, '_ps_suppress_dirty', False)
                             or getattr(porysuite_main, '_loading_depth', 0) > 0):
                return
            _original_set_modified(modified)
            if modified:
                self.setWindowModified(True)

        porysuite_main.setWindowModified = _unified_set_modified

        # ── Per-section dirty indicator on the sidebar tab icons ─────────────
        if hasattr(porysuite_main, "sectionDirtyChanged"):
            porysuite_main.sectionDirtyChanged.connect(self.set_page_dirty)

        # Text editor and config dirty dots — those tabs fire setWindowModified
        # via mainwindow.py but don't emit sectionDirtyChanged.  Wire directly.
        if hasattr(porysuite_main, "ui_tab"):
            porysuite_main.ui_tab.modified.connect(
                lambda: self.set_page_dirty("ui", True))
        if hasattr(porysuite_main, "config_tab"):
            porysuite_main.config_tab.modified.connect(
                lambda: self.set_page_dirty("config", True))

        # ── Scroll-wheel guard over every page in the stack ─────────────────
        # Added 2026-10-29. This window builds pages of its own (the Tilemap
        # Editor among them) and adopts others, and it never ran the guard at
        # all — so a page created here had NO protection, and the Tilemap
        # Editor's width, height, tile-offset and palette-slot boxes could be
        # changed by scrolling the page. MainWindow's own sweep runs in its
        # __init__, long before this.
        #
        # The sweep deliberately skips any widget whose class overrides
        # wheelEvent itself (see scroll_guard._handles_its_own_wheel), so the
        # editors that subclass their combos to allow popup scrolling keep that
        # behaviour. Re-running it is harmless.
        try:
            from ui.custom_widgets.scroll_guard import (
                install_scroll_guard_recursive,
            )
            for _i in range(self.stack.count()):
                _page = self.stack.widget(_i)
                if _page is not None:
                    install_scroll_guard_recursive(_page)
        except Exception:
            import logging
            logging.exception("scroll guard sweep over stack pages failed")

    # ═════════════════════════════════════════════════════════════════════════
    # Project loading
    # ═════════════════════════════════════════════════════════════════════════

    def _sync_fame_checker_button(self) -> None:
        """Re-apply visibility once the project's Fame Checker support is known.

        A gated tab shows only when it's BOTH supported by the project AND not
        hidden in Settings → Tabs; `_apply_tab_visibility` combines the two."""
        self._apply_tab_visibility()

    def _sync_encounters_button(self) -> None:
        """Re-apply visibility once encounter support is known (see above)."""
        self._apply_tab_visibility()

    def load_data(self, project_info: dict):
        """Store project info and update window title."""
        self.project_info = project_info
        project_name = project_info.get("name", os.path.basename(
            project_info.get("dir", "")))
        self.setWindowTitle(f"PorySuite-Z — {project_name}[*]")

        # Enable git actions
        self._git_set_all_enabled(True)

        self._sync_fame_checker_button()
        self._sync_encounters_button()

        # Load credits editor data
        project_dir = project_info.get("dir", "")
        if project_dir and hasattr(self, "_credits_editor"):
            try:
                self._credits_editor.load_project(project_dir)
            except Exception:
                pass

        # Load label manager data
        if project_dir and hasattr(self, "_label_manager"):
            try:
                self._label_manager.load_project(project_dir)
            except Exception:
                pass

        # Load Sound Editor data
        if project_dir and hasattr(self, "_sound_editor"):
            try:
                self._sound_editor.load_project(project_dir)
            except Exception:
                pass

        # Refresh Event Editor display names (species, items, trainers, etc.)
        self._update_event_editor_display_names()

        # ── Start Porymap bridge watcher ────────────────────────────────────
        self._start_bridge_watcher(project_dir)

        # ── Start shared file watcher (detects Porymap saves on disk) ──────
        self._start_shared_file_watcher(project_dir)

        # Auto-inject bridge script into project's Porymap config
        if project_dir and is_porymap_installed():
            try:
                inject_bridge_script(project_dir)
            except Exception:
                pass

        # Ensure bridge IPC files are in the project's .gitignore
        if project_dir:
            try:
                ensure_bridge_gitignored(project_dir)
            except Exception:
                pass

        # Check if Porymap patches are still intact (detects self-update)
        self._check_porymap_patch_integrity()

        # Project plugins (the project's own porysuite_plugins folder). Run
        # once the event loop is going, so an approval question appears over
        # the finished window instead of behind the loading dialog.
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, lambda d=project_dir: self._load_project_plugins(d))

        self.setWindowModified(False)
        if self._porysuite_window:
            self._porysuite_window.setWindowModified(False)
        if self._eventide_window:
            self._eventide_window.setWindowModified(False)
        # Deferred loads (e.g. _deferred_load_items via QTimer.singleShot(0))
        # fire after the event loop resumes, populating widgets that emit
        # change signals through the dirty override.  Schedule a clear AFTER
        # those deferred loads have settled.
        from PyQt6.QtCore import QTimer
        def _clear_load_dirty():
            if self._porysuite_window:
                self._porysuite_window.setWindowModified(False)
            if self._eventide_window:
                self._eventide_window.setWindowModified(False)
            self.setWindowModified(False)
        QTimer.singleShot(200, _clear_load_dirty)
        self._git_refresh_status_bar()
        self.log_message(f"Loaded project: {project_name}")

    # ═════════════════════════════════════════════════════════════════════════
    # Project plugins (core/project_plugins, ui/project_plugin_host.py)
    # ═════════════════════════════════════════════════════════════════════════

    def _load_project_plugins(self, project_dir: str) -> None:
        """Find, check and (once approved) load the project's own plugins.
        A project without a porysuite_plugins folder gets nothing here and
        keeps its normal interface."""
        try:
            if getattr(self, "_plugin_host", None) is None:
                from ui.project_plugin_host import ProjectPluginHost
                self._plugin_host = ProjectPluginHost(self)
            self._plugin_host.load_project(project_dir)
        except Exception as e:
            self.log_message(f"Project plugins could not be loaded: {e}")
            import logging as _lg
            _lg.getLogger(__name__).exception("project plugin load failed")

    def _unload_project_plugins(self) -> None:
        host = getattr(self, "_plugin_host", None)
        if host is not None:
            try:
                host.unload()
            except Exception as e:
                self.log_message(f"Project plugins did not unload cleanly: {e}")

    def _open_project_plugins(self) -> None:
        if getattr(self, "_plugin_host", None) is None:
            if not self.project_info:
                return
            self._load_project_plugins(self.project_info.get("dir", ""))
        if getattr(self, "_plugin_host", None) is not None:
            self._plugin_host.open_manager_dialog()

    # ═════════════════════════════════════════════════════════════════════════
    # Action handlers
    # ═════════════════════════════════════════════════════════════════════════

    def _confirm_saved(self, label, probe, outcome, saved_detail=""):
        """After a save call returns, confirm it actually reached the disk.

        Returns True when the editor now reports itself clean.

        WHY THIS EXISTS (2026-10-29). A returning save call is NOT proof of a
        save. `credits_editor._on_save`, `label_manager._save_labels` and
        EVENTide's `event_editor_tab._on_save` all catch their own exception,
        show their own dialog and return normally; two of them also have early
        `return`s that write nothing (no project directory, no map loaded, the
        user cancelling the overwrite prompt). Save All's per-editor
        try/except cannot see any of that, so it recorded `saved` and the
        status bar said "All changes saved." while the work sat unsaved and the
        dirty markers were cleared. Reproduced before this was written.

        Each of those editors clears its dirty flag ONLY after a successful
        write, so asking it again is the proof. Deliberately implemented here
        rather than by changing the editors: their own Save buttons rely on
        that self-contained error handling, and this needs no editor to change
        behaviour.
        """
        still_dirty = self._editor_dirty(label, probe, outcome)
        if still_dirty is None:
            return False            # unanswerable; _editor_dirty recorded it
        if still_dirty:
            outcome.failed(
                label,
                "the editor reported a problem of its own and the changes are "
                "still unsaved")
            self.log_message(
                f"{label}: the save did not take — it still has unsaved "
                f"changes. Look for that editor's own error message.")
            return False
        outcome.saved(label, saved_detail)
        return True

    def _editor_dirty(self, label, probe, outcome):
        """Ask an editor whether it has unsaved work, tolerating a broken answer.

        Returns True (has changes), False (none) or None (could not tell).

        WHY THIS EXISTS (2026-10-29). Each editor's SAVE in _on_save_all is
        wrapped in try/except, but the question that PRECEDES it was not, at
        nine call sites. A raising has_unsaved_changes() therefore aborted Save
        All mid-sequence and skipped every later editor — the same data loss as
        the AttributeError crash fixed the same day, by a different route.
        Reproduced before this was written.

        None is NOT the same as False. SaveOutcome.nothing_to_save()
        overwrites, so collapsing "cannot tell" into "clean" would let the
        `elif` after each check relabel the failure as "nothing to save" and
        clear the user's dirty marker with the work still unsaved. An
        unanswerable check is recorded FAILED: the marker stays, the summary
        names it, and the save carries on with the remaining editors.
        """
        try:
            return bool(probe())
        except Exception as e:
            outcome.failed(label, f"could not check for unsaved changes: {e}")
            self.log_message(f"Error checking {label} for unsaved changes: {e}")
            import logging as _lg
            _lg.getLogger(__name__).exception(
                "unsaved-changes check failed for %s", label)
            return None

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §12, §13, §14, §15 first. Contracts it carries: C58, C60, C68, C69, C71.
    # What: ONLY the Sound Editor part of Save All is protected (the block marked 'Save Sound Editor
    #   data'): it saves the dirty voicegroups (instrument edits included), the open Piano Roll and the
    #   song table, songs.h and midi.cfg through their own protected save paths. The rest of Save All
    #   is ordinary code.
    # Why: Those calls are how music edits reach disk; each one carries its own recorded rules (only
    #   changed voicegroups / midi.cfg lines are written, a refused save stays pending).
    # Record: BUGS.md: 'PorySuite: owner-authorized music correction pass — three audit regressions
    #   and protection gaps — FIXED 2026-12-04'
    def _on_save_all(self, note: str = "") -> bool:
        """Save all dirty editors and emit change signals. *note* is added to
        the question, for a caller that knows what the save is about.

        Returns True when a caller may safely go on to do something that
        destroys unsaved work — close the window, refresh from disk, switch
        project. False means the work is still only in memory: either the
        user cancelled the confirmation below, or at least one editor failed
        or only partly saved.

        WHY THIS RETURNS SOMETHING (2026-11-08). The 2026-10-29 repair made
        failures VISIBLE to the user but never AVAILABLE to callers — this
        method returned None on every path. So `_refresh_project` (F5) and
        `closeEvent` called it, ignored the result, and destroyed exactly the
        edits the user had just asked to protect. `SaveOutcome` already
        computed the answer; it was dropped at the method boundary.

        A cancelled confirmation returns False deliberately. The user reaches
        it by choosing Save over Discard on a close or refresh prompt and then
        declining to write, so nothing was saved and the destructive step must
        not go ahead. Discard is still offered on a fresh attempt.
        """
        try:
            family = getattr(self._porysuite_window, "family_tab", None)
            if not note and family is not None \
                    and family.has_unsaved_changes():
                note = ("Family plans and settings (Evo Family tab) are "
                        "stored as they are: they change no moves in the "
                        "game.")
        except Exception:           # only a sentence; saving goes on
            import logging as _lg
            _lg.getLogger(__name__).exception("family plan note for Save All")
        ans = QMessageBox.question(
            self, "Save All",
            "Save all changes to disk?\n\n"
            "This will write your edits to the project's C source files, "
            "assembly files, JSON data, and any other modified files."
            + (f"\n\n{note}" if note else ""),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return False

        # Per-editor outcome bookkeeping. Before 2026-10-29 each editor set its
        # own ad-hoc flag, every failure went only to the side log panel, and
        # the EVENTide dirty dot was cleared whether or not its save had thrown
        # — so a failed save was indistinguishable from a successful one. See
        # ui/save_outcome.py for why "nothing to save", "saved", "partly saved"
        # and "failed" must stay four separate states.
        from ui.save_outcome import SaveOutcome
        outcome = SaveOutcome()

        saved_porysuite = False
        saved_eventide = False

        # Overworld renames go LAST, after every editor has written its files
        # under the old names. Taken now because an editor's save can reload
        # the overworld tab, which would forget them.
        ow_tab = getattr(self._porysuite_window, 'overworld_graphics_tab', None)
        ow_renames = ow_tab.take_staged_renames() if ow_tab else ([], False)

        # Constant renames wait too, until every editor that writes map scripts
        # has saved. Run inside update_save(), they changed files the Event
        # and Shop editors then wrote back with the old names.
        try:
            defer_renames = (self._porysuite_window.source_data
                             .refactor_service.staged_rename_count() > 0)
        except AttributeError:      # no project loaded
            defer_renames = False

        # Save PorySuite data — always attempt if a project is loaded.
        # The dirty flag can fall out of sync with suppress-dirty wrappers,
        # so we rely on update_save()'s own internal checks instead of
        # gating on isWindowModified().
        if self._porysuite_window:
            try:
                if defer_renames:
                    self._porysuite_window.update_save(defer_renames=True)
                else:
                    self._porysuite_window.update_save()
                # update_save() swallows per-editor problems so one bad editor
                # cannot abort the rest. The Items flush records its failures
                # instead of discarding them, so a failed item or icon write
                # is no longer reported as a successful save.
                _item_errs = list(getattr(
                    self._porysuite_window, "_item_save_errors", []) or [])
                # A header write that failed or was REFUSED (it could not be
                # done without losing data it does not understand) is
                # recorded on `_write_failures`; that save is not complete.
                _item_errs += list(getattr(
                    self._porysuite_window, "_write_failures", []) or [])
                if _item_errs:
                    outcome.partial("PorySuite data", "; ".join(_item_errs))
                    self.log_message(
                        "Some PorySuite data did not save: "
                        + "; ".join(_item_errs))
                else:
                    self._porysuite_window.setWindowModified(False)
                    saved_porysuite = True
                    outcome.saved("PorySuite data")
                    self.set_page_dirty("ui", False)
                    self.set_page_dirty("config", False)
            except Exception as e:
                outcome.failed("PorySuite data", str(e))
                self.log_message(f"Error saving PorySuite data: {e}")
        else:
            outcome.nothing_to_save("PorySuite data")

        # Save EVENTide data (skip if no map is loaded — nothing to save)
        _ev_dirty = (self._editor_dirty(
            "EVENTide maps and scripts",
            self._eventide_window.isWindowModified, outcome)
            if self._eventide_window else False)
        if _ev_dirty:
            eet = self._eventide_window.event_editor_tab
            if getattr(eet, '_map_dir', None) and getattr(eet, '_map_data', None):
                try:
                    eet._on_save()
                    # Its own handler swallows write errors and it has a
                    # cancel path, so a returning call proves nothing —
                    # the window-modified flag it clears on success does.
                    saved_eventide = self._confirm_saved(
                        "EVENTide maps and scripts",
                        self._eventide_window.isWindowModified, outcome)
                except Exception as e:
                    outcome.failed("EVENTide maps and scripts", str(e))
                    self.log_message(f"Error saving EVENTide data: {e}")
            else:
                # Marked dirty but no map loaded — a stray change signal from a
                # field refresh can leave EVENTide dirty with nothing actually
                # needing saving. That is genuinely "nothing to save", which is
                # NOT a failure.
                outcome.nothing_to_save("EVENTide maps and scripts")
            # Clearing the window-modified flag is correct for both of the
            # branches above (saved, or nothing outstanding) but NOT after an
            # exception — that would present a failed save as a successful one
            # and lose the retry. The dirty dot itself is handled further down
            # via outcome.may_clear_dirty("EVENTide maps and scripts").
            if outcome.may_clear_dirty("EVENTide maps and scripts"):
                self._eventide_window.setWindowModified(False)
        elif _ev_dirty is False and self._eventide_window:
            outcome.nothing_to_save("EVENTide maps and scripts")

        # Maps tab: flush staged section/in-game-name edits to disk first.
        # Region Map tab: flush staged cell paints. Both have save() that
        # returns False on failure and preserves pending state so the user
        # can retry — don't wipe markers in that case.
        if self._eventide_window:
            maps_tab = getattr(self._eventide_window, 'maps_tab', None)
            region_tab = getattr(self._eventide_window, 'region_map_tab', None)
            maps_save_ok = True
            region_save_ok = True
            if maps_tab:
                try:
                    maps_save_ok = maps_tab.save()
                    if maps_save_ok:
                        outcome.saved("Maps")
                    else:
                        outcome.failed("Maps", "the Maps tab reported a failure")
                except Exception as e:
                    maps_save_ok = False
                    outcome.failed("Maps", str(e))
                    self.log_message(f"Error saving Maps tab: {e}")
            if region_tab and hasattr(region_tab, 'save'):
                try:
                    region_save_ok = region_tab.save()
                    if region_save_ok:
                        outcome.saved("Region Map")
                    else:
                        outcome.failed("Region Map",
                                       "the Region Map tab reported a failure")
                except Exception as e:
                    region_save_ok = False
                    outcome.failed("Region Map", str(e))
                    self.log_message(f"Error saving Region Map tab: {e}")

            # The events dot used to be cleared unconditionally here, so a
            # failed EVENTide save still looked saved. It now follows the
            # recorded outcome: cleared when the save succeeded OR there was
            # nothing outstanding, kept when the save threw.
            if outcome.may_clear_dirty("EVENTide maps and scripts"):
                self.set_page_dirty("events", False)
            if region_save_ok:
                self.set_page_dirty("regionmap", False)
            if maps_save_ok:
                self.set_page_dirty("maps", False)
                if maps_tab:
                    maps_tab.clear_dirty_markers()

        # Emit change signals so the other side picks up changes.
        #
        # Guarded as a block: these are NOTIFICATIONS, not saves. A listener
        # raising here must not abort the editors that still have to save below
        # (credits, labels, sound, tilemap, tile animations, shops). That is
        # exactly what happened before 2026-10-29, when
        # `notify_scripts_changed` did not exist: the AttributeError killed the
        # application with six editors still unsaved.
        if hasattr(self, 'project_data'):
            try:
                if saved_porysuite:
                    self.project_data.notify_trainers_changed()
                    self.project_data.notify_items_changed()
                    self.project_data.notify_species_changed()
                    self.project_data.notify_moves_changed()
                if saved_eventide:
                    self.project_data.notify_texts_changed()
                    self.project_data.notify_scripts_changed()
            except Exception as e:
                # Not an editor failure — nothing was lost, the other side just
                # may not have refreshed. Log it and carry on saving.
                self.log_message(
                    f"Warning: could not notify the other editor of changes: {e}")
                import logging as _lg
                _lg.getLogger(__name__).exception(
                    "cross-editor change notification failed")

        # Save credits editor
        saved_credits = False
        _cred_dirty = (self._editor_dirty(
            "Credits", self._credits_editor.has_unsaved_changes, outcome)
            if hasattr(self, "_credits_editor") else False)
        if _cred_dirty:
            try:
                self._credits_editor._on_save()
                saved_credits = self._confirm_saved(
                    "Credits", self._credits_editor.has_unsaved_changes,
                    outcome)
            except Exception as e:
                outcome.failed("Credits", str(e))
                self.log_message(f"Error saving credits: {e}")
        elif _cred_dirty is False and hasattr(self, "_credits_editor"):
            outcome.nothing_to_save("Credits")

        # Save label manager
        saved_labels = False
        _lab_dirty = (self._editor_dirty(
            "Label Manager", self._label_manager.has_unsaved_changes, outcome)
            if hasattr(self, "_label_manager") else False)
        if _lab_dirty:
            try:
                self._label_manager._save_labels()
                saved_labels = self._confirm_saved(
                    "Label Manager", self._label_manager.has_unsaved_changes,
                    outcome)
            except Exception as e:
                outcome.failed("Label Manager", str(e))
                self.log_message(f"Error saving labels: {e}")
        elif _lab_dirty is False and hasattr(self, "_label_manager"):
            outcome.nothing_to_save("Label Manager")

        # Save Shop Editor (rewrites .2byte item lists in map scripts.inc)
        saved_shops = False
        _shop_dirty = (self._editor_dirty(
            "Shop Editor", self._shop_editor.has_unsaved_changes, outcome)
            if hasattr(self, '_shop_editor') else False)
        if _shop_dirty:
            try:
                ok, errs = self._shop_editor.flush_to_disk()
                if ok > 0:
                    saved_shops = True
                    self.log_message(f"Saved {ok} shop(s)")
                if errs:
                    self.log_message(f"Shop save errors: {', '.join(errs)}")
                if errs and ok > 0:
                    outcome.partial("Shop Editor", "; ".join(errs))
                elif errs:
                    outcome.failed("Shop Editor", "; ".join(errs))
                else:
                    outcome.saved("Shop Editor")
            except Exception as e:
                outcome.failed("Shop Editor", str(e))
                self.log_message(f"Error saving shops: {e}")
        elif _shop_dirty is False and hasattr(self, '_shop_editor'):
            outcome.nothing_to_save("Shop Editor")
        # Same partial-save trap as the tilesets dot above: `saved_shops` is
        # True when ANY shop was written, so a partial save would have cleared
        # the dot with shops still unsaved.
        if saved_shops and outcome.may_clear_dirty("Shop Editor"):
            self.set_page_dirty("shops", False)

        if defer_renames:
            self._apply_constant_renames(outcome)

        # Save Sound Editor data (voicegroups + song table when modified)
        saved_sound = False
        if hasattr(self, '_sound_editor'):
            se = self._sound_editor
            # PROTECTED MUSIC BEHAVIOR (docs/MUSIC_ARCHITECTURE.md §12-§15): this
            # Sound Editor block, down to the song table save, is protected.
            # Voicegroups — also triggered when instruments-only edits are pending.
            # Instruments are embedded in voice_groups.inc. A voicegroup save
            # writes only the voicegroups marked changed (and in them only the
            # changed slot values); every Instruments-tab edit marks each
            # voicegroup holding that instrument as changed, so the edit is
            # written by this save even when no voicegroup was edited directly.
            vg_tab = getattr(se, '_voicegroups_tab', None)
            inst_tab = getattr(se, '_instruments_tab', None)
            inst_dirty = self._editor_dirty(
                "Sound Editor (instruments)",
                lambda: bool(inst_tab and inst_tab._dirty_inst_keys), outcome)
            _vg_dirty = (self._editor_dirty(
                "Sound Editor (voicegroups)",
                vg_tab.has_unsaved_changes, outcome) if vg_tab else False)
            if vg_tab and (_vg_dirty or inst_dirty):
                try:
                    vg_tab.save_to_disk()
                    saved_sound = self._confirm_saved(
                        "Sound Editor (voicegroups)",
                        vg_tab.has_unsaved_changes, outcome)
                    # Only once the write is CONFIRMED: save_to_disk has an
                    # early return that writes nothing, and clearing the
                    # instruments flag then would discard pending edits.
                    if saved_sound and inst_tab:
                        inst_tab.clear_dirty()
                except Exception as e:
                    # The instruments dirty flag is deliberately NOT cleared
                    # here: the write failed, so those edits are still pending.
                    outcome.failed("Sound Editor (voicegroups)", str(e))
                    self.log_message(f"Error saving voicegroups: {e}")
            # Piano roll edits (song .s files)
            pr = getattr(se, '_piano_roll_window', None)
            _pr_dirty = (self._editor_dirty(
                "Sound Editor (piano roll)",
                getattr(pr, 'has_unsaved_changes', lambda: False), outcome)
                if pr else False)
            if _pr_dirty:
                try:
                    path = pr.save_to_disk()
                    saved_sound = True
                    outcome.saved("Sound Editor (piano roll)")
                    self.log_message(f"Saved piano roll edits to {path}")
                except Exception as e:
                    outcome.failed("Sound Editor (piano roll)", str(e))
                    self.log_message(f"Error saving piano roll: {e}")

            # Song table (song_table.inc, songs.h, midi.cfg) — when modified
            st = getattr(se, '_song_table', None)
            if st and getattr(st, '_dirty', False):
                try:
                    from core.sound.song_table_manager import (
                        write_song_table, write_songs_h, write_midi_cfg)
                    write_song_table(se._project_root, st)
                    write_songs_h(se._project_root, st)
                    write_midi_cfg(se._project_root, st)
                    st._dirty = False
                    saved_sound = True
                    outcome.saved("Sound Editor (song table)")
                    self.log_message("Saved song table, songs.h, and midi.cfg")
                except Exception as e:
                    # _dirty is left True so the edits can be retried.
                    outcome.failed("Sound Editor (song table)", str(e))
                    self.log_message(f"Error saving song table: {e}")

            if saved_sound:
                self.set_page_dirty("sound", False)

        # Save Tilemap Editor (.bin file) and Tile Animation Editor (C source)
        saved_tilemap = False
        saved_tile_anim = False
        if hasattr(self, '_tilemap_editor'):
            # Tilemap .bin
            _tm_dirty = (self._editor_dirty(
                "Tilemap Editor",
                self._tilemap_editor.has_unsaved_changes, outcome)
                if hasattr(self._tilemap_editor, 'has_unsaved_changes')
                else False)
            if _tm_dirty:
                try:
                    ok, errs = self._tilemap_editor.flush_to_disk()
                    if ok > 0:
                        saved_tilemap = True
                        self.log_message("Saved tilemap .bin")
                    if errs:
                        self.log_message(f"Tilemap save errors: {', '.join(errs)}")
                    # Some written AND some refused is PARTIAL, not success.
                    if errs and ok > 0:
                        outcome.partial("Tilemap Editor", "; ".join(errs))
                    elif errs:
                        outcome.failed("Tilemap Editor", "; ".join(errs))
                    else:
                        outcome.saved("Tilemap Editor")
                except Exception as e:
                    outcome.failed("Tilemap Editor", str(e))
                    self.log_message(f"Error saving tilemap: {e}")
            # Tile animation properties
            anim_ed = getattr(self._tilemap_editor, '_anim_viewer', None)
            _anim_dirty = (self._editor_dirty(
                "Tile Animations", anim_ed.has_unsaved_changes, outcome)
                if (anim_ed and hasattr(anim_ed, 'has_unsaved_changes'))
                else False)
            if _anim_dirty:
                try:
                    ok, errs = anim_ed.flush_to_disk()
                    if ok > 0:
                        saved_tile_anim = True
                        self.log_message(f"Saved {ok} tile animation property change(s)")
                    if errs:
                        self.log_message(f"Tile animation save errors: {', '.join(errs)}")
                    if errs and ok > 0:
                        outcome.partial("Tile Animations", "; ".join(errs))
                    elif errs:
                        outcome.failed("Tile Animations", "; ".join(errs))
                    else:
                        outcome.saved("Tile Animations")
                except Exception as e:
                    outcome.failed("Tile Animations", str(e))
                    self.log_message(f"Error saving tile animation properties: {e}")

        # Clear the tilesets dirty dot if the tab is now clean — whether THIS
        # Save-All did the writing OR a prior per-tab Save already saved it (in
        # which case flush_to_disk is a no-op but the dot must still come off).
        # `saved_tilemap` / `saved_tile_anim` are True whenever ANY item was
        # written, so on a PARTIAL save (some written, some refused) they were
        # clearing the dot while work was still outstanding. Require that
        # neither recorded a failure or a partial.
        _tiles_clean = (
            outcome.state("Tilemap Editor") not in ("failed", "partial")
            and outcome.state("Tile Animations") not in ("failed", "partial"))
        try:
            _tm_now_clean = (
                hasattr(self, '_tilemap_editor')
                and hasattr(self._tilemap_editor, 'has_unsaved_changes')
                and not self._tilemap_editor.has_unsaved_changes())
        except Exception as e:
            # Deliberately records no outcome: the editor may already be down
            # as `saved`, and this is only the question "may the dot come off".
            # Unanswerable means the dot stays on, which is the safe direction.
            self.log_message(
                f"Could not re-check the tilemap editor; leaving the tilesets "
                f"marker as it is: {e}")
            _tm_now_clean = False
        if _tiles_clean and (saved_tilemap or saved_tile_anim or _tm_now_clean):
            self.set_page_dirty("tilesets", False)

        if outcome.may_clear_dirty("Label Manager"):
            self.set_page_dirty("labels", False)

        # Project plugin editors — held to the same rules as every editor
        # above (asked first, re-asked after saving, failures kept dirty).
        if getattr(self, "_plugin_host", None) is not None:
            try:
                self._plugin_host.save_all(outcome)
            except Exception as e:
                outcome.failed("Project plugins", str(e))
                self.log_message(f"Error saving project plugin editors: {e}")

        renamed_overworlds = False
        if ow_renames[0]:
            renamed_overworlds = self._apply_overworld_renames(
                ow_tab, ow_renames, outcome)

        # Clear the window-modified flag only when nothing FAILED. It used to
        # be cleared unconditionally, with the comment below as the reason —
        # which is right for "emitted modified() but already persisted", and
        # wrong after a genuine failure, because it removed the last sign that
        # work was still outstanding.
        #
        # (Original note, still true for the no-op case: the Sound Editor and
        # others can emit modified() for actions that are immediately persisted
        # — a .s file import, the piano roll Save button — leaving the unified
        # window dirty with nothing left to actually save.)
        if outcome.all_ok():
            self.setWindowModified(False)

        # ── One outcome report, never a barrage, never a false success ──────
        # Every per-editor log_message above is kept for troubleshooting; this
        # is the part the user actually sees. Before 2026-10-29 the status bar
        # said "All changes saved." whenever ANY editor saved, so a partial or
        # failed save was announced as a complete one.
        for line in outcome.log_lines():
            self.log_message(line)

        if outcome.should_warn():
            failed = outcome.failed_names()
            self.statusBar().showMessage(
                f"Save incomplete — {len(failed)} editor(s) did not save.",
                8000)
            self._report_save_outcome(outcome)
        elif outcome.saved_names():
            self.statusBar().showMessage("All changes saved.", 4000)
        else:
            self.statusBar().showMessage("Nothing to save.", 2000)

        if renamed_overworlds:
            self._reload_after_overworld_rename()

        # The answer a destructive caller needs. `all_ok()` is True for an
        # editor that had nothing to save, which is right here: there is
        # nothing left in memory to lose. An EMPTY outcome also reports True,
        # which happens only when no project is loaded — a loaded project
        # always records "PorySuite data" — and allowing the close then is
        # correct. Said out loud because "nothing was recorded" and
        # "everything succeeded" must never be confused by accident.
        return outcome.all_ok()

    def _apply_constant_renames(self, outcome) -> None:
        """Write the staged constant renames. Only runs when every editor so
        far saved: one that did not still holds the old name and would write
        it back later. Anything not applied stays staged."""
        name = "Constant rename"
        ps = self._porysuite_window
        applied = []
        if outcome.any_failed():
            outcome.failed(name, "waiting until everything else has saved")
        else:
            try:
                applied = ps.apply_deferred_renames()
                problems = list(getattr(ps, "_write_failures", []) or [])
                if problems:
                    outcome.failed(name, "; ".join(problems))
                else:
                    outcome.saved(name)
            except Exception as e:
                outcome.failed(name, str(e))
                self.log_message(f"Error applying the renames: {e}")
        if outcome.state(name) == "failed":
            ps.setWindowModified(True)
            self.setWindowModified(True)
        if applied:
            self._reload_after_constant_rename()

    def _reload_after_constant_rename(self) -> None:
        """Re-read what the other editors loaded under the old names. Nothing
        unsaved is lost: renames are only applied once these have saved."""
        steps = []
        if hasattr(self, "project_data"):
            pd = self.project_data
            # The rename reload made a new data manager.
            pd.attach_source_data(self._porysuite_window.source_data)
            # One signal refreshes EVENTide's lists for every kind.
            steps.append(("EVENTide's lists", pd.notify_trainers_changed))
        if self._eventide_window:
            eet = self._eventide_window.event_editor_tab
            steps.append(("The Event Editor",
                          lambda: eet.reload_current_map(force=True)))
        shops = getattr(self, "_shop_editor", None)
        if shops is not None and getattr(shops, "_project_root", ""):
            def _shops():
                if hasattr(self, "project_data"):
                    shops.set_item_names(self.project_data.get_items_list())
                shops.load()
            steps.append(("The Shop editor", _shops))
        for name, step in steps:
            try:
                step()
            except Exception as e:
                self.log_message(
                    f"{name} may still show the old names; press F5 to "
                    f"reload: {e}")

    def _apply_overworld_renames(self, ow_tab, staged: tuple, outcome) -> bool:
        """Write the staged overworld renames. Only runs when every editor
        saved: one that did not still holds the old name and would write it
        back later. Anything not applied stays staged."""
        name = "Overworld rename"
        if outcome.any_failed():
            outcome.failed(name, "waiting until everything else has saved")
        else:
            try:
                from core.overworld_rename import apply_plan, build_plan
                root = self.project_info.get("dir", "")
                plan = build_plan(root, staged[0], staged[1])
                if plan.problems:
                    outcome.failed(name, " ".join(plan.problems))
                else:
                    apply_plan(root, plan)
                    outcome.saved(name)
                    self.log_message(
                        f"Renamed {len(plan.overworlds)} overworld(s): "
                        f"{len(plan.edits)} file(s) updated, "
                        f"{len(plan.files)} renamed.")
                    return True
            except Exception as e:
                outcome.failed(name, str(e))
                self.log_message(f"Error renaming overworlds: {e}")
        ow_tab.restore_staged_renames(staged)
        self.set_page_dirty("overworld", True)
        self.setWindowModified(True)
        return False

    def _reload_after_overworld_rename(self) -> None:
        """Reload only what shows an overworld's name: the Overworld and Fame
        Checker tabs, EVENTide, and project plugins (which may).

        Not the full F5 refresh: that re-reads every song, creature, trainer
        and battle animation, about twenty seconds in which the window is
        frozen, and none of them can hold an overworld name. Nothing unsaved
        is lost: a rename is only applied when every editor has saved."""
        from core.sprite_palette_bus import CAT_OVERWORLD, get_bus
        from ui.overworld_graphics_tab import clear_overworld_cache
        root = self.project_info.get("dir", "")
        get_bus().forget_category(CAT_OVERWORLD)
        clear_overworld_cache()
        steps = [
            ("Overworld GFX", lambda:
                self._porysuite_window.overworld_graphics_tab.load(root)),
            ("Fame Checker", lambda:
                self._porysuite_window._sync_fame_checker_tab(root)),
        ]
        ev = self._eventide_window
        if ev and ev.project_info:
            steps.append(("EVENTide", lambda: ev.load_data(ev.project_info)))
        if getattr(self, "_plugin_host", None) is not None:
            steps.append(("Project plugins", self._plugin_host.reload))
        for name, step in steps:
            try:
                step()
            except Exception as e:
                self.log_message(
                    f"{name} still shows the old overworld names; press F5 "
                    f"to reload it: {e}")
        for section in ("overworld", "events", "maps", "regionmap"):
            self.set_page_dirty(section, False)

    def _report_save_outcome(self, outcome) -> None:
        """Show ONE dialog naming what saved and what did not.

        Only called when something actually failed — having nothing to save is
        not a failure and must not produce a warning.
        """
        if not outcome.should_warn():
            return
        try:
            QMessageBox.warning(
                self, "Some changes were NOT saved",
                outcome.summary_text() + "\n\n"
                "The log panel has the full details.")
        except Exception:
            import logging as _lg
            _lg.getLogger(__name__).exception(
                "could not show the save outcome dialog; outcome was: %s",
                outcome.summary_text())

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §7, §2, §16 first. Contracts it carries: C12, C26.
    # What: Make / Make Modern: CRLF heal, ROM lock check, spritesheet heal, sweep, song check,
    #   ledger seed, run make, verify songs.
    # Why: Song protections run before make; the old step 2 blanket-touch of .s files ate DAW edits
    #   (2026-11-12) and was replaced by the content check (2026-11-15).
    # Record: BUGS_ARCHIVE: 'FIXED — the build's own pre-build step was eating every DAW edit —
    #   2026-11-12'
    # Record: BUGS_ARCHIVE: 'FIXED (Priority-0 repairs) - The Make button chose which song file to
    #   build by timestamps / git tracking, the build cleanup deleted songs, and the MIDI import
    #   kept its choices only in the .s - 2026-11-15'
    # Record: BUGS.md: 'PorySuite: preserve-unknown audit CONCLUDED — remaining limitations
    #   classified; sound architecture frozen — 2026-12-04'
    def _on_make(self, extra_args: list):
        """Delegate make to PorySuite's existing _run_make method.

        Song protections run before delegating:

          1. **Song integrity sweep** — render a content-matching .mid for
             any song where the .s has tracks but the .mid is a placeholder
             (< 30 bytes), so the build never converts an empty stand-in.

          2. **Song sync check** (``_prepare_song_sync``, core/sound/song_sync.py)
             — decides by what each song's files PLAY which one holds its
             newest music, sets the file times make reads to match, and stops
             the build for songs with unique work on both sides. After make,
             ``_verify_song_sync`` checks the result.

        Step 1 runs first so the check sees the rendered .mid files.
        """
        if not self._porysuite_window:
            self.log_message("Cannot build — no project loaded.")
            return

        project_dir = self.project_info.get("dir", "")
        midi_dir = os.path.join(project_dir, "sound", "songs", "midi") if project_dir else ""

        # Step 0a: CRLF guard. The decomp toolchain is LF-only and mapjson is
        # silently broken by CRLF. Every tool writer passes newline='\n', but
        # this backstop normalizes any decomp text file that slipped through
        # (a missed writer, a hand edit, a bad merge) so the class of bug can
        # never reach the compiler.
        if project_dir:
            try:
                from core.crlf_guard import heal_project_crlf
                healed = heal_project_crlf(project_dir)
                if healed:
                    shown = ", ".join(healed[:8])
                    if len(healed) > 8:
                        shown += f", … (+{len(healed) - 8} more)"
                    self.log_message(
                        f"Pre-build CRLF guard: normalized {len(healed)} "
                        f"file(s) to LF ({shown})")
            except Exception as exc:
                self.log_message(f"Pre-build CRLF guard failed: {exc}")

        # Step 0: pre-flight .gba lock check.  If an emulator (mGBA, VBA-M,
        # etc.) still has the previously-built .gba open, the final objcopy
        # step will fail with a cryptic "Invalid argument" error.  Detect it
        # here and surface a plain-English message before kicking off Make.
        if project_dir:
            for gba_name in ("pokefirered_modern.gba", "pokefirered.gba"):
                gba_path = os.path.join(project_dir, gba_name)
                if not os.path.isfile(gba_path):
                    continue
                try:
                    # Try to open for read+write without truncating.  If
                    # another process holds an exclusive write lock (as
                    # emulators typically do on Windows), this raises
                    # PermissionError / OSError immediately.
                    with open(gba_path, "r+b"):
                        pass
                except (PermissionError, OSError) as exc:
                    QMessageBox.warning(
                        self, "Build blocked — ROM file is locked",
                        f"The file <b>{gba_name}</b> appears to be open in "
                        f"another program (likely the emulator from a "
                        f"previous Play session).<br><br>"
                        f"Close the emulator window and press Make again."
                        f"<br><br><span style='color:#888'>"
                        f"({type(exc).__name__}: {exc})</span>")
                    self.log_message(
                        f"Build aborted: {gba_name} is locked by another "
                        f"process. Close the emulator and retry.")
                    return

        # Step 0b: overworld sprite metatile-rule self-heal.  Without
        # this, any sprite added through "Add New Sprite" (or by hand)
        # that lacks an explicit -mwidth/-mheight rule in
        # spritesheet_rules.mk will be built by the generic
        # `%.4bpp: %.png` rule and emit a row-major .4bpp — which the
        # engine's `overworld_frame` macro then misreads as two adjacent
        # frames stitched together.  In-game symptom: a small sprite
        # shows two heads stacked vertically per direction.
        if project_dir and os.path.isfile(
            os.path.join(project_dir, "spritesheet_rules.mk")
        ):
            try:
                from core.overworld_sprite_creator import (
                    ensure_all_overworld_spritesheet_rules,
                )
                rules_added, invalidated, ow_errors = (
                    ensure_all_overworld_spritesheet_rules(project_dir)
                )
                if rules_added:
                    self.log_message(
                        f"Pre-build self-heal: added "
                        f"{len(rules_added)} missing spritesheet rule(s): "
                        + ", ".join(rules_added[:8])
                        + (" ..." if len(rules_added) > 8 else "")
                    )
                if invalidated:
                    self.log_message(
                        f"Pre-build self-heal: deleted "
                        f"{len(invalidated)} stale .4bpp file(s) — will "
                        f"rebuild with correct tile order"
                    )
                for err in ow_errors:
                    self.log_message(f"Pre-build self-heal warning: {err}")
            except Exception as exc:
                self.log_message(
                    f"Pre-build overworld self-heal failed: {exc}"
                )

        # Step 1: integrity sweep — regenerate placeholder .mids from .s
        # content so a stale placeholder can't drive mid2agb to wipe the
        # user's hand-composed work.
        sync = None
        swept: list = []
        if project_dir and os.path.isdir(midi_dir):
            try:
                from core.sound.song_integrity import run_sweep
                report = run_sweep(project_dir)
                swept = list(report.regenerated)
                if report.regenerated:
                    self.log_message(
                        f"Pre-build integrity sweep: regenerated "
                        f"{len(report.regenerated)} placeholder .mid file(s) "
                        f"from .s content")
                if report.errors:
                    for label, err in report.errors:
                        self.log_message(
                            f"Pre-build sweep warning: {label} — {err}")
            except Exception as exc:
                self.log_message(f"Pre-build integrity sweep failed: {exc}")

            # Step 2: decide, by what each song's files PLAY, which one holds its
            # newest music (core/sound/song_sync.py), then make the build follow
            # that decision. Never decided from file times, git tracking or a
            # missing record. Songs with unique work on both sides stop the build
            # until the user chooses.
            sync = self._prepare_song_sync(project_dir, swept)
            if sync is False:
                return
            try:
                from core.sound.midi_ownership import seed_ledger
                seed_ledger(project_dir)
            except Exception:
                pass

        dlg = self._porysuite_window._run_make(extra_args)
        if dlg is not None and sync:
            dlg._proc.finished.connect(
                lambda *_a, d=dlg, r=sync, root=project_dir: self._verify_song_sync(d, root, r))

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §7 first. Contracts it carries: C28, C29, C30, C31.
    # What: Runs classify_project, stops on CONFLICT/UNKNOWN with Cancel as default, applies the
    #   plan.
    # Why: Recorded DO-NOT: CONFLICT / UNKNOWN never resolved without the user's explicit choice;
    #   Cancel is the default and changes nothing.
    # Record: BUGS_ARCHIVE: 'FIXED (Priority-0 repairs) - The Make button chose which song file to
    #   build by timestamps / git tracking, the build cleanup deleted songs, and the MIDI import
    #   kept its choices only in the .s - 2026-11-15'
    # Record: BUGS.md: 'FINDINGS ([project name] integration check, disposable copy) + song
    #   protection status line - 2026-11-16'
    def _prepare_song_sync(self, project_dir: str, swept):
        """The Make button's song check. Returns the ApplyReport to verify
        after the build, None when nothing needs verifying, or False when the
        build must not run (the user cancelled, or the check could not run and
        the user chose not to build unchecked)."""
        from PyQt6.QtWidgets import QProgressDialog, QApplication
        from core.sound import song_sync
        prog = QProgressDialog("Checking songs…", "", 0, 0, self)
        prog.setWindowTitle("Make")
        prog.setCancelButton(None)
        prog.setMinimumDuration(600)
        prog.setWindowModality(Qt.WindowModality.WindowModal)

        def tick(done, total):
            prog.setMaximum(total)
            prog.setValue(done)
            QApplication.processEvents()

        try:
            plan = song_sync.classify_project(project_dir, rendered_from_s=swept, progress=tick)
        except Exception as exc:
            prog.close()
            self.log_message(f"Pre-build song check failed: {exc}")
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Song check failed")
            box.setText("PorySuite could not check which of each song's files holds its newest "
                        "music, so it cannot protect songs from being rebuilt or ignored by this "
                        "build.\n\nNothing has been changed.")
            box.setDetailedText(str(exc))
            cancel = box.addButton("Cancel build", QMessageBox.ButtonRole.RejectRole)
            go = box.addButton("Build without the check", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel)
            box.exec()
            return None if box.clickedButton() is go else False
        prog.close()
        self.log_message(f"Pre-build song check: {plan.summary()}")
        if plan.protected:
            self.log_message("  Song build protection is installed: terminal builds, make clean "
                             "and pulls are guarded by the project's own build too.")
        else:
            own = plan.of(song_sync.S_AHEAD, song_sync.S_AUTHORED)
            if own:
                self.log_message(
                    f"  {len(own)} song(s) hold work that only their .s has. This build keeps it, "
                    f"but a terminal make after a pull, or make clean, would erase it in this "
                    f"project (Tools → Song Build Protection guards terminal builds too): "
                    + ", ".join(sorted(s.label for s in own)[:8]) + (" …" if len(own) > 8 else ""))
        if plan.note:
            self.log_message(f"  Note: {plan.note}. This build follows make's own rules for the "
                             f"other songs; build again afterwards to check them.")

        keep = []
        blocking = plan.blocking
        if blocking:
            names = {song_sync.CONFLICT: "changed in both files",
                     song_sync.UNKNOWN: "cannot tell which file is newer"}
            lines = [f"• {s.label} ({names[s.state]}): {s.reason}" for s in blocking]
            for line in lines:
                self.log_message("  " + line)
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Songs need your decision before building")
            shown = "\n".join(lines[:8]) + (f"\n… and {len(lines) - 8} more" if len(lines) > 8 else "")
            box.setText(
                f"{len(blocking)} song(s) have changes in both their MIDI file (.mid) and their "
                f"assembled music file (.s), or PorySuite cannot tell which of the two is newer. "
                f"PorySuite cannot safely decide which changes you want to keep, so it has changed "
                f"nothing.\n\n{shown}")
            box.setInformativeText(
                "Your choices:\n"
                "• Cancel build (recommended): nothing changes. You can look at the songs first.\n"
                "• Keep the MIDI version: cancel, then in the Sound Editor select the song and use "
                "Refresh from MIDI. The .s changes are replaced (a backup is kept).\n"
                "• Keep the .s version: choose “Keep the .s versions and build”. The MIDI changes "
                "are not used in this build"
                + (" or later ones, until the MIDI changes again" if plan.protected else "")
                + ". The .mid files are not changed, and each .s is backed up first.")
            box.setDetailedText("\n".join(lines))
            cancel = box.addButton("Cancel build", QMessageBox.ButtonRole.RejectRole)
            keep_btn = box.addButton("Keep the .s versions and build", QMessageBox.ButtonRole.AcceptRole)
            box.setDefaultButton(cancel)
            box.exec()
            if box.clickedButton() is not keep_btn:
                self.log_message("Build cancelled: songs need a decision (listed above). "
                                 "Nothing was changed.")
                return False
            keep = [s.label for s in blocking]
            self.log_message(f"Keeping the .s of {len(keep)} song(s) for this build, by choice.")

        rep = song_sync.apply_plan(plan, keep=keep)
        song_sync.expected_rebuilds(plan, rep)
        if rep.rebuild:
            self.log_message(f"Pre-build: {len(rep.rebuild)} song(s) will be rebuilt from their "
                             f"newer .mid: {', '.join(rep.rebuild[:8])}"
                             + (" …" if len(rep.rebuild) > 8 else ""))
        if rep.kept:
            self.log_message(f"Pre-build: kept the .s of {len(rep.kept)} song(s) that hold work "
                             f"their .mid does not (backed up to {rep.backup_dir}): "
                             + ", ".join(sorted(rep.kept)[:8]) + (" …" if len(rep.kept) > 8 else ""))
        for label, err in rep.errors:
            self.log_message(f"Pre-build song check warning: {label} — {err}")
        return rep if (rep.kept or rep.expected) else None

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §7 first. Contracts it carries: C32.
    # What: After make, reports kept songs that changed and rebuilds that did not happen.
    # Why: 'A ROM that links is not proof the music survived' (2026-11-15).
    # Record: BUGS_ARCHIVE: 'FIXED (Priority-0 repairs) - The Make button chose which song file to
    #   build by timestamps / git tracking, the build cleanup deleted songs, and the MIDI import
    #   kept its choices only in the .s - 2026-11-15'
    def _verify_song_sync(self, dlg, project_dir: str, rep) -> None:
        """After make: check the songs the pre-build check protected or sent to
        the build. A successful ROM build is not proof the music survived."""
        from core.sound.song_sync import verify_after_build
        try:
            problems = verify_after_build(project_dir, rep)
        except Exception as exc:
            problems = [f"the after-build song check failed: {exc}"]
        if problems:
            msg = "\n".join(["", "=== Song check after the build: PROBLEMS ==="]
                            + [f"  {p}" for p in problems]) + "\n"
            try:
                dlg._append_colored(msg, "#f44747")
            except RuntimeError:
                pass
            for p in problems:
                self.log_message(f"After-build song check: {p}")
        else:
            n = len(rep.kept) + len(rep.expected)
            try:
                dlg._append_colored(f"\n=== Song check after the build: all {n} checked song(s) "
                                    f"are as intended ===\n", "#4ec9b0")
            except RuntimeError:
                pass
            self.log_message(f"After-build song check: all {n} checked song(s) are as intended.")

    def _species_json(self, method: str):
        """Run one of the Pokemon editor's species data tools."""
        ps = getattr(self, "_porysuite_window", None)
        if not self.project_info or ps is None or \
                getattr(ps, "source_data", None) is None:
            QMessageBox.information(self, "Species Data",
                                    "The project's species data isn't "
                                    "loaded yet.")
            return
        getattr(ps, method)()

    def _on_export_fulldex(self):
        """Export one big PNG of every species — front, back, icon, types.

        Everything drawn comes from the open project: the species order and
        names from its data, the sprites through the shared palette pipeline
        (so unsaved Graphics-tab palette edits show up), and the type badges
        from the sheet and palette the project's own engine code uses.
        """
        if not self.project_info:
            QMessageBox.information(self, "Export Full Dex Sheet",
                                    "No project is open.")
            return
        root = self.project_info.get("dir", "")
        ps = getattr(self, "_porysuite_window", None)
        source_data = getattr(ps, "source_data", None) if ps else None
        if not root or source_data is None:
            QMessageBox.information(
                self, "Export Full Dex Sheet",
                "The project's species data isn't loaded yet.")
            return

        gcache = None
        try:
            if ps is not None and hasattr(ps, "_graphics_cache"):
                gcache = ps._graphics_cache()
        except Exception:
            gcache = None

        from PyQt6.QtWidgets import (QProgressDialog, QApplication,
                                     QInputDialog, QSpinBox)
        from core.fulldex_sheet import (export_fulldex, DEFAULT_FILENAME,
                                        DEFAULT_COLUMNS, MIN_COLUMNS,
                                        MAX_COLUMNS)

        # How wide should the sheet be? Asked every time rather than
        # remembered — the right width depends on how many species the
        # project has and what the sheet is being used for.
        ask = QInputDialog(self)
        ask.setWindowTitle("Export Full Dex Sheet")
        ask.setLabelText(
            "How many species per row?\n\n"
            "Fewer columns give a narrower, taller sheet; more give a "
            "wider, shorter one.\n\n"
            f"Allowed: {MIN_COLUMNS}–{MAX_COLUMNS}.")
        ask.setInputMode(QInputDialog.InputMode.IntInput)
        ask.setIntRange(MIN_COLUMNS, MAX_COLUMNS)
        ask.setIntValue(DEFAULT_COLUMNS)
        spin = ask.findChild(QSpinBox)
        if spin is not None:
            spin.wheelEvent = lambda e: e.ignore()   # RDP scroll safety
        if not ask.exec():
            return
        columns = max(MIN_COLUMNS, min(MAX_COLUMNS, ask.intValue()))

        prog = QProgressDialog("Collecting species…", None, 0, 1, self)
        prog.setWindowTitle("Exporting Full Dex Sheet")
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(0)
        prog.setValue(0)

        def cb(i, total, msg):
            prog.setMaximum(max(1, total))
            prog.setValue(min(i, total))
            prog.setLabelText(msg)
            QApplication.processEvents()

        try:
            res = export_fulldex(root, source_data, gcache,
                                 columns=columns, progress=cb)
        except Exception as e:
            prog.close()
            import logging
            logging.getLogger(__name__).exception(
                "full dex sheet export failed")
            QMessageBox.critical(self, "Export Full Dex Sheet",
                                 f"The export failed:\n\n{e}")
            return
        prog.setValue(prog.maximum())
        prog.close()

        if not res.get("path"):
            QMessageBox.critical(
                self, "Export Full Dex Sheet",
                "Nothing was written.\n\n" + "\n".join(res.get("warnings", [])))
            return

        msg = (f"Wrote {DEFAULT_FILENAME} to the project folder.\n\n"
               f"{res['count']} species in {res['columns']} columns "
               f"× {res['rows']} rows\n"
               f"{res['width']} × {res['height']} pixels\n\n"
               f"{res['path']}")
        if res.get("warnings"):
            msg += "\n\nNotes:\n• " + "\n• ".join(res["warnings"])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Export Full Dex Sheet")
        box.setText(msg)
        open_btn = box.addButton("Open Folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_btn:
            try:
                from ui.open_folder_util import open_folder
                open_folder(root)
            except Exception:
                pass

    def _on_repair_map_scripts(self):
        """Find and offer to repair damage left by older EVENTide saves.

        Opened from Tools → Repair…, which lists it alongside the other
        repairs; this is its own confirm-and-report flow and is unchanged by
        that. Read-only until the user presses Repair. Everything it would change is
        listed first, grouped and counted, and the one class of damage that
        cannot be told apart from the user's own edits is listed separately as
        review-only. See `core/eventide_repair.py` for how each detector was
        calibrated against a clean copy of the game.
        """
        if not self.project_info:
            QMessageBox.information(self, "Repair Map Script Damage",
                                    "No project is open.")
            return
        root = self.project_info.get("dir", "")
        if not root:
            QMessageBox.information(self, "Repair Map Script Damage",
                                    "No project folder is set.")
            return

        from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QCheckBox,
                                     QPlainTextEdit, QDialogButtonBox)
        from core.eventide_repair import (
            scan, repair, summarize, damaged_maps, title_for,
            KIND_INDENT, REPAIRABLE)

        try:
            findings = scan(root)
        except Exception as exc:
            QMessageBox.critical(self, "Repair Map Script Damage",
                                 f"Could not read the map scripts:\n{exc}")
            return

        if not findings:
            QMessageBox.information(
                self, "Repair Map Script Damage",
                "Nothing to repair — none of the project's map scripts show "
                "the damage older EVENTide builds left behind.")
            return

        counts = summarize(findings)
        maps = damaged_maps(findings)

        report = [
            f"{len(maps)} map(s) were saved by an older EVENTide build and "
            f"still carry its damage.", ""]
        for kind in REPAIRABLE:
            if counts.get(kind):
                report.append(f"  {counts[kind]:>5}  {title_for(kind)}")
        report += ["", "Where:", ""]
        for name in maps:
            lines = sorted(f.line for f in findings
                           if f.map_name == name and f.kind != KIND_INDENT)
            report.append(f"  {name} — line(s) {', '.join(map(str, lines))}")
        report += ["", "Detail:", ""]
        for f in findings:
            if f.kind != KIND_INDENT:
                report.append(f"  {f.map_name}:{f.line}  {f.detail}")

        dlg = QDialog(self)
        dlg.setWindowTitle("Repair Map Script Damage")
        dlg.resize(820, 560)
        v = QVBoxLayout(dlg)

        head = QLabel(
            "<b>Back up or commit your game project before repairing.</b><br>"
            "This edits your map scripts. Nothing is written until you press "
            "Repair, and the repair can be run again safely.")
        head.setWordWrap(True)
        v.addWidget(head)

        box = QPlainTextEdit()
        box.setPlainText("\n".join(report))
        box.setReadOnly(True)
        from PyQt6.QtGui import QFont
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(9)
        box.setFont(mono)
        v.addWidget(box, 1)

        # Indentation is a big, purely cosmetic change — let the user decide.
        n_indent = counts.get(KIND_INDENT, 0)
        chk_indent = QCheckBox(
            f"Also restore the lost tab indentation ({n_indent} line(s) across "
            f"the same {len(maps)} map(s))")
        chk_indent.setChecked(True)
        chk_indent.setToolTip(
            "Purely cosmetic — the game builds and plays the same either way.\n"
            "Worth doing: it is what makes these files readable in git again.\n"
            "Only the maps listed above are touched; maps that were simply\n"
            "written unindented upstream are left alone.")
        v.addWidget(chk_indent)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel)
        do_btn = buttons.addButton("Repair",
                                   QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(dlg.reject)
        do_btn.clicked.connect(dlg.accept)
        v.addWidget(buttons)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            self.log_message("Repair Map Script Damage: cancelled, "
                             "nothing was written.")
            return

        # Convenience, NOT the safety mechanism. EVENTide's own save path now
        # fingerprints every file it reads and refuses to write over one that
        # changed underneath it (see EventEditorTab._changed_on_disk), so a
        # repair can no longer be silently undone even if this check is
        # skipped. Asking here just keeps the user out of a confusing state —
        # repair, then hit a "changed outside the editor" prompt they did not
        # expect — rather than being what prevents the data loss.
        ev_tab = getattr(self._eventide_window, "event_editor_tab", None)
        open_map = getattr(ev_tab, "_current_map", "") if ev_tab else ""
        if (open_map and open_map in maps
                and self._eventide_window
                and self._eventide_window.isWindowModified()):
            QMessageBox.warning(
                self, "Repair Map Script Damage",
                f"EVENTide has unsaved changes to '{open_map}', which is one "
                f"of the maps that needs repairing.\n\n"
                f"Save or discard those changes in EVENTide first, then run "
                f"the repair again — otherwise saving in EVENTide afterwards "
                f"would write its older copy back over the repair.\n\n"
                f"Nothing has been changed.")
            self.log_message(
                "Repair Map Script Damage: stopped — EVENTide has unsaved "
                f"edits to {open_map}. Nothing was written.")
            return

        kinds = set(REPAIRABLE)
        if not chk_indent.isChecked():
            kinds.discard(KIND_INDENT)

        try:
            result = repair(root, kinds=kinds, findings=findings)
        except Exception as exc:
            QMessageBox.critical(self, "Repair Map Script Damage",
                                 f"The repair failed:\n{exc}")
            return

        done = summarize(result.repaired)
        lines = [f"Repaired {len(result.files_written)} file(s)."]
        for kind in REPAIRABLE:
            if done.get(kind):
                lines.append(f"  {done[kind]} × {title_for(kind)}")
        if result.errors:
            lines += ["", "Problems:"] + [f"  {e}" for e in result.errors]

        # Pull the repaired file back into EVENTide if it is showing one of
        # the maps we just rewrote, so its view matches disk. The guarded
        # reload prompts if there are unsaved edits rather than discarding.
        if ev_tab and open_map and open_map in maps:
            try:
                ev_tab.reload_current_map()
                lines.append("")
                lines.append(f"EVENTide reloaded '{open_map}' from disk.")
            except Exception as exc:
                lines.append("")
                lines.append(f"Could not reload '{open_map}' in EVENTide "
                             f"({exc}) — press F5 before saving there.")

        lines += ["", "Rebuild the game to pick up the changes."]
        self.log_message("Repair Map Script Damage: " + lines[0])
        QMessageBox.information(self, "Repair Map Script Damage",
                                "\n".join(lines))

    def _on_engine_patches(self):
        """Tools → Engine Patches: every patch PorySuite applies, one window.

        Replaced the per-patch "Install X…" menu items (sprite swap, expand
        ROM, song build protection, de-unown). The window reads its list from
        `core.engine_patches` and explains each change; opening it writes
        nothing.
        """
        if not self.project_info:
            QMessageBox.information(self, "Engine Patches",
                                    "No project is open.")
            return
        root = self.project_info.get("dir", "")
        if not root:
            QMessageBox.information(self, "Engine Patches",
                                    "No project folder is set.")
            return
        from ui.dialogs.engine_patches_dialog import EnginePatchesDialog
        dlg = EnginePatchesDialog(root, parent=self, log=self.log_message,
                                  on_project_changed=self._refresh_project)
        dlg.exec()


    def _open_heal_locations(self):
        """Tools → Heal Locations: edit respawn points + coordinates."""
        if not self.project_info:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return
        project_dir = self.project_info.get("dir", "")
        try:
            from eventide.ui.heal_locations_dialog import HealLocationsDialog
            HealLocationsDialog(project_dir, parent=self).exec()
        except Exception as e:
            QMessageBox.critical(self, "Heal Locations", str(e))

    def _open_repair_dialog(self):
        """Tools → Repair…: the one window for every repair.

        Each repair keeps its own confirm-and-report flow — those are where the
        user sees what would be written and agrees to it — and this just lists
        them, says what each one found, and hands over when a button is
        pressed. Adding a repair means adding a `RepairSpec` in `core.repairs`
        and one entry in the map below.
        """
        if not self.project_info:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return
        root = self.project_info.get("dir", "")
        if not root:
            QMessageBox.warning(self, "Repair",
                                "This project has no folder set.")
            return
        try:
            from core.repairs import KEY_DIALOGUE, KEY_MAP_SCRIPTS
            from ui.dialogs.repair_dialog import RepairDialog
            RepairDialog(root, {
                KEY_MAP_SCRIPTS: self._on_repair_map_scripts,
                KEY_DIALOGUE: self._on_repair_dialogue,
            }, parent=self).exec()
        except Exception as e:
            QMessageBox.critical(self, "Repair", str(e))

    def _on_repair_dialogue(self):
        """The dialogue repair's own flow, opened from Tools → Repair….

        The message box shows two lines. Dialogue whose third line is reached
        with a plain line break instead of a scroll is drawn below the box and
        never seen. The writer no longer produces that, but bytes already on
        disk stay broken until something rewrites them, and finding them by
        hand means opening every map. This does it in one pass, writes only the
        offending text blocks, and asks first.
        """
        if not self.project_info:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return
        project_dir = self.project_info.get("dir", "")
        from core.repairs import plural
        try:
            from eventide.backend.dialogue_repair import scan, repair
            findings = scan(project_dir)
        except Exception as e:
            QMessageBox.critical(self, "Repair Dialogue",
                                 f"Could not scan the project's maps:\n{e}")
            return

        if not findings:
            QMessageBox.information(
                self, "Repair Dialogue",
                "No dialogue problems found.\n\n"
                "Every text box in this project's maps fits what the game can "
                "display.")
            return

        shown = findings[:25]
        listing = "\n".join(f"  • {f.map_name} — {f.label}" for f in shown)
        if len(findings) > len(shown):
            listing += f"\n  … and {len(findings) - len(shown)} more"
        reply = QMessageBox.question(
            self, "Repair Overflowing Dialogue?",
            f"Found {plural(len(findings), 'text box', 'text boxes')} with a line the game cannot "
            "show.\nThe box opens, but that line is drawn below the bottom "
            "edge.\n\n"
            f"{listing}\n\n"
            "Fixing changes only the line breaks in these text blocks — not a "
            "word\nof the dialogue itself, and nothing else in the files.\n\n"
            "Close or save the Event Editor first if you have unsaved map "
            "edits.\nRebuild the game afterwards to see the change.\n\n"
            "Repair them now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return

        done, failed = repair(findings)
        for lab in done:
            self.log_message(f"[Dialogue] repaired {lab}")
        for lab in failed:
            self.log_message(f"[Dialogue] COULD NOT repair {lab}")

        fixed = plural(len(done), 'text box', 'text boxes')
        msg = (f"Repaired {fixed}.\n\n"
               "Rebuild the game to see the change in-game.")
        if failed:
            msg = (f"Repaired {fixed}.\n\n"
                   f"{plural(len(failed), 'one', 'of them')} could not be "
                   "written and were left exactly as they were:\n"
                   + "\n".join(f"  • {lab}" for lab in failed[:15])
                   + "\n\nNothing was lost — those files are unchanged.")
            QMessageBox.warning(self, "Repair Dialogue", msg)
        else:
            QMessageBox.information(self, "Repair Dialogue", msg)

    def _open_var_flag_manager(self):
        """Tools → Variables & Flags: switch to the manager page."""
        self._open_label_manager_page(None, False)

    def _open_label_manager_page(self, kind=None, new=False):
        """Switch to the Variables & Flags (Label Manager) page. If *new* is set,
        open its New dialog for *kind* ('var'/'flag')."""
        if not self.project_info:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return
        if "labels" not in self._page_indices:
            return
        self._switch_page("labels")
        lm = getattr(self, "_label_manager", None)
        if lm and new and kind:
            try:
                lm.focus_new(kind)
            except Exception:
                pass

    def _open_event_editor_page(self, const_name: str = ""):
        """Label Manager → EVENTide: switch to the Event Editor page."""
        # The EVENTide page is registered under the eventide icon name.
        for pname in ("eventide", "events", "event_editor"):
            if pname in self._page_indices:
                self._switch_page(pname)
                break

    def _on_constants_changed(self):
        """A var/flag was created or renamed in code — refresh EVENTide."""
        try:
            self._update_event_editor_display_names()
        except Exception:
            pass
        ev = getattr(self, '_eventide_window', None)
        tab = getattr(ev, 'event_editor_tab', None) if ev else None
        if tab and hasattr(tab, '_refresh_var_flag_pickers'):
            try:
                tab._refresh_var_flag_pickers()
            except Exception:
                pass


    def _on_cleanup_sound(self):
        """Open the Sound Cleanup dialog to find and delete orphaned audio data."""
        if not self.project_info:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return
        sample_data = None
        if hasattr(self, '_sound_editor') and self._sound_editor:
            sample_data = getattr(self._sound_editor, '_sample_data', None)
        project_dir = self.project_info.get('dir', '')
        from ui.dialogs.sound_cleanup_dialog import SoundCleanupDialog
        dlg = SoundCleanupDialog(project_dir, sample_data, parent=self)
        dlg.exec()

    def _on_play(self):
        """Launch the compiled .gba file using the configured emulator or Windows default."""
        if not self.project_info:
            QMessageBox.information(self, "Play", "No project is open.")
            return

        project_dir = self.project_info.get("dir", "")

        # Read settings for which .gba and which emulator
        settings = QSettings(get_settings_path(), QSettings.Format.IniFormat)
        gba_name = settings.value("build/gba_file", "pokefirered_modern.gba", type=str)
        emulator = settings.value("build/emulator_path", "", type=str)

        gba_path = os.path.join(project_dir, gba_name)
        if not os.path.isfile(gba_path):
            # Try the other one as fallback
            fallback = ("pokefirered.gba" if "modern" in gba_name
                        else "pokefirered_modern.gba")
            gba_path = os.path.join(project_dir, fallback)
        if not os.path.isfile(gba_path):
            QMessageBox.warning(
                self, "Play",
                "No .gba file found. Build the ROM first using Make or Make Modern.")
            return

        try:
            if emulator and os.path.isfile(emulator):
                import subprocess
                subprocess.Popen([emulator, gba_path])
            else:
                # No emulator configured — hand the ROM to the OS default app.
                # os.startfile is Windows-only, so branch for Linux/macOS.
                import subprocess as _sp, sys as _sys
                if _sys.platform == "win32":
                    os.startfile(gba_path)  # type: ignore[attr-defined]
                elif _sys.platform == "darwin":
                    _sp.Popen(["open", gba_path])
                else:
                    _sp.Popen(["xdg-open", gba_path])
            self.log_message(f"Launched: {gba_path}")
        except Exception as e:
            QMessageBox.warning(self, "Play", f"Could not launch ROM:\n{e}")

    def _switch_to_page(self, name: str):
        """Switch to a page and update the toolbar button state."""
        self._switch_page(name)
        btn = self._page_buttons.get(name)
        if btn:
            btn.setChecked(True)

    def _on_stack_page_changed(self, new_index: int):
        """Handle page switches — flush previous PorySuite page data, lazy-load new page."""
        # Find which page name we're going to
        new_name = None
        for name, idx in self._page_indices.items():
            if idx == new_index:
                new_name = name
                break

        # Flush data from the page we're leaving (PorySuite pages).
        # Suppress dirty tracking — flushing preserves existing data, it's
        # not a new edit.
        old_name = self._current_page_name
        self._suppress_dirty = True
        try:
            self._flush_porysuite_page(old_name)
        finally:
            self._suppress_dirty = False

        self._current_page_name = new_name

        # When entering an EVENTide page from a PorySuite page, refresh the
        # ConstantsManager cache so item/flag/var/trainer rename edits that
        # hit disk are reflected in EVENTide dropdowns. Cheap: re-reads a
        # handful of header files. No-op if already current.
        _PS_PAGES = {"pokemon", "pokedex", "moves", "items", "starters",
                     "trainers", "ui", "config", "credits", "sound"}
        _EV_PAGES = {"events", "maps", "regionmap"}
        if new_name in _EV_PAGES and old_name in _PS_PAGES:
            try:
                from eventide.backend.constants_manager import ConstantsManager
                ConstantsManager.refresh()
            except Exception:
                pass

        if new_name:
            self._suppress_dirty = True
            try:
                self._trigger_lazy_load(new_name)
            finally:
                self._suppress_dirty = False

    def _flush_porysuite_page(self, page_name: str):
        """Save in-memory data from a PorySuite page before leaving it."""
        ps = self._porysuite_window
        if not ps or not ps.source_data:
            return
        try:
            if page_name == "pokemon":
                # Save current species data
                if ps.previous_selected_species is not None:
                    if ps._is_learnset_tab(
                            ps.ui.tab_pokemon_data.currentIndex()):
                        ps.save_species_learnset_table()
                    ps.save_species_data(
                        ps.previous_selected_species,
                        form=ps.previous_selected_form,
                    )
            elif page_name == "pokedex":
                ps._flush_pokedex_panel()
            elif page_name == "items":
                ps.save_items_table()
            elif page_name == "moves":
                ps.save_moves_defs_table()
            elif page_name == "trainers":
                ps._save_trainers_editor()
            elif page_name == "starters":
                # Delegate to the single flush method so both save paths
                # stay in sync — field additions only need to be in one place.
                if hasattr(ps, "_flush_starter_widgets"):
                    ps._flush_starter_widgets()
        except Exception as e:
            self.log_message(f"Warning: could not flush {page_name} data: {e}")

    def _trigger_lazy_load(self, page_name: str):
        """Trigger lazy data loading that PorySuite normally does on tab change."""
        ps = self._porysuite_window
        if not ps or not ps.source_data:
            return
        if page_name == "items":
            ps.load_items_table()
        elif page_name == "trainers":
            ps._load_trainers_editor()
        elif page_name == "moves":
            ps.load_moves_defs_table()
        elif page_name == "diagnostics":
            project_dir = (self.project_info or {}).get("dir", "")
            if project_dir and hasattr(self, '_diagnostics_tab'):
                self._diagnostics_tab.set_project(project_dir)
        elif page_name == "tilesets":
            project_dir = (self.project_info or {}).get("dir", "")
            if project_dir and hasattr(self, '_tilemap_editor'):
                self._tilemap_editor.set_project(project_dir)
        elif page_name == "shops":
            project_dir = (self.project_info or {}).get("dir", "")
            if project_dir and hasattr(self, '_shop_editor'):
                # Scan once on first open. Re-opening the tab must NOT discard
                # unsaved edits — that's what Refresh (F5) is for. set_project
                # calls load() which resets dirty state, so only do it when the
                # editor isn't already pointed at this project.
                if getattr(self._shop_editor, '_project_root', '') != project_dir:
                    # Pass the app's friendly item names so the shop stock shows
                    # "Poké Ball", not "ITEM_POKE_BALL" (same source every editor
                    # uses). Optional — the tab prettifies constants without it.
                    item_names = (self.project_data.get_items_list()
                                  if hasattr(self, 'project_data') else None)
                    self._shop_editor.set_project(
                        project_dir, item_names=item_names)
        elif page_name == "maptransfer":
            project_dir = (self.project_info or {}).get("dir", "")
            if project_dir and hasattr(self, '_map_transfer'):
                # Rescan only when first pointed at this project — reopening the
                # tab must not clobber a half-configured import. F5 forces a
                # full reload via load().
                if getattr(self._map_transfer, '_root', '') != project_dir:
                    self._map_transfer.set_project(project_dir)

    # ── Phase 3: Cross-editor navigation handlers ─────────────────────────

    def _on_jump_to_event_editor(self, trainer_const: str):
        """Jump to EVENTide for a trainer ('Set up battle script' button).

        If the trainer is already wired to a map — an NPC there runs a
        trainerbattle for it — that map is opened in EVENTide and the NPC is
        selected.  If the trainer isn't on any map yet, EVENTide simply opens
        so the user can place it.

        The earlier version only switched to the EVENTide page and never
        loaded anything, so the button "did nothing".
        """
        import re
        self._switch_to_page('events')
        ev = self._eventide_window
        eet = getattr(ev, 'event_editor_tab', None) if ev else None
        if eet is None:
            return

        # Find the map whose scripts.inc wires this exact trainer constant.
        root = getattr(eet, '_root_dir', None)
        map_name = ''
        if root:
            maps_dir = os.path.join(str(root), 'data', 'maps')
            const_re = re.compile(r'\b' + re.escape(trainer_const) + r'\b')
            if os.path.isdir(maps_dir):
                for name in sorted(os.listdir(maps_dir)):
                    sp = os.path.join(maps_dir, name, 'scripts.inc')
                    if not os.path.isfile(sp):
                        continue
                    try:
                        with open(sp, encoding='utf-8',
                                  errors='replace') as f:
                            content = f.read()
                    except OSError:
                        continue
                    if const_re.search(content):
                        map_name = name
                        break

        if map_name:
            # open_map_and_select loads the map, then walks every NPC's
            # command tree for a trainerbattle referencing this constant and
            # selects that NPC.
            eet.open_map_and_select(map_name, trainer_const=trainer_const)
            self.log_message(
                f'Opened {map_name} in EVENTide and selected the NPC that '
                f'battles {trainer_const}.')
            self.statusBar().showMessage(
                f'{trainer_const}: NPC selected in {map_name}.', 8000)
        else:
            self.log_message(
                f'Switched to EVENTide. {trainer_const} is not wired to a map '
                f'yet — place it on an NPC and add a trainerbattle command.')
            self.statusBar().showMessage(
                f'{trainer_const} is not on a map yet — add a trainerbattle '
                f'command to an NPC.', 8000)

    def _on_add_trainer_battle(self, trainer_const: str, map_name: str,
                               person: int, texts: dict):
        """Trainer editor "Add battle dialogue…": EVENTide gives the chosen
        person its Trainer template for this trainer (in memory; written by
        Save), and the Trainer editor is told how it went. The user stays on
        the Trainer editor."""
        editor = self.sender()
        ev = self._eventide_window
        eet = getattr(ev, 'event_editor_tab', None) if ev else None
        if eet is None:
            ok, msg = False, 'EVENTide is not loaded.'
        else:
            try:
                ok, msg = eet.add_trainer_battle_to_person(
                    map_name, person, trainer_const, texts)
            except Exception as e:
                ok, msg = False, f'EVENTide could not add the battle: {e}'
        self.log_message(f'Add battle dialogue ({trainer_const}): {msg}')
        if editor is not None and hasattr(editor, 'battle_dialogue_added'):
            editor.battle_dialogue_added(trainer_const, ok, msg)

    def _on_jump_to_shop_script(self, map_name: str, mart_label: str):
        """Jump to EVENTide for a shop ("Open in EVENTide" in the Shop Editor).

        Opens the map whose NPC runs this shop's `pokemart` call and selects
        that NPC. For a not-yet-wired shop mart_label is '' — the map just opens
        so the user can add a `pokemart` NPC.
        """
        if not map_name:
            return
        self._switch_to_page('events')
        ev = self._eventide_window
        eet = getattr(ev, 'event_editor_tab', None) if ev else None
        if eet is None:
            return
        try:
            eet.open_map_and_select(map_name, mart_label=mart_label)
        except Exception as e:
            self.log_message(f'Shop → EVENTide jump error: {e}')
            return
        if mart_label:
            self.log_message(
                f'Opened {map_name} in EVENTide and selected the NPC that '
                f'opens shop {mart_label}.')
            self.statusBar().showMessage(
                f'{mart_label}: NPC selected in {map_name}.', 8000)
        else:
            self.log_message(
                f'Opened {map_name} in EVENTide — add a pokemart command to an '
                f'NPC to wire the shop.')
            self.statusBar().showMessage(
                f'Opened {map_name} in EVENTide.', 8000)

    def _on_jump_to_trainer(self, trainer_const: str):
        """Switch to Trainers tab and select the given trainer."""
        self._switch_to_page('trainers')
        ps = self._porysuite_window
        if ps and hasattr(ps, 'trainers_editor'):
            editor = ps.trainers_editor
            # Find and select the trainer in the list
            for i in range(editor._list.count()):
                item = editor._list.item(i)
                if item and item.data(Qt.ItemDataRole.UserRole) == trainer_const:
                    editor._list.setCurrentRow(i)
                    break
        self.log_message(f'Jumped to trainer: {trainer_const}')

    def _on_jump_to_item(self, item_const: str):
        """Switch to Items tab and select the given item."""
        self._switch_to_page('items')
        ps = self._porysuite_window
        if ps:
            # Try to find and select the item in PorySuite's items table
            try:
                table = ps.ui.items_table
                for row in range(table.rowCount()):
                    cell = table.item(row, 0)
                    if cell and cell.text() == item_const:
                        table.selectRow(row)
                        table.scrollTo(table.model().index(row, 0))
                        break
            except Exception:
                pass
        self.log_message(f'Jumped to item: {item_const}')

    def _on_jump_to_label(self, const: str):
        """Switch to Label Manager and select the given flag/var constant."""
        self._switch_to_page('labels')
        if hasattr(self, '_label_manager'):
            self._label_manager.select_constant(const)
        self.log_message(f'Jumped to label: {const}')

    def _on_open_in_eventide(self, info: dict):
        """Text Editor 'Open in EVENTide' — switch to events page and load map.

        *info* has:
          'file'       — absolute path to scripts.inc
          'text_label' — the text constant (e.g. PalletTown_Text_FatManDialogue)
        We extract the map folder name from the path, open that map in
        EVENTide, and let it search every NPC's command tree for a msgbox
        that references the text label — so it selects the right NPC
        regardless of script chain depth.
        """
        import pathlib
        file_path = info.get("file", "")
        text_label = info.get("text_label", "")
        # Extract map name from path like .../data/maps/PalletTown/scripts.inc
        p = pathlib.PurePath(file_path)
        parts = p.parts
        map_name = ""
        for i, part in enumerate(parts):
            if part == "maps" and i + 1 < len(parts):
                map_name = parts[i + 1]
                break
        if not map_name:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, "Cannot Open",
                f"Could not determine map name from:\n{file_path}",
            )
            return
        self._switch_to_page('events')
        ev = self._eventide_window
        if ev and hasattr(ev, 'event_editor_tab'):
            ev.event_editor_tab.open_map_and_select(
                map_name, text_label=text_label)
        self.log_message(f'Opened map in EVENTide: {map_name}')
        if text_label:
            self.statusBar().showMessage(
                f'Jumped to NPC with {text_label} in {map_name}', 8000)

    def _on_map_selected(self, map_folder: str):
        """Double-clicking a map in Maps tab opens it in Event Editor."""
        self._switch_to_page('events')
        ev = self._eventide_window
        if ev and hasattr(ev, 'event_editor_tab'):
            ev.event_editor_tab.open_map_and_select(map_folder)
        self.log_message(f'Opened map in Event Editor: {map_folder}')

    # ── Sound Editor integration handlers ──────────────────────────────────

    def _sound_preview_song(self, constant: str) -> bool:
        """Called from EVENTide playbgm/playse/playfanfare ▶ button.

        Plays the song in the background — does NOT switch tabs.
        The user stays on whatever page they were on.
        """
        if not constant or not hasattr(self, '_sound_editor'):
            return False
        return self._sound_editor.preview_song_by_constant(constant)

    def _sound_open_song(self, constant: str):
        """Called from EVENTide 'Open in Sound Editor' button.

        Switches to the Sound Editor page and selects (but doesn't play)
        the song.
        """
        if not constant or not hasattr(self, '_sound_editor'):
            return
        self._switch_page("sound")
        self._sound_editor.select_song_by_constant(constant)

    def _sound_stop_preview(self):
        """Called from EVENTide Stop button — stops audio without switching pages."""
        if hasattr(self, '_sound_editor'):
            self._sound_editor.stop_preview()

    def _open_ow_sprite(self, gfx_const: str):
        """Called from EVENTide 'Open in OW Graphics' — switch to OW tab and select sprite."""
        self._switch_page("overworld")
        ps = getattr(self, '_porysuite_window', None)
        if ps is None:
            return
        ow_tab = getattr(ps, 'overworld_graphics_tab', None)
        if ow_tab is None:
            return
        ow_tab.select_sprite_by_gfx_const(gfx_const)

    def _open_tilemap_for_region(self, bin_path: str):
        """Called from EVENTide Region Map 'Open in Tilemap Editor' button.

        Switches to the Tilemap Editor page and pre-loads the given .bin
        with the shared region-map sheet (`region_map.png`) and palette
        (`region_map.gbapal`, multi-palette) explicitly overridden — the
        editor's name-matching auto-discovery would skip both since
        neither matches the region's .bin basename.
        """
        if not bin_path:
            return
        import os
        gfx_dir = os.path.dirname(bin_path)
        sheet_path = os.path.join(gfx_dir, "region_map.png")
        pal_path = os.path.join(gfx_dir, "region_map.gbapal")
        if not os.path.exists(sheet_path):
            sheet_path = ""
        if not os.path.exists(pal_path):
            pal_path = ""
        self._switch_page("tilesets")
        if hasattr(self, '_tilemap_editor'):
            try:
                self._tilemap_editor._load_tilemap(
                    bin_path,
                    sheet_override=sheet_path,
                    palette_override=pal_path,
                )
            except Exception as e:
                self.log_message(f"Tilemap Editor: failed to load {bin_path}: {e}")

    def _toggle_log_panel(self):
        """Show or hide the log panel.  Saves preference to settings."""
        visible = not self.log_panel.isVisible()
        self.log_panel.setVisible(visible)
        self._toggle_log_action.setChecked(visible)
        s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
        s.setValue("ui/show_log_panel", visible)

    def _refresh_project(self):
        """Reload everything from disk — both PorySuite and EVENTide data."""
        if not self.project_info:
            return

        # Check for unsaved changes first
        if self._has_unsaved_changes():
            from app_util import create_unsaved_changes_dialog
            ret = create_unsaved_changes_dialog(
                self,
                "You have unsaved changes. Refreshing will discard them.\n"
                "Would you like to save first?")
            if ret == QMessageBox.StandardButton.Cancel:
                return
            if ret == QMessageBox.StandardButton.Save:
                # Refreshing reloads every editor from disk. If the save did
                # not happen, going ahead discards precisely the edits the
                # user just asked to protect — the defect this guard fixes
                # (2026-11-08). Save All has already told them what went
                # wrong, so say nothing more; just leave the work alone.
                if not self._on_save_all():
                    self.log_message(
                        "Refresh cancelled: your changes were not saved, so "
                        "reloading from disk would have discarded them.")
                    return

        # Refresh PorySuite (clears caches, re-parses headers, reloads all editors)
        if self._porysuite_window:
            try:
                self._porysuite_window._refresh_project()
            except Exception as e:
                self.log_message(f"PorySuite refresh error: {e}")

        # Refresh EVENTide (reloads all tabs from disk)
        if self._eventide_window and self._eventide_window.project_info:
            try:
                self._eventide_window.load_data(self._eventide_window.project_info)
            except Exception as e:
                self.log_message(f"EVENTide refresh error: {e}")

        # Refresh Label Manager
        project_dir = self.project_info.get("dir", "")
        if project_dir and hasattr(self, "_label_manager"):
            try:
                self._label_manager.load_project(project_dir)
            except Exception:
                pass

        # Refresh Sound Editor (Songs / Instruments / Voicegroups)
        if project_dir and hasattr(self, "_sound_editor"):
            try:
                self._sound_editor.load_project(project_dir)
            except Exception as e:
                self.log_message(f"Sound editor refresh error: {e}")

        # Refresh Credits Editor
        if project_dir and hasattr(self, "_credits_editor"):
            try:
                self._credits_editor.load_project(project_dir)
            except Exception:
                pass

        # Refresh Shop Editor — only if it was already pointed at this project
        # (i.e. the user has opened the tab at least once). load() does a full
        # state reset + fresh re-scan, honouring the F5 contract.
        if project_dir and hasattr(self, "_shop_editor"):
            if getattr(self._shop_editor, "_project_root", ""):
                try:
                    # Refresh friendly item names too (items may have changed).
                    if hasattr(self, 'project_data'):
                        self._shop_editor.set_item_names(
                            self.project_data.get_items_list())
                    self._shop_editor.load()
                except Exception as e:
                    self.log_message(f"Shop editor refresh error: {e}")

        # Map Transfer — re-scan maps/groups (e.g. after an import added some).
        if project_dir and hasattr(self, "_map_transfer"):
            if getattr(self._map_transfer, "_root", ""):
                try:
                    self._map_transfer.load()
                except Exception as e:
                    self.log_message(f"Map Transfer refresh error: {e}")

        # Tile Animations — F5 drops staged (unsaved) palette and property
        # edits and re-reads frames and palettes from disk. Only once the
        # editor has been opened on this project.
        anim_ed = getattr(getattr(self, "_tilemap_editor", None),
                          "_anim_viewer", None)
        if project_dir and anim_ed is not None \
                and getattr(anim_ed, "_project_dir", ""):
            try:
                anim_ed.load(project_dir)
            except Exception as e:
                self.log_message(f"Tile animation refresh error: {e}")

        # Project plugins — unload and load again: their editors re-read the
        # disk, and a plugin added, removed or changed since is picked up
        # (a changed one asks for approval again).
        if project_dir and getattr(self, "_plugin_host", None) is not None:
            try:
                self._plugin_host.reload()
            except Exception as e:
                self.log_message(f"Project plugin refresh error: {e}")

        # Clear dirty flags on all sub-editors immediately AND after deferred
        # widget loads (QTimer.singleShot(0) in PorySuite's load path).
        if self._porysuite_window:
            self._porysuite_window.setWindowModified(False)
        if self._eventide_window:
            self._eventide_window.setWindowModified(False)
        self.setWindowModified(False)
        # Clear ALL toolbar dots — every section, not just PorySuite ones.
        for section in list(self._section_to_page):
            self.set_page_dirty(section, False)
        from PyQt6.QtCore import QTimer
        def _clear_refresh_dirty():
            if self._porysuite_window:
                self._porysuite_window.setWindowModified(False)
            if self._eventide_window:
                self._eventide_window.setWindowModified(False)
            self.setWindowModified(False)
            for section in list(self._section_to_page):
                self.set_page_dirty(section, False)
        QTimer.singleShot(200, _clear_refresh_dirty)
        self.statusBar().showMessage("Everything refreshed from disk.", 4000)
        self.log_message("Full refresh complete — all data reloaded from disk.")

    def _open_project_folder(self):
        """Open the project directory in the system file manager."""
        if self.project_info:
            import app_util
            app_util.reveal_directory(self.project_info.get("dir", ""))

    def _rename_entity(self):
        """Delegate to PorySuite's rename_entity."""
        if self._porysuite_window:
            self._porysuite_window.rename_entity()

    def _open_name_decapitalizer(self):
        """Open the bulk Name Decapitalizer dialog (Edit menu)."""
        from ui.name_decapitalizer import open_decapitalizer
        open_decapitalizer(self, self._porysuite_window)

    def _open_terminal(self):
        """Open a terminal in the project directory."""
        if self._porysuite_window:
            # Call the handler directly. The old code called the generic
            # update_action() dispatcher, which resolves the target from
            # self.sender() — but there's no triggering action here, so it
            # matched nothing and silently did nothing.
            self._porysuite_window._open_terminal_in_project()

    def _open_settings(self):
        """Open the settings dialog."""
        from settingsdialog import SettingsDialog
        dlg = SettingsDialog(self, project_info=self.project_info,
                             tabs=self._tab_defs(),
                             hidden_tabs=self._load_hidden_tabs())
        if dlg.exec():
            # If project name changed, update window title + projects.json
            if dlg.project_name_changed and self.project_info:
                new_name = dlg.new_project_name
                self.project_info["name"] = new_name
                self.setWindowTitle(f"PorySuite-Z — {new_name}[*]")
                self._save_project_name(new_name)

            # Apply the chosen tab visibility (Settings → Tabs).
            self._hidden_tabs = set(dlg.hidden_tabs())
            self._apply_tab_visibility()

            # Reload all event editor settings (colors, tooltips, etc.)
            if (self._eventide_window
                    and hasattr(self._eventide_window, 'event_editor_tab')):
                self._eventide_window.event_editor_tab.reload_settings()

    def _save_project_name(self, new_name: str):
        """Persist project display name to projects.json and config.json."""
        import json
        from app_info import get_data_dir

        # Update projects.json
        data_dir = get_data_dir()
        pj_path = os.path.join(data_dir, "projects.json")
        try:
            with open(pj_path, encoding="utf-8") as f:
                pj = json.load(f)
            proj_dir = self.project_info.get("dir", "")
            for entry in pj.get("projects", []):
                if entry.get("dir", "") == proj_dir:
                    entry["name"] = new_name
                    break
            with open(pj_path, "w", encoding="utf-8", newline='\n') as f:
                json.dump(pj, f, indent=2)
        except Exception:
            pass

        # Update project config.json
        proj_dir = self.project_info.get("dir", "")
        cfg_path = os.path.join(proj_dir, "config.json")
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, encoding="utf-8") as f:
                    cfg = json.load(f)
                cfg["name"] = new_name
                with open(cfg_path, "w", encoding="utf-8", newline='\n') as f:
                    json.dump(cfg, f, indent=4)
            except Exception:
                pass

    def _check_for_updates(self):
        """Manual check for updates from Help menu."""
        from PyQt6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            from core.updater import check_for_update, download_and_install
            release = check_for_update()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Update Check Failed", str(e))
            return
        QApplication.restoreOverrideCursor()

        if release is None:
            from core.app_info import VERSION
            QMessageBox.information(
                self, "Up to Date",
                f"You are running the latest version ({VERSION}).",
            )
            return

        from ui.dialogs.startup_dialogs import UpdateDialog
        dlg = UpdateDialog(release, parent=self)
        dlg.exec()
        if dlg.action == UpdateDialog.INSTALL:
            zipball = release.get("zipball_url", "")
            if not zipball:
                QMessageBox.warning(self, "Update Error", "No download URL found.")
                return
            try:
                from core.updater import launch_update_and_exit
                msg = download_and_install(zipball)
                QMessageBox.information(
                    self, "Applying Update",
                    "Update downloaded. PorySuite-Z will now close "
                    "and apply the update, then relaunch automatically.",
                )
                launch_update_and_exit()
            except Exception as e:
                QMessageBox.warning(
                    self, "Update Error", f"Failed to install:\n{e}",
                )

    def _show_about(self):
        from core.app_info import VERSION
        QMessageBox.about(
            self, "About PorySuite-Z",
            f"<h2>PorySuite-Z {VERSION}</h2>"
            "<p>Unified editor for <b>pokefirered</b> decomp projects.<br>"
            "Combines PorySuite (data editing) and EVENTide (map/script editing) "
            "into a single window.</p>"
            "<p><b>Original PorySuite</b> by jschoeny<br>"
            "<b>PorySuite-Z</b> by InnerMobius<br>"
            "Built with the assistance of AI tools</p>"
        )

    def _refresh_eventide_constants(self):
        """Reload EVENTide's constants so its dropdowns pick up PorySuite changes."""
        if not self._eventide_window or not self.project_info:
            return
        try:
            from eventide.backend.constants_manager import ConstantsManager
            ConstantsManager.load(self.project_info.get("dir", ""))
            self.log_message("EVENTide constants refreshed.")
        except Exception as e:
            self.log_message(f"Warning: could not refresh EVENTide constants: {e}")
        # Refresh the event editor's GFX dropdown
        try:
            eet = self._eventide_window.event_editor_tab
            if hasattr(eet, 'refresh_gfx_constants'):
                eet.refresh_gfx_constants()
        except Exception:
            pass
        # Also refresh display names since constants may have changed
        self._update_event_editor_display_names()

    def _update_event_editor_display_names(self):
        """Push display name data into the Event Editor's module-level resolver.

        This lets _stringize() show friendly names (e.g. 'Gym Leader Brock'
        instead of 'TRAINER_BROCK') and enables color coding by constant type.
        """
        try:
            from eventide.ui.event_editor_tab import _set_display_data

            # Get display name lists from shared data
            species = []
            items = []
            moves = []
            trainers = {}
            labels = {}

            if hasattr(self, 'project_data'):
                species = self.project_data.get_species_list()
                items = self.project_data.get_items_list()
                moves = self.project_data.get_moves_list()
                trainers = self.project_data.get_trainers()

            # Get Label Manager labels
            if hasattr(self, '_label_manager'):
                labels = self._label_manager.get_labels()

            _set_display_data(species, items, moves, trainers, labels)
            self.log_message(
                f"Display names loaded: {len(species)} species, "
                f"{len(items)} items, {len(moves)} moves, "
                f"{len(trainers)} trainers, {len(labels)} labels")

            # Re-render the currently displayed command list so items
            # already on screen pick up the new friendly names.
            if (self._eventide_window
                    and hasattr(self._eventide_window, 'event_editor_tab')):
                self._eventide_window.event_editor_tab.refresh_display_names()
        except Exception as e:
            self.log_message(f"Warning: could not update display names: {e}")
            import traceback
            self.log_message(traceback.format_exc())

    def _on_child_modified(self):
        """Called when a child window reports modifications."""
        if self._suppress_dirty:
            return
        # Also check PorySuite's navigation suppress flag
        ps = self._porysuite_window
        if ps and getattr(ps, '_ps_suppress_dirty', False):
            return
        self.setWindowModified(True)

    # ═════════════════════════════════════════════════════════════════════════
    # Unsaved changes / close
    # ═════════════════════════════════════════════════════════════════════════

    def _has_unsaved_changes(self) -> bool:
        """Check if any editor has unsaved changes.

        WHY THE WINDOW'S OWN FLAG IS READ FIRST (2026-11-08). The named list
        below answered a SHORTER question than Save All asks: Save All records
        outcomes for twelve editors, this consulted six attributes. The
        Tilemap Editor was absent entirely and the sound branch reached only
        `_voicegroups_tab`, so a pending tilemap, tile-animation, instrument
        or piano-roll edit made the window close with no prompt at all —
        verified down to an unchanged `.bin` on disk while the editor itself
        said it had unsaved work.

        Adding four more names would have drifted again. Those editors are
        already reporting correctly, through a channel this method ignored:
        they call `setWindowModified(True)` on THIS window. Reading that flag
        subsumes the list instead of extending it.

        Safe to rely on because clearing it is disciplined: the unified flag
        is cleared on project load, on F5 (both of which wipe in-memory edits
        by design) and in Save All only when `outcome.all_ok()`. Setting it
        is suppressed during loads and bulk population by `_suppress_dirty`,
        `_ps_suppress_dirty` and `_loading_depth`.

        Keep the named checks below. `_porysuite_window` and
        `_eventide_window` track their own flags and are not covered by this
        one, and the editors with a real `has_unsaved_changes()` are a more
        precise answer when they are present.
        """
        if self.isWindowModified():
            return True
        if self._porysuite_window and self._porysuite_window.isWindowModified():
            return True
        if self._eventide_window and self._eventide_window.isWindowModified():
            return True
        if hasattr(self, "_credits_editor") and self._credits_editor.has_unsaved_changes():
            return True
        if hasattr(self, "_label_manager") and self._label_manager.has_unsaved_changes():
            return True
        # Sound editor voicegroups
        if hasattr(self, '_sound_editor'):
            vg_tab = getattr(self._sound_editor, '_voicegroups_tab', None)
            if vg_tab and vg_tab.has_unsaved_changes():
                return True
        if hasattr(self, '_shop_editor') and \
                self._shop_editor.has_unsaved_changes():
            return True
        if getattr(self, "_plugin_host", None) is not None and \
                self._plugin_host.has_unsaved_changes():
            return True
        return False

    def closeEvent(self, event):
        """Prompt to save unsaved changes before closing."""
        if not self._has_unsaved_changes():
            self._unload_project_plugins()
            event.accept()
            self._maybe_relaunch_to_launcher()
            return

        from app_util import create_unsaved_changes_dialog
        ret = create_unsaved_changes_dialog(
            self,
            "You have unsaved changes. Would you like to save before closing?")
        if ret == QMessageBox.StandardButton.Save:
            # A save that did not happen must not be followed by a close
            # (2026-11-08). No "Close Anyway" is offered at this moment on
            # purpose: the user already chose Save over Discard, and a second
            # destructive button here invites an accidental discard. Discard
            # is still on the dialog if they try to close again.
            if not self._on_save_all():
                event.ignore()
                # Quit to Launcher routes through close(), so a blocked quit
                # must not leave the relaunch armed.
                self._return_to_launcher = False
                return
            self._unload_project_plugins()
            event.accept()
            self._maybe_relaunch_to_launcher()
        elif ret == QMessageBox.StandardButton.Discard:
            self._unload_project_plugins()
            event.accept()
            self._maybe_relaunch_to_launcher()
        else:
            event.ignore()
            # User cancelled — keep the window open and clear the
            # relaunch flag so a follow-up plain Quit doesn't relaunch.
            self._return_to_launcher = False

    def _quit_to_launcher(self):
        """Close the window and re-show the project selector.

        Saves unsaved changes via the standard close-prompt path, then
        spawns a fresh app process so all per-project state (sprite
        palette bus, voicegroup caches, song table, etc.) is guaranteed
        clean. Cleaner than trying to surgically reset every singleton
        in the live process.
        """
        self._return_to_launcher = True
        self.close()

    def _maybe_relaunch_to_launcher(self):
        """If the user picked Quit to Launcher, spawn a new app process.

        Called from closeEvent after the close has been accepted. Uses
        a child Python process so module-level state, GPU resources,
        Qt cached objects, etc. all start fresh — same effect as
        quitting and double-clicking the shortcut again.
        """
        if not getattr(self, "_return_to_launcher", False):
            return
        try:
            import subprocess
            import sys as _sys
            # Re-execute the same script with the same interpreter.
            # Detached so this process can fully terminate without the
            # child being a zombie of it.
            creationflags = 0
            if hasattr(subprocess, "DETACHED_PROCESS"):
                creationflags = subprocess.DETACHED_PROCESS
            subprocess.Popen(
                [_sys.executable] + _sys.argv,
                close_fds=True,
                creationflags=creationflags,
            )
        except Exception as exc:
            # If we can't spawn the child, fall back to staying open
            # and warn the user — better than silently quitting and
            # leaving them with no window.
            QMessageBox.warning(
                self, "Couldn't Relaunch",
                f"Failed to start a new launcher window:\n{exc}\n\n"
                "Please reopen PorySuite-Z manually.")

    # ═════════════════════════════════════════════════════════════════════════
    # Logging
    # ═════════════════════════════════════════════════════════════════════════

    def log_message(self, msg: str):
        """Append a message to the log panel."""
        self.log_panel.append(msg)

    # Alias so PorySuite code that calls self.log() works when delegated
    def log(self, msg: str):
        self.log_panel.append(msg)

    # ═════════════════════════════════════════════════════════════════════════
    # Git — delegates to PorySuite or EVENTide's git methods
    # ═════════════════════════════════════════════════════════════════════════

    def _git_exe(self) -> str:
        """Find git executable."""
        for c in (
            r"C:\Program Files\Git\bin\git.exe",
            r"C:\Program Files (x86)\Git\bin\git.exe",
        ):
            if os.path.isfile(c):
                return c
        return "git"

    def _git_run(self, *args, timeout: int = 120) -> tuple:
        """Run a git command in the project directory."""
        import subprocess
        cwd = (self.project_info or {}).get("dir", "")
        _no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            r = subprocess.run(
                [self._git_exe(), "-C", cwd, *args],
                capture_output=True, text=True, timeout=timeout,
                creationflags=_no_win,
            )
            out = (r.stdout + r.stderr).strip()
            return r.returncode == 0, out
        except FileNotFoundError:
            return False, "git not found — install Git for Windows."
        except subprocess.TimeoutExpired:
            return False, f"git timed out after {timeout}s."
        except Exception as exc:
            return False, str(exc)

    def _git_status_entries(self) -> list:
        """[(xy, path), ...] with every path verbatim — see core/git_status.py.

        The Git panel's Commit list calls this on the window that opened it.
        It used to exist only on the legacy MainWindow, so here it raised
        AttributeError and aborted the panel's refresh half way: Branches,
        Stash, History and Remotes never filled in. tests/
        test_git_panel_contract.py now checks every call the panel makes."""
        from core.git_status import status_entries
        return status_entries(self._git_exe(), (self.project_info or {}).get("dir", ""))

    def _open_git_panel(self, page: str = ""):
        """Open the Git panel dialog."""
        from git_panel import GitPanel
        panel = getattr(self, "_git_panel_instance", None)
        if panel is None or not panel.isVisible():
            panel = GitPanel(self)
            self._git_panel_instance = panel
        panel.show()
        panel.raise_()
        panel.activateWindow()
        if page and hasattr(panel, 'switch_to_page'):
            panel.switch_to_page(page)

    def _git_set_all_enabled(self, enabled: bool):
        """Enable/disable all git-related actions."""
        for name in (
            "_git_panel_action", "_git_configure_remotes_action",
            "_git_configure_action", "_git_status_action",
            "_pull_upstream_action", "_pull_origin_action",
            "_push_action", "_git_commit_action", "_git_new_branch_action",
            "_git_stash_action", "_git_pop_stash_action", "_git_log_action",
        ):
            act = getattr(self, name, None)
            if act:
                act.setEnabled(enabled)
        pm = getattr(self, "_pull_menu", None)
        if pm:
            pm.setEnabled(enabled)

    def _git_pull(self, use_upstream: bool = False, branch: str = ""):
        """Delegate to the appropriate child window's git pull.
        *branch*: the origin branch to pull from ('' = the current branch's own)."""
        # Use PorySuite's implementation if available (it has the full git UI)
        target = self._porysuite_window or self._eventide_window
        if target:
            def _after_refresh():
                self._git_refresh_status_bar()
                # Also refresh EVENTide if pull was done via PorySuite
                if target is self._porysuite_window and self._eventide_window:
                    try:
                        ew = self._eventide_window
                        if ew.project_info:
                            ew.load_data(ew.project_info)
                    except Exception:
                        pass
                # Refresh Sound Editor (lives in unified window, not PorySuite)
                project_dir = self.project_info.get("dir", "") if self.project_info else ""
                if project_dir and hasattr(self, "_sound_editor"):
                    try:
                        self._sound_editor.load_project(project_dir)
                    except Exception:
                        pass
                # Refresh Credits Editor
                if project_dir and hasattr(self, "_credits_editor"):
                    try:
                        self._credits_editor.load_project(project_dir)
                    except Exception:
                        pass
            target._git_pull(use_upstream=use_upstream, branch=branch,
                             on_refresh_done=_after_refresh)

    def _git_push(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_push()

    def _git_commit(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_commit()

    def _git_stash(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_stash()

    def _git_pop_stash(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_pop_stash()

    def _git_new_branch(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_new_branch()

    def _git_checkout_branch(self, branch: str, remote_only: bool = False):
        # The Git panel's Switch button passes remote_only (the branch exists only on
        # origin -> create it locally, tracking origin/<branch>). PorySuite's checkout
        # takes it; EVENTide's does not, so it goes only to PorySuite. Without it here
        # every Switch click raised TypeError and nothing switched (BUGS.md 2026-11-14).
        if self._porysuite_window:
            self._porysuite_window._git_checkout_branch(branch, remote_only=remote_only)
        elif self._eventide_window:
            self._eventide_window._git_checkout_branch(branch)

    def _git_view_log(self):
        target = self._porysuite_window or self._eventide_window
        if target:
            target._git_view_log()

    def _git_refresh_status_bar(self):
        """Show current branch in the status bar."""
        if not self.project_info:
            return
        ok, branch = self._git_run("branch", "--show-current")
        if ok and branch:
            self._git_bar_label.setText(f"  {branch}  ")
        else:
            self._git_bar_label.setText("")

    # ── Saved-remotes persistence (needed by GitPanel) ───────────────────────

    def _remotes_file(self) -> str:
        from app_info import get_data_dir
        return os.path.join(get_data_dir(), "git_remotes.json")

    def _load_saved_remotes(self) -> list:
        import json
        cwd = (self.project_info or {}).get("dir", "")
        try:
            with open(self._remotes_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get(cwd, [])
        except Exception:
            return []

    def _save_saved_remotes(self, remotes: list) -> None:
        import json
        cwd = (self.project_info or {}).get("dir", "")
        path = self._remotes_file()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
        data[cwd] = remotes
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline='\n') as f:
            json.dump(data, f, indent=2)

    def _git_upstream_url(self) -> str:
        import json
        cwd = (self.project_info or {}).get("dir", "")
        try:
            with open(self._remotes_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("__upstream__", {}).get(
                cwd, "https://github.com/pret/pokefirered.git")
        except Exception:
            return "https://github.com/pret/pokefirered.git"

    def _git_save_upstream_url(self, url: str) -> None:
        import json
        cwd = (self.project_info or {}).get("dir", "")
        path = self._remotes_file()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
        if "__upstream__" not in data:
            data["__upstream__"] = {}
        data["__upstream__"][cwd] = url
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline='\n') as f:
            json.dump(data, f, indent=2)

    # ═════════════════════════════════════════════════════════════════════════
    # Porymap integration
    # ═════════════════════════════════════════════════════════════════════════

    def _start_bridge_watcher(self, project_dir: str):
        """Start (or restart) the Porymap bridge watcher for a project."""
        # Stop any existing watcher
        if self._bridge_watcher:
            self._bridge_watcher.stop()
            self._bridge_watcher.deleteLater()
            self._bridge_watcher = None

        if not project_dir:
            return

        self._bridge_watcher = BridgeWatcher(project_dir, parent=self)
        self._connect_bridge_signals()
        self._bridge_watcher.start()

    def _connect_bridge_signals(self):
        """Connect bridge watcher signals to the appropriate editors."""
        bw = self._bridge_watcher
        if not bw:
            return

        # Map navigation — when Porymap opens a map, switch Event Editor there
        bw.map_opened.connect(self._on_bridge_map_opened)
        bw.sync_requested.connect(self._on_bridge_map_opened)

        # Event selection — when user clicks an event in Porymap
        bw.event_selected.connect(self._on_bridge_event_selected)
        bw.edit_requested.connect(self._on_bridge_edit_requested)

        # Map data changes — reload when Porymap saves
        bw.map_saved.connect(self._on_bridge_map_saved)

        # Event lifecycle callbacks removed — these were patched into Porymap's
        # scripting layer but never wired to actual C++ invocation sites, so they
        # never fired. Cleaned up in v0.0.55b.

    def _porymap_answering_our_open(self) -> bool:
        """True while Porymap is still opening a map PorySuite asked it to.

        Porymap, opening a map, selects that map's first event by itself and
        reports it BEFORE it announces the new map (porymap_src mainwindow.cpp
        setMap: refreshMapScene, then cb_MapOpened). The bridge script only
        learns the map's name from that announcement, so the report even
        carries the PREVIOUS map's name. Following it sent EVENTide back to the
        old map and then reloaded the new one on its first event, undoing every
        jump into EVENTide (a trainer, a shop, a plugin's script line). So:
        from our openMap until Porymap confirms it (plus a moment), its
        selection reports are its own, not the user's, and are ignored.
        """
        echo = self._porymap_open_echo
        if echo is None:
            return False
        import time as _time
        now = _time.monotonic()
        _map, sent, confirmed, _kind = echo
        if confirmed is None:
            busy = now - sent < 5.0
        else:
            busy = now - confirmed < 1.0
        if not busy:
            self._porymap_open_echo = None
        return busy

    def _on_bridge_map_opened(self, map_name: str):
        """Porymap opened a map — navigate Event Editor there."""
        if not map_name:
            return
        echo = self._porymap_open_echo
        if (echo is not None and echo[3] == "open" and echo[0] == map_name
                and echo[2] is None):
            # Porymap confirming the map WE asked it to open: EVENTide already
            # shows it (and the event a jump selected). Nothing to follow.
            import time as _time
            echo[2] = _time.monotonic()
            import logging as _lg
            _lg.getLogger("EVENTide.EventEditor.Bridge").debug(
                "map_opened %s: Porymap confirming our open, not followed",
                map_name)
            return
        # Switch to Event Editor page
        self._switch_to_page("events")
        # Navigate the Event Editor to this map (suppress sync-back to Porymap)
        ew = self._eventide_window
        if ew and hasattr(ew, "event_editor_tab"):
            try:
                self._porymap_initiated_load = True
                self._last_porymap_sync_map = map_name
                ew.event_editor_tab.navigate_to_map(map_name)
            except Exception:
                pass
            finally:
                self._porymap_initiated_load = False
        self.log_message(f"Porymap: opened {map_name}")

    def _on_bridge_event_selected(self, map_name: str, event_type: str,
                                   event_index: int, script_label: str,
                                   x: int, y: int):
        """Porymap user clicked an event — select it in our Event Editor."""
        # See _porymap_answering_our_open.
        ignored = self._porymap_answering_our_open()
        echo = self._porymap_open_echo
        if ignored and echo is not None and echo[3] == "select" and echo[2] is None:
            # Porymap reporting the selection we asked for: done waiting
            import time as _time
            echo[2] = _time.monotonic()
        import logging as _lg
        _lg.getLogger("EVENTide.EventEditor.Bridge").debug(
            "event_selected map=%s %s #%s %s — %s", map_name, event_type,
            event_index, script_label,
            "Porymap's own selection while opening our map, not followed"
            if ignored else "followed")
        if ignored:
            return
        # Make sure we're on the right map first
        self._switch_to_page("events")
        self._bring_to_front()
        ew = self._eventide_window
        if not ew or not hasattr(ew, "event_editor_tab"):
            return
        tab = ew.event_editor_tab
        found = False
        try:
            self._porymap_initiated_load = True
            # Navigate to map if needed
            tab.navigate_to_map(map_name)
            # Select the event by type and index
            found = bool(tab.select_event_by_bridge(
                event_type, event_index, script_label))
        except Exception:
            pass
        finally:
            self._porymap_initiated_load = False
        if found:
            self.log_message(
                f"Porymap: selected {event_type} #{event_index} "
                f"({script_label or 'no script'}) at ({x},{y})")
        else:
            self.log_message(
                f"Porymap: could not match {event_type} #{event_index} "
                f"on {map_name} — data may be out of sync")

    def _on_bridge_edit_requested(self, map_name: str, x: int, y: int):
        """Porymap user pressed Ctrl+E — find event at position and select it.

        Brings the unified window forward so the user can see the result, and
        emits clear feedback: which event was picked, or that no event was
        near the hovered tile.
        """
        self._switch_to_page("events")
        self._bring_to_front()
        ew = self._eventide_window
        if not ew or not hasattr(ew, "event_editor_tab"):
            return
        tab = ew.event_editor_tab
        found = False
        try:
            self._porymap_initiated_load = True
            tab.navigate_to_map(map_name)
            found = bool(tab.select_event_at_position(x, y))
        except Exception:
            pass
        finally:
            self._porymap_initiated_load = False
        if found:
            self.log_message(
                f"Porymap Ctrl+E: selected event near {map_name} ({x},{y})")
        else:
            self.log_message(
                f"Porymap Ctrl+E: no event within 2 tiles of "
                f"{map_name} ({x},{y})")

    def _bring_to_front(self) -> None:
        """Raise the unified window above other apps (used by bridge callbacks).
        Cheap and safe to call repeatedly — no-op if already focused.
        """
        try:
            # Restore if minimized, raise, and activate
            from PyQt6.QtCore import Qt
            st = self.windowState()
            if st & Qt.WindowState.WindowMinimized:
                self.setWindowState(st & ~Qt.WindowState.WindowMinimized)
            self.raise_()
            self.activateWindow()
        except Exception:
            pass

    def _on_bridge_map_saved(self, map_name: str):
        """Porymap saved a map — reload our data for it."""
        ew = self._eventide_window
        if not ew or not hasattr(ew, "event_editor_tab"):
            return
        try:
            self._porymap_initiated_load = True
            tab = ew.event_editor_tab
            # Only reload if we're looking at the same map
            if hasattr(tab, "_current_map") and tab._current_map == map_name:
                tab.reload_current_map()
                self.log_message(f"Porymap saved {map_name} — reloaded")
        except Exception:
            pass
        finally:
            self._porymap_initiated_load = False

    # ═════════════════════════════════════════════════════════════════════════
    # Shared file watcher — detects external edits to project files
    # ═════════════════════════════════════════════════════════════════════════

    def _start_shared_file_watcher(self, project_dir: str):
        """Start (or restart) the shared file watcher for a project."""
        if self._shared_file_watcher:
            self._shared_file_watcher.stop()
            self._shared_file_watcher.deleteLater()
            self._shared_file_watcher = None

        if not project_dir:
            return

        self._shared_file_watcher = SharedFileWatcher(project_dir, parent=self)

        # Connect signals
        sfw = self._shared_file_watcher
        sfw.map_json_changed.connect(self._on_shared_map_changed)
        sfw.scripts_changed.connect(self._on_shared_scripts_changed)
        sfw.layouts_changed.connect(self._on_shared_layouts_changed)
        sfw.map_groups_changed.connect(self._on_shared_map_groups_changed)
        sfw.heal_locations_changed.connect(
            self._on_shared_heal_locations_changed)
        sfw.sound_s_changed.connect(self._on_sound_s_changed)
        sfw.midi_cfg_changed.connect(self._on_midi_cfg_changed)
        sfw.file_changed.connect(
            lambda rel: self.log_message(f"External change detected: {rel}"))

        sfw.start()

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §5, §6, §15 first. Contracts it carries: C20.
    # What: On an outside midi.cfg change, settles midi.cfg by content.
    # Why: A git checkout rewrote midi.cfg and a blind backdate let a terminal make rebuild 371
    #   songs (2026-11-15).
    # Record: BUGS.md: 'NOTE - Any change to sound/songs/midi/midi.cfg regenerates EVERY song .s
    #   from its .mid - 2026-11-15'
    # Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change
    #   made the build rebuild every song - 2026-11-15'
    def _on_midi_cfg_changed(self):
        """midi.cfg changed on disk (a git pull, another program). Every song's
        build depends on it, so let the next build rebuild only the songs
        whose flags really changed (decided by content, midi_cfg_freshness)."""
        project_dir = (self.project_info or {}).get("dir", "")
        if not project_dir:
            return
        try:
            from core.sound.midi_cfg_freshness import settle_midi_cfg
            report = settle_midi_cfg(project_dir)
        except Exception as exc:
            self.log_message(f"Could not check midi.cfg: {exc}")
            return
        if report.checked:
            self.log_message(f"midi.cfg changed: {report.summary()}.")

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §5, §2 first. Contracts it carries: C21, C78.
    # What: On an outside .s change, runs the integrity sweep for that song only.
    # Why: An outside .s edit beside a placeholder .mid would otherwise be lost to the next rebuild;
    #   wording narrowed 2026-11-16 to 'only for empty stand-in .mid's'.
    # Record: BUGS.md: 'NOTE - Any change to sound/songs/midi/midi.cfg regenerates EVERY song .s
    #   from its .mid - 2026-11-15'
    # Record: BUGS.md: 'I TESTED MY OWN TOP RECOMMENDATION AND IT NEEDED REFINING — 2026-10-29'
    #   (finding; no fix record found)
    def _on_sound_s_changed(self, label: str):
        """A sound .s file was edited externally (hand-fix, another tool, etc.).

        Runs the song-integrity sweep for just this song. The sweep writes a
        real .mid from the .s only when the song's .mid is an empty stand-in
        (a song written in PorySuite), so a rebuild cannot turn it into
        silence. A song with a real .mid is left alone: which file holds its
        newest music is decided by content (core/sound/song_sync.py), and the
        Sound Editor offers Refresh from MIDI when the two disagree.
        """
        project_dir = (self.project_info or {}).get("dir", "")
        if not project_dir:
            return
        try:
            from core.sound.song_integrity import run_sweep
            report = run_sweep(project_dir, song_labels=[label])
            if report.regenerated:
                self.log_message(
                    f"♪ '{label}' had music only in its .s (its .mid was an empty "
                    f"stand-in), so PorySuite wrote a real '{label}.mid' from it. A "
                    f"rebuild can no longer turn this song silent.")
                self.setWindowModified(True)
            elif report.errors:
                for lbl, err in report.errors:
                    self.log_message(
                        f"⚠ Couldn't capture '{lbl}.s' edit: {err}")
        except Exception as exc:
            self.log_message(f"Sound .s capture failed for '{label}': {exc}")

    def _on_shared_map_changed(self, map_folder: str):
        """A map's map.json was modified externally (likely by Porymap)."""
        ew = self._eventide_window
        if not ew or not hasattr(ew, "event_editor_tab"):
            return
        tab = ew.event_editor_tab
        # Only auto-reload if we're looking at the changed map
        if hasattr(tab, "_current_map") and tab._current_map == map_folder:
            try:
                self._porymap_initiated_load = True
                tab.reload_current_map()
                self.log_message(
                    f"Reloaded {map_folder} (map.json changed externally)")
            except Exception:
                pass
            finally:
                self._porymap_initiated_load = False

    def _on_shared_scripts_changed(self, map_folder: str):
        """A map's scripts.inc was modified externally."""
        ew = self._eventide_window
        if not ew or not hasattr(ew, "event_editor_tab"):
            return
        tab = ew.event_editor_tab
        if hasattr(tab, "_current_map") and tab._current_map == map_folder:
            try:
                self._porymap_initiated_load = True
                tab.reload_current_map()
                self.log_message(
                    f"Reloaded {map_folder} (scripts.inc changed externally)")
            except Exception:
                pass
            finally:
                self._porymap_initiated_load = False

    def _on_shared_layouts_changed(self):
        """layouts.json was modified externally — refresh the Layouts tab."""
        ew = self._eventide_window
        if not ew or not hasattr(ew, "layouts_tab"):
            return
        try:
            if self.project_info:
                ew.layouts_tab.load_project(self.project_info)
                self.log_message("Reloaded layouts (layouts.json changed externally)")
        except Exception:
            pass

    def _on_shared_map_groups_changed(self):
        """map_groups.json was modified externally — refresh the Maps tab."""
        ew = self._eventide_window
        if not ew or not hasattr(ew, "maps_tab"):
            return
        try:
            if self.project_info:
                ew.maps_tab.load_project(self.project_info)
                self.log_message(
                    "Reloaded maps (map_groups.json changed externally)")
        except Exception:
            pass

    def _on_shared_heal_locations_changed(self):
        """heal_locations.json changed outside PorySuite (Porymap, a text
        editor, a git pull): re-read the heal-location ids so the Set Respawn
        picker offers what the file now holds."""
        try:
            from eventide.backend.constants_manager import ConstantsManager
            if ConstantsManager.refresh_heal_locations():
                self.log_message(
                    "Reloaded heal locations (heal_locations.json changed "
                    "externally)")
        except Exception:
            import logging
            logging.exception("heal location refresh failed")

    @staticmethod
    def _porymap_install_label(pm_info):
        """Tools-menu text and tooltip for the Porymap install action.

        A build made before this PorySuite-Z's newest bridge abilities says so
        in the label itself (menus hide tooltips), with no popup.
        """
        if not pm_info["installed"]:
            return ("Install Porymap...",
                    "Downloads Porymap source from GitHub, applies "
                    "PorySuite-Z bridge patches, downloads Qt SDK, "
                    "and compiles a custom build. Requires internet.")
        if pm_info["patched"] and not pm_info["patches_intact"]:
            return ("⚠ Re-patch Porymap...",
                    "Porymap was updated outside PorySuite — "
                    "bridge patches are missing. Click to rebuild.")
        built = (f"Currently installed: built {pm_info['built']}"
                 f", commit {pm_info['commit'] or 'unknown'}"
                 if pm_info["built"] else
                 "Reinstall or update to latest Porymap")
        missing = porymap_missing_features()
        if missing:
            return (f"⚠ Update Porymap (adds {', '.join(missing)})...",
                    built + ". This PorySuite-Z can build in more than the "
                    "installed Porymap has: " + ", ".join(missing) + ".")
        return "Update Porymap...", built

    def _install_porymap(self):
        """Tools → Install/Update Porymap. Downloads, patches, and builds."""
        pm_info = get_installed_porymap_info()

        if pm_info["installed"]:
            built_str = f"\n\nCurrently installed: built {pm_info['built']}, commit {pm_info['commit']}" if pm_info["built"] else ""
            reply = QMessageBox.question(
                self, "Update Porymap",
                "This will pull the latest Porymap source from GitHub, "
                "re-apply PorySuite-Z bridge patches, and recompile.\n\n"
                "Requires internet access.{}\n\n"
                "Continue?".format(built_str),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
        else:
            reply = QMessageBox.question(
                self, "Install Porymap",
                "This will:\n\n"
                "  1. Download Porymap source from GitHub\n"
                "  2. Apply PorySuite-Z bridge patches (adds bidirectional\n"
                "     sync between PorySuite and Porymap)\n"
                "  3. Download Qt 6 SDK (~400 MB, one-time)\n"
                "  4. Compile Porymap from source\n"
                "  5. Deploy the binary with required DLLs\n\n"
                "Requires internet access. The Qt SDK download is large\n"
                "but only happens once.\n\n"
                "Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )

        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            from porymap_bridge.porymap_installer import run_install
            run_install(self)
        except ImportError:
            QMessageBox.information(
                self, "Not Yet Available",
                "The Porymap installer module is missing.",
            )
            return

        # Refresh menu state
        installed = is_porymap_installed()
        self._open_porymap_action.setEnabled(installed)
        self._check_porymap_update_action.setEnabled(installed)
        if installed:
            label, tip = self._porymap_install_label(
                get_installed_porymap_info())
            self._install_porymap_action.setText(label)
            self._install_porymap_action.setToolTip(tip)
            self._open_porymap_action.setToolTip("")
            self.log_message("Porymap installed successfully")

    def _check_porymap_updates(self):
        """Tools → Check for Porymap Updates."""
        self.statusBar().showMessage("Checking for Porymap updates...", 3000)
        try:
            has_update, local, remote = check_porymap_update_available()
        except Exception as e:
            QMessageBox.warning(self, "Update Check Failed", str(e))
            return

        # Also check patch integrity
        patch_status = verify_patches_intact()
        patch_warning = ""
        if patch_status["status"] == "patches_replaced":
            patch_warning = (
                "\n\n⚠ WARNING: Your Porymap binary has changed since "
                "PorySuite last built it. This usually means Porymap's "
                "built-in updater replaced our patched version with a "
                "stock build. Use Tools → Update Porymap to re-patch."
            )
        elif patch_status["status"] == "stock":
            patch_warning = (
                "\n\nNote: Your Porymap has no PorySuite patches. "
                "Use Tools → Install Porymap to build a patched version "
                "with bidirectional sync."
            )

        if has_update:
            QMessageBox.information(
                self, "Porymap Update Available",
                f"A newer version of Porymap is available.\n\n"
                f"  Installed: {local}\n"
                f"  Latest:    {remote}\n\n"
                f"Use Tools → Update Porymap to download the latest source, "
                f"re-apply PorySuite bridge patches, and recompile.\n\n"
                f"Important: Do NOT update Porymap from within Porymap itself — "
                f"that replaces our patched build with stock Porymap and removes "
                f"the bidirectional sync bridge.{patch_warning}"
            )
        elif not remote:
            QMessageBox.information(
                self, "Update Check",
                "Could not reach the GitHub releases API to check for updates.\n"
                "Make sure you have internet access and try again.\n\n"
                "If this keeps happening, GitHub's API rate limit may be "
                "temporarily blocking requests (resets after a few minutes)."
                f"{patch_warning}"
            )
        else:
            QMessageBox.information(
                self, "Up to Date",
                f"Your Porymap is up to date (version {local})."
                f"{patch_warning}"
            )

    def _check_porymap_patch_integrity(self):
        """Run on project load — warn if Porymap was updated outside PorySuite."""
        if not is_porymap_installed():
            return
        patch_status = verify_patches_intact()
        if patch_status["status"] == "patches_replaced":
            QMessageBox.warning(
                self, "Porymap Patches Missing",
                "It looks like Porymap was updated outside of PorySuite — "
                "the binary has changed since we last built it.\n\n"
                "This happens when you use Porymap's built-in updater, "
                "which replaces our patched version with stock Porymap.\n\n"
                "The bidirectional sync bridge (map switching, event "
                "callbacks, etc.) will NOT work until you re-patch.\n\n"
                "Go to Tools → Update Porymap to rebuild with patches."
            )

    def _open_in_porymap(self):
        """Tools → Open in Porymap. Launches Porymap at the current map."""
        if not is_porymap_installed():
            QMessageBox.information(
                self, "Porymap Not Installed",
                "Install Porymap first via Tools → Install Porymap.",
            )
            return

        project_dir = (self.project_info or {}).get("dir", "")
        if not project_dir:
            QMessageBox.warning(self, "No Project", "Open a project first.")
            return

        # Try to get current map name — check multiple sources
        map_name = ""
        ew = self._eventide_window
        if ew:
            # 1. Event editor's currently loaded map
            if hasattr(ew, "event_editor_tab"):
                tab = ew.event_editor_tab
                if hasattr(tab, "_current_map"):
                    map_name = tab._current_map or ""
            # 2. Maps tab's currently selected map (if event editor has nothing)
            if not map_name and hasattr(ew, "maps_tab"):
                try:
                    data = ew.maps_tab._selected_item_data()
                    if data and data.get("type") == "map":
                        map_name = data.get("folder", "")
                except Exception:
                    pass
        # 3. Fallback: read map_groups.json and pick the first real town/route
        if not map_name:
            map_name = self._first_map_from_project(project_dir)

        ok = launch_porymap(project_dir, map_name)
        if ok:
            self.log_message(
                f"Launched Porymap"
                + (f" at {map_name}" if map_name else ""))
        else:
            QMessageBox.warning(
                self, "Launch Failed",
                "Could not launch Porymap. Check that it's installed correctly.",
            )

    @staticmethod
    def _first_map_from_project(project_dir: str) -> str:
        """Read map_groups.json and return the first town/route map name."""
        import json as _json
        groups_path = os.path.join(project_dir, "data", "maps", "map_groups.json")
        try:
            with open(groups_path, "r", encoding="utf-8") as f:
                data = _json.load(f)
        except (OSError, ValueError):
            return ""
        # Prefer TownsAndRoutes group for a sensible default
        for group_name in data.get("group_order", []):
            if "towns" in group_name.lower() or "route" in group_name.lower():
                maps = data.get(group_name, [])
                if maps:
                    return maps[0]
        # Otherwise grab the first map from the first non-empty group
        for group_name in data.get("group_order", []):
            maps = data.get(group_name, [])
            if maps:
                return maps[0]
        return ""

    def _on_map_loaded_sync_porymap(self, map_name: str):
        """Auto-sync: when Event Editor loads a map, tell Porymap to follow.

        Suppressed when:
        - The load was triggered BY Porymap (flag set by bridge handlers)
        - The map is the same one we last sent (prevents echo loops)
        """
        if self._porymap_initiated_load:
            return
        if not map_name or not is_porymap_installed():
            return
        # Command-file sync only works against our patched Porymap.
        if not is_porymap_patched():
            return
        # Don't re-send if Porymap already has this map (prevents echo loop
        # from bridge response arriving after the flag was cleared)
        if map_name == self._last_porymap_sync_map:
            return
        project_dir = (self.project_info or {}).get("dir", "")
        if not project_dir:
            return
        self._last_porymap_sync_map = map_name
        self._porymap_out = {"action": "openMap", "map": map_name}
        self._schedule_porymap_flush()

    def _on_eventide_event_shown(self, map_name: str):
        """A jump into EVENTide selected an event: ask Porymap to select the
        same one. Needs a Porymap installed with the selectEvent patch (the
        install marker says so); an older build keeps just following the map,
        and the log says once how to update it."""
        if not map_name or not is_porymap_installed() or not is_porymap_patched():
            return
        if not porymap_supports("selectEvent"):
            if not self._porymap_select_hint_shown:
                self._porymap_select_hint_shown = True
                self.log_message(
                    "Porymap: this Porymap build cannot select events for "
                    "PorySuite-Z, so it only follows the map. Reinstall it from "
                    "the Tools menu to have it select the event too.")
            return
        ew = self._eventide_window
        tab = getattr(ew, "event_editor_tab", None) if ew else None
        ref = tab.porymap_event_ref() if tab is not None else None
        if not ref:
            return
        select = {"group": ref[0], "index": ref[1]}
        out = self._porymap_out
        if out and out.get("action") == "openMap" and out.get("map") == map_name:
            out["select"] = select          # one command: open, then select
        else:
            self._porymap_out = {"action": "selectEvent", "map": map_name,
                                 "select": select}
        self._schedule_porymap_flush()

    def _schedule_porymap_flush(self):
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, self._flush_porymap_command)

    def _flush_porymap_command(self):
        out, self._porymap_out = self._porymap_out, None
        if not out:
            return
        project_dir = (self.project_info or {}).get("dir", "")
        if not project_dir:
            return
        _send_command(project_dir, out)
        import time as _time
        kind = "open" if out.get("action") == "openMap" else "select"
        self._porymap_open_echo = [out.get("map", ""), _time.monotonic(), None,
                                   kind]
        import logging as _lg
        _lg.getLogger("EVENTide.EventEditor.Bridge").debug(
            "TO PORYMAP %s", out)
