# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# Some functions in this module are part of PorySuite-Z's protected music architecture (sections 7
#   of docs/MUSIC_ARCHITECTURE.md); each one carries its own "PROTECTED MUSIC BEHAVIOR" warning.
#   Behaviour in them that looks redundant or backwards is intentional. A general bug-fix, audit,
#   data-preservation or clean-up request does NOT authorize changing them;
#   tests/test_music_architecture_contract.py checks them. The rest of this module is not covered by
#   that protection.
# ==================================================================================================
import os
import re
import sys
import json
import copy
import datetime
import shutil
import subprocess
import logging
from contextlib import contextmanager
try:
    from PyQt6.QtCore import pyqtSignal, Qt, QEvent, QSignalBlocker, QTimer, QSize, QEventLoop
except Exception:
    try:
        from PyQt6.QtCore import pyqtSignal, Qt, QEvent, QSignalBlocker, QEventLoop
    except Exception:
        class pyqtSignal:
            def __init__(*a, **k):
                pass

        class Qt:
            pass

        class QEvent:
            pass

        class QSignalBlocker:
            def __init__(*a, **k):
                pass

    QTimer = None
from PyQt6.QtGui import QBrush, QColor, QFont, QIcon, QKeyEvent, QKeySequence, QPixmap
try:
    from PyQt6.QtWidgets import (
        QApplication,
        QMainWindow,
        QTreeWidgetItem,
        QLabel,
        QProgressBar,
        QListWidgetItem,
        QListWidget,
        QComboBox,
        QTableWidget,
        QTableWidgetItem,
        QMessageBox,
        QPushButton,
        QCheckBox,
        QSpinBox,
        QLineEdit,
        QInputDialog,
        QTabWidget,
        QWidget,
        QVBoxLayout,
        QHBoxLayout,
        QHeaderView,
        QFormLayout,
        QSizePolicy,
        QScrollArea,
        QFrame,
    )
except Exception:
    from PyQt6.QtWidgets import (
        QApplication,
        QMainWindow,
        QTreeWidgetItem,
        QLabel,
        QProgressBar,
        QListWidgetItem,
        QTableWidgetItem,
        QMessageBox,
        QPushButton,
        QInputDialog,
    )

    class _DummySignal:
        def connect(self, *args, **kwargs):
            return None

    class QComboBox:
        class InsertPolicy:
            NoInsert = 0

        def __init__(self, *args, **kwargs):
            self._items = []
            self._text = ""
            self._editable = False
            self._props = {}
            self.currentTextChanged = _DummySignal()

        def setInsertPolicy(self, *args, **kwargs):
            return None

        def setEditable(self, flag):
            self._editable = flag

        def blockSignals(self, *args, **kwargs):
            return None

        def clear(self):
            self._items.clear()
            if not self._editable:
                self._text = ""

        def addItem(self, text):
            self._items.append(str(text))

        def addItems(self, iterable):
            for item in iterable:
                self.addItem(item)

        def findText(self, text, *args, **kwargs):
            try:
                return self._items.index(str(text))
            except ValueError:
                return -1

        def insertItem(self, index, text):
            self._items.insert(index, str(text))

        def setCurrentText(self, text):
            self._text = str(text)

        def currentText(self):
            return self._text

        def setCurrentIndex(self, index):
            try:
                self._text = self._items[index]
            except Exception:
                self._text = self._items[0] if self._items else ""

        def setProperty(self, key, value):
            self._props[key] = value

        def property(self, key):
            return self._props.get(key)

        def pos(self):
            return 0

    class QSpinBox:
        def __init__(self, *args, **kwargs):
            self._value = 0
            self._props = {}
            self.valueChanged = _DummySignal()

        def setRange(self, *args, **kwargs):
            return None

        def setProperty(self, key, value):
            self._props[key] = value

        def property(self, key):
            return self._props.get(key)

        def setValue(self, value):
            try:
                self._value = int(value)
            except Exception:
                self._value = 0

        def value(self):
            return self._value

        def blockSignals(self, *args, **kwargs):
            return None

        def pos(self):
            return 0

    class QLineEdit:
        def __init__(self, *args, **kwargs):
            self._text = ""
            self._props = {}
            self.textChanged = _DummySignal()

        def setProperty(self, key, value):
            self._props[key] = value

        def property(self, key):
            return self._props.get(key)

        def setText(self, text):
            self._text = str(text)

        def text(self):
            return self._text

        def blockSignals(self, *args, **kwargs):
            return None

        def pos(self):
            return 0

try:
    from PyQt6.QtWidgets import QDialog
except Exception:  # pragma: no cover - used in tests

    class QDialog:
        class DialogCode:
            Accepted = 1
            Rejected = 0


import urllib.request

import app_util
from local_env import LocalUtil
from app_info import APP_NAME, AUTHOR, get_data_dir
import core as _core
from core.gender_ratio import from_percent, to_c as gender_to_c
from core.file_io import write_text_if_changed
# C1 containment: raised when a rename's own replacement rule would rewrite
# other, unrelated identifiers. Every rename handler below catches it and
# shows the refusal instead of corrupting files.
from core.refactor_service import UnsafeRenameError
from suppress_dialog import maybe_exec
try:
    from newproject import NewProject
except Exception:  # pragma: no cover - optional dependency in tests
    class NewProject:
        def __init__(self, *args, **kwargs):
            pass

        def show(self):
            pass

try:
    from exportingwindow import Exporting
except Exception:  # pragma: no cover - optional dependency in tests
    class Exporting:
        def __init__(self, *args, **kwargs):
            pass

        def show(self):
            pass

try:
    from ui.delegates.pokedexitemdelegate import PokedexItemDelegate
except Exception:  # pragma: no cover - optional dependency in tests
    class PokedexItemDelegate:
        def __init__(self, *args, **kwargs):
            pass

        def setEditorData(self, *args, **kwargs):
            pass

        def setModelData(self, *args, **kwargs):
            pass

from ui.ui_mainwindow import Ui_MainWindow
from ui.items_tab_widget import ItemsTabWidget
from ui.trainers_tab_widget import TrainersTabWidget as TrainersTabWidgetUI, _replace_party_declaration
from ui.trainer_class_editor import (
    TrainerClassEditor, write_trainer_class_names, write_money_table,
    write_facility_pic_mapping,
)
from ui.trainer_graphics_tab import TrainerGraphicsTab
from ui.trainer_back_sprite_tab import TrainerBackSpriteTab
from ui.overworld_graphics_tab import OverworldGraphicsTab
from ui.battle_anim_tab import BattleAnimTab
from ui.fame_checker_tab import FameCheckerTab
from ui.encounters_tab import EncountersTab
from ui.pokedex_detail_panel import PokedexDetailPanel
from ui.dex_description_edit import attach_dex_limit_ui
from ui.moves_tab_widget import MovesTabWidget
from ui.abilities_tab_widget import AbilitiesTabWidget
from ui.config_tab_widget import ConfigTabWidget
from ui.text_editor_tab import TextEditorTab


def _plugin_baseline(source_data, key: str):
    """A plugin's data as it stood at load / the last clean save.

    Parsed back from the signature `MainWindow._capture_plugin_signatures`
    keeps, so a writer can tell WHICH entries and fields the user changed
    instead of rewriting everything it knows about. None when no snapshot
    exists (the caller then treats everything as changed).
    """
    try:
        plugin = source_data.data.get(key)
        sig = getattr(plugin, "_load_signature", None)
        return json.loads(sig) if sig else None
    except Exception:
        return None


def _json_norm(value):
    """*value* as the baseline snapshot holds it (tuples become lists, keys
    sorted), so it can be compared with `_plugin_baseline` data."""
    try:
        return json.loads(json.dumps(
            value, sort_keys=True,
            default=lambda v: f"__nonjson_{type(v).__name__}__"))
    except Exception:
        return value


def _c_value_end(line: str, start: int):
    """Index just past the C initialiser value that begins at *start*.

    Stops at the first top-level ``,``, an unmatched closing bracket or a
    comment, so whatever follows the value on the same line (a comment, a
    second ``.field = x,``) is kept. Returns None when the value does not end
    on this line (a multi-line value), which the caller must not rewrite as
    if it did.
    """
    depth = 0
    quote = None
    i = start
    n = len(line)
    while i < n:
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in "({[":
            depth += 1
        elif ch in ")}]":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch == "," or line.startswith("//", i)
                             or line.startswith("/*", i)):
            break
        elif ch in "\r\n":
            break
        i += 1
    if depth != 0:
        return None
    # A value with nothing after it on the line: trim trailing blanks and a
    # macro continuation so they stay where they were.
    j = i
    while j > start and line[j - 1] in " \t\\":
        j -= 1
    return j


def _record_ability_write_failure(owner, path: str) -> None:
    """Record a failed abilities header write for the save's report."""
    failures = getattr(owner, "_write_failures", None)
    if failures is None:
        failures = owner._write_failures = []
    failures.append(
        f"Abilities: {os.path.basename(path)} could not be written. Your "
        f"ability edits are still in the editor - save again once the "
        f"problem is fixed.")


def _select_or_add(combo, value) -> None:
    """Select the entry holding *value* in *combo*; when the list lacks it,
    add an entry for it first, so the stored value is shown and kept rather
    than replaced by the first entry. A falsy value selects the first entry."""
    if not value:
        if combo.count():
            combo.setCurrentIndex(0)
        return
    idx = combo.findData(value)
    if idx < 0:
        combo.addItem(str(value), value)
        idx = combo.count() - 1
    combo.setCurrentIndex(idx)


def _kept_text_note(kept, limit: int = 10) -> str:
    """Confirm-box text listing game-text lines (dialogue, dex entries,
    battle messages) a rename will leave as they are."""
    if not kept:
        return ""
    lines = "\n".join(f"  {f}:{n}  {t.strip()}" for f, n, t in kept[:limit])
    more = (f"\n  …and {len(kept) - limit} more" if len(kept) > limit else "")
    return (f"\n\nLeft unchanged (dialogue / game text): {len(kept)} line(s) "
            f"still say the old name. Edit them yourself if you want them "
            f"changed.\n" + lines + more)


class MainWindow(QMainWindow):
    # (duplicate removed) _open_crashlogs_folder is defined earlier in this class
    loadAndSaveProjectSignal = pyqtSignal(dict)
    logSignal = pyqtSignal(str)
    # Emitted when a logical section (species, pokedex, items, moves, ...)
    # changes its unsaved-edits state. The unified window listens so it can
    # overlay a small amber dot on the matching sidebar icon.
    sectionDirtyChanged = pyqtSignal(str, bool)
    open_in_eventide_signal = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)

        # Initialize UI
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)
        # Both dex lists are reordered by dragging, and the order of a dex
        # lives ONLY in the list -- saving walks it row by row. So the lists
        # have to own their own drops. This runs before anything is connected
        # to them or lays them out, because it replaces the widgets.
        for _dex_list in ("list_pokedex_national", "list_pokedex_regional"):
            try:
                self._promote_dex_list(_dex_list)
            except Exception:
                logging.getLogger(__name__).exception(
                    "could not promote %s; drag-reorder stays unsafe",
                    _dex_list)
        # Install diagnostics logging filter
        try:
            from diagnostics import install_global_filter

            install_global_filter()
        except Exception:
            pass
        # Make the gender slider show percent (0-100) to users instead of engine 0-255
        try:
            self.ui.gender_ratio.setMaximum(100)
            self.ui.gender_ratio.setSingleStep(1)
            self.ui.gender_ratio.setPageStep(10)
        except Exception:
            pass
        self.ui.logOutput.setFont(QFont("Source Code Pro", 11))
        # Ensure Pokémon data tabs start enabled so new data can be entered
        self.ui.tab_pokemon_data.setEnabled(True)

        # Max characters per Pokédex line; updated from header after project load
        self.description_max_chars_per_line = 48

        # Info-tab front-pic state (see _update_species_info_sprites).
        # Remembered so _on_sprite_palette_changed can reskin in place
        # when the Graphics tab edits our species' palette.
        self._info_front_species: str = ""
        self._info_front_path: str = ""
        # Subscribe to the cross-tab palette bus so viewer labels that
        # live directly on MainWindow (Info tab front pic, species tree,
        # starter sprites, animated icons) pick up unsaved edits.
        try:
            from core.sprite_palette_bus import get_bus as _spbus
            _spbus().palette_changed.connect(
                self._on_sprite_palette_changed
            )
        except Exception:
            pass

        # Reset buttons for discarding tab-specific edits still in memory
        self.reset_species_button = QPushButton("\u21bb Reset")
        self.reset_pokedex_button = QPushButton("\u21bb Reset to Vanilla")
        self.reset_starters_button = QPushButton("\u21bb Reset to Vanilla")

        # Insert the buttons into their respective tab layouts
        self.ui.tab_pokemon_grid.addWidget(self.reset_species_button, 1, 1, 1, 1)
        self.ui.tab_pokedex_grid.addWidget(self.reset_pokedex_button, 2, 1, 1, 1)
        self.ui.tab_starters_grid.addWidget(self.reset_starters_button, 1, 0, 1, 3)

        # Connect reset buttons
        self.reset_species_button.clicked.connect(self.reset_current_species_view)
        self.reset_pokedex_button.clicked.connect(
            lambda: self.reset_to_vanilla("pokedex")
        )
        self.reset_starters_button.clicked.connect(
            lambda: self.reset_to_vanilla("starters")
        )

        # ── Premium Items Editor ──────────────────────────────────────────────
        # Remove the old spreadsheet-style QTableWidget and replace with the
        # new left-list + right-detail panel widget.
        self.ui.tab_items_grid.removeWidget(self.ui.items_table)
        self.ui.items_table.hide()
        self.ui.items_table.deleteLater()

        self.items_editor = ItemsTabWidget()
        self.ui.tab_items_grid.addWidget(self.items_editor, 0, 0, 1, 1)
        self.items_editor.item_modified.connect(self._on_item_edited)
        # The items editor's QListWidget carries its own QSS, so install the
        # amber-dirty delegate to paint the tint under edited rows.
        try:
            _il = getattr(self.items_editor, "_list", None)
            if _il is not None:
                self._install_dirty_delegate(_il)
        except Exception:
            pass
        self.items_editor.reset_requested.connect(lambda: self.reset_to_vanilla("items"))
        self.items_editor.rename_requested.connect(self._on_item_rename)

        # ── Trainers editor ──────────────────────────────────────────────────
        # Remove the old spreadsheet-style QTableWidget the same way items_table
        # was removed — otherwise its header row stays visible behind the new widget.
        self.ui.tab_trainers_grid.removeWidget(self.ui.trainers_table)
        self.ui.trainers_table.hide()
        self.ui.trainers_table.deleteLater()

        self.trainers_editor = TrainersTabWidgetUI()
        # Dirty-flag wiring: amber row on edited trainer + trainers sidebar
        # dot + title-bar asterisk. All three trainer sub-tabs (Trainers /
        # Trainer Classes / Graphics) share the single "trainers" section
        # icon, which is mapped via `_section_to_page` in UnifiedMainWindow.
        self.trainers_editor.changed.connect(self._on_trainer_edited)
        self.trainers_editor.rename_requested.connect(self._on_trainer_rename_from_panel)

        self.trainer_class_editor = TrainerClassEditor()
        self.trainer_class_editor.changed.connect(self._on_trainer_class_edited)
        # Amber-tint delegate on the class list: unlike the Trainers tab
        # which has its own custom delegate, this list uses the stock one
        # so we can stack the shared _DirtyDelegate on top.
        try:
            _tcl = getattr(self.trainer_class_editor, "_list", None)
            if _tcl is not None:
                self._install_dirty_delegate(_tcl)
        except Exception:
            pass
        # Live-push pending class-name renames into the sibling Trainers
        # editor so the trainer list and detail panel reflect them without
        # requiring save.
        self.trainer_class_editor.class_name_edited.connect(
            self.trainers_editor.apply_class_name
        )

        self.trainer_graphics_tab = TrainerGraphicsTab()
        self.trainer_graphics_tab.modified.connect(self._on_trainer_graphics_edited)

        self.trainer_back_sprite_tab = TrainerBackSpriteTab()
        self.trainer_back_sprite_tab.modified.connect(self._on_trainer_graphics_edited)

        # Tab switcher: Trainers / Trainer Classes / Graphics
        _TRAINER_TAB_SS = """
QTabWidget::pane {
    border: 1px solid #2e2e2e;
    background: #1a1a1a;
    border-radius: 0px;
}
QTabBar::tab {
    background: #222222;
    color: #777777;
    padding: 6px 18px;
    border: 1px solid #2e2e2e;
    border-bottom: none;
    margin-right: 2px;
    font-size: 11px;
}
QTabBar::tab:selected {
    background: #1a1a1a;
    color: #dddddd;
    border-bottom: 1px solid #1a1a1a;
}
QTabBar::tab:hover:!selected {
    background: #282828;
    color: #aaaaaa;
}
"""
        self._trainers_tab_switcher = QTabWidget()
        self._trainers_tab_switcher.setStyleSheet(_TRAINER_TAB_SS)
        self._trainers_tab_switcher.setDocumentMode(True)
        self._trainers_tab_switcher.addTab(self.trainers_editor, "Trainers")
        self._trainers_tab_switcher.addTab(self.trainer_class_editor, "Trainer Classes")
        self._trainers_tab_switcher.addTab(self.trainer_graphics_tab, "Graphics")
        self._trainers_tab_switcher.addTab(self.trainer_back_sprite_tab, "Back Sprites")
        self.ui.tab_trainers_grid.addWidget(self._trainers_tab_switcher, 0, 0, 1, 1)

        # Initialize instance variables
        self.project_info = None
        self.source_data = None
        self.plugin = None
        self.local_util = None
        self.previous_main_tab = self.ui.mainTabs.currentIndex()
        self.previous_selected_species = None
        self.previous_selected_form = None
        # Map type constants to their indices once the combo boxes are populated
        self.type_index_map: dict[str, int] = {}
        # Guard against re-entrant selection handlers
        self._is_updating_selection = False

        # Loading guard — while > 0, the auto-connected `_dirty` lambda is
        # suppressed so programmatic widget population (loading a species,
        # switching tabs, refreshing lists) doesn't falsely mark the window
        # modified. This is a counter, not a boolean, so nested loads don't
        # clear the guard early. Use `self._loading_guard()` as a context
        # manager around any code that programmatically sets widget values.
        self._loading_depth = 0

        # Initialize status bar widgets
        self.statusbar_progressbar = QProgressBar()
        self.statusbar_progressbar.setMaximum(100)
        self.statusbar_progressbar.setMaximumWidth(100)
        self.statusbar_project_label = QLabel("Unknown Project Type")
        self.ui.statusbar.addPermanentWidget(self.statusbar_progressbar, 0)
        self.ui.statusbar.addPermanentWidget(self.statusbar_project_label, 0)

        # Tab indices
        self.items_tab_index = self.ui.mainTabs.indexOf(self.ui.tab_items)
        self.trainers_tab_index = self.ui.mainTabs.indexOf(self.ui.tab_trainers)
        self.previous_pokemon_tab = self.ui.tab_pokemon_data.currentIndex()

        # Add a global Moves editor main tab
        try:
            self.ui.moves_widget = MovesTabWidget()
            self.ui.moves_widget.data_changed.connect(self._on_move_edited)
            # The moves list ships its own QSS that overrides per-item brushes,
            # so install the dirty-highlight delegate to paint amber under
            # edited rows.
            _ml = getattr(self.ui.moves_widget, "_list", None)
            if _ml is not None:
                self._install_dirty_delegate(_ml)
            self.ui.moves_widget.rename_requested.connect(self._on_move_rename)
            self.ui.moves_widget.distribution_requested.connect(
                self._open_move_distribution)
            self.ui.mainTabs.addTab(self.ui.moves_widget, "Moves")
            self.moves_main_tab_index = self.ui.mainTabs.indexOf(self.ui.moves_widget)
        except Exception:
            self.moves_main_tab_index = -1

        # Add a global Abilities editor tab
        try:
            self.abilities_tab = AbilitiesTabWidget()
            # Dirty-flag wiring: amber row on edited ability + sidebar dot.
            # The abilities list ships its own QSS like moves/items, so the
            # delegate-based tint is required to see dirty rows.
            self.abilities_tab.data_changed.connect(self._on_ability_edited)
            _al = getattr(self.abilities_tab, "_list", None)
            if _al is not None:
                self._install_dirty_delegate(_al)
            self.abilities_tab.data_changed.connect(self._refresh_ability_combos)
            self.abilities_tab.rename_requested.connect(self._on_ability_rename)
            self.abilities_tab.species_jump_requested.connect(self._jump_to_species)
        except Exception as e:
            self.abilities_tab = None
            print(f"[AbilitiesEditor] Failed to create: {e}")

        # ── Overworld Graphics tab (top-level) ──────────────────────────────
        try:
            self.overworld_graphics_tab = OverworldGraphicsTab()
            self.overworld_graphics_tab.modified.connect(
                lambda: (
                    self.setWindowModified(True),
                    self.sectionDirtyChanged.emit("overworld", True),
                )
            )
            self.ui.mainTabs.addTab(self.overworld_graphics_tab, "Overworld GFX")
            self.overworld_gfx_tab_index = self.ui.mainTabs.indexOf(
                self.overworld_graphics_tab
            )
        except Exception:
            self.overworld_gfx_tab_index = -1

        # ── Battle Animations tab (top-level) ───────────────────────────────
        try:
            _ba_res = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "res", "images",
            )
            self.battle_anim_tab = BattleAnimTab(_ba_res)
            self.battle_anim_tab.modified.connect(
                lambda: (
                    self.setWindowModified(True),
                    self.sectionDirtyChanged.emit("battle_anim", True),
                )
            )
            self.ui.mainTabs.addTab(self.battle_anim_tab, "Battle Anims")
            self.battle_anim_tab_index = self.ui.mainTabs.indexOf(
                self.battle_anim_tab
            )
        except Exception:
            self.battle_anim_tab_index = -1

        # ── Fame Checker page ────────────────────────────────────────────────
        # Built here, but NOT added to mainTabs — UnifiedMainWindow adopts it as
        # a toolbar page. See _sync_fame_checker_tab().
        try:
            self.fame_checker_tab = FameCheckerTab()
        except Exception:
            self.fame_checker_tab = None
        self.fame_checker_supported = False

        # ── Wild Encounters page ─────────────────────────────────────────────
        # Same adoption pattern as Fame Checker: built here, shown as a toolbar
        # page by UnifiedMainWindow. See _sync_encounters_tab().
        try:
            self.encounters_tab = EncountersTab(self)
        except Exception:
            self.encounters_tab = None
        self.encounters_supported = False

        # ── Config tab ───────────────────────────────────────────────────────
        self.config_tab = ConfigTabWidget(self.ui.tab_config)
        self.ui.tab_config_grid.addWidget(self.config_tab, 0, 0, 1, 1)
        self.config_tab.modified.connect(lambda: self.setWindowModified(True))

        # ── Text Editor tab (replaces old UI Settings) ───────────────────────
        self.ui_tab = TextEditorTab(self.ui.tab_ui)
        self.ui.tab_ui_grid.addWidget(self.ui_tab, 0, 0, 1, 1)
        self.ui_tab.modified.connect(lambda: self.setWindowModified(True))

        # Build the 4-tab learnset editor inside the Pokémon "Moves" sub-tab.
        self.learnset_methods = ["LEVEL", "TM", "HM", "TUTOR", "EGG"]
        self.learnset_move_options = []
        self.learnset_tmhm_options = []
        self.learnset_tmhm_move_map: dict = {}   # "TM06" -> "MOVE_TOXIC"
        self.learnset_tutor_moves: list = []      # all known tutor move constants
        self._learnset_cache_valid = False        # invalidated on data load
        self._level_up_readers = None             # core.learnset_limits
        self._build_learnset_ui()

        # ── Species info tab enhancements ─────────────────────────────────────
        self._setup_species_info_enhancements()

        # ── Pokédex tab: add detail panel ─────────────────────────────────────
        self._setup_pokedex_tab()

        # ── Graphics tab: REPLACED by GraphicsTabWidget ───────────────────────
        self._current_species_gfx_folder: str = ""
        try:
            from ui.graphics_tab_widget import GraphicsTabWidget
            # Hide the legacy sprite buttons (keep alive — other code
            # still writes stylesheets to them harmlessly).
            _sink = QWidget(self.ui.tab_pokemon_graphics)
            _sink.hide()
            for _name in ("frontPic_0", "frontPic_1", "backPic", "iconPic",
                          "footprintPic", "label_33", "label_34", "label_51",
                          "label_52"):
                _w = getattr(self.ui, _name, None)
                if _w is not None:
                    _w.setParent(_sink)
            # Also stash the animated icon label if _setup_species_info
            # replaced iconPic earlier with it.
            _anim = getattr(self, "_icon_anim_lbl", None)
            if _anim is not None:
                _anim.setParent(_sink)
            # Remove the old formLayout_2 from the grid so it doesn't overlap
            try:
                self.ui.tab_pokemon_graphics_grid.removeItem(self.ui.formLayout_2)
            except Exception:
                pass
            # Build the new Graphics widget (its own res folder)
            _res_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "res", "images",
            )
            self.graphics_tab_widget = GraphicsTabWidget(_res_dir)
            self.graphics_tab_widget.modified.connect(
                self._on_species_field_edited
            )
            self.graphics_tab_widget.item_anim_positions_applied.connect(
                self._on_item_anim_positions_applied
            )
            self.graphics_tab_widget.set_species_navigation(
                self._item_anim_species_list, self._item_anim_front_path
            )
            self.ui.tab_pokemon_graphics_grid.addWidget(
                self.graphics_tab_widget, 0, 0, 1, 1
            )
        except Exception as _e:
            logging.exception("Failed to build GraphicsTabWidget: %s", _e)
            self.graphics_tab_widget = None

        # ── Cry tab: next to Graphics ─────────────────────────────────────────
        self.cry_tab = None
        try:
            from ui.cry_tab import CryTab
            self.cry_tab = CryTab()
            self.cry_tab.modified.connect(self._on_species_field_edited)
            _tabs = self.ui.tab_pokemon_data
            _tabs.insertTab(_tabs.indexOf(self.ui.tab_pokemon_graphics) + 1,
                            self.cry_tab, "Cry")
        except Exception as _e:
            logging.exception("Failed to build the Cry tab: %s", _e)

        # ── Evo Family tab: the Evolutions editor (first page, unchanged
        # widgets) followed by the Family Balance Assistant's pages. It takes
        # the Evolutions tab's place. Family settings are saved by Save.
        self.family_tab = None
        try:
            from ui.family_tab import FamilyTab
            self.family_tab = FamilyTab(
                self._species_json_entries,
                lambda: getattr(self, "source_data", None),
                before_read=self._flush_species_page_for_json,
                apply_suggestions=self._apply_family_suggestions,
                open_species=self._open_species_from_family,
                describe_move=self._move_tooltip,
                move_combo=self._family_move_combo)
            self.family_tab.modified.connect(self._on_family_settings_edited)
            self.family_tab.eggSpeciesChanged.connect(
                self._on_egg_species_changed_elsewhere)
            _tabs = self.ui.tab_pokemon_data
            _evos = self.ui.tab_pokemon_evos
            _at = _tabs.indexOf(_evos)
            _tabs.removeTab(_at)
            self.family_tab.add_leading_page(_evos, "Evolutions")
            _tabs.insertTab(_at, self.family_tab, "Evo Family")
        except Exception as _e:
            logging.exception("Failed to build the Evo Family tab: %s", _e)
            self.family_tab = None

        # "Normalize this species…" button on the Info (main) tab. Hidden unless
        # the selected species is a multi-form mon that can be collapsed.
        self._normalize_btn = None
        try:
            self._normalize_btn = QPushButton("Normalize this species…")
            self._normalize_btn.setToolTip(
                "Collapse this multi-form species (Unown, Deoxys, Castform) down "
                "to ONE normal, editable sprite and stop it producing different "
                "forms. Edits the game source; rebuild afterward.")
            self._normalize_btn.setStyleSheet("QPushButton { color: #ffb74d; }")
            self._normalize_btn.setVisible(False)
            self._normalize_btn.clicked.connect(self._on_normalize_species)
            _ig = self.ui.tab_pokemon_info_grid
            _ig.addWidget(self._normalize_btn, _ig.rowCount(), 0,
                          1, max(1, _ig.columnCount()))
        except Exception:
            logging.exception("Failed to add Normalize button")
            self._normalize_btn = None

        # A setting of the app, not of the species: it never marks anything
        # as changed.
        self._cry_on_select = QCheckBox("Play the cry when I select a Pokémon")
        self._cry_on_select.setToolTip(
            "Clicking a Pokémon in the list, or moving to it with the arrow "
            "keys, plays its cry.")
        self._cry_on_select.setChecked(self._app_settings().value(
            "pokemon/play_cry_on_select", True, type=bool))
        self._cry_on_select.toggled.connect(
            lambda on: self._app_settings().setValue(
                "pokemon/play_cry_on_select", on))
        _ig = self.ui.tab_pokemon_info_grid
        _ig.addWidget(self._cry_on_select, _ig.rowCount(), 0,
                      1, max(1, _ig.columnCount()))
        # A short wait, so holding an arrow key plays only where it stops.
        self._cry_select_timer = QTimer(self)
        self._cry_select_timer.setSingleShot(True)
        self._cry_select_timer.setInterval(120)
        self._cry_select_timer.timeout.connect(
            lambda: self._play_cry_of_current_species())
        self.ui.tree_pokemon.itemSelectionChanged.connect(
            self._on_species_picked)

        # ── Stat Balance Assistant (advisory, read-only) ─────────────────
        # Sits under the six Base Stats inputs. Its widgets belong to the
        # panel object, NOT to self.ui, so the blanket _dirty auto-wiring
        # below never connects to them: choosing a tier/role there is
        # editor metadata (PorySuite data folder), never a species edit,
        # and must never mark the window modified.
        self._stat_balance_panel = None
        try:
            from ui.stat_balance_panel import StatBalancePanel
            self._stat_balance_panel = StatBalancePanel()
            self.ui.formLayout_baseStats.addRow(self._stat_balance_panel)
            for _w in (self.ui.base_hp, self.ui.base_atk, self.ui.base_def,
                       self.ui.base_spatk, self.ui.base_spdef,
                       self.ui.base_speed):
                _w.valueChanged.connect(self._refresh_stat_balance_stats)
        except Exception:
            logging.exception("Failed to add the Stat Balance panel")
            self._stat_balance_panel = None

        # ── "Suggest EV Yield…" (advisory, preview-first) ────────────────
        # Lives inside the EV Yield group, right under the six controls it
        # advises on. Kept OFF self.ui so the blanket _dirty auto-wiring
        # never connects to it; nothing changes unless the user clicks
        # Apply in the preview, and Apply writes through the ordinary EV
        # spinboxes exactly like typing (same dirty/save behavior).
        # NOTE: QPushButton comes from the module-level import. A local
        # "from PyQt6.QtWidgets import QPushButton" here would make the
        # name local to ALL of __init__ and crash the earlier
        # reset_species_button line with UnboundLocalError — that exact
        # crash shipped on 2026-11-22 and killed every launch.
        self._ev_suggest_btn = None
        try:
            self._ev_suggest_btn = QPushButton("Suggest EV Yield…")
            self._ev_suggest_btn.setToolTip(
                "<qt style='white-space:normal'>Recommends the EVs this "
                "creature awards when defeated, from its stats, its place "
                "in the project's evolution lines and authentic vanilla "
                "Gen 3 patterns. Preview only — nothing changes unless "
                "you apply it.</qt>")
            self._ev_suggest_btn.clicked.connect(self._on_suggest_ev_yield)
            self.ui.formLayout_evYield.addRow(self._ev_suggest_btn)
        except Exception:
            logging.exception("Failed to add the Suggest EV Yield button")
            self._ev_suggest_btn = None

        # Monitor tab changes
        self.ui.mainTabs.currentChanged.connect(self.on_main_tab_changed)
        self.ui.tab_pokemon_data.currentChanged.connect(self.on_pokemon_tab_changed)
        self.ui.trainers_table.itemChanged.connect(lambda *_: self.setWindowModified(True))
        self.ui.trainers_table.cellDoubleClicked.connect(self._on_trainer_cell_double_clicked)

        # Connect signals to slots
        self.loadAndSaveProjectSignal.connect(self.load_save_data)
        self.logSignal.connect(self.log)

        # Connect File menu actions
        self.ui.actionOpen_Plugins_Folder.triggered.connect(self._open_plugins_folder)
        self.ui.action_Open.triggered.connect(self._open_project_dialog)

        # Add "Open Project Folder" to File menu
        from PyQt6.QtGui import QAction as _QAction
        self._open_project_folder_action = _QAction("Open Project Folder", self)
        self._open_project_folder_action.triggered.connect(self._open_project_folder)
        self.ui.menuFile.addSeparator()
        self.ui.menuFile.addAction(self._open_project_folder_action)

        # Add "Open in EVENTide" to File menu
        self._open_eventide_action = _QAction("Open in EVENTide", self)
        self._open_eventide_action.setToolTip(
            "Open this project in EVENTide for map, layout,\n"
            "region map, and event editing."
        )
        self._open_eventide_action.setEnabled(False)
        self._open_eventide_action.triggered.connect(self._open_in_eventide)
        self.ui.menuFile.addAction(self._open_eventide_action)

        self.ui.menuFile.addSeparator()

        # Add "Refresh" to File menu — reloads all data and clears sprite caches
        self._refresh_action = _QAction("Refresh", self)
        self._refresh_action.setShortcut("F5")
        self._refresh_action.setToolTip(
            "Reload all data and graphics from disk.\n"
            "Use this after swapping sprite/icon files outside of PorySuite."
        )
        self._refresh_action.setEnabled(False)   # enabled once a project is loaded
        self._refresh_action.triggered.connect(self._refresh_project)
        self.ui.menuFile.addAction(self._refresh_action)

        # ── Git menu ─────────────────────────────────────────────────────────
        from PyQt6.QtWidgets import QMenu as _QMenu, QLabel as _QLabel
        self._git_menu = _QMenu("&Git", self)
        self.ui.menubar.insertMenu(
            self.ui.menuTools.menuAction(), self._git_menu
        )

        # ── Git Panel (main entry point) ──────────────────────────────────────
        self._git_panel_action = _QAction("Git Panel…", self)
        self._git_panel_action.setShortcut("Ctrl+Shift+G")
        self._git_panel_action.setToolTip(
            "Open the Git panel — pull, push, commit, branches, stash, history,\n"
            "and remote configuration, all in one window with full descriptions."
        )
        self._git_panel_action.setEnabled(False)
        self._git_panel_action.triggered.connect(self._open_git_panel)
        self._git_menu.addAction(self._git_panel_action)

        self._git_menu.addSeparator()

        # ── Quick-access keyboard shortcuts (no panel needed) ─────────────────
        self._pull_upstream_action = _QAction("Pull from Upstream", self)
        self._pull_upstream_action.setShortcut("Ctrl+Shift+L")
        self._pull_upstream_action.setEnabled(False)
        self._pull_upstream_action.triggered.connect(
            lambda: self._git_pull(use_upstream=True)
        )
        self._git_menu.addAction(self._pull_upstream_action)

        self._pull_origin_action = _QAction("Pull from origin", self)
        self._pull_origin_action.setEnabled(False)
        self._pull_origin_action.triggered.connect(self._git_pull)
        self._git_menu.addAction(self._pull_origin_action)

        self._push_action = _QAction("Push to origin", self)
        self._push_action.setShortcut("Ctrl+Shift+U")
        self._push_action.setEnabled(False)
        self._push_action.triggered.connect(self._git_push)
        self._git_menu.addAction(self._push_action)

        self._git_commit_action = _QAction("Commit…", self)
        self._git_commit_action.setShortcut("Ctrl+Shift+K")
        self._git_commit_action.setEnabled(False)
        self._git_commit_action.triggered.connect(self._git_commit)
        self._git_menu.addAction(self._git_commit_action)

        self._git_menu.addSeparator()

        self._git_configure_remotes_action = _QAction("Configure Remotes…", self)
        self._git_configure_remotes_action.setToolTip(
            "Set origin and upstream URLs, manage saved remotes.")
        self._git_configure_remotes_action.setEnabled(False)
        self._git_configure_remotes_action.triggered.connect(
            lambda: self._open_git_panel(page="remotes"))
        self._git_menu.addAction(self._git_configure_remotes_action)

        # Keep these stubs so _git_set_all_enabled doesn't break
        self._git_configure_action  = _QAction("", self)
        self._git_status_action     = _QAction("", self)
        self._git_new_branch_action = _QAction("", self)
        self._git_stash_action      = _QAction("", self)
        self._git_pop_stash_action  = _QAction("", self)
        self._git_log_action        = _QAction("", self)
        self._pull_menu             = _QMenu("", self)  # kept for _populate_pull_menu_branches

        # ── Git status bar (permanent right-side label) ───────────────────────
        self._git_bar_label = _QLabel("")
        self._git_bar_label.setObjectName("git_status_bar")
        self._git_bar_label.setStyleSheet("color: #888; margin-right: 8px;")
        self._git_bar_label.setCursor(
            __import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.CursorShape.PointingHandCursor
        )
        self._git_bar_label.mousePressEvent = lambda _e: self._open_git_panel()
        self.statusBar().addPermanentWidget(self._git_bar_label)

        # Remove BPS export from Project menu (not relevant for decomp projects)
        try:
            self.ui.menuProject.removeAction(self.ui.actionExport_to_Patch_bps)
        except Exception:
            pass

        # Add Make / Make Modern to Project menu
        self.ui.menuProject.addSeparator()
        self._make_action = _QAction("Make (Build ROM)", self)
        self._make_action.setShortcut("Ctrl+M")
        self._make_action.triggered.connect(lambda: self._run_make([]))
        self._make_modern_action = _QAction("Make Modern", self)
        self._make_modern_action.setShortcut("Ctrl+Shift+M")
        self._make_modern_action.triggered.connect(lambda: self._run_make(["MODERN=1"]))
        self.ui.menuProject.addAction(self._make_action)
        self.ui.menuProject.addAction(self._make_modern_action)

        # Add Settings action to Tools menu
        try:
            from settingsdialog import SettingsDialog

            self._settings_action = _QAction("Settings...", self)
            self._settings_action.triggered.connect(lambda: SettingsDialog(self).exec())
            try:
                self.ui.menuTools.addSeparator()
                self.ui.menuTools.addAction(self._settings_action)
            except Exception:
                pass
        except Exception:
            pass

        try:
            self._build_egg_species_row()
        except Exception:
            logging.exception("could not build the Egg species row")

        # Install event filters
        self.ui.species_description.installEventFilter(self)
        self.ui.held_item_common.installEventFilter(self)
        self.ui.held_item_rare.installEventFilter(self)
        self.ui.evo_species.installEventFilter(self)
        self.ui.starter1_species.installEventFilter(self)
        self.ui.starter1_item.installEventFilter(self)
        self.ui.starter2_species.installEventFilter(self)
        self.ui.starter2_item.installEventFilter(self)
        self.ui.starter3_species.installEventFilter(self)
        self.ui.starter3_item.installEventFilter(self)

        # ── Structural dirty-marking for ALL editable widgets ────────────────
        # Instead of connecting each widget individually (whack-a-mole), we
        # iterate every QComboBox, QSpinBox, QDoubleSpinBox, QSlider, QLineEdit,
        # and QTextEdit in the UI form and connect the appropriate change signal
        # to setWindowModified(True). This catches everything — starters, stats,
        # EVs, types, held items, abilities, egg groups, catch rate, etc.
        from PyQt6.QtWidgets import (QComboBox, QSpinBox, QDoubleSpinBox,
                                      QSlider, QLineEdit, QTextEdit, QPlainTextEdit)
        # The dirty marker no-ops while a load is in progress. Programmatic
        # setValue/setText/setCurrentIndex during species switching, tab load,
        # etc. fires widget change signals — without this guard those would
        # falsely mark the project modified just for viewing data.
        def _dirty(*_a):
            if self._loading_depth > 0:
                return
            self._on_species_field_edited()
        # Starter widgets get their own handler so changes light up the
        # Starters sidebar dot, not the Pokemon dot.
        _STARTER_PREFIXES = ("starter1_", "starter2_", "starter3_")
        # Display-only / non-field widgets that are NOT user-editable species
        # fields. Connecting their change signals to _dirty falsely marks the
        # currently-selected species dirty:
        #   * logOutput — every self.log() line (e.g. pre-build Make output)
        #     would light up the current species amber.
        #   * the search/filter boxes — TYPING A SEARCH is not an edit, but each
        #     keystroke fired _dirty and painted the selected species amber
        #     (you'd only notice once the row was filtered out and back in).
        _NON_FIELD_TEXT_WIDGETS = {
            "logOutput",
            "species_search",
            "pokedex_national_search",
            "pokedex_regional_search",
        }
        for attr_name in dir(self.ui):
            if attr_name.startswith('_'):
                continue
            if any(attr_name.startswith(p) for p in _STARTER_PREFIXES):
                continue  # handled separately below
            if attr_name in _NON_FIELD_TEXT_WIDGETS:
                continue  # display-only log / console widgets
            w = getattr(self.ui, attr_name, None)
            if w is None:
                continue
            try:
                if isinstance(w, (QSpinBox, QDoubleSpinBox)):
                    w.valueChanged.connect(_dirty)
                elif isinstance(w, QSlider):
                    w.valueChanged.connect(_dirty)
                elif isinstance(w, QComboBox):
                    w.currentIndexChanged.connect(_dirty)
                elif isinstance(w, QLineEdit):
                    w.textChanged.connect(_dirty)
                elif isinstance(w, (QTextEdit, QPlainTextEdit)):
                    w.textChanged.connect(_dirty)
            except Exception:
                pass  # some attrs aren't real widgets

        # ── Starter-specific dirty connections ───────────────────────────────
        # Each starter combo/spinbox fires _on_starter_edited(idx) instead of
        # _on_species_field_edited, so only the Starters sidebar dot lights up
        # and only the edited starter's groupbox turns amber.
        _STARTER_FIELDS = [
            ("starter1_species", 0), ("starter1_level", 0),
            ("starter1_item",    0), ("starter1_move",  0),
            ("starter2_species", 1), ("starter2_level", 1),
            ("starter2_item",    1), ("starter2_move",  1),
            ("starter3_species", 2), ("starter3_level", 2),
            ("starter3_item",    2), ("starter3_move",  2),
        ]
        for _sf, _si in _STARTER_FIELDS:
            _sw = getattr(self.ui, _sf, None)
            if _sw is None:
                continue
            try:
                if isinstance(_sw, (QSpinBox, QDoubleSpinBox)):
                    _sw.valueChanged.connect(
                        lambda *_, i=_si: self._on_starter_edited(i))
                elif isinstance(_sw, QComboBox):
                    _sw.currentIndexChanged.connect(
                        lambda *_, i=_si: self._on_starter_edited(i))
            except Exception:
                pass

        # Connect selection change signals
        self.ui.tree_pokemon.itemSelectionChanged.connect(self.update_tree_pokemon)
        # Right-click menu on the species tree: Add Form (base) / Delete Form (form)
        try:
            self.ui.tree_pokemon.setContextMenuPolicy(
                Qt.ContextMenuPolicy.CustomContextMenu)
            self.ui.tree_pokemon.customContextMenuRequested.connect(
                self._pokemon_tree_context_menu)
        except Exception:
            pass
        # In-page form selector bar above the species editor tabs.
        try:
            self._setup_form_bar()
        except Exception:
            logging.getLogger(__name__).exception("form bar setup failed")
        # React to changes in species flags (e.g. Genderless)
        try:
            self.ui.species_flags.itemChanged.connect(self.on_species_flag_changed)
        except Exception:
            pass
        self.ui.list_pokedex_national.itemSelectionChanged.connect(
            self.update_pokedex_entry
        )
        self.ui.list_pokedex_regional.itemSelectionChanged.connect(
            self.update_pokedex_entry
        )
        # Search boxes above the Species tree and the two Pokédex lists.
        try:
            self.ui.species_search.textChanged.connect(self._filter_species_tree)
            self.ui.pokedex_national_search.textChanged.connect(
                lambda t: self._filter_list_widget(self.ui.list_pokedex_national, t))
            self.ui.pokedex_regional_search.textChanged.connect(
                lambda t: self._filter_list_widget(self.ui.list_pokedex_regional, t))
        except Exception:
            logging.getLogger(__name__).exception("search box wiring failed")
        # Export / Import buttons under the species list (the same commands
        # as Tools > Export / Import Species Data and the list's right-click).
        try:
            self._build_species_json_buttons()
        except Exception:
            logging.getLogger(__name__).exception(
                "species JSON buttons could not be added")
        # Drag-to-reorder on either dex list. This used to hang off the
        # internal model's rowsMoved signal, which a dropped row never emits
        # — so neither the reorder nor the dirty marking was reliable. The
        # promoted lists ask here instead, and the move is made below.
        for _name in ("list_pokedex_national", "list_pokedex_regional"):
            try:
                _lst = getattr(self.ui, _name)
                _lst.rows_move_requested.connect(
                    lambda rows, dest, lst=_lst:
                    self._on_dex_rows_move_requested(lst, rows, dest)
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    "drag-reorder wiring failed for %s", _name)
        self.ui.tab_pokemon_data.currentChanged.connect(self.refresh_current_species)
        self.ui.evolutions.itemSelectionChanged.connect(self.update_evolutions)
        self.ui.pushButton_7.clicked.connect(self.add_evolution)
        self.ui.evoDeleteButton.clicked.connect(self.delete_evolution)
        self.ui.evo_species.currentTextChanged.connect(self.edit_evolution)
        self.ui.evo_method.currentIndexChanged.connect(self.refresh_evo_param_choices)
        self.ui.evo_method.currentTextChanged.connect(self.edit_evolution)
        self.ui.evo_param.currentTextChanged.connect(self.edit_evolution)
        self.ui.evo_species.lineEdit().editingFinished.connect(
            self._settle_evo_species)
        # A changed evolution target is checked against the Egg Species
        # table once it is picked, not on every typed letter.
        self.ui.evo_species.activated.connect(
            lambda *_: QTimer.singleShot(0, self._egg_check_pending_target))

        # ── Evolution method reference panel ──────────────────────────────────
        self._setup_evo_reference_panel()

        # ── Scroll-wheel guard ────────────────────────────────────────────────
        # Prevent accidental value changes when hovering over combo boxes or
        # spin boxes without clicking them first.
        try:
            from ui.custom_widgets.scroll_guard import install_scroll_guard_recursive
            install_scroll_guard_recursive(self)
        except Exception:
            pass

    def _configure_description_limits(self):
        """Set per-line char limit and editor width based on pokedex_text_fr.h.

        Falls back to 42 if the header is unavailable. Width is computed using
        the current font's average character advance assuming monospaced font.
        """
        # One measurement shared with the species JSON import
        # (core/species_json.py), so neither accepts what the other refuses.
        from core.species_json import dex_description_line_limit
        try:
            proj = getattr(self, "project_info", {}) or {}
            limit = dex_description_line_limit(proj.get("dir") or "")
        except Exception:
            limit = 42
        self.description_max_chars_per_line = limit
        try:
            fm = self.ui.species_description.fontMetrics()
        except Exception:
            from PyQt6.QtGui import QFontMetrics
            fm = QFontMetrics(self.ui.species_description.font())
        # Approximate width for monospaced characters + padding for margins/scrollbar
        char_w = fm.horizontalAdvance('M')
        pad = 24
        width = char_w * self.description_max_chars_per_line + pad
        try:
            self.ui.species_description.setMinimumWidth(width)
            self.ui.species_description.setMaximumWidth(width)
        except Exception:
            pass

        # Push the detected limit to both description editors
        try:
            if hasattr(self, "_species_desc_attachment"):
                self._species_desc_attachment.update_limits(limit, 3)
        except Exception:
            pass
        try:
            if hasattr(self, "_pokedex_panel"):
                self._pokedex_panel.set_description_limits(limit, 3)
        except Exception:
            pass
        try:
            if hasattr(self, "_pokedex_panel") and self.project_info.get("dir"):
                self._pokedex_panel.set_project_root(self.project_info["dir"])
        except Exception:
            pass
        try:
            if (getattr(self, "graphics_tab_widget", None) is not None
                    and self.project_info.get("dir")):
                self.graphics_tab_widget.set_project_root(self.project_info["dir"])
        except Exception:
            pass
        # This also runs after a save. A cry that save could not write stays
        # waiting; F5 and opening another project drop it.
        if getattr(self, "cry_tab", None) is not None:
            _cry_dir = str(self.project_info.get("dir") or "")
            _same = _cry_dir == getattr(self, "_cry_tab_root", None)
            self._cry_tab_root = _cry_dir
            self.cry_tab.load(_cry_dir, keep_edits=_same and not getattr(
                self, "_refresh_discarding", False))
        if getattr(self, "family_tab", None) is not None:
            self.family_tab.load(
                str(self.project_info.get("dir") or ""),
                keep_edits=not getattr(self, "_refresh_discarding", False))
        self._load_egg_species(not getattr(self, "_refresh_discarding",
                                           False))
        # Which multi-form species can be normalized in this project (drives the
        # "Normalize this species…" button on the Info tab).
        self._normalizable_species = set()
        self._known_multiform_species = set()
        try:
            from core.normalize_forms_patch import (
                normalizable_species, known_multiform_species)
            self._known_multiform_species = set(known_multiform_species())
            root = self.project_info.get("dir")
            if root:
                self._normalizable_species = set(normalizable_species(root))
        except Exception:
            logging.exception("normalizable_species failed")

    def _on_normalize_species(self):
        """Collapse the current multi-form species to a single sprite (patcher)."""
        species = getattr(self, "previous_selected_species", None)
        root = (self.project_info or {}).get("dir")
        if not species or not root:
            return
        friendly = species.replace("SPECIES_", "").replace("_", " ").title()
        reply = QMessageBox.warning(
            self, "Normalize species",
            f"Collapse {friendly} down to a single, normal sprite?\n\n"
            "Its base form becomes the one sprite set; other forms are repointed "
            "to it so none can render differently, and it stops producing forms "
            "in-game (Unown/Deoxys also delete the extra art).\n\n"
            "This edits the game source directly and isn't auto-undoable — use "
            "Git to revert if needed. Rebuild afterward to see it in-game.\n\nProceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            from core.normalize_forms_patch import normalize_species
            res = normalize_species(root, species)
        except Exception as e:
            QMessageBox.critical(self, "Normalize failed", f"An error occurred:\n{e}")
            return
        if not res.get("ok"):
            QMessageBox.warning(self, "Normalize",
                                res.get("message") or "Could not normalize this species.")
            return
        self._normalizable_species.discard(species)
        self._species_formes = {}  # drop the cached forme detection for this project
        if getattr(self, "_normalize_btn", None) is not None:
            self._normalize_btn.setVisible(False)
        deleted = len(res.get("deleted", []))
        QMessageBox.information(
            self, "Species normalized",
            (res.get("message", "Done.")
             + (f"\n\nDeleted {deleted} extra file(s)/folder(s)." if deleted else "")
             + "\n\nReload the project (or restart) to see the new sprite in the "
               "app, and rebuild (Make) to see it in-game."))

    def _open_crashlogs_folder(self):
        """Open the project's crashlogs folder in the host OS file browser.

        The UI connects to this method; creating it avoids crashes when the action is used.
        """
        try:
            # Crashlogs live at the app root, not the project root
            try:
                import crashlog
                path = crashlog.logs_dir()
            except Exception:
                projdir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                path = os.path.join(projdir, 'crashlogs')
            if not os.path.isdir(path):
                QMessageBox.information(self, 'Crashlogs', f'No crashlogs folder found: {path}')
                return
            if hasattr(os, 'startfile'):
                os.startfile(os.path.normpath(path))
            else:
                try:
                    import subprocess
                    subprocess.Popen(['xdg-open', path])
                except Exception:
                    QMessageBox.information(self, 'Crashlogs', f'Open folder: {path}')
        except Exception as e:
            QMessageBox.warning(self, 'Open Crashlogs', f'Failed to open crashlogs: {e}')

    def _open_plugins_folder(self):
        app_util.open_plugins_folder()

    def _open_project_dialog(self):
        """File > Open Project — browse for a project directory and load it."""
        from PyQt6.QtWidgets import QFileDialog
        dialog = QFileDialog(self)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.setWindowTitle("Open Project")
        if dialog.exec() != QFileDialog.DialogCode.Accepted:
            return
        import json, datetime
        project_dir = os.path.normpath(dialog.selectedFiles()[0])

        # Locate or create a project config
        project_json = os.path.join(project_dir, "project.json")
        config_json = os.path.join(project_dir, "config.json")
        p_info = None
        for path in (project_json, config_json):
            if os.path.exists(path):
                try:
                    with open(path, "r") as f:
                        p_info = json.load(f)
                    break
                except Exception:
                    pass
        if p_info is None:
            QMessageBox.warning(
                self, "Open Project",
                "No project.json or config.json found in that directory.\n"
                "Please select a valid PorySuite project folder."
            )
            return

        required = {"project_name", "name", "version", "plugin_identifier", "plugin_version"}
        if not required.issubset(p_info.keys()):
            QMessageBox.warning(
                self, "Open Project",
                "The project config is missing required fields.\n"
                "Is this a valid PorySuite project?"
            )
            return

        # Record in projects.json so it appears in the recent list
        from app_info import get_data_dir
        data_dir = get_data_dir()
        os.makedirs(data_dir, exist_ok=True)
        projects_file = os.path.join(data_dir, "projects.json")
        try:
            with open(projects_file, "r") as f:
                projects = json.load(f)
        except Exception:
            projects = {"projects": []}
        new_entry = {
            "name": p_info.get("name", os.path.basename(project_dir)),
            "project_name": p_info.get("project_name", os.path.basename(project_dir)),
            "dir": project_dir,
            "last_opened": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        projects["projects"] = [p for p in projects.get("projects", []) if p.get("dir") != project_dir]
        projects["projects"].insert(0, new_entry)
        try:
            with open(projects_file, "w", newline='\n') as f:
                json.dump(projects, f)
        except Exception:
            pass

        # Emit the load signal — this handles unsaved-changes prompt and loads data
        self.loadAndSaveProjectSignal.emit(new_entry | p_info)

    def _sync_fame_checker_tab(self, project_dir: str) -> None:
        """Load the Fame Checker page and record whether this project has one.

        NOTE: this does NOT touch `self.ui.mainTabs`. In the shipping app that
        tab widget is never shown — `UnifiedMainWindow` pulls each page out of
        it into its own icon toolbar — so adding a tab here would be invisible.
        The unified window reads `fame_checker_supported` and shows or hides the
        toolbar button, because plenty of hacks strip the Fame Checker out and
        must not be offered a button for a feature they do not have.
        """
        tab = getattr(self, "fame_checker_tab", None)
        if tab is None:
            self.fame_checker_supported = False
            return
        # Deliberately NOT a bare `except Exception: supported = False`. That
        # swallows a typo in this very call and the feature then never appears,
        # with nothing anywhere saying why — the same silent-nothing failure the
        # diagnostics panel exists to prevent. Only file/parse errors are
        # tolerated, and they are logged.
        supported = False
        if project_dir:
            try:
                supported = FameCheckerTab.is_supported(project_dir)
            except (OSError, ValueError):
                logging.getLogger("PorySuite").warning(
                    "Could not determine Fame Checker support for %s",
                    project_dir, exc_info=True)

        self.fame_checker_supported = supported
        try:
            if supported:
                tab.load(project_dir)
            else:
                # Forget the old project, so switching to one that HAS the
                # feature can't briefly show the previous project's people.
                tab.clear_project()
        except Exception:
            logging.getLogger("PorySuite").warning(
                "Fame Checker page failed to load", exc_info=True)

    def _sync_encounters_tab(self, project_dir: str) -> None:
        """Load the Wild Encounters page and record whether this project has
        encounter data. Same shape as _sync_fame_checker_tab."""
        tab = getattr(self, "encounters_tab", None)
        if tab is None:
            self.encounters_supported = False
            return
        supported = False
        if project_dir:
            try:
                supported = EncountersTab.is_supported(project_dir)
            except (OSError, ValueError):
                logging.getLogger("PorySuite").warning(
                    "Could not determine encounters support for %s",
                    project_dir, exc_info=True)
        self.encounters_supported = supported
        try:
            if supported:
                tab.load(project_dir)
            else:
                tab.clear_project()
        except Exception:
            logging.getLogger("PorySuite").warning(
                "Wild Encounters page failed to load", exc_info=True)

    def _refresh_project(self):
        """
        Full project refresh — equivalent to Tools → Rebuild Caches plus the
        two things that action was missing:
          • Sprite/icon cache clearing  (so swapped PNGs are picked up)
          • Force-reload of Trainers and Moves tabs  (lazy tabs that only
            reloaded on tab-switch before)

        Re-parses C headers → rebuilds JSON caches → reloads all editors.
        No round-trip to the launch screen needed.
        """
        if not self.source_data or not self.project_info:
            return

        # Clear in-memory sprite / icon caches BEFORE rebuild so the freshly
        # written PNGs are read rather than the stale QIcons.
        if hasattr(self, "_species_icon_cache"):
            self._species_icon_cache.clear()
        # Drop the lazy graphics-data cache so the new project's icon
        # palette indices + pic coords are re-parsed on next access.
        if hasattr(self, "_graphics_cache_obj"):
            self._graphics_cache_obj = None
        # Drop the cross-tab palette cache — a new project has fresh
        # .pal files on disk; unsaved RAM values from the old project
        # would shadow them otherwise.
        try:
            from core.sprite_palette_bus import get_bus as _spbus
            _spbus().clear()
        except Exception:
            pass
        # The parsed engine facts for tilemaps (cell size, declared width, which
        # sheet and palettes each .bin belongs to) are read from the game's C
        # source once per project. A new or refreshed project has different
        # source, so the previous parse must not shadow it.
        try:
            from core.tilemap_engine_index import clear_engine_index
            clear_engine_index()
        except Exception:
            pass
        # Same class of cross-tab cache, so it is cleared in the same place:
        # the overworld sprite/palette model that read-only viewers share.
        # Without this a viewer keeps drawing icons from the PRE-EDIT parse
        # after an overworld palette is saved, or after F5 on the same project
        # — the cache is keyed per project directory, so a switch is safe but a
        # reload of the same directory is not.
        try:
            from ui.overworld_graphics_tab import clear_overworld_cache
            clear_overworld_cache()
        except Exception:
            pass
        try:
            self.items_editor._icon_cache.clear()
        except Exception:
            pass

        # Refresh is supposed to DISCARD unsaved edits. Reset every data
        # object to its original_data snapshot and tell rebuild_caches not
        # to re-apply the species-edit stash (that stash exists to survive
        # rename reloads, not to subvert a user-requested revert).
        try:
            self._reset_data_objects()
        except Exception:
            pass
        # Moves widget owns its own in-memory _moves_data dict; wipe it so
        # load_moves_defs_table re-reads from the reset source_data.
        try:
            mw = getattr(self.ui, "moves_widget", None)
            if mw is not None:
                mw._moves_data = {}
                mw._move_descriptions = {}
                mw._dirty = False
                mw._current_move = None
        except Exception:
            pass
        self._refresh_discarding = True
        try:
            # Delegate the heavy work (delete JSON caches, re-parse C headers,
            # load_data) to the existing rebuild_caches() method so there is
            # a single implementation of that logic.
            self.rebuild_caches()
        except Exception:
            # rebuild_caches() failed (e.g. a PyQt RuntimeError from a widget
            # being deleted mid-refresh, or a JSON parse error).  Swallow it
            # here so the cleanup phase below ALWAYS runs — in particular,
            # _clear_all_dirty_markers() must fire even on a failed rebuild so
            # the toolbar amber dots and section dirty counts are reset to match
            # the clean on-disk state the user expects after pressing F5.
            # NOTE: keep _refresh_discarding True across the panel-reload
            # phase below — update_pokedex_entry() calls _flush_pokedex_panel
            # first, and we must suppress that flush so the still-stale
            # widget values don't overwrite the reset source_data.
            pass

        # rebuild_caches() calls load_data() but does not reload Trainers or
        # Moves (they are lazy-loaded on tab-switch).  Force them now.
        try:
            self._load_trainers_editor()
        except Exception:
            pass
        try:
            self.load_moves_defs_table()
        except Exception:
            pass
        try:
            self.load_abilities_editor()
        except Exception:
            pass
        # Overworld Graphics tab reads its own C headers independently of
        # source_data, so it gets an explicit reload here — same pattern as
        # _load_trainers_editor above.  This guarantees load() runs on every
        # F5 even if rebuild_caches() failed before reaching load_data().
        try:
            if hasattr(self, "overworld_graphics_tab") and self.project_info:
                _ow_dir = str(self.project_info.get("dir", "") or "")
                if _ow_dir:
                    self.overworld_graphics_tab.load(_ow_dir)
        except Exception:
            pass
        try:
            if hasattr(self, "battle_anim_tab") and self.project_info:
                _ba_dir = str(self.project_info.get("dir", "") or "")
                if _ba_dir:
                    self.battle_anim_tab.load(_ba_dir)
        except Exception:
            pass
        try:
            if self.project_info:
                _fc_dir = str(self.project_info.get("dir", "") or "")
                self._sync_fame_checker_tab(_fc_dir)
                self._sync_encounters_tab(_fc_dir)
        except Exception:
            pass

        # Panels cache their displayed values independently of source_data
        # (e.g. the Pokédex panel's height/weight spinboxes). Resetting the
        # backing data is not enough — force the current selection to reload
        # from the freshly-reset data so the UI values visibly revert.
        try:
            self._loading_depth += 1
            try:
                self.refresh_current_species()
            finally:
                self._loading_depth -= 1
        except Exception:
            pass
        # F5 also reverts the form dropdown + Forms panel to disk: drop the
        # detected-forme cache and clear the unsaved-rules flag FIRST (so the panel
        # reloads clean instead of flushing the edits), then resync the bar.
        try:
            self._loading_depth += 1
            try:
                if getattr(self, "_species_formes", None) is not None:
                    self._species_formes.clear()
                self._form_rules_dirty = False
                self._pending_form_rules = {}
                base = self.previous_selected_species
                if base:
                    self._sync_form_bar(base, self.previous_selected_form)
            finally:
                self._loading_depth -= 1
        except Exception:
            pass
        try:
            self._loading_depth += 1
            try:
                self.update_pokedex_entry()
            finally:
                self._loading_depth -= 1
        except Exception:
            pass

        # Reload phase complete — clear the discard flag now so subsequent
        # user edits flush normally.
        self._refresh_discarding = False

        # Refresh wipes in-memory edits; clear every amber marker AND every
        # sidebar tab dot so the UI matches the clean on-disk state.
        try:
            self._clear_all_dirty_markers()
        except Exception:
            pass
        try:
            self.setWindowModified(False)
        except Exception:
            pass

        self.statusBar().showMessage("Project refreshed from disk.", 4000)

    def _open_project_folder(self):
        """Open the current project directory in the host OS file browser."""
        if not self.project_info:
            QMessageBox.information(self, 'Open Project Folder', 'No project is open.')
            return
        try:
            project_dir = self.project_info.get('dir', '')
            if not project_dir or not os.path.isdir(project_dir):
                QMessageBox.warning(self, 'Open Project Folder', f'Project folder not found: {project_dir}')
                return
            app_util.reveal_directory(project_dir)
        except Exception as e:
            QMessageBox.warning(self, 'Open Project Folder', f'Failed to open project folder: {e}')

    def _open_in_eventide(self):
        """Emit signal to open the current project in EVENTide."""
        if self.project_info:
            self.open_in_eventide_signal.emit(self.project_info)

    def _open_terminal_in_project(self):
        """Open an MSYS2 MINGW64 terminal in the project directory (Windows) or a native terminal."""
        if not self.project_info:
            QMessageBox.information(self, 'Open Terminal', 'No project is open.')
            return
        project_dir = self.project_info.get('dir', '')
        if not project_dir:
            return
        try:
            if sys.platform == 'win32':
                # Prefer MSYS2 for GBA development; fall back to Windows Terminal then cmd
                from programsetup import _find_bash as _ps_find_bash, _devkitpro_env_exports
                bash_for_terminal = _ps_find_bash()
                if bash_for_terminal:
                    msys_path = project_dir.replace('\\', '/').replace('C:', '/c').replace('c:', '/c')
                    bash_cmd = (
                        _devkitpro_env_exports() +
                        f'cd "{msys_path}"; exec bash'
                    )
                    env = os.environ.copy()
                    env['MSYSTEM'] = 'MINGW64'
                    env['CHERE_INVOKING'] = '1'
                    subprocess.Popen(
                        [bash_for_terminal, '--login', '-c', bash_cmd],
                        env=env,
                        creationflags=subprocess.CREATE_NEW_CONSOLE,
                    )
                else:
                    # Fall back to cmd
                    subprocess.Popen(
                        ['cmd', '/K', f'cd /d "{project_dir}"'],
                        creationflags=subprocess.CREATE_NEW_CONSOLE,
                    )
            elif sys.platform == 'darwin':
                subprocess.Popen(['open', '-a', 'Terminal', project_dir])
            else:
                subprocess.Popen(['xdg-open', project_dir])
        except Exception as e:
            QMessageBox.warning(self, 'Open Terminal', f'Failed to open terminal: {e}')

    # ── Git helpers ───────────────────────────────────────────────────────────

    def _git_exe(self) -> str:
        """Return the path to the git executable, preferring Git for Windows."""
        for c in (
            r"C:\Program Files\Git\bin\git.exe",
            r"C:\Program Files (x86)\Git\bin\git.exe",
        ):
            if os.path.isfile(c):
                return c
        return "git"   # rely on PATH

    def _git_run(self, *args, timeout: int = 120) -> tuple[bool, str]:
        """
        Run a git command in the project directory synchronously.
        Returns (success, output/error message).
        """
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
            return False, "git not found — install Git for Windows (https://git-scm.com)."
        except subprocess.TimeoutExpired:
            return False, f"git timed out after {timeout}s."
        except Exception as exc:
            return False, str(exc)

    def _git_status_entries(self) -> "list[tuple[str, str]]":
        """[(xy, path), ...] with every path verbatim — see core/git_status.py.
        The unified window has the same method over the same helper; the Git
        panel calls it on whichever window opened it."""
        from core.git_status import status_entries
        return status_entries(self._git_exe(), (self.project_info or {}).get("dir", ""))

    def _open_git_panel(self, page: str = "") -> None:
        """Open (or bring to front) the Git Panel window.

        page: optional section name to scroll/switch to (e.g. "remotes").
        """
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

    def _git_set_all_enabled(self, enabled: bool) -> None:
        """Enable or disable all git menu actions at once."""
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

    # ── Saved-remotes persistence ─────────────────────────────────────────────

    def _remotes_file(self) -> str:
        """Path to the JSON file that stores saved remote lists per project."""
        from app_info import get_data_dir
        return os.path.join(get_data_dir(), "git_remotes.json")

    def _load_saved_remotes(self) -> list[dict]:
        """
        Return the saved-remotes list for the current project.
        Each entry is {"name": str, "url": str}.
        """
        cwd = (self.project_info or {}).get("dir", "")
        try:
            with open(self._remotes_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get(cwd, [])
        except Exception:
            return []

    def _save_saved_remotes(self, remotes: list[dict]) -> None:
        """Persist the saved-remotes list for the current project."""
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
        """Return the upstream URL stored for this project.
        Defaults to pret/pokefirered if not set."""
        cwd = (self.project_info or {}).get("dir", "")
        try:
            with open(self._remotes_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("__upstream__", {}).get(cwd,
                "https://github.com/pret/pokefirered.git")
        except Exception:
            return "https://github.com/pret/pokefirered.git"

    def _git_save_upstream_url(self, url: str) -> None:
        """Persist the upstream URL for this project."""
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

    def _git_refresh_status_bar(self) -> None:
        """Update the permanent git status label in the status bar."""
        lbl = getattr(self, "_git_bar_label", None)
        if lbl is None or not self.project_info:
            return
        _, branch = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=5)
        branch = (branch or "").strip()
        if not branch or branch == "HEAD":
            lbl.setText("")
            return

        # Dirty check (staged or unstaged changes)
        _, dirty_out = self._git_run("status", "--porcelain", timeout=5)
        dirty_lines = [l for l in (dirty_out or "").splitlines() if l.strip()]
        dirty_part = f"  ✎ {len(dirty_lines)}" if dirty_lines else ""

        # Ahead / behind origin
        _, ab = self._git_run(
            "rev-list", "--left-right", "--count", f"origin/{branch}...HEAD",
            timeout=5,
        )
        ab_part = ""
        if ab:
            parts = ab.strip().split()
            if len(parts) == 2:
                try:
                    behind, ahead = int(parts[0]), int(parts[1])
                    if ahead:
                        ab_part += f"  ↑{ahead}"
                    if behind:
                        ab_part += f"  ↓{behind}"
                except ValueError:
                    pass

        lbl.setText(f"⎇ {branch}{dirty_part}{ab_part}")

        # Color-code: red for main/master, default otherwise
        if branch in ("main", "master"):
            lbl.setStyleSheet(
                "QLabel { color: #e06c75; font-weight: bold; padding: 0 6px; }"
            )
        else:
            lbl.setStyleSheet(
                "QLabel { padding: 0 6px; }"
            )

        lbl.setToolTip(
            f"Branch: {branch}"
            + (" ⚠ Protected branch!" if branch in ("main", "master") else "")
            + (f"\n{len(dirty_lines)} uncommitted file(s)" if dirty_lines else "")
            + (f"\n{ahead} commit(s) ahead of origin" if ab_part and ahead else "")
            + (f"\n{behind} commit(s) behind origin" if ab_part and behind else "")
        )

    # ── Configure Remote dialog ───────────────────────────────────────────────

    def _git_configure_remote(self) -> None:
        """
        Git → Configure Remotes

        Two sections:
        - Origin: the remote you push/pull your fork to (git remote origin)
        - Upstream: the base repo you periodically pull clean updates from
          (defaults to pret/pokefirered; NOT stored as a git remote — just a URL)
        Plus a saved-remotes list for quick origin switching.
        """
        if not self.project_info:
            return
        cwd = self.project_info.get("dir", "")

        ok_url, current_origin = self._git_run("remote", "get-url", "origin", timeout=10)
        current_origin = current_origin.strip() if ok_url else ""
        _, branch = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=10)
        current_upstream = self._git_upstream_url()
        saved = self._load_saved_remotes()

        if current_origin and not any(r["url"] == current_origin for r in saved):
            saved.insert(0, {"name": "origin", "url": current_origin})
            self._save_saved_remotes(saved)

        from PyQt6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
            QLabel, QLineEdit, QPushButton, QDialogButtonBox,
            QListWidget, QListWidgetItem,
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Configure Git Remotes")
        dlg.setMinimumWidth(620)
        outer = QVBoxLayout(dlg)
        outer.setSpacing(10)

        # ── Header ────────────────────────────────────────────────────────────
        outer.addWidget(QLabel(f"<b>Project:</b> {cwd}"))
        if branch:
            outer.addWidget(QLabel(f"<b>Current branch:</b> {branch.strip()}"))
        outer.addSpacing(4)

        # ── Origin group ──────────────────────────────────────────────────────
        grp_origin = QGroupBox("Origin  (your fork — push/pull here)")
        form_origin = QFormLayout(grp_origin)
        origin_edit = QLineEdit(current_origin)
        origin_edit.setPlaceholderText("https://github.com/yourname/pokefirered.git")
        form_origin.addRow("URL:", origin_edit)

        origin_btns = QHBoxLayout()
        btn_set_origin = QPushButton("Apply Origin")
        btn_set_origin.setToolTip("Run  git remote set-url origin <URL>")
        origin_btns.addWidget(btn_set_origin)
        origin_btns.addStretch()
        form_origin.addRow("", origin_btns)
        outer.addWidget(grp_origin)

        # ── Upstream group ────────────────────────────────────────────────────
        grp_up = QGroupBox("Upstream  (base repo — pull clean updates from here)")
        form_up = QFormLayout(grp_up)
        upstream_edit = QLineEdit(current_upstream)
        upstream_edit.setPlaceholderText("https://github.com/pret/pokefirered.git")
        form_up.addRow("URL:", upstream_edit)

        up_note = QLabel(
            "This URL is used by  Git → Pull → Pull from Upstream.\n"
            "It is NOT registered as a git remote — only used for one-time fetches."
        )
        up_note.setWordWrap(True)
        up_note.setStyleSheet("color: #888; font-size: 11px;")
        form_up.addRow("", up_note)

        up_btns = QHBoxLayout()
        btn_set_upstream = QPushButton("Save Upstream URL")
        up_btns.addWidget(btn_set_upstream)
        up_btns.addStretch()
        form_up.addRow("", up_btns)
        outer.addWidget(grp_up)

        # ── Saved remotes (quick-switch origin list) ──────────────────────────
        grp_saved = QGroupBox("Saved Remotes  (quick-switch origin)")
        saved_layout = QVBoxLayout(grp_saved)

        list_widget = QListWidget()
        list_widget.setAlternatingRowColors(True)
        list_widget.setMaximumHeight(140)

        _nc = {"origin": current_origin}  # mutable nonlocal

        def _rebuild_list():
            list_widget.clear()
            for r in saved:
                marker = "  ✓  [active origin]" if r["url"] == _nc["origin"] else ""
                item = QListWidgetItem(f"{r['name']}{marker}  —  {r['url']}")
                item.setData(256, r)
                list_widget.addItem(item)

        _rebuild_list()
        saved_layout.addWidget(list_widget)

        list_btns = QHBoxLayout()
        btn_activate = QPushButton("Set as Active Origin")
        btn_remove   = QPushButton("Remove")
        list_btns.addWidget(btn_activate)
        list_btns.addWidget(btn_remove)
        list_btns.addStretch()

        # Add-to-list form
        add_form = QFormLayout()
        name_edit2 = QLineEdit()
        name_edit2.setPlaceholderText("e.g. my fork, team repo, …")
        url_edit2  = QLineEdit()
        url_edit2.setPlaceholderText("https://github.com/user/pokefirered.git")
        add_form.addRow("Name:", name_edit2)
        add_form.addRow("URL:", url_edit2)
        btn_add = QPushButton("Add to List")

        add_row = QHBoxLayout()
        add_row.addWidget(btn_add)
        add_row.addStretch()

        saved_layout.addLayout(list_btns)
        saved_layout.addSpacing(6)
        saved_layout.addLayout(add_form)
        saved_layout.addLayout(add_row)
        outer.addWidget(grp_saved)

        # ── Status label + close ──────────────────────────────────────────────
        status_lbl = QLabel("")
        outer.addWidget(status_lbl)

        close_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close_box.rejected.connect(dlg.reject)
        outer.addWidget(close_box)

        # ── Wire up actions ───────────────────────────────────────────────────

        def _on_set_origin():
            new_url = origin_edit.text().strip()
            if not new_url:
                status_lbl.setText("⚠  URL cannot be empty.")
                return
            if _nc["origin"]:
                ok2, msg2 = self._git_run("remote", "set-url", "origin", new_url, timeout=10)
            else:
                ok2, msg2 = self._git_run("remote", "add", "origin", new_url, timeout=10)
            if ok2:
                _nc["origin"] = new_url
                if not any(r["url"] == new_url for r in saved):
                    saved.insert(0, {"name": "origin", "url": new_url})
                    self._save_saved_remotes(saved)
                _rebuild_list()
                status_lbl.setText(f"✓  Origin set to: {new_url}")
                self._git_refresh_status_bar()
            else:
                status_lbl.setText(f"✗  git error: {msg2}")

        def _on_set_upstream():
            new_url = upstream_edit.text().strip()
            if not new_url:
                status_lbl.setText("⚠  URL cannot be empty.")
                return
            self._git_save_upstream_url(new_url)
            # Update the Pull menu label
            act = getattr(self, "_pull_upstream_action", None)
            if act:
                host = new_url.replace("https://github.com/", "").replace(".git", "")
                act.setText(f"⬇  Pull from Upstream  ({host})")
            status_lbl.setText(f"✓  Upstream saved: {new_url}")

        def _on_activate():
            item = list_widget.currentItem()
            if not item:
                return
            r = item.data(256)
            if r["url"] == _nc["origin"]:
                status_lbl.setText("Already the active origin.")
                return
            if _nc["origin"]:
                ok2, msg2 = self._git_run("remote", "set-url", "origin", r["url"], timeout=10)
            else:
                ok2, msg2 = self._git_run("remote", "add", "origin", r["url"], timeout=10)
            if ok2:
                _nc["origin"] = r["url"]
                origin_edit.setText(r["url"])
                _rebuild_list()
                status_lbl.setText(f"✓  Active origin: {r['url']}")
                self._git_refresh_status_bar()
            else:
                status_lbl.setText(f"✗  git error: {msg2}")

        def _on_remove():
            item = list_widget.currentItem()
            if not item:
                return
            r = item.data(256)
            saved[:] = [x for x in saved if x["url"] != r["url"]]
            self._save_saved_remotes(saved)
            _rebuild_list()

        def _on_add():
            n = name_edit2.text().strip()
            u = url_edit2.text().strip()
            if not n or not u:
                status_lbl.setText("⚠  Both name and URL are required.")
                return
            for r in saved:
                if r["url"] == u:
                    r["name"] = n
                    break
            else:
                saved.append({"name": n, "url": u})
            self._save_saved_remotes(saved)
            _rebuild_list()
            name_edit2.clear()
            url_edit2.clear()

        def _on_select():
            item = list_widget.currentItem()
            if item:
                r = item.data(256)
                url_edit2.setText(r["url"])
                name_edit2.setText(r["name"])

        btn_set_origin.clicked.connect(_on_set_origin)
        btn_set_upstream.clicked.connect(_on_set_upstream)
        btn_activate.clicked.connect(_on_activate)
        btn_remove.clicked.connect(_on_remove)
        btn_add.clicked.connect(_on_add)
        list_widget.currentItemChanged.connect(lambda *_: _on_select())

        dlg.exec()

    def _git_pull(self, override_url: str = "", use_upstream: bool = False,
                  on_refresh_done: "callable | None" = None,
                  branch: str = "") -> None:
        """
        Git → Pull submenu actions.

        override_url: if given (e.g. pret upstream URL), fetch directly from
        that URL and reset to FETCH_HEAD instead of using origin.
        use_upstream: if True, load the upstream URL from storage.
        branch: the ORIGIN branch to pull from (the Git panel's branch picker,
        the counterpart of Push's target-branch picker). '' = the current
        branch's own upstream, as before.
        """
        if not self.project_info:
            return
        project_dir = self.project_info.get("dir", "")
        if not project_dir or not os.path.isdir(project_dir):
            QMessageBox.warning(self, "Pull", "Project directory not found.")
            return

        # Resolve where we're actually pulling from
        if use_upstream and not override_url:
            override_url = self._git_upstream_url()
        is_upstream_pull = bool(override_url)
        if override_url:
            remote_label = override_url
            fetch_args  = ["fetch", override_url]
            reset_args  = ["reset", "--hard", "FETCH_HEAD"]
            fetch_label = f"git fetch {override_url}"
            reset_label = "git reset --hard FETCH_HEAD"
        else:
            _, remote_url = self._git_run("remote", "get-url", "origin", timeout=10)
            remote_label = (remote_url or "origin").strip()
            _, _cur = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=10)
            _cur = (_cur or "").strip()
            # Pull the CURRENT branch from ITS OWN upstream — so on 'master' you
            # pull origin/master, not whatever origin's default HEAD points at.
            ok_up, _up = self._git_run(
                "rev-parse", "--abbrev-ref", "@{upstream}", timeout=10)
            _up = (_up or "").strip()
            _target = _up if (ok_up and _up and "fatal" not in _up.lower()) else ""
            if branch:
                _target = f"origin/{branch}"   # the branch the user chose to pull from
            if not _target:
                ok_ls, _ls = self._git_run(
                    "ls-remote", "--heads", "origin", _cur, timeout=15)
                _target = (f"origin/{_cur}"
                           if (ok_ls and (_ls or "").strip() and _cur)
                           else "origin/HEAD")
            fetch_args  = ["fetch", "origin"]
            reset_args  = ["reset", "--hard", _target]
            fetch_label = "git fetch origin"
            reset_label = f"git reset --hard {_target}"

        _, _head = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=10)
        branch_label = (_head or "").strip()
        # Pulling ANOTHER branch into this one: say both, so it is plain that
        # e.g. origin/master's contents are about to become 'camera-work'.
        _source_label = reset_args[-1] if not is_upstream_pull else ""
        _cross_branch = bool(_source_label) and _source_label != f"origin/{branch_label}"

        # If this branch has committed work the remote target doesn't, a hard
        # reset pull would discard it — warn loudly (the stash only covers
        # uncommitted changes, not commits).
        _diverge_warn = ""
        if not is_upstream_pull:
            _, _ahead = self._git_run(
                "rev-list", "--count", f"{reset_args[-1]}..HEAD", timeout=10)
            try:
                _ahead_n = int((_ahead or "0").strip() or 0)
            except ValueError:
                _ahead_n = 0
            if _ahead_n > 0:
                _diverge_warn = (
                    f"\n⚠ '{branch_label}' has {_ahead_n} commit(s) that are NOT "
                    f"on {reset_args[-1]}. Pull replaces your branch with the "
                    f"remote, so those commit(s) would be LOST — Push them first "
                    f"if you want to keep them.\n")

        # For upstream pulls, preview what untracked files would be wiped
        clean_preview = ""
        if is_upstream_pull:
            _, dry = self._git_run(
                "clean", "-fd", "--dry-run",
                "--exclude=project.json",
                "--exclude=src/data/*.json",
                "--exclude=temp",
                timeout=10,
            )
            if dry and dry.strip():
                lines = dry.strip().splitlines()
                preview_lines = lines[:12]
                if len(lines) > 12:
                    preview_lines.append(f"  … and {len(lines) - 12} more")
                clean_preview = "\n\nUntracked files (saved to the stash, not deleted):\n" + "\n".join(
                    f"  {l}" for l in preview_lines
                )

        confirm_text = (
            "Pull replaces your local files with what's on the remote.\n\n"
            "Before that, PorySuite SAVES all your uncommitted work to a Git "
            "stash, so nothing is lost — you can restore it afterward from the "
            "Git panel → Stash section (or 'git stash pop').\n\n"
            f"  Remote: {remote_label}\n"
            + (f"  From:   {_source_label}\n  Into your branch: {branch_label}\n"
               if _cross_branch else
               (f"  Branch: {branch_label}\n" if branch_label else "")) +
            _diverge_warn +
            "\nSaved to the stash first:\n"
            "  • Uncommitted changes to tracked files\n"
            + ("  • Untracked files (custom graphics, scripts, etc.)\n" if is_upstream_pull else "") +
            clean_preview +
            "\n⚠ NOT saved: edits open in an editor tab you haven't written to "
            "disk yet, and queued renames not yet applied — Save those first.\n"
            "\nContinue?"
        )

        ans = QMessageBox.question(
            self,
            "Pull from Remote",
            confirm_text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        # ── Progress dialog ───────────────────────────────────────────────────
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton
        from PyQt6.QtCore import QThread, pyqtSignal as _sig
        from PyQt6.QtGui import QFont

        prog_dlg = QDialog(self)
        prog_dlg.setWindowTitle("Git Pull")
        prog_dlg.setMinimumWidth(620)
        prog_dlg.setMinimumHeight(340)
        prog_dlg.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        _vlayout = QVBoxLayout(prog_dlg)
        _vlayout.setSpacing(8)

        _from_lbl = QLabel(f"<b>Pulling from:</b> {remote_label}"
                           + (f"&nbsp;&nbsp;<b>From:</b> {_source_label}"
                              f"&nbsp;&nbsp;<b>Into:</b> {branch_label}"
                              if _cross_branch else
                              (f"&nbsp;&nbsp;<b>Branch:</b> {branch_label}" if branch_label else "")))
        _from_lbl.setWordWrap(True)
        _vlayout.addWidget(_from_lbl)

        _out = QPlainTextEdit()
        _out.setReadOnly(True)
        _out.setFont(QFont("Courier New", 9))
        _out.setPlaceholderText("Waiting for git output…")
        _vlayout.addWidget(_out)

        _status_lbl = QLabel("Running…")
        _vlayout.addWidget(_status_lbl)

        _btn_row = QHBoxLayout()
        _btn_row.addStretch()
        _close_btn = QPushButton("Close")
        _close_btn.setEnabled(False)
        _close_btn.clicked.connect(prog_dlg.accept)
        _btn_row.addWidget(_close_btn)
        _vlayout.addLayout(_btn_row)

        prog_dlg.show()

        self._refresh_action.setEnabled(False)
        self._git_set_all_enabled(False)

        # SAFETY: stash ALL uncommitted work (tracked changes + untracked
        # files) BEFORE the destructive reset/clean, so a pull can never
        # silently destroy work — it lands in a stash the user can restore.
        # `git stash push` is a no-op when the tree is clean ("No local changes
        # to save", rc 0), so this step is harmless then.  --include-untracked
        # also pulls in custom files the later `clean -fd` would otherwise wipe.
        import time as _time
        _stash_msg = ("PorySuite pre-pull safety stash "
                      + _time.strftime("%Y-%m-%d %H:%M:%S"))
        # Stash tracked changes always (reset --hard would discard them). Add
        # untracked files only for an upstream pull, where the follow-up
        # `clean -fd` would delete them — a plain origin pull leaves untracked
        # files alone, so don't relocate them into a stash needlessly.
        _stash_args = ["stash", "push"]
        if is_upstream_pull:
            _stash_args.append("--include-untracked")
        _stash_args += ["-m", _stash_msg]
        _steps = [
            (_stash_args, 60, "git stash  (safety: saving your uncommitted work)"),
            (fetch_args, 180, fetch_label),
            (reset_args,  60, reset_label),
        ]
        if is_upstream_pull:
            # Remove every untracked file/directory so the working tree is a
            # byte-for-byte match of what's on the remote.  -f = force,
            # -d = also remove untracked directories.
            # Does NOT use -x so .gitignored files (build/, toolchain, etc.)
            # are preserved — you don't want to recompile agbcc from scratch.
            #
            # Exclusions protect PorySuite's own data files that live in the
            # project folder but are NOT part of vanilla pokefirered:
            #   - project.json     : PorySuite project identity
            #   - src/data/*.json  : PorySuite data (trainers, species, moves…)
            #   - temp/            : PorySuite staging area for pending renames
            _clean_args = [
                "clean", "-fd",
                "--exclude=project.json",
                "--exclude=src/data/*.json",
                "--exclude=temp",
                "--exclude=porysuite_bridge.json",
                "--exclude=porysuite_command.json",
                "--exclude=porymap.user.cfg",
            ]
            _clean_label = "git clean -fd  (excluding PorySuite data files)"
            _steps.append((_clean_args, 60, _clean_label))

        class _PullWorker(QThread):
            line_out = _sig(str)
            done = _sig(bool, str)

            def __init__(self, git, cwd, steps):
                super().__init__()
                self._git   = git
                self._cwd   = cwd
                self._steps = steps

            def _run_streaming(self, args, timeout_s):
                proc = subprocess.Popen(
                    [self._git, "-C", self._cwd, *args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                import threading, queue as _queue
                q = _queue.Queue()

                def _reader():
                    for ln in proc.stdout:
                        q.put(ln)
                    q.put(None)

                threading.Thread(target=_reader, daemon=True).start()
                deadline = __import__("time").monotonic() + timeout_s
                while True:
                    remaining = deadline - __import__("time").monotonic()
                    if remaining <= 0:
                        proc.kill()
                        return None, "timed out"
                    try:
                        item = q.get(timeout=min(0.1, remaining))
                    except _queue.Empty:
                        continue
                    if item is None:
                        break
                    self.line_out.emit(item.rstrip("\n"))
                proc.wait()
                return proc.returncode, None

            def run(self):
                for args, tmo, label in self._steps:
                    self.line_out.emit(f"\n$ {label}")
                    try:
                        rc, err = self._run_streaming(args, tmo)
                    except FileNotFoundError:
                        self.done.emit(False, "git not found — install Git for Windows.")
                        return
                    except Exception as exc:
                        self.done.emit(False, str(exc))
                        return
                    if err:
                        self.done.emit(False, f"{label}: {err}")
                        return
                    if rc != 0:
                        self.done.emit(False, f"{label} exited with code {rc}")
                        return
                self.done.emit(True, "Done.")

        worker = _PullWorker(self._git_exe(), project_dir, _steps)
        self._git_worker = worker

        _pull_stash_made = [False]

        def _append_line(ln: str):
            _out.appendPlainText(ln)
            # The safety stash prints "Saved working directory ..." only when it
            # actually stashed something (clean tree prints "No local changes").
            if "Saved working directory" in ln:
                _pull_stash_made[0] = True

        def _on_done(ok: bool, msg: str):
            self._refresh_action.setEnabled(True)
            self._git_set_all_enabled(True)
            _status_lbl.setText(("✓ " if ok else "✗ ") + msg)
            _close_btn.setEnabled(True)
            prog_dlg.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, True)
            prog_dlg.show()

            if ok:
                if _pull_stash_made[0]:
                    _out.appendPlainText(
                        "\n✓ Your uncommitted work was saved to a Git stash "
                        "before the pull. Restore it any time from the Git "
                        "panel → Stash section (or run 'git stash pop'). "
                        "Nothing was lost.")
                    _status_lbl.setText(
                        "✓ Pulled — your prior work is saved in a stash (Git → Stash).")
                # Clear ALL in-memory state referencing the old repo so
                # apply_pending on next Save doesn't re-write stale renames.
                try:
                    svc = getattr(
                        getattr(self, "source_data", None), "refactor_service", None
                    )
                    if svc and hasattr(svc, "pending"):
                        svc.pending.clear()
                except Exception:
                    pass
                self.setWindowModified(False)
                try:
                    for data_obj in (self.source_data.data or {}).values():
                        data_obj.pending_changes = False
                except Exception:
                    pass

                # Delete auto-generated .h files that are NOT tracked by git.
                # These are regenerated by `make` from the JSON source files.
                # If they're stale (e.g. contain renamed constants from before
                # the pull), make will compile the old content and fail.
                # Deleting them forces make to regenerate them fresh.
                _auto_gen = [
                    "src/data/wild_encounters.h",
                    "src/data/items.h",
                    "src/data/heal_locations.h",
                    "src/data/region_map/region_map_entries.h",
                    "src/data/region_map/region_map_entry_strings.h",
                    "include/constants/heal_locations.h",
                    "include/constants/region_map_sections.h",
                    "include/constants/map_groups.h",
                    "include/constants/layouts.h",
                    "include/constants/map_event_ids.h",
                ]
                deleted = []
                for rel in _auto_gen:
                    p = os.path.join(project_dir, rel)
                    try:
                        if os.path.isfile(p):
                            os.remove(p)
                            deleted.append(rel)
                    except Exception:
                        pass
                if deleted:
                    _append_line(f"\nDeleted {len(deleted)} stale generated file(s) — make will regenerate them:")
                    for d in deleted:
                        _append_line(f"  {d}")

                _append_line("\n✓ Pull complete. Click Done to refresh project data.")
                _close_btn.setText("Done")

                # Disconnect the old Close handler and wire Done to
                # refresh-then-close so the project reloads when the
                # user clicks the button (not automatically).
                _close_btn.clicked.disconnect()

                def _done_clicked():
                    self.statusBar().showMessage("Refreshing project…", 4000)
                    prog_dlg.accept()
                    # Defer refresh so the dialog finishes closing first.
                    def _do_refresh():
                        self._refresh_project()
                        self._git_refresh_status_bar()
                        self.statusBar().showMessage("Pull complete.", 4000)
                        if on_refresh_done:
                            on_refresh_done()
                    QTimer.singleShot(50, _do_refresh)

                _close_btn.clicked.connect(_done_clicked)
            else:
                self.statusBar().showMessage("Pull failed.", 4000)

        worker.line_out.connect(_append_line)
        worker.done.connect(_on_done)
        worker.start()

    # ── Pull submenu: branch list ─────────────────────────────────────────────

    def _populate_pull_menu_branches(self) -> None:
        """
        Called every time the Pull submenu opens.
        Removes any old branch items, then appends the current local branch list.
        """
        # Update the upstream action label with the currently configured URL
        upstream_act = getattr(self, "_pull_upstream_action", None)
        if upstream_act and self.project_info:
            url = self._git_upstream_url()
            host = url.replace("https://github.com/", "").replace("https://", "").replace(".git", "")
            upstream_act.setText(f"⬇  Pull from Upstream  ({host})")
            upstream_act.setToolTip(f"Fetch from: {url}\nThen reset --hard FETCH_HEAD")

        menu = self._pull_menu
        # Remove previously added branch items
        for act in list(menu.actions()):
            if getattr(act, "_branch_item", False):
                menu.removeAction(act)

        if not self.project_info:
            return
        project_dir = self.project_info.get("dir", "")

        _, current_raw = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=5)
        current = (current_raw or "").strip()

        _, branches_raw = self._git_run(
            "branch", "--format=%(refname:short)", timeout=5
        )
        branches = [b.strip() for b in (branches_raw or "").splitlines() if b.strip()]

        if not branches:
            return

        # Header label (disabled, just for visual grouping)
        header = _QAction("  Local Branches", self)
        header.setEnabled(False)
        header._branch_item = True
        menu.addAction(header)

        for b in branches:
            is_current = b == current
            label = f"  {'✓' if is_current else '   '}  {b}"
            act = _QAction(label, self)
            act._branch_item = True
            act.setEnabled(not is_current)
            act.setToolTip(
                f"Switch to branch '{b}'"
                + (" (current)" if is_current else "")
            )
            act.triggered.connect(lambda checked=False, br=b: self._git_checkout_branch(br))
            menu.addAction(act)

    def _git_finish_switch(self, branch: str, project_dir: str) -> None:
        """After landing on *branch*: make it track origin/<branch> (so Push AND
        Pull both follow it), then refresh the project.

        Switching ONLY switches. It used to follow up with an "Update to
        latest?" offer (fast-forward) or a "Branch has diverged" warning when
        the branch was behind GitHub — removed 2026-11-15 at the owner's
        request: people switch with their own plan in mind, and the branch
        list already says "update available — N behind GitHub". Updating is
        Pull's job, when the user chooses. tests/test_git_panel_contract.py
        guards that this path never merges."""
        # Track origin/<branch> so push/pull default here. Harmless if already set.
        self._git_run("branch", f"--set-upstream-to=origin/{branch}", branch, timeout=10)
        # Align the push default with the branch you're now working on.
        self._git_save_push_target(project_dir, branch)
        self.statusBar().showMessage(
            f"Now working on '{branch}' — Push and Pull both use it. Refreshing…",
            5000)
        QTimer.singleShot(50, self._refresh_project)

    def _git_checkout_branch(self, branch: str, remote_only: bool = False) -> None:
        """Switch the working branch to *branch* and wire it to its remote.

        Makes *branch* the branch you work on AND sets it to track
        origin/<branch>, so from then on Push and Pull both target it — no
        picking, and pull can't grab a stale different branch. If *branch* only
        exists on the remote (remote_only), a local copy that tracks it is
        created. The branch is NOT updated from GitHub — that is Pull's job.
        Conflicts with uncommitted changes use an in-app Stash/Discard prompt —
        no terminal.
        """
        if not self.project_info:
            return
        project_dir = self.project_info.get("dir", "")
        if not project_dir or not os.path.isdir(project_dir):
            return

        from PyQt6.QtWidgets import QMessageBox as _MB
        ans = _MB.question(
            self, "Switch Branch",
            f"Switch to the '{branch}' branch?\n\n"
            f"Your project's files will change to match '{branch}' as it is "
            f"on this PC. After that, Push sends to '{branch}' on GitHub and "
            f"Pull brings in '{branch}' from GitHub.\n\n"
            f"If you have changes you haven't committed, you'll be asked "
            f"first whether to set them aside (stash) or throw them away.",
            _MB.StandardButton.Yes | _MB.StandardButton.Cancel,
        )
        if ans != _MB.StandardButton.Yes:
            return

        # Fetch so a GitHub-only branch (remote_only) exists to be checked out.
        # Fetch only updates the remote-tracking copies; it never touches files.
        self._git_run("fetch", "origin", timeout=90)
        checkout_args = (
            ["checkout", "-b", branch, "--track", f"origin/{branch}"]
            if remote_only else ["checkout", branch])

        ok, msg = self._git_run(*checkout_args, timeout=30)
        if ok:
            self._git_finish_switch(branch, project_dir)
            return

        # ── Error path: try to recover in-app ────────────────────────────
        msg_lower = (msg or "").lower()
        is_overwrite_conflict = (
            "would be overwritten" in msg_lower
            or "please commit your changes or stash them" in msg_lower
        )

        if not is_overwrite_conflict:
            _MB.warning(self, "Switch Branch", f"git checkout failed:\n{msg}")
            return

        # Parse the list of conflicting files out of git's error text.
        # Git formats them as indented lines between the error header
        # and the "Please commit..." / "Aborting" trailer.
        import re
        conflict_files: list[str] = []
        for line in (msg or "").splitlines():
            s = line.strip()
            if not s:
                continue
            # Skip header / footer lines
            if s.lower().startswith(("error:", "please commit", "aborting")):
                continue
            # A file path line in git's output looks like "\tpath/to/file"
            # or simply "  path/to/file" — just a path, no spaces at start
            # of a sentence like "Your local changes...".
            if line.startswith(("\t", "        ", "    ")) and " " not in s.split()[0]:
                conflict_files.append(s)
        # Dedupe while preserving order
        seen = set()
        conflict_files = [p for p in conflict_files if not (p in seen or seen.add(p))]

        self._show_switch_branch_conflict_dialog(branch, conflict_files, msg, remote_only)

    def _show_switch_branch_conflict_dialog(
        self, branch: str, conflict_files: list[str], raw_msg: str,
        remote_only: bool = False
    ) -> None:
        """In-app recovery dialog for 'local changes would be overwritten'.

        Three buttons:
          * Stash & Switch  — git stash push -u, then retry checkout.
          * Discard & Switch — git checkout -- <files>, then retry checkout.
          * Cancel          — do nothing.
        Everything happens inside the app; no terminal needed.
        """
        from PyQt6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit,
            QPushButton, QMessageBox,
        )
        from PyQt6.QtGui import QFont

        dlg = QDialog(self)
        dlg.setWindowTitle("Switch Branch — Unsaved Changes")
        dlg.setMinimumWidth(620)
        lay = QVBoxLayout(dlg)

        header = QLabel(
            f"<b>Can't switch to '{branch}' yet — some files on your "
            f"computer are different from what's saved in git.</b>"
        )
        header.setWordWrap(True)
        lay.addWidget(header)

        explain = QLabel(
            "This usually happens because PorySuite (or a failed build) wrote "
            "to these files as part of normal operation, even though you didn't "
            "manually edit them. Git is protecting you from losing those "
            "differences during the switch.<br><br>"
            "Pick one of the options below — you don't need a terminal:"
            "<ul>"
            "<li><b>Stash &amp; Switch</b> (safe) — tucks the differences "
            "aside into git's stash area, switches branches, and you can "
            "restore them later from the Stash section if you need them.</li>"
            "<li><b>Discard &amp; Switch</b> (destructive) — throws away the "
            "differences in the listed files and switches. Use this if the "
            "files are just auto-generated output you don't care about "
            "(items.json, .gitignore tweaks from setup, etc.).</li>"
            "<li><b>Cancel</b> — do nothing, stay on the current branch.</li>"
            "</ul>"
        )
        explain.setWordWrap(True)
        explain.setStyleSheet("color: #bbb; font-size: 11px;")
        lay.addWidget(explain)

        lay.addWidget(QLabel(f"<b>Affected files ({len(conflict_files)}):</b>"))
        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setFont(QFont("Courier New", 9))
        txt.setMaximumHeight(140)
        if conflict_files:
            txt.setPlainText("\n".join(conflict_files))
        else:
            # Fall back to raw git output if we couldn't parse the list
            txt.setPlainText(raw_msg or "(git did not list specific files)")
        lay.addWidget(txt)

        # Buttons
        btn_row = QHBoxLayout()
        stash_btn   = QPushButton("📦  Stash && Switch")
        stash_btn.setToolTip(
            "Tuck the changes aside safely with  git stash push -u ,\n"
            "then switch to the selected branch. You can restore the\n"
            "stashed changes later from the Stash section."
        )
        discard_btn = QPushButton("🗑  Discard && Switch")
        discard_btn.setToolTip(
            "Throw away the local differences in the listed files\n"
            "( git checkout -- <files> ), then switch. Cannot be undone."
        )
        cancel_btn  = QPushButton("Cancel")

        btn_row.addWidget(stash_btn)
        btn_row.addWidget(discard_btn)
        btn_row.addStretch()
        btn_row.addWidget(cancel_btn)
        lay.addLayout(btn_row)

        result = {"action": None}
        stash_btn.clicked.connect(lambda: (result.update(action="stash"), dlg.accept()))
        discard_btn.clicked.connect(lambda: (result.update(action="discard"), dlg.accept()))
        cancel_btn.clicked.connect(dlg.reject)

        if dlg.exec() != QDialog.DialogCode.Accepted or not result["action"]:
            return

        from PyQt6.QtWidgets import QMessageBox as _MB

        if result["action"] == "stash":
            # Include untracked so items.json etc. are captured even if new.
            ok, out = self._git_run(
                "stash", "push", "-u",
                "-m", f"PorySuite auto-stash before switching to {branch}",
                timeout=30,
            )
            if not ok:
                _MB.warning(
                    self, "Stash Failed",
                    "Couldn't stash the changes, so the switch was "
                    "cancelled. Git said:\n\n" + (out or "")
                )
                return
        else:  # discard
            confirm = _MB.question(
                self, "Discard Changes",
                "This will permanently throw away your local edits to "
                f"{len(conflict_files)} file(s). This cannot be undone.\n\n"
                "Continue?",
                _MB.StandardButton.Yes | _MB.StandardButton.Cancel,
            )
            if confirm != _MB.StandardButton.Yes:
                return
            if conflict_files:
                # Discard only the specific files git named.
                # Batch in small chunks to stay under Windows arg limits.
                for i in range(0, len(conflict_files), 40):
                    chunk = conflict_files[i:i + 40]
                    ok, out = self._git_run(
                        "checkout", "--", *chunk, timeout=30
                    )
                    if not ok:
                        _MB.warning(
                            self, "Discard Failed",
                            "Couldn't discard the local changes, so the "
                            "switch was cancelled. Git said:\n\n" + (out or "")
                        )
                        return
            else:
                # Nothing parsed — fall back to a broader reset of tracked files.
                ok, out = self._git_run("checkout", "--", ".", timeout=60)
                if not ok:
                    _MB.warning(
                        self, "Discard Failed",
                        "Couldn't discard the local changes, so the switch "
                        "was cancelled. Git said:\n\n" + (out or "")
                    )
                    return

        # Retry the checkout now that the working tree is clean.
        checkout_args = (
            ["checkout", "-b", branch, "--track", f"origin/{branch}"]
            if remote_only else ["checkout", branch])
        ok, msg2 = self._git_run(*checkout_args, timeout=30)
        if not ok:
            _MB.warning(
                self, "Switch Branch",
                "Even after cleaning up, git still wouldn't switch. "
                "Git said:\n\n" + (msg2 or "")
            )
            return

        self._git_finish_switch(branch, self.project_info.get("dir", ""))

    def _git_show_status(self) -> None:
        """Git → Status — show branch, changed files, ahead/behind in a dialog."""
        if not self.project_info:
            return
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPlainTextEdit, QPushButton, QHBoxLayout
        from PyQt6.QtGui import QFont

        _, branch = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=5)
        branch = (branch or "HEAD").strip()

        _, status_out = self._git_run("status", "--short", timeout=10)
        _, log_ahead = self._git_run("log", "--oneline", f"origin/{branch}..HEAD", timeout=10)
        _, log_behind = self._git_run("log", "--oneline", f"HEAD..origin/{branch}", timeout=10)
        _, stash_out = self._git_run("stash", "list", timeout=5)

        dlg = QDialog(self)
        dlg.setWindowTitle("Git Status")
        dlg.setMinimumWidth(560)
        vlay = QVBoxLayout(dlg)

        vlay.addWidget(QLabel(f"<b>Branch:</b> {branch}"))

        ahead_lines  = [l for l in (log_ahead or "").splitlines() if l.strip()]
        behind_lines = [l for l in (log_behind or "").splitlines() if l.strip()]
        stash_lines  = [l for l in (stash_out or "").splitlines() if l.strip()]

        if ahead_lines:
            vlay.addWidget(QLabel(f"<b>↑ {len(ahead_lines)} commit(s) ahead of origin</b>"))
        if behind_lines:
            vlay.addWidget(QLabel(f"<b>↓ {len(behind_lines)} commit(s) behind origin</b>"))
        if stash_lines:
            vlay.addWidget(QLabel(f"<b>📦 {len(stash_lines)} stash entry(s)</b>"))

        changed = [l for l in (status_out or "").splitlines() if l.strip()]
        if changed:
            vlay.addWidget(QLabel(f"<b>Changed files ({len(changed)}):</b>"))
            txt = QPlainTextEdit()
            txt.setReadOnly(True)
            txt.setFont(QFont("Courier New", 9))
            txt.setMaximumHeight(200)
            txt.setPlainText("\n".join(changed))
            vlay.addWidget(txt)
        else:
            vlay.addWidget(QLabel("<i>Working tree is clean.</i>"))

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn)
        vlay.addLayout(btn_row)

        dlg.exec()

    def _git_commit(self) -> None:
        """Git → Commit — stage files and write a commit message."""
        if not self.project_info:
            return
        project_dir = self.project_info.get("dir", "")

        entries = self._git_status_entries()

        if not entries:
            from PyQt6.QtWidgets import QMessageBox as _MB
            _MB.information(self, "Commit", "Nothing to commit — working tree is clean.")
            return

        from PyQt6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
            QListWidgetItem, QPlainTextEdit, QPushButton, QDialogButtonBox,
        )
        from PyQt6.QtCore import Qt as _Qt

        dlg = QDialog(self)
        dlg.setWindowTitle("Commit Changes")
        dlg.setMinimumWidth(560)
        dlg.setMinimumHeight(420)
        vlay = QVBoxLayout(dlg)

        vlay.addWidget(QLabel("<b>Files to commit</b>  (check to stage):"))
        file_list = QListWidget()
        file_list.setAlternatingRowColors(True)
        file_list.setMaximumHeight(180)

        for xy, path in entries:
            item = QListWidgetItem(f"{xy}  {path}")
            item.setData(256, path)          # VERBATIM path (no quotes) → git add works
            item.setCheckState(_Qt.CheckState.Checked)
            file_list.addItem(item)

        vlay.addWidget(file_list)
        vlay.addWidget(QLabel("<b>Commit message:</b>"))

        msg_edit = QPlainTextEdit()
        msg_edit.setPlaceholderText("Describe your changes…")
        msg_edit.setMaximumHeight(100)
        vlay.addWidget(msg_edit)

        status_lbl = QLabel("")
        vlay.addWidget(status_lbl)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText("Commit")
        btns.rejected.connect(dlg.reject)
        vlay.addWidget(btns)

        from PyQt6.QtCore import QThread, pyqtSignal as _sig

        class _CommitWorker(QThread):
            """Stage + commit off the UI thread so a big commit can't freeze the
            app. Stages ALL paths in ONE `git add` (NUL-separated via stdin — no
            per-file process spawn, no command-line length limit), with a chunked
            fallback for git older than 2.25."""
            done = _sig(bool, str)

            def __init__(self, git, cwd, paths, message):
                super().__init__()
                self._git = git
                self._cwd = cwd
                self._paths = list(paths)
                self._msg = message

            def _run(self, args, timeout, data=None):
                return subprocess.run(
                    [self._git, "-C", self._cwd, *args],
                    capture_output=True, timeout=timeout, input=data,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

            def run(self):
                try:
                    blob = ("\0".join(self._paths) + "\0").encode("utf-8")
                    r = self._run(["add", "--pathspec-from-file=-",
                                   "--pathspec-file-nul"], 300, data=blob)
                    if r.returncode != 0:
                        for i in range(0, len(self._paths), 100):
                            rr = self._run(["add", "--",
                                            *self._paths[i:i + 100]], 300)
                            if rr.returncode != 0:
                                self.done.emit(False, "Staging failed: " + (
                                    rr.stdout + rr.stderr).decode(
                                    "utf-8", "replace").strip()[:200])
                                return
                    rc = self._run(["commit", "-m", self._msg], 300)
                    out = (rc.stdout + rc.stderr).decode("utf-8", "replace").strip()
                    self.done.emit(rc.returncode == 0, out)
                except subprocess.TimeoutExpired:
                    self.done.emit(False, "git timed out.")
                except FileNotFoundError:
                    self.done.emit(False, "git not found — install Git for Windows.")
                except Exception as exc:
                    self.done.emit(False, str(exc))

        def _do_commit():
            msg = msg_edit.toPlainText().strip()
            if not msg:
                status_lbl.setText("⚠  Please write a commit message.")
                return
            checked = [file_list.item(i).data(256)
                       for i in range(file_list.count())
                       if file_list.item(i).checkState() == _Qt.CheckState.Checked]
            if not checked:
                status_lbl.setText("⚠  No files checked.")
                return

            ok_btn = btns.button(QDialogButtonBox.StandardButton.Ok)
            ok_btn.setEnabled(False)
            file_list.setEnabled(False)
            status_lbl.setText(f"⏳  Committing {len(checked)} file(s)…")

            worker = _CommitWorker(self._git_exe(), project_dir, checked, msg)
            self._git_commit_worker = worker    # keep a ref so it isn't GC'd

            def _on_done(success: bool, out: str):
                if success:
                    self.statusBar().showMessage(
                        f"Committed {len(checked)} file(s).", 5000)
                    self._git_refresh_status_bar()
                    dlg.accept()
                else:
                    ok_btn.setEnabled(True)
                    file_list.setEnabled(True)
                    status_lbl.setText(
                        "✗  " + ((out or "commit failed").splitlines()[0][:180]
                                 if out else "commit failed"))

            worker.done.connect(_on_done)
            worker.start()

        btns.accepted.connect(_do_commit)
        dlg.exec()

    def _git_new_branch(self) -> None:
        """Git → New Branch — create and switch to a new local branch."""
        if not self.project_info:
            return
        from PyQt6.QtWidgets import QInputDialog, QMessageBox as _MB
        name, ok = QInputDialog.getText(
            self, "New Branch", "Branch name:",
        )
        if not ok or not name.strip():
            return
        name = name.strip().replace(" ", "-")
        ok2, msg = self._git_run("checkout", "-b", name, timeout=15)
        if ok2:
            self.statusBar().showMessage(f"Created and switched to branch '{name}'", 4000)
            self._git_refresh_status_bar()
        else:
            _MB.warning(self, "New Branch", f"git checkout -b failed:\n\n{msg}")

    def _git_stash(self) -> None:
        """Git → Stash Changes — git stash push."""
        if not self.project_info:
            return
        _, status_out = self._git_run("status", "--short", timeout=5)
        if not (status_out or "").strip():
            from PyQt6.QtWidgets import QMessageBox as _MB
            _MB.information(self, "Stash", "Nothing to stash — working tree is clean.")
            return
        ok, msg = self._git_run("stash", "push", "--include-untracked", "-m",
                                "PorySuite stash", timeout=30)
        if ok:
            self.statusBar().showMessage("Changes stashed.", 3000)
            self._git_refresh_status_bar()
        else:
            from PyQt6.QtWidgets import QMessageBox as _MB
            _MB.warning(self, "Stash Failed", f"git stash failed:\n\n{msg}")

    def _git_pop_stash(self) -> None:
        """Git → Pop Stash — git stash pop."""
        if not self.project_info:
            return
        _, stash_list = self._git_run("stash", "list", timeout=5)
        if not (stash_list or "").strip():
            from PyQt6.QtWidgets import QMessageBox as _MB
            _MB.information(self, "Pop Stash", "No stash entries to restore.")
            return
        ok, msg = self._git_run("stash", "pop", timeout=30)
        if ok:
            self.statusBar().showMessage("Stash restored.", 3000)
            self._git_refresh_status_bar()
        else:
            from PyQt6.QtWidgets import QMessageBox as _MB
            _MB.warning(self, "Pop Stash Failed", f"git stash pop failed:\n\n{msg}")

    def _git_view_log(self) -> None:
        """Git → View Log — show last 30 commits in a scrollable dialog."""
        if not self.project_info:
            return
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit, QPushButton
        from PyQt6.QtGui import QFont

        _, log_out = self._git_run(
            "log", "--oneline", "--format=%C(auto)%h  %ad  %s  [%an]",
            "--date=short", "-30",
            timeout=15,
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Git Log  (last 30 commits)")
        dlg.setMinimumWidth(700)
        dlg.setMinimumHeight(400)
        vlay = QVBoxLayout(dlg)

        txt = QPlainTextEdit()
        txt.setReadOnly(True)
        txt.setFont(QFont("Courier New", 9))
        txt.setPlainText(log_out or "(no commits found)")
        vlay.addWidget(txt)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn)
        vlay.addLayout(btn_row)

        dlg.exec()

    @staticmethod
    def _git_push_target_key(project_dir: str) -> str:
        """Settings key for a repo's remembered push-target branch."""
        import re as _re
        safe = _re.sub(r"[^A-Za-z0-9]", "_", project_dir or "default")
        return f"git/push_target/{safe}"

    def _git_saved_push_target(self, project_dir: str) -> str:
        """The branch this repo last pushed to, or '' if none saved."""
        try:
            from PyQt6.QtCore import QSettings
            from app_info import get_settings_path
            return QSettings(get_settings_path(), QSettings.Format.IniFormat).value(
                self._git_push_target_key(project_dir), "", type=str) or ""
        except Exception:
            return ""

    def _git_save_push_target(self, project_dir: str, branch: str) -> None:
        """Remember the branch this repo pushed to so the next push defaults to it."""
        try:
            from PyQt6.QtCore import QSettings
            from app_info import get_settings_path
            QSettings(get_settings_path(), QSettings.Format.IniFormat).setValue(
                self._git_push_target_key(project_dir), branch)
        except Exception:
            pass

    def _clone_safety_gate(self, project_dir: str) -> bool:
        """Warn before pushing a tree that will not build once cloned.

        A decomp .gitignore ignores compiled graphics and audio on purpose —
        `make` rebuilds them from tracked sources. The trap is a file the
        build *reads* that is ignored and has no tracked source behind it: it
        works forever on the machine that happens to hold it, and the failure
        lands on whoever clones next, as a bare missing-file error from a
        makefile rule they have never heard of.

        Returns True to carry on with the push.

        Deliberately quiet: anything the checker is unsure about is treated as
        fine. The whole value of this dialog is that it means something when
        it appears, and a warning that fires on files which turn out to be OK
        gets dismissed on reflex — at which point it is worth less than
        nothing. See core/clone_safety.py for what that costs.
        """
        try:
            from core import clone_safety
        except ImportError:
            return True

        from PyQt6.QtWidgets import QApplication, QMessageBox
        from PyQt6.QtCore import Qt as _Qt

        # The check needs the repository root, which is not always the project
        # directory — a project with a `source/` prefix keeps its .git above
        # it, and passing the wrong one makes the check skip in silence.
        try:
            root = self.util.repo_root()
        except Exception:
            root = project_dir
        if not root or not os.path.isdir(os.path.join(root, ".git")):
            root = project_dir

        try:
            QApplication.setOverrideCursor(_Qt.CursorShape.WaitCursor)
            try:
                report = clone_safety.check(root)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            # Never block a push over a bug in the check itself.
            logging.exception("Clone-safety check failed: %s", exc)
            return True

        if not report.ran or not report.findings:
            return True

        findings = report.findings

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("This push would not build elsewhere")
        box.setTextFormat(_Qt.TextFormat.RichText)
        box.setText(clone_safety.warning_html(findings))
        add_btn = box.addButton("Add them to git",
                                QMessageBox.ButtonRole.AcceptRole)
        push_btn = box.addButton("Push anyway",
                                 QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(add_btn)
        box.exec()

        clicked = box.clickedButton()
        if clicked is push_btn:
            return True
        if clicked is not add_btn:
            return False

        result = clone_safety.repair(root, findings)
        QMessageBox.information(self, "Clone safety",
                                clone_safety.repair_summary(result))
        # Keep an already-open Git Panel honest about what is now staged.
        panel = getattr(self, "_git_panel_instance", None)
        if panel is not None:
            try:
                panel.refresh()
            except Exception:
                logging.exception("Git panel refresh after clone-safety fix")
        return False

    def _git_push(self) -> None:
        """
        Git → Push to Remote

        Shows a push dialog with branch selector, main/master protection,
        and first-push detection. Runs in a background QThread.
        """
        if not self.project_info:
            return
        project_dir = self.project_info.get("dir", "")
        if not project_dir or not os.path.isdir(project_dir):
            QMessageBox.warning(self, "Push", "Project directory not found.")
            return

        _, remote_url = self._git_run("remote", "get-url", "origin", timeout=10)
        if not remote_url:
            QMessageBox.warning(
                self, "Push to Remote",
                "No remote is configured.\n\nUse Git → Configure Remote… to set one first."
            )
            return

        # Clone-safety pre-flight. A push is the last moment the project is
        # still whole on one machine: after it, somebody clones and finds out.
        if not self._clone_safety_gate(project_dir):
            return

        _, current_branch = self._git_run("rev-parse", "--abbrev-ref", "HEAD", timeout=10)
        current_branch = (current_branch or "HEAD").strip()

        # Get all local branches
        _, branches_out = self._git_run(
            "branch", "--format=%(refname:short)", timeout=10
        )
        all_branches = [b.strip() for b in (branches_out or "").splitlines() if b.strip()]
        if not all_branches:
            all_branches = [current_branch]

        # ── Build push dialog ─────────────────────────────────────────────────
        from PyQt6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
            QPlainTextEdit, QPushButton, QFrame,
        )
        from PyQt6.QtGui import QFont
        from PyQt6.QtCore import Qt as _Qt

        dlg = QDialog(self)
        dlg.setWindowTitle("Push to Remote")
        dlg.setMinimumWidth(520)
        vlay = QVBoxLayout(dlg)

        # Branch selector — this is the TARGET branch on the remote. The push
        # always sends the CURRENT branch's work (HEAD) to it, so "push to
        # master" promotes everything you're working on, not some other
        # branch's stale tip.
        branch_row = QHBoxLayout()
        branch_row.addWidget(QLabel(f"<b>Push '{current_branch}' → branch:</b>"))
        branch_combo = QComboBox()
        # Use the SHARED guard, not the old local filter. The local one only
        # swallowed the wheel while the widget lacked focus — measured on
        # 2026-10-29, a focused combo still jumped B -> C on one notch, which
        # is exactly the "clicked then scrolled" case scroll_guard.py was
        # written to stop. It also sets StrongFocus for us.
        self._guard_wheel(branch_combo)
        for b in all_branches:
            branch_combo.addItem(b)
        # Default to the branch THIS repo last pushed to, so you don't have to
        # re-pick 'master' every time (e.g. when your local branch is named
        # something else but you always publish to master). Falls back to the
        # current branch on first push.
        _saved_target = self._git_saved_push_target(project_dir)
        _default_target = (_saved_target if _saved_target in all_branches
                           else current_branch)
        idx = branch_combo.findText(_default_target)
        if idx >= 0:
            branch_combo.setCurrentIndex(idx)
        branch_row.addWidget(branch_combo, 1)
        vlay.addLayout(branch_row)

        # Remote info
        remote_lbl = QLabel(f"<b>Remote:</b>  {remote_url.strip()}")
        remote_lbl.setStyleSheet("color: #aaa; font-size: 11px;")
        vlay.addWidget(remote_lbl)

        # Warning label (updates dynamically)
        warn_lbl = QLabel("")
        warn_lbl.setWordWrap(True)
        warn_lbl.setStyleSheet("font-size: 12px;")
        vlay.addWidget(warn_lbl)

        # Ahead log
        ahead_text = QPlainTextEdit()
        ahead_text.setReadOnly(True)
        ahead_text.setFont(QFont("Courier New", 9))
        ahead_text.setMaximumHeight(140)
        vlay.addWidget(ahead_text)

        # Status label
        status_lbl = QLabel("")
        status_lbl.setStyleSheet("font-size: 11px;")
        vlay.addWidget(status_lbl)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        new_branch_btn = QPushButton("Create New Branch…")
        push_btn = QPushButton("Push")
        push_btn.setDefault(True)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(new_branch_btn)
        btn_row.addWidget(push_btn)
        btn_row.addWidget(cancel_btn)
        vlay.addLayout(btn_row)

        PROTECTED = {"main", "master"}

        def _refresh_push_info():
            """Update warning text and ahead log for the selected branch."""
            sel = branch_combo.currentText()

            # Check ahead/behind
            _, ahead_log = self._git_run(
                "log", "--oneline", f"origin/{sel}..HEAD", timeout=10
            )
            ahead_lines = [l for l in (ahead_log or "").splitlines() if l.strip()]

            if ahead_lines:
                ahead_text.setPlainText("\n".join(ahead_lines))
                ahead_text.show()
            else:
                ahead_text.setPlainText("")
                ahead_text.hide()

            # Check if branch exists on remote
            _, remote_check = self._git_run(
                "ls-remote", "--heads", "origin", sel, timeout=15
            )
            is_first_push = not bool((remote_check or "").strip())

            # Build warning text
            parts = []
            if sel in PROTECTED:
                parts.append(
                    f"⚠ <b>You are pushing directly to '{sel}'.</b><br>"
                    f"This is the main branch — everyone pulling from this remote "
                    f"will get these changes immediately. If your work is not ready, "
                    f"consider creating a feature branch instead."
                )
            if is_first_push:
                parts.append(
                    f"ℹ  Branch '{sel}' does not exist on the remote yet. "
                    f"This push will create it."
                )
            if not ahead_lines:
                parts.append("No commits ahead of origin — nothing new to push.")

            if parts:
                warn_lbl.setText("<br><br>".join(parts))
                if sel in PROTECTED:
                    warn_lbl.setStyleSheet(
                        "font-size: 12px; color: #e8a44a; "
                        "background: #3a2a10; padding: 8px; border-radius: 4px;"
                    )
                else:
                    warn_lbl.setStyleSheet("font-size: 12px; color: #aaa;")
                warn_lbl.show()
            else:
                count = len(ahead_lines)
                warn_lbl.setText(f"✓  {count} commit(s) ready to push to '{sel}'.")
                warn_lbl.setStyleSheet("font-size: 12px; color: #7cbb5e;")
                warn_lbl.show()

            # Change push button text for protected branches
            if sel in PROTECTED:
                push_btn.setText("⚠ Push to " + sel)
                push_btn.setStyleSheet(
                    "QPushButton { background: #5a3a10; color: #e8a44a; font-weight: bold; }"
                )
            else:
                push_btn.setText("Push")
                push_btn.setStyleSheet("")

        branch_combo.currentTextChanged.connect(lambda _: _refresh_push_info())
        _refresh_push_info()

        def _create_and_switch():
            """Create a new branch from current HEAD and select it."""
            from PyQt6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(dlg, "New Branch", "Branch name:")
            if not ok or not name.strip():
                return
            name = name.strip().replace(" ", "-")
            ok2, msg = self._git_run("checkout", "-b", name, timeout=15)
            if ok2:
                branch_combo.addItem(name)
                branch_combo.setCurrentText(name)
                self._git_refresh_status_bar()
            else:
                QMessageBox.warning(dlg, "New Branch", f"Failed:\n{msg}")

        new_branch_btn.clicked.connect(_create_and_switch)

        chosen_branch = [None]
        force_push = [False]

        def _do_push():
            sel = branch_combo.currentText()
            # Final confirmation for protected branches
            if sel in PROTECTED:
                ans = QMessageBox.warning(
                    dlg,
                    f"Push to {sel}?",
                    f"You are about to push your current branch "
                    f"('{current_branch}') to '{sel}'.\n\n"
                    f"This will update the remote immediately. Anyone pulling "
                    f"from this remote will receive these changes.\n\n"
                    f"Are you sure? Consider using a feature branch if your "
                    f"work is incomplete.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    return
            # If origin/<sel> has commits the current branch doesn't, a normal
            # push is rejected (non-fast-forward). Offer an explicit force so
            # "push everything to that branch" still works, but warn loudly.
            force_push[0] = False
            ok_ls, ls_out = self._git_run("ls-remote", "--heads", "origin", sel, timeout=15)
            if (ls_out or "").strip():
                is_anc, _anc_out = self._git_run(
                    "merge-base", "--is-ancestor", f"origin/{sel}", "HEAD", timeout=10)
                if not is_anc:
                    ans = QMessageBox.warning(
                        dlg, f"'{sel}' has work yours doesn't",
                        f"origin/{sel} contains commits your current branch "
                        f"('{current_branch}') does not have.\n\n"
                        f"A normal push would be rejected. Force-pushing makes "
                        f"'{sel}' match your branch EXACTLY, discarding those "
                        f"other commits on the remote.\n\n"
                        f"Only force-push if you're certain '{sel}' should be "
                        f"replaced with your branch.",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel,
                    )
                    if ans != QMessageBox.StandardButton.Yes:
                        return
                    force_push[0] = True
            chosen_branch[0] = sel
            dlg.accept()

        push_btn.clicked.connect(_do_push)

        if dlg.exec() != QDialog.DialogCode.Accepted or not chosen_branch[0]:
            return

        branch = chosen_branch[0]

        # ── Execute push in background thread ─────────────────────────────────
        self.statusBar().showMessage(f"Pushing {branch} to origin…", 0)
        self._refresh_action.setEnabled(False)
        self._git_set_all_enabled(False)

        from PyQt6.QtCore import QThread, pyqtSignal as _sig

        class _PushWorker(QThread):
            done = _sig(bool, str)
            def __init__(self, git, cwd, br, force=False):
                super().__init__()
                self._git = git
                self._cwd = cwd
                self._branch = br
                self._force = force
            def run(self):
                # Push the CURRENT work (HEAD) to the chosen target branch, so
                # "push to master" sends everything you're on — not the stale
                # local branch that happens to be named master. --force-with-
                # lease only when the user explicitly confirmed overwriting a
                # diverged target.
                push_args = ["push"]
                if self._force:
                    push_args.append("--force-with-lease")
                push_args += ["origin", f"HEAD:{self._branch}"]
                try:
                    r = subprocess.run(
                        [self._git, "-C", self._cwd, *push_args],
                        capture_output=True, text=True, timeout=180,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    out = (r.stdout + r.stderr).strip()
                    self.done.emit(r.returncode == 0, out)
                except FileNotFoundError:
                    self.done.emit(False, "git not found — install Git for Windows.")
                except subprocess.TimeoutExpired:
                    self.done.emit(False, "git push timed out after 3 minutes.")
                except Exception as exc:
                    self.done.emit(False, str(exc))

        worker = _PushWorker(self._git_exe(), project_dir, branch, force=force_push[0])
        self._git_worker = worker

        # Capture remote URL for the success dialog so the user can copy
        # it (handy for opening the repo in a browser to verify the
        # commits landed).
        captured_remote_url = (remote_url or "").strip()

        def _on_done(ok: bool, msg: str):
            self._refresh_action.setEnabled(True)
            self._git_set_all_enabled(True)
            self._git_refresh_status_bar()
            if ok:
                # Remember this target so the next push defaults to it.
                self._git_save_push_target(project_dir, branch)
                _low = (msg or "").lower()
                if "up-to-date" in _low or "up to date" in _low:
                    self.statusBar().showMessage(
                        f"{branch}: already up to date — nothing pushed", 5000)
                else:
                    self.statusBar().showMessage(
                        f"Push complete: {branch} → origin", 5000)
                self._show_push_success_dialog(branch, captured_remote_url, msg)
            else:
                self.statusBar().showMessage("Push failed.", 4000)
                self._show_push_failure_dialog(branch, msg)

        worker.done.connect(_on_done)
        worker.start()

    # ── Push result dialogs ───────────────────────────────────────────────

    def _show_push_success_dialog(
        self, branch: str, remote_url: str, output: str,
    ) -> None:
        """Explicit success confirmation after a push completes.

        The status bar already shows ``Push complete: <branch> → origin``
        for 5 seconds, but that's easy to miss if the user has tabbed
        away.  This dialog is the visible "yes it worked" signal — short
        body, full git output behind Show Details, OK button to close.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        # Be honest: git push returns success even when it pushed NOTHING
        # ("Everything up-to-date"). Don't claim work was pushed if it wasn't —
        # that's the "it said it worked, but it didn't" trap.
        low = (output or "").lower()
        nothing_pushed = "up-to-date" in low or "up to date" in low
        box.setWindowTitle("Nothing to Push" if nothing_pushed else "Push Complete")
        if nothing_pushed:
            box.setText(
                f"<b>{branch}</b> was already up to date on the remote — "
                f"nothing new was pushed.")
        else:
            box.setText(f"Pushed <b>{branch}</b> to origin successfully.")
        info_lines = []
        if remote_url:
            info_lines.append(f"Remote: {remote_url}")
        info_lines.append(
            "Nothing changed on the remote — your branch already matched it. "
            "If you expected to push work, check you're on the right branch "
            "(the Git panel flags unpushed work on other branches)."
            if nothing_pushed else
            f"origin/{branch} is now up to date with your pushed commits."
        )
        box.setInformativeText("\n\n".join(info_lines))
        if output:
            box.setDetailedText(output)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _show_push_failure_dialog(self, branch: str, output: str) -> None:
        """Categorise the failure via ``git_push_errors.classify_push_error``
        and show an actionable dialog.  Auth failures get a one-click
        Re-authenticate button that launches ``gh auth login`` in a new
        terminal so the user doesn't have to leave the app.  Other
        categories surface plain-English next-step guidance with the raw
        git output behind Show Details.
        """
        try:
            from core.git_push_errors import classify_push_error
            category = classify_push_error(output)
        except Exception:
            category = None

        if category == "auth":
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle("Push Failed — Authentication")
            box.setText(
                "GitHub rejected your credentials when pushing "
                f"<b>{branch}</b>."
            )
            box.setInformativeText(
                "Your stored token has likely expired or been revoked.\n\n"
                "Click <b>Re-authenticate</b> below to launch <code>gh auth login</code> "
                "in a new terminal window, follow the prompts, then return "
                "here and click Push again.\n\n"
                "If you'd rather fix it manually, run <code>gh auth login</code> "
                "(or update your Git credential manager) in a terminal."
            )
            box.setDetailedText(output)
            reauth_btn = box.addButton(
                "Re-authenticate (gh auth login)",
                QMessageBox.ButtonRole.AcceptRole,
            )
            box.addButton(QMessageBox.StandardButton.Close)
            box.setDefaultButton(reauth_btn)
            box.exec()
            if box.clickedButton() is reauth_btn:
                self._launch_gh_auth_login()
            return

        if category == "non_fast_forward":
            QMessageBox.warning(
                self, "Push Failed — Pull First",
                f"<b>{branch}</b> is behind the remote, so the push was rejected.\n\n"
                "Pull the remote changes first (Git → Pull), resolve any "
                "merge conflicts if they come up, then try Push again.\n\n"
                "<b>Git output:</b>\n" + output
            )
            return

        if category == "network":
            QMessageBox.critical(
                self, "Push Failed — Network",
                "PorySuite-Z couldn't reach the remote.\n\n"
                "Check your internet connection, then try Push again.  If "
                "you're on a VPN or behind a firewall, that may be blocking "
                "the connection.\n\n"
                "<b>Git output:</b>\n" + output
            )
            return

        if category == "no_repo":
            QMessageBox.critical(
                self, "Push Failed — Repo Not Found",
                "The remote repository doesn't exist, or your account no "
                "longer has access to it.\n\n"
                "Verify the remote URL via <b>Git → Configure Remote…</b>.  "
                "If the URL is correct, make sure you've been added as a "
                "collaborator on the GitHub repo.\n\n"
                "<b>Git output:</b>\n" + output
            )
            return

        if category == "protected_branch":
            QMessageBox.warning(
                self, "Push Failed — Branch Protection",
                f"The remote blocked the push to <b>{branch}</b> because of "
                "branch-protection rules (required reviews, required CI "
                "checks, etc.).\n\n"
                "Either push to a feature branch and open a pull request, "
                "or have an admin loosen the protection rules.\n\n"
                "<b>Git output:</b>\n" + output
            )
            return

        # Unknown / unhandled — fall back to the original generic dialog
        # but with Show Details so the raw output is at least scrollable.
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Push Failed")
        box.setText(f"git push to <b>{branch}</b> failed.")
        box.setInformativeText(
            "PorySuite-Z couldn't classify this error automatically.  "
            "Click <b>Show Details</b> for the raw git output — if it "
            "mentions authentication or credentials, run <code>gh auth login</code> "
            "and try again."
        )
        box.setDetailedText(output)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _launch_gh_auth_login(self) -> None:
        """Launch ``gh auth login`` in a new console window so the user
        can do the interactive auth flow.

        On Windows: opens a new ``cmd`` window with the gh command pre-
        typed.  On macOS / Linux: best-effort attempt via the platform's
        default terminal.  Falls back to a clear instructional dialog if
        gh isn't installed.
        """
        gh_path = shutil.which("gh")
        if not gh_path:
            QMessageBox.warning(
                self, "GitHub CLI Not Found",
                "PorySuite-Z couldn't find the <code>gh</code> command on your "
                "system.\n\n"
                "Install GitHub CLI from <a href='https://cli.github.com/'>"
                "cli.github.com</a>, then run <code>gh auth login</code> in a "
                "terminal.\n\n"
                "Once you've logged in, return here and click Push again."
            )
            return

        try:
            if os.name == "nt":
                # New cmd window left open after the command runs so the
                # user can see the auth flow output.  /k = keep window
                # open after the command exits.
                subprocess.Popen(
                    ["cmd", "/c", "start", "cmd", "/k", f"\"{gh_path}\" auth login"],
                    shell=False,
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
            elif sys.platform == "darwin":
                # macOS — open in Terminal.app via osascript.
                subprocess.Popen([
                    "osascript", "-e",
                    f'tell app "Terminal" to do script "{gh_path} auth login"'
                ])
            else:
                # Linux — try a few common terminals in order.
                for term in ("x-terminal-emulator", "gnome-terminal",
                             "konsole", "xterm"):
                    if shutil.which(term):
                        subprocess.Popen([term, "-e", gh_path, "auth", "login"])
                        break
                else:
                    raise RuntimeError("no supported terminal found")
        except Exception as exc:
            QMessageBox.critical(
                self, "Launch Failed",
                "Couldn't open a terminal automatically.\n\n"
                f"Open a terminal yourself and run:\n\n"
                f"<code>{gh_path} auth login</code>\n\n"
                f"(Error: {exc})"
            )
            return

        QMessageBox.information(
            self, "Re-authentication Started",
            "A new terminal window has been opened with <code>gh auth login</code>.\n\n"
            "Follow the prompts there (it usually opens a browser tab for "
            "GitHub login).\n\n"
            "When the terminal says <i>Logged in as &lt;your-username&gt;</i>, "
            "return here and click Push again."
        )

    # `_combo_wheel_filter` was removed on 2026-10-29. It blocked the wheel only
    # while a widget lacked focus, which `ui/custom_widgets/scroll_guard.py`
    # documents as the wrong rule for value-bearing widgets — measured, a
    # FOCUSED combo under that filter still changed B -> C on one wheel notch.
    # Use `self._guard_wheel(widget)` (the shared guard) instead.

    # ── Make ──────────────────────────────────────────────────────────────────

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §7 first. Contracts it carries: C33.
    # What: Before make, backs up and removes only provably stale .s files naming a missing
    #   voicegroup.
    # Why: Same as stale_voicegroup_verdict.
    # Record: BUGS_ARCHIVE: 'FIXED (Priority-0 repairs) - The Make button chose which song file to
    #   build by timestamps / git tracking, the build cleanup deleted songs, and the MIDI import
    #   kept its choices only in the .s - 2026-11-15'
    def _prune_stale_song_s_files(self, project_dir: str) -> None:
        """Before a build, deal with song files that name a voicegroup the
        project no longer has (``undefined reference to voicegroupXXX`` at
        link time otherwise).

        * A ``sound/songs/midi/*.s`` naming a missing voicegroup is removed
          ONLY when it is provably an old build of its ``.mid``: the build of
          the current ``.mid`` + midi.cfg line names a voicegroup that exists
          and plays exactly what the ``.s`` plays apart from that voicegroup
          (``song_sync.stale_voicegroup_verdict``). It is backed up to
          PorySuite's cache first, then removed with its ``.o`` so the build
          remakes it. Any other such ``.s`` — music its ``.mid`` does not
          have, a placeholder ``.mid``, a midi.cfg line naming a missing
          voicegroup too, no converter — is LEFT UNTOUCHED and reported with
          what to do. Until 2026-11-15 every such ``.s`` was deleted, which
          destroyed tracked songs' only copy of their edits (forensic
          scenario L).
        * A ``build/*/sound/songs/midi/*.o`` whose ``.s`` is gone and which
          names a missing voicegroup is build output and is deleted, so make
          does not link the stale object.
        """
        vg_inc = os.path.join(project_dir, "sound", "voice_groups.inc")
        midi_dir = os.path.join(project_dir, "sound", "songs", "midi")
        if not os.path.isfile(vg_inc) or not os.path.isdir(midi_dir):
            return

        # Build the set of valid voicegroup labels from voice_groups.inc.
        # Labels appear as `voicegroupNNN::` at column 0.
        valid_vgs: set = set()
        with open(vg_inc, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r'^(voicegroup\w+)::', line)
                if m:
                    valid_vgs.add(m.group(1))
        if not valid_vgs:
            return  # Unexpected — don't prune if we can't verify.

        grp_re = re.compile(
            r'^\s*\.equ\s+\w+_grp\s*,\s*(voicegroup\w+)', re.MULTILINE)

        # Locate every build subdirectory that might hold a compiled .o
        # for a midi song (firered, firered_modern, firered_rev10, …).
        build_root = os.path.join(project_dir, "build")
        build_midi_dirs: list[str] = []
        if os.path.isdir(build_root):
            for child in os.listdir(build_root):
                cand = os.path.join(
                    build_root, child, "sound", "songs", "midi"
                )
                if os.path.isdir(cand):
                    build_midi_dirs.append(cand)

        def _delete_matching_o(stem: str) -> list[str]:
            """Delete ``build/*/sound/songs/midi/STEM.o`` in every subtree.

            Returns the list of repo-relative paths that were removed so
            the caller can log them.
            """
            deleted: list[str] = []
            for bdir in build_midi_dirs:
                o_path = os.path.join(bdir, stem + ".o")
                if os.path.isfile(o_path):
                    try:
                        os.remove(o_path)
                        deleted.append(
                            os.path.relpath(o_path, project_dir).replace(
                                "\\", "/"
                            )
                        )
                    except OSError:
                        pass
            return deleted

        def _vg_from_object(o_path: str) -> str | None:
            """Return the voicegroup symbol referenced by a compiled .o,
            or ``None`` if no voicegroup relocation is present."""
            try:
                with open(o_path, "rb") as f:
                    blob = f.read()
            except OSError:
                return None
            # Symbol names live in the ELF string tables as NUL-terminated
            # ASCII.  A crude scan finds every ``voicegroupNNN`` token.
            for m in re.finditer(rb"voicegroup\w+", blob):
                return m.group(0).decode("ascii", errors="replace")
            return None

        from core.sound.song_sync import stale_voicegroup_verdict, backup_song_file

        removed_s: list[tuple[str, str, list[str], str, str]] = []
        kept_s: list[tuple[str, str, str]] = []
        removed_o_only: list[tuple[str, str, list[str]]] = []
        handled_stems: set[str] = set()

        # 1) Every .s on disk that names a missing voicegroup. Removed only
        #    when provably an old build of its .mid (backed up first);
        #    otherwise left exactly as it is and reported.
        for name in os.listdir(midi_dir):
            if not name.endswith(".s"):
                continue
            s_path = os.path.join(midi_dir, name)
            try:
                with open(s_path, "rb") as f:
                    s_text = f.read().decode("latin-1")
            except OSError:
                continue
            m = grp_re.search(s_text[:4096])  # voicegroup line is always near the top
            if not m:
                continue  # No detectable vg reference — leave it alone.
            vg = m.group(1)
            stem = name[:-2]
            handled_stems.add(stem)
            if vg in valid_vgs:
                continue  # Valid reference — keep the .s and the .o.
            try:
                ok, why = stale_voicegroup_verdict(project_dir, stem, s_text, valid_vgs)
            except Exception as exc:
                ok, why = False, f"it could not be checked ({exc})"
            if not ok:
                kept_s.append((name, vg, why))
                continue
            try:
                backup = backup_song_file(project_dir, s_path, "song_backups")
                os.remove(s_path)
            except OSError as exc:
                kept_s.append((name, vg, f"it could not be backed up and removed ({exc})"))
                continue
            dead_os = _delete_matching_o(stem)
            removed_s.append((name, vg, dead_os, why, backup))

        # 2) Pass over every .o in the build tree whose .s is already
        #    gone — catches the case where a previous PorySuite session
        #    pruned the .s but left the baked-in stale .o behind.
        for bdir in build_midi_dirs:
            for oname in os.listdir(bdir):
                if not oname.endswith(".o"):
                    continue
                stem = oname[:-2]
                if stem in handled_stems:
                    continue
                # Only consider .o where the matching .s no longer exists —
                # a fresh .s-on-disk would already have been handled above.
                if os.path.isfile(os.path.join(midi_dir, stem + ".s")):
                    continue
                o_path = os.path.join(bdir, oname)
                vg = _vg_from_object(o_path)
                if not vg or vg in valid_vgs:
                    continue
                dead_os = _delete_matching_o(stem)
                removed_o_only.append((stem + ".o", vg, dead_os))
                handled_stems.add(stem)

        if removed_s:
            self.log(
                f"Pre-build cleanup: removed {len(removed_s)} old song .s "
                f"file(s) naming voicegroups no longer in "
                f"sound/voice_groups.inc. Each was checked to be an old build "
                f"of its .mid and backed up first; the build remakes it."
            )
            for name, vg, dead_os, why, backup in removed_s:
                suffix = f" + {len(dead_os)} stale .o" if dead_os else ""
                self.log(f"  - sound/songs/midi/{name} (named {vg}; {why}){suffix} "
                         f"— backup: {backup}")

        if kept_s:
            self.log(
                f"Pre-build cleanup: {len(kept_s)} song .s file(s) name a "
                f"voicegroup that sound/voice_groups.inc no longer defines. "
                f"They were LEFT UNTOUCHED, so the build will stop with "
                f"'undefined reference to voicegroup…' until each is fixed: "
                f"restore that voicegroup, or open the song in the Sound "
                f"Editor and choose a voicegroup that exists."
            )
            for name, vg, why in kept_s:
                self.log(f"  - sound/songs/midi/{name} names {vg}: not removed because {why}")

        if removed_o_only:
            self.log(
                f"Pre-build cleanup: removed {len(removed_o_only)} stale "
                f"compiled song .o file(s) whose voicegroup is no longer "
                f"in sound/voice_groups.inc. Make will re-compile from "
                f"the .mid on this build."
            )
            for name, vg, dead_os in removed_o_only:
                for rel in dead_os:
                    self.log(f"  - {rel} (→ {vg})")

    def _run_make(self, extra_args: list) -> None:
        """Open an MSYS2 MINGW64 terminal and run make in the pokefirered project directory."""
        if not self.project_info:
            QMessageBox.information(self, 'Make', 'No project is open.')
            return
        project_dir = self.project_info.get('dir', '')
        if not project_dir:
            return
        if sys.platform != 'win32':
            QMessageBox.information(self, 'Make', 'Make is only supported on Windows.')
            return

        from programsetup import (
            _find_bash as _ps_find_bash,
            _find_agbcc_source,
            _devkitpro_env_exports,
            _win_path_to_msys,
            _InAppBuildDialog,
            _suppress_win_error_dialogs,
            _restore_win_error_mode,
        )

        # ── Check MSYS2 is available ───────────────────────────────────────────
        bash_exe = _ps_find_bash()
        if not bash_exe:
            QMessageBox.warning(self, 'MSYS2 Required',
                'MSYS2 was not found at C:\\msys64\\usr\\bin\\bash.exe.\n\n'
                'Install MSYS2 from https://www.msys2.org/ to use this feature.\n\n'
                'You can also open Settings → Setup Wizard for guided installation.')
            return

        # ── Auto-provision agbcc if missing from the project ──────────────────
        # Under MSYS2, OS=Windows_NT the Makefile looks for agbcc.exe.
        # We provision the FULL toolchain tree (bin/, lib/, include/) so that
        # libgcc.a, libc.a and the GBA headers are also available.
        # Check for full completeness — a partial provision (e.g. bin/ only)
        # means include/ and lib/ are also needed.
        agbcc_project_root = os.path.join(project_dir, 'tools', 'agbcc')
        agbcc_bin = os.path.join(agbcc_project_root, 'bin')
        agbcc_complete = (
            os.path.isfile(os.path.join(agbcc_bin, 'agbcc.exe')) and
            os.path.isfile(os.path.join(agbcc_project_root, 'lib', 'libgcc.a')) and
            os.path.isfile(os.path.join(agbcc_project_root, 'include', 'string.h'))
        )
        if not agbcc_complete:
            src_root = _find_agbcc_source()   # returns agbcc toolchain root dir
            if src_root:
                import shutil as _shutil
                # Mirror each subdirectory using copytree so nested dirs
                # (include/machine/, include/sys/) are handled correctly.
                for subdir in ('bin', 'lib', 'include'):
                    src_sub = os.path.join(src_root, subdir)
                    dst_sub = os.path.join(agbcc_project_root, subdir)
                    if os.path.isdir(src_sub):
                        if os.path.exists(dst_sub):
                            _shutil.rmtree(dst_sub)
                        _shutil.copytree(src_sub, dst_sub)
                if os.path.isfile(os.path.join(agbcc_bin, 'agbcc.exe')):
                    self.log(f"agbcc toolchain provisioned from {src_root}")
                else:
                    QMessageBox.warning(self, 'agbcc Missing',
                        f'agbcc folder found at {src_root} but contains no binaries.\n'
                        'Open Settings → Setup Wizard and click "Build agbcc".')
                    return
            else:
                QMessageBox.warning(self, 'agbcc Not Found',
                    'agbcc.exe was not found.\n\n'
                    'Open Settings → Setup Wizard and click "Build agbcc".')
                return

        msys_path = _win_path_to_msys(project_dir)
        make_args = ' '.join(extra_args)
        make_cmd  = f'make {make_args}'.strip()

        # ── Pre-build: song files that name a voicegroup that no longer exists ─
        # A leftover .s (or its .o) naming a removed voicegroup breaks linking
        # with `undefined reference to voicegroupXXX`. An .s that is provably an
        # old build of its .mid is backed up and removed so the build remakes
        # it; any other is left untouched and reported (it may hold the song's
        # only copy of its music). See _prune_stale_song_s_files.
        try:
            self._prune_stale_song_s_files(project_dir)
        except Exception as _prune_err:
            # Non-fatal: log and proceed. We'd rather try to build than refuse
            # outright if the sweep hits an unexpected file layout.
            self.log(f"Pre-build song sweep failed (continuing): {_prune_err}")

        # Build the GBA host tools if ANY critical one is missing or invalid.
        # Check all tools that are required for a full build — not just one.
        # We also verify each .exe actually runs on this machine (not just that
        # the file exists) — a leftover binary from a different OS/arch will
        # fail to execute and gets rebuilt automatically.
        _required_tools = [
            'gbagfx', 'bin2c', 'gbafix', 'rsfont', 'mid2agb',
            'scaninc', 'preproc', 'ramscrgen', 'wav2agb',
        ]

        def _tool_works(tool_name: str) -> bool:
            """Return True only if the tool .exe exists AND can execute."""
            exe = os.path.join(project_dir, 'tools', tool_name, tool_name + '.exe')
            if not os.path.isfile(exe):
                return False
            prev = _suppress_win_error_dialogs()
            try:
                # Most tools print usage/version and exit 0 or 1 when called
                # with no args.  We just need the OS to successfully load the
                # binary — any return code is fine, OSError means it can't run.
                import subprocess as _sp
                # CREATE_NO_WINDOW (0x08000000) is Windows-only; 0 on other OSes.
                _sp.run([exe], capture_output=True, timeout=5,
                        creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
                return True
            except (OSError, _sp.TimeoutExpired):
                return False
            finally:
                _restore_win_error_mode(prev)

        needs_tools = any(not _tool_works(t) for t in _required_tools)
        tools_prefix = ''
        if needs_tools:
            # Newer MinGW GCC (14+) flags warnings in its own system headers
            # (string.h, assert.h).  pokefirered's tool Makefiles hardcode
            # -Werror in CFLAGS, turning those into fatal errors.
            # Fix: build each affected tool individually, overriding CFLAGS
            # on the make command line.  Must use single quotes inside the
            # bash -c string — double quotes get mangled by the QProcess →
            # bash quoting chain.  -Wno-error cancels -Werror even if the
            # Makefile re-adds it via CFLAGS +=.  This only affects host
            # tool compilation — the ROM uses arm-none-eabi-gcc from devkitPro.
            #
            # pkg-config is expanded by bash at runtime (single quotes don't
            # prevent $() expansion inside the outer double-quoted -c string).
            tools_prefix = (
                "echo 'Cleaning stale host tools...'; "
                "for d in gbagfx bin2c gbafix rsfont mid2agb scaninc preproc ramscrgen wav2agb jsonproc mapjson; do "
                "make -C tools/$d clean 2>/dev/null; done; "
                "echo 'Building host tools (with -Wno-error for GCC compat)...'; "
                "make -C tools/gbagfx 'CFLAGS=-Wall -Wextra -Wno-error -Wno-sign-compare -std=c11 -O3 -flto -DPNG_SKIP_SETJMP_CHECK' "
                "'LDFLAGS=$(pkg-config --libs-only-L libpng)' && "
                "make -C tools/rsfont 'CFLAGS=-Wall -Wextra -Wno-error -std=c11 -O2 -DPNG_SKIP_SETJMP_CHECK' "
                "'LDFLAGS=$(pkg-config --libs-only-L libpng)' && "
                "make -C tools/bin2c 'CFLAGS=-Wall -Wextra -Wno-error -std=c11 -O2' && "
                "make -C tools/gbafix && "
                "make -C tools/mid2agb && "
                "make -C tools/scaninc && "
                "make -C tools/preproc && "
                "make -C tools/ramscrgen && "
                "make -C tools/jsonproc && "
                "make -C tools/mapjson && "
                "make -C tools/wav2agb && "
                "echo 'Host tools built successfully.' && "
            )
            self.log("Host tools missing — will run 'make tools' first.")

        # devkitPro env: sets DEVKITPRO, DEVKITARM, and prepends devkitARM/bin
        dkp_exports = _devkitpro_env_exports()
        if not dkp_exports:
            QMessageBox.warning(self, 'devkitPro Not Found',
                'devkitPro was not found. PorySuite looks in C:\\devkitPro '
                'and at the DEVKITPRO environment variable.\n\n'
                'Install devkitPro (selecting GBA Development) from '
                'https://devkitpro.org/wiki/Getting_Started, then try again.')
            return

        # pokefirered's non-modern Makefile sets CPP := $(CC) -E.  GNU make
        # defaults CC to 'cc', which doesn't exist in MSYS2 — pass the ARM
        # cross-compiler explicitly so preprocessing works.
        # Always safe: modern mode uses arm-none-eabi-cpp and ignores CC.
        cc_override = 'CC=arm-none-eabi-gcc'
        if cc_override not in make_cmd:
            make_cmd = make_cmd.replace('make ', f'make {cc_override} ', 1)

        bash_cmd = (
            f'{dkp_exports}'
            # devkitPro's MSYS2 does not ship libstdc++-6.dll; it lives in
            # standalone MSYS2.  Pre-compiled tools (scaninc.exe, preproc.exe,
            # gbafix.exe) link against it dynamically, so add both mingw64/bin
            # dirs so Windows can resolve the DLL regardless of which MSYS2
            # bash is running.
            'export PATH=/c/msys64/mingw64/bin:/mingw64/bin:$PATH; '
            f'cd "{msys_path}" && '
            f'{tools_prefix}'
            f'{make_cmd}; '
            'EXIT_CODE=$?; '
            'echo ""; echo "--- build finished (exit $EXIT_CODE) ---"; '
            'exit $EXIT_CODE'
        )
        env_extra = {'MSYSTEM': 'MINGW64', 'CHERE_INVOKING': '1'}
        title = 'Make (Modern)' if extra_args else 'Make'
        dlg = _InAppBuildDialog(
            title, bash_exe, ['--login', '-c', bash_cmd],
            env_extra=env_extra, parent=self,
        )
        # Modeless — user can interact with the app while the build runs.
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dlg.show()
        return dlg      # the Make button checks songs when it finishes

    def load_save_data(self, project_info):
        """
        Loads the save data for the specified project_info and saves the data afterwards.
        Used as a slot for the loadAndSaveProjectSignal.

        Parameters:
            project_info: The project information to load the save data for.
        """
        # Check if there are unsaved changes
        if self.isWindowModified():
            # Open dialog asking to save first
            ret = app_util.create_unsaved_changes_dialog(self)
            if ret == QMessageBox.StandardButton.Cancel:
                return
            if ret == QMessageBox.StandardButton.Save:
                # Loading another project replaces everything in memory. If
                # the save did not happen, keep this project and its pending
                # edits instead (2026-11-08).
                if not self._save_for_destructive_action("switch projects"):
                    return

        # Load data for the requested project. Do not automatically persist
        # any in-memory adjustments made during load; saving must be an
        # explicit user action.
        self.load_data(project_info)

    # ── save-outcome accounting ──────────────────────────────────────────
    # A header writer's return is one of FIVE outcomes, and the save
    # coordinator has to treat them differently:
    #
    #   > 0   WRITTEN     data persisted
    #   == 0  UNCHANGED   destination already matched what we intended
    #   < 0   FAILED      the data was NOT persisted
    #   -2    SKIPPED     the writer does not apply to this project
    #         NOT RUN     a dependency failed, so it never executed
    #
    # Until 2026-10-31 every call site collapsed those into one branch —
    # `if n > 0: log(...)` with no else — so a FAILED write was
    # indistinguishable from "nothing needed doing", and the save went on to
    # clear the dirty markers and re-baseline the snapshot as though it had
    # succeeded. That also killed the retry: the next Save compared against a
    # baseline that already contained the unwritten edit and skipped the work.
    #
    # CAUTION, deliberately not papered over: a return of 0 does NOT prove the
    # destination matches. `_write_pokedex_text_header` returns 0 after
    # silently discarding a description whose symbol is shared or missing
    # (finding NEW3). Treat 0 as "nothing written", not as proof of success.
    # NEW3's own repair is tracked separately as NEW3a.

    def _note_write(self, label: str, rv, dlg=None, *,
                    ok_msg: str = "{label} updated ({n})",
                    noop_msg: str | None = None,
                    skipped: tuple = (),
                    skipped_msg: str = "{label}: not applicable to this project"
                    ) -> bool:
        """Classify one writer's return, log it, and record any failure.

        Returns True when the write is known not to have failed. Failures are
        collected on ``self._write_failures`` so the save can report them and
        refuse to claim a clean state.
        """
        failures = getattr(self, "_write_failures", None)
        if failures is None:
            failures = self._write_failures = []
        # A bool is an int in Python, so `int(True) == 1` would be read as
        # "wrote one thing" and `int(False) == 0` as "nothing to do". No
        # writer returns a bool today, but the contract is a count, and a
        # silent misread here is exactly the class of bug this repair exists
        # to remove — so refuse it rather than guess which it meant.
        if isinstance(rv, bool) or rv is None:
            failures.append(f"{label}: writer returned an unusable result "
                            f"({rv!r}); treating it as a failure rather than "
                            f"guessing. Nothing was confirmed written.")
            return False
        try:
            n = int(rv)
        except (TypeError, ValueError):
            failures.append(f"{label}: writer returned an unusable result "
                            f"({rv!r}); nothing was written.")
            return False
        if n != n:          # NaN survives int() on some paths
            failures.append(f"{label}: writer returned an unusable result "
                            f"({rv!r}); nothing was written.")
            return False

        if n in skipped:
            if dlg is not None:
                dlg.log_line(skipped_msg.format(label=label, n=n))
            return True
        if n < 0:
            failures.append(
                f"{label}: the file could not be written. Your change is "
                f"still pending — it was NOT saved.")
            if dlg is not None:
                dlg.log_line(f"{label}: FAILED — not written")
            return False
        if n == 0:
            if dlg is not None and noop_msg:
                dlg.log_line(noop_msg.format(label=label, n=n))
            return True
        if dlg is not None:
            dlg.log_line(ok_msg.format(label=label, n=n))
        return True

    # Files a new move must appear in. If any one of them misses the write,
    # the engine source refers to a constant the others never defined — a
    # reproduced build break (`MOVE_X undeclared here`).
    _NEW_MOVE_TARGETS = (
        ("moves.h", ("include", "constants", "moves.h")),
        ("move_names.h", ("src", "data", "text", "move_names.h")),
        ("move_descriptions.c", ("src", "move_descriptions.c")),
        ("battle_anim_scripts.s", ("data", "battle_anim_scripts.s")),
    )

    def _write_new_moves_guarded(self, new_moves_data: dict,
                                 all_descs: dict, dlg=None) -> bool:
        """Write all four new-move files, or leave all four as they were.

        NOT atomic, and deliberately not described as such: this takes a
        snapshot of the four targets, runs the existing writers, and restores
        every snapshot if any of them fails. A crash mid-restore can still
        leave a mixed state, which is why a failed restore is reported rather
        than swallowed.

        Before this, the four writers ran straight through: a failure in the
        first still let the other three write, leaving `move_names.h` naming a
        constant `moves.h` had never defined. Verified against a real build —
        `error: 'MOVE_...' undeclared here (not in a function)`.
        """
        root = self.project_info.get("dir", "")
        snapshot: dict[str, bytes | None] = {}
        for label, parts in self._NEW_MOVE_TARGETS:
            path = os.path.join(root, *parts)
            try:
                with open(path, "rb") as fh:
                    snapshot[path] = fh.read()
            except OSError:
                snapshot[path] = None       # absent; a writer will refuse it

        writers = (
            ("moves.h", lambda: self._write_new_move_constants(new_moves_data),
             "moves.h: {n} new constants added"),
            ("move_names.h", lambda: self._write_new_move_names(new_moves_data),
             "move_names.h: {n} new names added"),
            ("move_descriptions.c",
             lambda: self._write_new_move_descriptions(new_moves_data, all_descs),
             "move_descriptions.c: {n} new descriptions added"),
            ("battle_anim_scripts.s",
             lambda: self._write_new_move_animations(new_moves_data),
             "battle_anim_scripts.s: {n} new animation entries added"),
        )

        ok = True
        for label, call, msg in writers:
            try:
                rv = call()
            except Exception:
                logging.exception("%s writer raised", label)
                rv = -1
            if not self._note_write(label, rv, dlg, ok_msg=msg):
                ok = False
                break                       # do not write files that depend
                                            # on the one that just failed
        if ok:
            return True

        # Put every target back the way it was.
        unrecovered = []
        for path, original in snapshot.items():
            try:
                if original is None:
                    if os.path.exists(path):
                        os.remove(path)
                else:
                    with open(path, "wb") as fh:
                        fh.write(original)
            except OSError:
                unrecovered.append(path)
        if unrecovered:
            logging.error("New-move rollback incomplete: %s", unrecovered)
            self._write_failures.append(
                "Adding the new move failed AND undoing the partial write did "
                "not fully succeed. These files may be inconsistent and should "
                "be checked or restored from version control: "
                + ", ".join(os.path.relpath(p, root) for p in unrecovered))
        else:
            self._write_failures.append(
                "The new move was not added. Every file involved has been put "
                "back as it was, and the move is still pending, so you can "
                "fix the problem and save again.")
        return False

    def _report_write_failures(self, failures: list[str]) -> None:
        """Tell the user that writes were ATTEMPTED AND FAILED.

        Deliberately NOT routed through `_report_save_refusals`: that dialog
        says the files were "left alone on purpose", which is true of a
        validation refusal and false of an I/O failure. Conflating them tells
        the user their data was deliberately skipped when in fact it is lost
        unless they save again.
        """
        if not failures:
            return
        logging.error("Save: %d write(s) FAILED: %s", len(failures), failures)
        if getattr(self, "_loading_depth", 0) > 0 \
                or getattr(self, "_refresh_discarding", False):
            return
        shown = failures[:8]
        body = "\n\n".join(f"• {f}" for f in shown)
        if len(failures) > len(shown):
            body += f"\n\n…and {len(failures) - len(shown)} more (see the log)."
        try:
            QMessageBox.critical(
                self, "Some changes were NOT saved",
                "These files could not be written, so the changes they carry "
                "are still unsaved:\n\n" + body +
                "\n\nYour edits are still in the editor and the unsaved "
                "markers have been left on. Fix the problem above (a missing "
                "file, a read-only file, or one open in another program) and "
                "save again.")
        except Exception:
            logging.exception("Could not show the write-failure dialog")

    def _report_save_refusals(self, refusals: list[str]) -> None:
        """Show the things a save REFUSED to write, once, in plain language.

        Added 2026-10-29. The tab flushes already returned an error list and
        `export_indexed_png` already explained itself, but the only consumer was
        `logging.info`, so a refused sprite write was indistinguishable from a
        successful one from the user's side. Everything else about the save
        still succeeds; this says what did not.
        """
        if not refusals:
            return
        logging.warning("Save refused %d item(s): %s", len(refusals), refusals)
        if getattr(self, "_loading_depth", 0) > 0 \
                or getattr(self, "_refresh_discarding", False):
            return
        shown = refusals[:8]
        body = "\n\n".join(f"• {r}" for r in shown)
        if len(refusals) > len(shown):
            body += f"\n\n…and {len(refusals) - len(shown)} more (see the log)."
        try:
            QMessageBox.warning(
                self, "Some files were not written",
                "Everything else saved, but these were left alone on purpose "
                "rather than written incorrectly:\n\n"
                f"{body}\n\n"
                "The files named above are unchanged on disk. Fix the cause and "
                "save again.")
        except Exception:
            pass

    def save_data(self, parse_headers: bool = True):
        """
        Save the source data and update project information.

        This method saves the source data, updates the date_modified field in the project_info dictionary,
        updates the projects.json file, and saves the local project info in the project.json file.
        It also updates the window title with the project name.

        Parameters:
        - None

        Returns:
        - None
        """
        # Anything a flush REFUSED to write is collected here and shown to the
        # user once at the end of the save. Before 2026-10-29 these went to
        # logging.info() only, so a refused sprite write looked exactly like a
        # successful one — the reason existed but nothing displayed it.
        save_refusals: list[str] = []

        # Flush Graphics tab edits (pic coords, elevation, icon palette index,
        # .pal files) before the main save pipeline runs.
        try:
            if getattr(self, "graphics_tab_widget", None) is not None:
                ok, errs = self.graphics_tab_widget.flush_to_disk()
                if ok or errs:
                    logging.info(
                        "Graphics tab: wrote %d file(s); errors: %s",
                        ok, errs or "none",
                    )
                if errs:
                    save_refusals.extend(f"Graphics: {e}" for e in errs)
        except Exception:
            logging.exception("graphics_tab_widget.flush_to_disk failed")

        if getattr(self, "cry_tab", None) is not None:
            try:
                _cry_errs = self.cry_tab.flush_to_disk()[1]
            except Exception as e:
                logging.exception("cry_tab.flush_to_disk failed")
                _cry_errs = [f"Cries were not saved: {e}"]
            if _cry_errs:
                if getattr(self, "_write_failures", None) is None:
                    self._write_failures = []
                self._write_failures.extend(_cry_errs)

        if getattr(self, "family_tab", None) is not None:
            try:
                _fam_errs = self.family_tab.flush_to_disk()[1]
            except Exception as e:
                logging.exception("family_tab.flush_to_disk failed")
                _fam_errs = [f"Family settings were not saved: {e}"]
            if _fam_errs:
                if getattr(self, "_write_failures", None) is None:
                    self._write_failures = []
                self._write_failures.extend(_fam_errs)

        if getattr(self, "_egg_model", None) is not None:
            try:
                _egg_errs = self._egg_model.flush()
            except Exception as e:
                logging.exception("egg species flush failed")
                _egg_errs = [f"Egg species were not saved: {e}"]
            if _egg_errs:
                if getattr(self, "_write_failures", None) is None:
                    self._write_failures = []
                self._write_failures.extend(_egg_errs)

        # Flush Wild Encounters tab edits (wild_encounters.json + the
        # time-of-day engine scaffolding). Held in RAM until this Save, like
        # every other tab.
        try:
            if getattr(self, "encounters_tab", None) is not None:
                ok, errs = self.encounters_tab.flush_to_disk()
                if ok or errs:
                    logging.info("Encounters tab: wrote %d file(s); errors: %s",
                                 ok, errs or "none")
                if errs:
                    save_refusals.extend(f"Wild Encounters: {e}" for e in errs)
        except Exception:
            logging.exception("encounters_tab.flush_to_disk failed")
        # Surface the refusals before the long header-writing phase, so the
        # message is tied to the thing that failed rather than appearing after
        # a minute of unrelated work.
        self._report_save_refusals(save_refusals)

        # Save the source data
        self.source_data.save()
        # Persist any generated C code (headers) back to the project's source files
        if parse_headers:
            try:
                # This calls the data manager's parse_to_c_code which regenerates headers
                self.parse_data_to_c_code()
            except Exception:
                # Don't block saving JSON if header generation fails; log instead
                try:
                    self.log("Warning: failed to write generated C headers during save")
                except Exception:
                    pass

        # Update the date_modified field
        self.project_info["date_modified"] = datetime.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        # Load the projects.json file
        d_dir = get_data_dir()
        p_file = os.path.join(d_dir, "projects.json")
        with open(p_file, "r") as f:
            p = json.load(f)

        # Remove the project from the list if it already exists, keeping its
        # entry so keys this code does not set survive the rewrite.
        d_dir_project_info = {}
        for i in range(len(p["projects"])):
            if p["projects"][i]["dir"] == self.project_info["dir"]:
                d_dir_project_info = dict(p["projects"].pop(i))
                break

        # Create the project info for the projects.json file
        d_dir_project_info.update({
            "name": self.project_info["name"],
            "project_name": self.project_info["project_name"],
            "dir": self.project_info["dir"],
            "last_opened": self.project_info["last_opened"],
        })

        # Insert the project info at the beginning of the list
        p["projects"].insert(0, d_dir_project_info)

        # Save the updated projects.json file
        with open(p_file, "w", newline='\n') as f:
            json.dump(p, f, indent=4)

        # Save the local project info in the project.json file. Start from
        # what the file already holds, so keys this code does not know about
        # (written by a newer version, another tool or the user) are kept.
        local_path = os.path.join(self.project_info["dir"], "project.json")
        local_project_info = {}
        try:
            with open(local_path, "r", encoding="utf-8") as f:
                existing = json.load(f)
            if isinstance(existing, dict):
                local_project_info = existing
        except (OSError, ValueError):
            pass
        local_project_info.update({
            "name": self.project_info["name"],
            "project_name": self.project_info["project_name"],
            "version": self.project_info["version"],
            "plugin_identifier": self.project_info["plugin_identifier"],
            "plugin_version": self.project_info["plugin_version"],
            "date_created": self.project_info["date_created"],
            "date_modified": self.project_info["date_modified"],
        })
        with open(local_path, "w", encoding="utf-8", newline='\n') as f:
            json.dump(local_project_info, f, indent=4)

        # Update the window title with the project path
        self.setWindowTitle(f"{self.project_info['dir']}[*]")

        # Reset the unsaved changes flag
        self.setWindowModified(False)

    def parse_data_to_c_code(self):
        """
        Parses the source data and generates C code.
        """
        self.source_data.parse_to_c_code()

    def load_data(self, combined_project_info):
        """
        Loads data for the main window of the PorySuite application.

        Parameters:
            combined_project_info (dict): A dictionary containing the combined project information.

        Returns:
            None
        """
        # Everything in this method populates widgets programmatically
        # (addItem, setCurrentIndex, clear, setText). Every such call can
        # trip the `_dirty` auto-connect lambda. Guard the whole method so
        # no spurious setWindowModified(True) fires during project load.
        self._loading_depth += 1
        try:
            return self._load_data_impl(combined_project_info)
        finally:
            self._loading_depth -= 1
            if self._loading_depth < 0:
                self._loading_depth = 0

    def _load_data_impl(self, combined_project_info):
        self.project_info = combined_project_info
        # Project-related file dialogs start in this project, never in the
        # application folder (ui/project_file_dialogs.py).
        from ui.project_file_dialogs import set_current_project
        set_current_project(self.project_info.get("dir", ""))
        self.setWindowTitle(f"{self.project_info['dir']}[*]")
        self.statusbar_project_label.setText(self.project_info["plugin_identifier"])
        self.statusBar().showMessage(f"Loaded project {self.project_info['name']}")

        # Reset selection state so switching projects doesn't run save_species_data
        # against stale species from the previous project.
        self.previous_selected_species = None
        self.previous_selected_form = None

        # Drop the previous project's roster/evolution context from the
        # Stat Balance panel so nothing carries across projects.
        try:
            if getattr(self, "_stat_balance_panel", None) is not None:
                self._stat_balance_panel.clear()
        except Exception:
            logging.exception("Stat Balance panel clear failed")

        # Invalidate learnset option cache so it rebuilds for the new project's move data.
        self._learnset_cache_valid = False

        # Configure description line limits/width based on the opened project
        self._configure_description_limits()

        # Load wild encounter data for the Pokédex Habitat/Area display
        self._encounter_db = None
        try:
            from core.encounter_data import load_encounter_database
            proj_dir = self.project_info.get("dir", "")
            if proj_dir:
                self._encounter_db = load_encounter_database(proj_dir)
        except Exception:
            pass

        # Setup the LocalUtil early — abilities editor and other loaders need it
        self.local_util = LocalUtil(self.project_info)

        # Create the data manager directly (no plugin discovery needed)
        try:
            self.source_data = _core.create_data_manager(
                combined_project_info, logger=self.log
            )
        except RuntimeError as e:
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setWindowTitle("Invalid Project Root")
            msg.setText("Project root validation failed.\n" + str(e))
            wizard_btn = msg.addButton(
                "Run Setup Wizard", QMessageBox.ButtonRole.AcceptRole
            )
            msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.exec()
            if msg.clickedButton() is wizard_btn:
                d = NewProject(parent=self)
                d.show()
            return

        # Keep PorySuite's type name-pools DYNAMIC: repopulate them from THIS project's actual TYPE_* constants,
        # so a project's custom types (e.g. TYPE_FAIRY) appear in every type dropdown and the physical/special split
        # follows the real type values -- no hardcoded 18-type assumption anywhere.
        try:
            from ui import constants as _ui_constants
            _ui_constants.set_types_from_source(self.source_data.get_constant("types") or {})
        except Exception as e:
            self.log(f"set_types_from_source failed: {e}")

        # Save selected plugin back to project.json
        project_file = os.path.join(self.project_info["dir"], "project.json")
        try:
            with open(project_file, "r") as f:
                p_data = json.load(f)
        except Exception:
            p_data = {}
        p_data.update(
            {
                "name": self.project_info.get("name"),
                "project_name": self.project_info.get("project_name"),
                "version": self.project_info.get("version"),
                "plugin_identifier": self.project_info.get("plugin_identifier"),
                "plugin_version": self.project_info.get("plugin_version"),
                "date_created": self.project_info.get("date_created"),
                "date_modified": self.project_info.get("date_modified"),
            }
        )
        with open(project_file, "w", newline='\n') as f:
            json.dump(p_data, f, indent=4)

        # Set item delegates and fonts for the UI elements
        self.ui.list_pokedex_national.setItemDelegate(
            PokedexItemDelegate(self.ui.list_pokedex_national)
        )
        self.ui.list_pokedex_national.setFont(QFont("Source Code Pro", 11))
        self.ui.list_pokedex_regional.setItemDelegate(
            PokedexItemDelegate(self.ui.list_pokedex_regional)
        )
        self.ui.list_pokedex_regional.setFont(QFont("Source Code Pro", 11))
        self.ui.tree_pokemon.setItemDelegate(PokedexItemDelegate(self.ui.tree_pokemon))
        self.ui.tree_pokemon.setFont(QFont("Source Code Pro", 11))
        self.ui.species_description.setFont(QFont("Source Code Pro", 11))

        # Ensure species types are authoritative from the header before UI population.
        # Some projects ship stale JSON caches; prefer the header's `.types` entries.
        try:
            def _read_species_types_from_header(root_path: str) -> dict:
                import re
                header_path = os.path.join(root_path, "src", "data", "pokemon", "species_info.h")
                mapping: dict[str, list[str]] = {}
                if not os.path.isfile(header_path):
                    return mapping
                with open(header_path, encoding="utf-8") as hf:
                    content = hf.read()
                # Find blocks like [SPECIES_BULBASAUR] = { ... }
                for m in re.finditer(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*\{(.*?)\},", content, re.S):
                    key = m.group(1)
                    block = m.group(2)
                    mt = re.search(r"\.types\s*=\s*\{([^}]*)\}", block)
                    if mt:
                        parts = [p.strip() for p in mt.group(1).split(",") if p.strip()]
                        cleaned = []
                        for p in parts[:2]:
                            token = re.sub(r"\(.*?\)", "", p).strip()
                            token = token.rstrip(',')
                            cleaned.append(token)
                        while len(cleaned) < 2:
                            cleaned.append("TYPE_NONE")
                        mapping[key] = cleaned
                return mapping

            proj_root = self.project_info.get("dir")
            if proj_root:
                hdr_map = _read_species_types_from_header(proj_root)
                # Iterate species in source_data and apply header types where present
                pokemon_data = self.source_data.get_pokemon_data()
                for sp in list(pokemon_data.keys()):
                    # species keys in JSON are often already 'SPECIES_...'
                    sp_const = sp if str(sp).upper().startswith("SPECIES_") else f"SPECIES_{str(sp).upper()}"
                    if sp_const in hdr_map:
                        # Directly overwrite the in-memory JSON cache to ensure the
                        # editor reads header types (bypass any set_species_info
                        # wrappers which may not update the raw JSON structure).
                        try:
                            data_dict = getattr(self.source_data, 'data', None)
                            if isinstance(data_dict, dict) and sp in data_dict:
                                si = data_dict[sp].get('species_info')
                                if isinstance(si, dict):
                                    if si.get('types') != hdr_map[sp_const]:
                                        si['types'] = hdr_map[sp_const]
                                        # mark pending and write back immediately so UI sees it
                                        try:
                                            self.source_data.pending_changes = True
                                        except Exception:
                                            pass
                            else:
                                # fallback to set_species_info if direct path unavailable
                                try:
                                    self.source_data.set_species_info(sp, 'types', hdr_map[sp_const])
                                    try:
                                        self.source_data.pending_changes = True
                                    except Exception:
                                        pass
                                except Exception:
                                    pass
                        except Exception:
                            pass
        except Exception:
            pass

        # Reset the list search boxes so a stale filter from the previous project
        # doesn't hide rows in the freshly loaded one.
        for _sb in ("species_search", "pokedex_national_search", "pokedex_regional_search"):
            try:
                getattr(self.ui, _sb).clear()
            except Exception:
                pass

        # Add Pokemon species — clear everything that add_species() populates so
        # re-loading a project doesn't accumulate duplicate entries.
        self.ui.tree_pokemon.clear()
        # This also runs after a save, which keeps an evolution still being
        # filled in. F5 and opening another project drop it.
        _evo_dir = str(self.project_info.get("dir") or "")
        if (_evo_dir != getattr(self, "_evo_drafts_root", None)
                or getattr(self, "_refresh_discarding", False)):
            self._evo_drafts = {}
        self._evo_drafts_root = _evo_dir
        self.ui.evo_species.clear()
        self.ui.starter1_species.clear()
        self.ui.starter2_species.clear()
        self.ui.starter3_species.clear()
        pokemon_data = self.source_data.get_pokemon_data()
        valid_species = []
        skipped = []
        # Fallback map: species -> its position in the national dex. A species
        # whose cached dex_num is stale/None (e.g. after a rename desync) must
        # NOT silently vanish from the list — if it's in the national dex, use
        # that position instead of dropping it.
        _natpos = {}
        for _i, _e in enumerate(self.source_data.get_national_dex() or []):
            _s = _e.get("species") if isinstance(_e, dict) else _e
            if _s and _s not in _natpos:
                _natpos[_s] = _i + 1
        for sp in pokemon_data.keys():
            dex = self.source_data.get_species_data(sp, "dex_num")
            if not isinstance(dex, int):
                dex = _natpos.get(sp)
            if isinstance(dex, int):
                valid_species.append((sp, dex))
            else:
                skipped.append(sp)
        for sp, _ in sorted(valid_species, key=lambda t: t[1]):
            self.add_species(sp, self.source_data.get_species_data(sp, "forms").keys())
        self._relabel_evo_species()
        if skipped:
            print(f"Skipped species with invalid dex numbers: {', '.join(skipped)}")

        # Add abilities to ability combo boxes
        self.ui.ability1.clear()
        self.ui.ability2.clear()
        for _ib in self._innate_combos():
            _ib.clear()
        abilities = self.source_data.get_pokemon_abilities()

        # Enrich with display names + descriptions from the C text file.
        # The JSON cache only stores {name, id}; the real display names
        # live in src/data/text/abilities.h.
        try:
            root = self.local_util.repo_root()
            self._enrich_abilities_from_text(root, abilities)
        except Exception:
            pass

        _innate_boxes = self._innate_combos()
        for ability in sorted(
            abilities.keys(), key=lambda x: self.source_data.get_ability_data(x, "id")
        ):
            display = (self.source_data.get_ability_data(ability, "display_name")
                        or self.source_data.get_ability_data(ability, "name"))
            self.ui.ability1.addItem(display, ability)
            self.ui.ability2.addItem(display, ability)
            # Innate combos carry the SAME ability list; ABILITY_NONE (id 0, sorted
            # first) is the "no innate" choice for an empty slot.
            for _ib in _innate_boxes:
                _ib.addItem(display, ability)

        # Load abilities editor
        try:
            self.load_abilities_editor()
        except Exception:
            pass

        # Show/hide the Innate Abilities group for this project's engine support.
        try:
            self._apply_innate_ui_visibility()
        except Exception:
            pass

        # Add items to item combo boxes (fallback to constants when cache is empty)
        self._populate_item_comboboxes([
            getattr(self.ui, 'held_item_common', None),
            getattr(self.ui, 'held_item_rare', None),
            getattr(self.ui, 'starter1_item', None),
            getattr(self.ui, 'starter2_item', None),
            getattr(self.ui, 'starter3_item', None),
        ])

        # Add types to type combo boxes
        types = self.source_data.get_constant("types") or {}
        # Ensure a "None" option exists even if not defined in headers
        if "TYPE_NONE" not in types:
            types = {"TYPE_NONE": {"name": "None", "value": -1}, **types}
        self.type_index_map.clear()
        self.ui.type1.clear()
        self.ui.type2.clear()
        # Map human-readable type names to their constant keys so update_data
        # can resolve types stored as names (e.g. "Grass") rather than
        # constant identifiers (e.g. "TYPE_GRASS").
        self.type_name_map: dict[str, str] = {}
        sorted_types = sorted(
            types.items(),
            key=lambda item: (
                item[1].get("value", 0) if isinstance(item[1], dict) else 0
            ),
        )
        for idx, (poke_type, type_info) in enumerate(sorted_types):
            name = type_info.get("name") if isinstance(type_info, dict) else type_info
            # TODO: Add type icons
            self.ui.type1.addItem(name, poke_type)
            self.ui.type2.addItem(name, poke_type)
            # remember mapping from displayed name to constant key
            try:
                if isinstance(name, str):
                    self.type_name_map[name.lower()] = poke_type
            except Exception:
                pass
            self.type_index_map[poke_type] = idx

        # Add egg groups to egg group combo boxes
        self.ui.egg_group_1.clear()
        self.ui.egg_group_2.clear()
        egg_groups = self.source_data.get_constant("egg_groups") or {}
        for egg_group, egg_info in egg_groups.items():
            name = egg_info.get("name") if isinstance(egg_info, dict) else egg_info
            self.ui.egg_group_1.addItem(name, egg_group)
            self.ui.egg_group_2.addItem(name, egg_group)

        # Add growth rates to growth rate combo box
        self.ui.exp_growth_rate.clear()
        growth_rates = self.source_data.get_constant("growth_rates") or {}
        for growth_rate, gr_info in growth_rates.items():
            name = gr_info.get("name") if isinstance(gr_info, dict) else gr_info
            self.ui.exp_growth_rate.addItem(name, growth_rate)
        # Add evolution methods to evolution method combo box
        evo_methods = self.source_data.get_constant("evolution_types") or {}
        try:
            self.ui.evo_method.clear()
        except Exception:
            pass
        # Insert a blank placeholder
        self.ui.evo_method.addItem("", None)
        for evolution_method, evo_info in evo_methods.items():
            # EVO_MODE_* are internal engine flags used by GetEvolutionTargetSpecies
            # to decide HOW to scan the table (level-up vs trade vs item use).
            # They are not valid evolution methods — skip them.
            if evolution_method.startswith("EVO_MODE_"):
                continue
            name = evo_info.get("name") if isinstance(evo_info, dict) else evo_info
            # Three methods the engine declares but never acts on: the two
            # time-of-day friendship ones have their switch bodies commented
            # out ("FR/LG removed the time of day evolutions due to having no
            # RTC") and EVO_LEVEL_SHEDINJA has no case in the switch at all.
            # Label them instead of removing them — removing would change what
            # existing species can keep, and a label changes no data.
            if evolution_method in self._EVO_UNSUPPORTED_METHODS:
                name = f"{name} — not supported by this engine"
            self.ui.evo_method.addItem(name, evolution_method)
            if evolution_method in self._EVO_UNSUPPORTED_METHODS:
                _i = self.ui.evo_method.count() - 1
                self.ui.evo_method.setItemData(
                    _i,
                    "This game's code never acts on this method, so an "
                    "evolution using it will never happen in play. It is left "
                    "selectable so existing species keep what they have.",
                    Qt.ItemDataRole.ToolTipRole,
                )
        self.ui.evo_param.setEditable(True)
        # Add species flags to the flags list
        self.ui.species_flags.clear()
        # Hard-wired flags mapping (PokéFirered uses concrete fields)
        virtual_flags = [
            ("UNBREEDABLE", "Egg Group: Undiscovered"),
            ("GENDERLESS", "Genderless"),
            ("NO_FLIP", "No Flip"),
            ("IN_NATDEX", "In National Dex"),
            ("IN_REGDEX", "In Regional Dex"),
        ]
        tooltips = {
            "UNBREEDABLE": "Species cannot breed (egg group: UNDISCOVERED).",
            "GENDERLESS": "Species is genderless in-game (genderRatio = 255).",
            "NO_FLIP": "Rendering hint: do not flip sprites.",
            "IN_NATDEX": "Managed by NATIONAL_DEX enum in include/constants/pokedex.h.",
            "IN_REGDEX": "Tick to put this Pokemon in the Regional Pokedex. It is added at the end; use the Regional Dex tab to change where it sits.",
        }
        for key, label in virtual_flags:
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, key)
            # IN_NATDEX stays engine-managed: the National Dex list owns
            # that ordering. IN_REGDEX is editable -- it drives the engine's
            # real Hoenn ordering and boundary, the same model the Regional Dex
            # tab edits. See core/hoenn_dex.py.
            if key == "IN_NATDEX":
                try:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                except Exception:
                    pass
            item.setToolTip(tooltips.get(key, ""))
            self.ui.species_flags.addItem(item)

        # cache for header-derived national ordering and cutoff
        self._nat_order_cache: list[str] | None = None
        self._kanto_cutoff_const: str | None = None
        # Same treatment for the engine limit the evolution editor enforces.
        # It is per-PROJECT (a different project can define a different
        # MAX_LEVEL), so it must be dropped here with the rest or opening a
        # second project would validate against the first one's number.
        # (EVOS_PER_MON is read fresh every time: _evos_per_mon.)
        self._max_level_cache: int | None = None

        # ── Remove the ability row entirely from each starter form layout ───
        # The generated UI file put the ability combo + checkbox in row 4
        # (0-indexed) of each groupbox QFormLayout. removeRow() deletes the
        # label AND field widgets from the layout — no invisible ghost rows.
        #
        # This MUST run exactly once for the life of the window. The .ui layout
        # is built once in setupUi() and is NOT rebuilt when load_data runs
        # again (e.g. the post-rename reload), so the ability row is already
        # gone on a second call. Removing "row 4" again would delete whatever
        # row 4 is NOW — the starter *move* combo — leaving self.ui.starterN_move
        # pointing at a deleted C++ object. The next .clear() on it then throws
        # RuntimeError, which strands the Save dialog on "Reloading project…"
        # and locks the app. Guard it so the reload is safe.
        if not getattr(self, "_starter_ability_rows_removed", False):
            _form_ability_row = 4
            for _form_name in ("groupBox_starter1_form",
                               "groupBox_starter2_form",
                               "groupBox_starter3_form"):
                _form = getattr(self.ui, _form_name, None)
                if _form is not None and _form.rowCount() > _form_ability_row:
                    _form.removeRow(_form_ability_row)
            self._starter_ability_rows_removed = True
        # Tooltip for Custom Move fields.
        for _n in ("starter1", "starter2", "starter3"):
            mv = getattr(self.ui, f"{_n}_move", None)
            if mv:
                mv.setToolTip(
                    "Optional extra move given to this starter at the start "
                    "of the game, on top of whatever it normally learns at "
                    "its starting level. Set to — None — to leave the "
                    "learnset unchanged."
                )

        # Set starter data without warnings if fewer than three
        starters = self.source_data.get_pokemon_starters()
        _sp_boxes  = [self.ui.starter1_species, self.ui.starter2_species, self.ui.starter3_species]
        _lv_spins  = [self.ui.starter1_level,   self.ui.starter2_level,   self.ui.starter3_level]
        _it_boxes  = [self.ui.starter1_item,     self.ui.starter2_item,    self.ui.starter3_item]
        for idx, starter in enumerate(starters):
            if idx >= 3:
                break
            species_box = _sp_boxes[idx]
            level_spin  = _lv_spins[idx]
            item_box    = _it_boxes[idx]
            species_idx = species_box.findData(starter.get("species"))
            if species_idx == -1:
                species_idx = 0
            species_box.setCurrentIndex(species_idx)
            level_spin.setValue(starter.get("level", level_spin.value()))
            item_idx = item_box.findData(starter.get("item"))
            if item_idx == -1:
                item_idx = 0
            item_box.setCurrentIndex(item_idx)

        # Add moves to move combo boxes
        self.ui.starter1_move.clear()
        self.ui.starter2_move.clear()
        self.ui.starter3_move.clear()
        moves = self.source_data.get_pokemon_moves()
        for move in sorted(
            moves.keys(), key=lambda x: (self.source_data.get_move_data(x, "id") or 0)
        ):
            self.ui.starter1_move.addItem(
                self.source_data.get_move_data(move, "name"), move
            )
            self.ui.starter2_move.addItem(
                self.source_data.get_move_data(move, "name"), move
            )
            self.ui.starter3_move.addItem(
                self.source_data.get_move_data(move, "name"), move
            )
        _mv_boxes = [self.ui.starter1_move, self.ui.starter2_move,
                     self.ui.starter3_move]
        for idx, starter in enumerate(starters[:3]):
            _select_or_add(_mv_boxes[idx], starter.get("custom_move"))

        # ── Starter sprite previews ──────────────────────────────────────
        self._setup_starter_sprites()

        # Add species to national dex list
        self.ui.list_pokedex_national.clear()
        natdex = self.source_data.get_national_dex()
        for entry in natdex:
            dex_const = entry.get("dex_constant", entry)
            species   = entry.get("species")
            name = None
            if species:
                name = self.source_data.get_species_data(species, "name")
            if not name:
                name = species or dex_const
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, dex_const)
            # Species icon (frame 0 of icon sprite)
            if species:
                item.setIcon(self._species_list_icon(species))
            self.ui.list_pokedex_national.addItem(item)

        # Auto-select first entry so the detail panel is populated on load.
        # setCurrentRow fires itemSelectionChanged → update_pokedex_entry.
        if self.ui.list_pokedex_national.count() > 0:
            self.ui.list_pokedex_national.setCurrentRow(0)

        # Regional dex list: the engine's full Hoenn ordering, split by the
        # membership boundary.
        self._populate_regional_dex_list()

        # Populate the items editor after the event loop has finished the current
        # layout pass, so the QListWidget is fully visible when items are added.
        # Loading into a hidden widget can cause Qt to cache a blank first-render,
        # making all rows invisible; deferring avoids this.
        if QTimer is not None:
            QTimer.singleShot(0, self._deferred_load_items)
        else:
            self._deferred_load_items()

        # Load Config and UI content tabs from the project directory
        _project_dir = str(self.project_info.get("dir", "") or "")
        if _project_dir:
            try:
                self.config_tab.load(_project_dir)
            except Exception:
                pass
            try:
                self.ui_tab.load(_project_dir)
            except Exception:
                pass
            try:
                if hasattr(self, "overworld_graphics_tab"):
                    self.overworld_graphics_tab.load(_project_dir)
            except Exception:
                pass
            try:
                if hasattr(self, "battle_anim_tab"):
                    self.battle_anim_tab.load(_project_dir)
            except Exception:
                pass
            self._sync_fame_checker_tab(_project_dir)
            self._sync_encounters_tab(_project_dir)

        # Enable Refresh, Open in EVENTide, and all Git menu actions now that a project is loaded
        if hasattr(self, "_refresh_action"):
            self._refresh_action.setEnabled(True)
        if hasattr(self, "_open_eventide_action"):
            self._open_eventide_action.setEnabled(True)
        for _act in (
            "_git_panel_action",
            "_git_configure_action", "_git_status_action",
            "_pull_upstream_action", "_pull_origin_action",
            "_push_action", "_git_commit_action", "_git_new_branch_action",
            "_git_stash_action", "_git_pop_stash_action", "_git_log_action",
        ):
            if hasattr(self, _act):
                getattr(self, _act).setEnabled(True)
        if hasattr(self, "_pull_menu"):
            self._pull_menu.setEnabled(True)
        self._git_refresh_status_bar()

        # ── Capture per-plugin data signatures for the save pipeline ──
        # The C-header writers (`_write_moves_headers`, `_write_species_info_header`,
        # `_write_pokedex_text_header`, `_write_items_header`, abilities saver)
        # are ALL run on every Save All by design. They produce output formatted
        # by PorySuite's own conventions, which doesn't match upstream's exact
        # byte layout for some files (e.g. upstream's `level_up_learnsets.h`
        # contains `#if defined(FIRERED) ... #elif defined(LEAFGREEN) ... #endif`
        # blocks that PorySuite's parser strips and the writer doesn't restore).
        # Result: any Save All — even with no edits in those domains — would
        # rewrite the file with semantically-equivalent but byte-different
        # content, dirtying it in git.
        #
        # Fix: snapshot each plugin's `data` dict at the end of load. Each
        # writer checks whether the live data still matches its snapshot;
        # if it does (no user edit since load), the writer returns early
        # without touching disk. Combined with the byte-equality guards in
        # `core/file_io.py::write_text_if_changed`, this gives two layers of
        # phantom-dirty defence — the snapshot guard catches lossy round-trip
        # writers, and the byte-equality guard catches everything else.
        self._capture_plugin_signatures()

        # Clear the modified flag — UI population fires signals that incorrectly
        # mark the window as dirty before the user touches anything.
        self.setWindowModified(False)

        # Tell the user about tutor assignments the project's tutor table does
        # not list. Read-only: the data is kept exactly as it was loaded.
        try:
            self._warn_unlisted_tutor_moves()
        except Exception:
            logging.getLogger(__name__).exception("tutor move check failed")

    @staticmethod
    def _stable_default(value):
        """Stable JSON fallback for non-serialisable values.

        Uses the type name only — never ``str(value)`` directly, because
        the default ``str`` of a generic object returns
        ``"<TypeName object at 0x7fab1234>"`` and the address is
        non-deterministic, making the signature drift between identical
        in-memory states. Returning just the type name keeps the
        signature stable.
        """
        return f"__nonjson_{type(value).__name__}__"

    def _capture_plugin_signatures(self):
        """Snapshot each writeback-relevant plugin's `data` so save-time
        writers can skip when no user edit happened since load.

        Uses a stable JSON serialisation (sort_keys + non-address-based
        fallback) so the snapshot survives across save cycles when no
        user edit happened. Any failure to snapshot is non-fatal — the
        writer just falls through to the unconditional write path,
        preserving previous behaviour.
        """
        if not getattr(self, "source_data", None):
            return
        keys = (
            "pokemon_moves", "species_data", "pokedex",
            "pokemon_items", "pokemon_evolutions", "pokemon_abilities",
        )
        for key in keys:
            plugin = self.source_data.data.get(key)
            if plugin is None or not hasattr(plugin, "data"):
                continue
            try:
                plugin._load_signature = json.dumps(
                    plugin.data, sort_keys=True,
                    default=self._stable_default)
            except Exception:
                plugin._load_signature = None

    def _plugin_data_unchanged(self, key: str) -> bool:
        """Return True if the plugin's `data` is unchanged since load.

        Falls back to ``False`` (i.e. proceed with save) on any error
        or when no snapshot was taken — preserves the unconditional-write
        behaviour for plugins we haven't wired up snapshotting for.

        On mismatch, logs the first byte position where the current
        serialisation diverges from the baseline so the user can see
        WHY a writer fired (which mutation produced the drift). Goes
        to ``porysuite/save_diag.log`` in the app folder.
        """
        if not getattr(self, "source_data", None):
            return False
        plugin = self.source_data.data.get(key)
        if plugin is None:
            return False
        baseline = getattr(plugin, "_load_signature", None)
        if baseline is None:
            self._log_save_diag(
                f"_plugin_data_unchanged({key}): no baseline snapshot")
            return False
        try:
            current = json.dumps(
                plugin.data, sort_keys=True,
                default=self._stable_default)
        except Exception as exc:
            self._log_save_diag(
                f"_plugin_data_unchanged({key}): "
                f"current serialisation failed: {exc}")
            return False
        if current == baseline:
            return True
        # Diff: find the first position where they differ and dump a
        # small window of context so we can see the mutation.
        for i, (a, b) in enumerate(zip(baseline, current)):
            if a != b:
                start = max(0, i - 30)
                end = min(max(len(baseline), len(current)), i + 60)
                self._log_save_diag(
                    f"_plugin_data_unchanged({key}): MISMATCH at byte {i}\n"
                    f"  baseline: ...{baseline[start:end]!r}...\n"
                    f"  current : ...{current[start:end]!r}...")
                return False
        # Length differs without a per-char diff (one is prefix of other)
        self._log_save_diag(
            f"_plugin_data_unchanged({key}): length differs "
            f"baseline={len(baseline)} current={len(current)}")
        return False

    def _log_save_diag(self, msg: str):
        """Append a diagnostic line to porysuite/save_diag.log.

        OFF BY DEFAULT since 2026-10-29 — same reasoning as `_diag` above: it
        appended on every save with no rotation or size cap and nothing read it.
        Enable for a session with PORYSUITE_DIAG=1 (see core/diag_log.py).
        """
        from core import diag_log
        if not diag_log.enabled():
            return
        import time
        from core.app_info import state_path
        log_path = state_path("save_diag.log")
        diag_log.append(log_path, f"[{time.strftime('%H:%M:%S')}] {msg}")

    def _load_national_order_from_header(self) -> list[str]:
        if self._nat_order_cache is not None:
            return self._nat_order_cache
        order: list[str] = []
        try:
            root = self.project_info.get("dir")
            if not root:
                return []
            path = os.path.join(root, "include", "constants", "pokedex.h")
            with open(path, encoding="utf-8") as f:
                counting = False
                for raw in f:
                    line = raw.split("//")[0].strip()
                    if not counting and line.startswith("enum"):
                        counting = True
                        continue
                    if not counting:
                        continue
                    if line.startswith("};"):
                        break
                    if "NATIONAL_DEX_" in line:
                        const = line.split("NATIONAL_DEX_")[-1]
                        const = "NATIONAL_DEX_" + const.split(",")[0].split()[0]
                        if const != "NATIONAL_DEX_NONE":
                            order.append(const)
        except Exception:
            order = []
        self._nat_order_cache = order
        return order

    def _load_kanto_cutoff_from_header(self) -> str:
        if self._kanto_cutoff_const is not None:
            return self._kanto_cutoff_const
        cutoff = "NATIONAL_DEX_MEW"  # default 151
        try:
            root = self.project_info.get("dir")
            if root:
                path = os.path.join(root, "include", "constants", "pokedex.h")
                with open(path, encoding="utf-8") as f:
                    for raw in f:
                        line = raw.split("//")[0].strip()
                        if line.startswith("#define KANTO_DEX_COUNT"):
                            parts = line.split()
                            if len(parts) >= 3:
                                cutoff = parts[2]
                            break
        except Exception:
            pass
        self._kanto_cutoff_const = cutoff
        return cutoff

    def add_species(self, species, forms):
        """
        Adds a species and its forms to the UI tree and dropdown menus.

        Parameters:
        - species (str): The species identifier.
        - forms (list): A list of form identifiers for the species.

        Returns:
        - species_item (QTreeWidgetItem): The added species item in the UI tree.
        """
        species_name = self.source_data.get_species_data(species, "name")
        species_item = QTreeWidgetItem([species_name, species])
        species_item.setIcon(0, self._species_list_icon(species))
        self.ui.tree_pokemon.addTopLevelItem(species_item)
        self.ui.evo_species.addItem(species_name, species)
        self.ui.starter1_species.addItem(species_name, species)
        self.ui.starter2_species.addItem(species_name, species)
        self.ui.starter3_species.addItem(species_name, species)

        # Add forms as child items and to the dropdown menus
        if len(forms) > 0:
            for form in forms:
                form_name = self.source_data.get_species_data(species, "name", form)
                form_item = QTreeWidgetItem([form_name, form, species])
                form_item.setIcon(0, self._species_list_icon(species, form))
                species_item.addChild(form_item)
                # QComboBox.addItem takes (text, userData) — one data value.
                # userData = the form const (uniquely identifies it, like the
                # base rows above use the species const).
                self.ui.evo_species.addItem("    " + form_name, form)
                self.ui.starter1_species.addItem("    " + form_name, form)
                self.ui.starter2_species.addItem("    " + form_name, form)
                self.ui.starter3_species.addItem("    " + form_name, form)
            species_item.setExpanded(False)

        return species_item

    # ── Alternate-form CRUD ───────────────────────────────────────────────
    # A form is an appended species linked to a base by a per-base form table.
    # Add/Delete drive the codegen in core/append_species.py; the engine source
    # is written immediately (a structural change, like the other patchers) and
    # the in-memory model + tree are kept in sync. Editing a form's stats needs
    # no special UI — selecting the child row loads it, and Save persists it.

    def _find_species_tree_item(self, const):
        """Top-level species-tree item whose const is *const*, or None."""
        tree = self.ui.tree_pokemon
        for i in range(tree.topLevelItemCount()):
            it = tree.topLevelItem(i)
            if it.text(1) == const:
                return it
        return None

    def _form_frame_index(self, base, form):
        """Frame of a form within the base's stacked sprite sheet: base = 0,
        first form = 1, second = 2, … (the form's position in the base's form
        list, which mirrors the engine form table). 0 for a base species."""
        if not form:
            return 0
        try:
            forms = (self.source_data.get_pokemon_data().get(base, {})
                     .get("forms", {}))
            return list(forms.keys()).index(form) + 1
        except Exception:
            return 0

    def _gfx_root(self):
        """The source root under which ``graphics/…`` lives (project dir joined
        with the source prefix, mirroring ``get_species_image_path``)."""
        info = self.project_info or {}
        d = info.get("dir", "") or ""
        prefix = info.get("source_prefix",
                          getattr(self.source_data, "SOURCE_PREFIX", "")) or ""
        return os.path.join(d, prefix) if prefix else d

    def _forme_abs(self, rel_png):
        """A forme's gfx-root-relative PNG → an absolute path (forward slashes,
        same shape as get_species_image_path), or None if the file is missing."""
        if not rel_png:
            return None
        p = os.path.normpath(os.path.join(self._gfx_root(), rel_png.replace("/", os.sep)))
        p = p.replace(os.sep, "/") if os.sep == "\\" else p
        return p if os.path.isfile(p) else None

    def _formes_for(self, species):
        """Vanilla alternate formes detected for *species* (cached). Deoxys →
        Normal/Attack/Defense; an ordinary mon → []. Reads the engine encoding
        in pokemon.h via core.forme_detect — nothing species-specific here."""
        cache = getattr(self, "_species_formes", None)
        if cache is None:
            cache = self._species_formes = {}
        if species in cache:
            return cache[species]
        formes = []
        try:
            from core.forme_detect import detect_formes
            short = species[len("SPECIES_"):] if species.startswith("SPECIES_") else species
            camel = "".join(p.capitalize() for p in short.lower().split("_"))
            formes = detect_formes(self._gfx_root(), camel)
        except Exception:
            logging.getLogger(__name__).exception(
                "detect_formes failed for %s", species)
            formes = []
        cache[species] = formes
        return formes

    def _set_active_forme(self, species, formes, idx):
        """Record which detected forme is currently being shown so the sprite
        render paths (Info tab + Graphics tab) override to its sheet/icon/frame."""
        if not formes or not (0 <= idx < len(formes)):
            self._active_forme = None
            return
        fm = formes[idx]
        self._active_forme = {"species": species, "index": idx, **fm}

    def _init_active_forme(self, species):
        """Reset the active forme when a species is freshly selected: a mon with
        detected formes starts on its Normal forme; everything else clears it."""
        formes = self._formes_for(species) if species else []
        if formes:
            self._set_active_forme(species, formes, 0)
        else:
            self._active_forme = None

    def _pokemon_tree_context_menu(self, pos):
        """Right-click menu: Add Form on a base row, Delete Form on a form row."""
        from PyQt6.QtWidgets import QMenu
        tree = self.ui.tree_pokemon
        item = tree.itemAt(pos)
        if item is None or not getattr(self, "source_data", None):
            return
        data = self.source_data.get_pokemon_data() or {}
        const = item.text(1)
        menu = QMenu(tree)
        if const in data:                         # base species row
            menu.addAction("Add Form…", lambda *_: self._add_form(const))
            menu.addAction("Form Change Triggers…",
                           lambda *_: self._edit_form_changes(const))
            menu.addAction("Set Female Art…",
                           lambda *_: self._set_female_art_ui(const))
        elif item.text(2):                        # form child row
            menu.addAction("Delete Form",
                           lambda *_: self._delete_form(item.text(2), const))
            menu.addAction("Form Change Triggers…",
                           lambda *_: self._edit_form_changes(const))
        else:
            return
        menu.addSeparator()
        menu.addAction("Export to JSON…",
                       lambda *_: self.export_species_json(const))
        menu.addAction("Import from JSON…",
                       lambda *_: self.import_species_json())
        menu.exec(tree.viewport().mapToGlobal(pos))

    def _set_female_art_ui(self, species_const):
        """Give a species FEMALE-different art (same stats): the game shows a
        different sprite/palette when the mon is female. Imports the female
        front/back (and optional palettes) the user picks — anything skipped is
        seeded from the male art as a starting point they can replace on disk."""
        from PyQt6.QtWidgets import QMessageBox, QFileDialog
        proj = (self.project_info or {}).get("dir")
        if not proj:
            return
        short = species_const[len("SPECIES_"):].title()
        QMessageBox.information(
            self, "Set Female Art",
            f"Pick {short}'s FEMALE sprites next. They must be the same kind of "
            f"indexed PNG as its normal sprites (same size / colour count).\n\n"
            f"You can Cancel any picker to keep the normal art as a placeholder in "
            f"that slot and drop the file in later.")
        png = "PNG image (*.png)"
        pal = "Palette (*.pal *.png)"
        front, _ = QFileDialog.getOpenFileName(self, f"{short} — female FRONT sprite", proj, png)
        back, _ = QFileDialog.getOpenFileName(self, f"{short} — female BACK sprite", proj, png)
        npal, _ = QFileDialog.getOpenFileName(self, f"{short} — female palette (optional)", proj, pal)
        spal, _ = QFileDialog.getOpenFileName(self, f"{short} — female SHINY palette (optional)", proj, pal)
        try:
            from core.female_art import set_female_art, female_slug
            set_female_art(proj, species_const,
                           front_png=front or None, back_png=back or None,
                           normal_pal=npal or None, shiny_pal=spal or None)
        except Exception as e:
            import traceback
            QMessageBox.critical(self, "Set Female Art",
                                 f"Could not set female art:\n\n{e}")
            self._log_diag("female_art", traceback.format_exc()) if hasattr(self, "_log_diag") else None
            return
        folder = f"graphics/pokemon/{female_slug(species_const)}"
        QMessageBox.information(
            self, "Set Female Art",
            f"Female art wired for {short}.\n\n"
            f"Its female files live in:\n  {folder}/\n"
            f"(front.png, back.png, normal.pal, shiny.pal — replace any of them "
            f"anytime with your female art).\n\nBuild with Make to see it in-game: "
            f"a female {short} will use these; a male one uses the normal art. Same stats.")

    @staticmethod
    def _gender_ratio_macro(val):
        """int gender ratio (model form) → C macro (append_species form)."""
        if not isinstance(val, int):
            return "MON_GENDERLESS"
        return gender_to_c(val)

    def _form_stats_from_species_info(self, si):
        """Convert a model species_info dict into the flat stats dict that
        create_form expects (lists → indexed macros, int gender → macro). A new
        form starts as a copy of its base."""
        types = si.get("types") or ["TYPE_NORMAL", "TYPE_NORMAL"]
        abil = si.get("abilities") or ["ABILITY_NONE", "ABILITY_NONE", "ABILITY_NONE"]
        eggs = si.get("eggGroups") or ["EGG_GROUP_NONE", "EGG_GROUP_NONE"]

        def _int(key, default):
            v = si.get(key, default)
            try:
                return int(v)
            except (TypeError, ValueError):
                return default

        stats = {
            "baseHP": _int("baseHP", 1), "baseAttack": _int("baseAttack", 1),
            "baseDefense": _int("baseDefense", 1), "baseSpeed": _int("baseSpeed", 1),
            "baseSpAttack": _int("baseSpAttack", 1),
            "baseSpDefense": _int("baseSpDefense", 1),
            "type1": types[0], "type2": types[1] if len(types) > 1 else types[0],
            "catchRate": _int("catchRate", 255), "expYield": _int("expYield", 0),
            "genderRatio": self._gender_ratio_macro(si.get("genderRatio", 255)),
            "eggCycles": _int("eggCycles", 20), "friendship": _int("friendship", 70),
            "growthRate": si.get("growthRate") or "GROWTH_MEDIUM_FAST",
            "eggGroup1": eggs[0], "eggGroup2": eggs[1] if len(eggs) > 1 else eggs[0],
            "ability1": abil[0] if abil else "ABILITY_NONE",
            "ability2": abil[1] if len(abil) > 1 else "ABILITY_NONE",
            "bodyColor": si.get("bodyColor") or "BODY_COLOR_RED",
            "noFlip": si.get("noFlip") if si.get("noFlip") in ("TRUE", "FALSE") else "FALSE",
        }
        for k in ("evYield_HP", "evYield_Attack", "evYield_Defense",
                  "evYield_Speed", "evYield_SpAttack", "evYield_SpDefense"):
            v = si.get(k)
            if isinstance(v, int) and v:
                stats[k] = v
        return stats

    def _add_form(self, base_const):
        """Add a form to *base_const* in one cohesive step (the Add-Form wizard):
        choose new-species vs link-existing, set graphics, AND set the in-game
        trigger — then create/link the form and write the trigger as a form-change
        rule, so it's wired end to end and Form Changes already reflects it."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        if not proj or not getattr(self, "source_data", None):
            return
        data = self.source_data.get_pokemon_data() or {}
        if base_const not in data:
            return
        base_name = base_const[len("SPECIES_"):]
        cur = set((data[base_const].get("forms") or {}).keys())
        choices = [(c[len("SPECIES_"):], c) for c in sorted(data.keys())
                   if c != base_const and c not in cur]
        try:
            from ui.dialogs.add_form_dialog import AddFormDialog
        except Exception as e:
            QMessageBox.critical(self, "Add Form", f"Could not open Add Form:\n\n{e}")
            return
        dlg = AddFormDialog(self, base_name.replace("_", " ").title(), choices,
                            self._form_change_param_options(proj),
                            self._form_change_methods(proj))
        if not dlg.exec():
            return
        if dlg.is_existing():
            form_const = self._do_link_form(base_const, dlg.existing_const())
        else:
            own_image, own_palette = dlg.graphics_mode()
            form_const = self._do_create_form(base_const, dlg.form_suffix(),
                                              own_image, own_palette)
        if not form_const:
            return
        # Write the chosen trigger as a form-change rule on the base, so the form
        # is wired in-game without a separate trip to Form Changes (which now
        # already shows this rule).
        method, param = dlg.trigger()
        if method:
            from core.append_species import read_form_changes, set_form_change
            rules = [r for r in read_form_changes(proj, base_const)
                     if r.get("target") != form_const]
            rules.append({"method": method, "target": form_const, "param": param})
            # The form exists either way; a refused or failed trigger write is
            # reported, and the trigger can be set later from Form Changes.
            self._run_form_engine_patch(
                "Add Form: trigger", lambda: set_form_change(proj, base_const, rules))
        # Land back on the base so the dropdown lists the new form and the Forms
        # tab shows its just-written trigger rule (rules are anchored on the base).
        # Create left the tree on the new child; link left it on the base — handle
        # both so everything (panels, dropdown, Forms tab) ends up consistent.
        base_item = self._find_species_tree_item(base_const)
        tree = getattr(self.ui, "tree_pokemon", None)
        if base_item is not None and tree is not None and tree.currentItem() is not base_item:
            tree.setCurrentItem(base_item)          # fires the full reload path
        else:
            self.update_data(base_const)
            self._sync_form_bar(base_const, None)
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)

    def _do_create_form(self, base_const, suffix, own_image, own_palette):
        """Create a NEW form-species + mirror it into the model/tree (no dialogs).
        Returns the form const, or None on failure."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        data = self.source_data.get_pokemon_data() or {}
        base_name = base_const[len("SPECIES_"):]
        if not suffix:
            return None
        form_const = f"SPECIES_{base_name}_{suffix}"
        if form_const in (data[base_const].get("forms") or {}):
            QMessageBox.warning(self, "Add Form", f"{form_const} already exists.")
            return None
        base_si = data[base_const].get("species_info", {})
        stats = self._form_stats_from_species_info(base_si)
        from core.form_system_patch import apply_form_system
        from core.append_species import create_form

        def _create():
            apply_form_system(proj)
            create_form(proj, base_const, suffix, stats,
                        own_image=own_image, own_palette=own_palette)
        if not self._run_form_engine_patch("Add Form", _create):
            return None
        label = f"{base_name}_{suffix}"
        data[base_const].setdefault("forms", {})[form_const] = {
            "species_info": copy.deepcopy(base_si), "name": label,
        }
        base_item = self._find_species_tree_item(base_const)
        if base_item is not None:
            child = QTreeWidgetItem([label, form_const, base_const])
            try:
                child.setIcon(0, self._species_list_icon(base_const, form_const))
            except Exception:
                pass
            base_item.addChild(child)
            base_item.setExpanded(True)
            self.ui.tree_pokemon.setCurrentItem(child)
        for combo, txt in ((getattr(self.ui, "evo_species", None), label),
                           (getattr(self.ui, "starter1_species", None), label),
                           (getattr(self.ui, "starter2_species", None), label),
                           (getattr(self.ui, "starter3_species", None), label)):
            try:
                if combo is not None:
                    combo.addItem("    " + txt, form_const)
            except Exception:
                pass
        return form_const

    def _do_link_form(self, base_const, existing_const):
        """Link an EXISTING mon as a form + mirror into the model/tree (warns on a
        cross-family conflict). Returns the linked const, or None on cancel/failure."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        data = self.source_data.get_pokemon_data() or {}
        base_name = base_const[len("SPECIES_"):]
        if not existing_const:
            return None
        label = existing_const[len("SPECIES_"):]
        try:
            from core.form_system_patch import apply_form_system
            from core.append_species import link_existing_form, form_family_of
        except Exception as e:
            QMessageBox.critical(self, "Add Form", f"Could not link the form:\n\n{e}")
            return None
        try:
            fam = form_family_of(proj, existing_const)
        except Exception:
            fam = None
        if fam:
            if QMessageBox.question(
                    self, "Add Form",
                    f"{label} already belongs to a form family. A species can be in "
                    f"only one — linking it to {base_name} moves it here. Continue?"
            ) != QMessageBox.StandardButton.Yes:
                return None
        def _link():
            apply_form_system(proj)
            link_existing_form(proj, base_const, existing_const)
        if not self._run_form_engine_patch("Add Form", _link):
            return None
        data[base_const].setdefault("forms", {})[existing_const] = {
            "species_info": data.get(existing_const, {}).get("species_info", {}),
            "name": label, "linked": True,
        }
        base_item = self._find_species_tree_item(base_const)
        if base_item is not None:
            child = QTreeWidgetItem([label, existing_const, base_const])
            try:
                child.setIcon(0, self._species_list_icon(existing_const, None))
            except Exception:
                pass
            base_item.addChild(child)
            base_item.setExpanded(True)
        return existing_const

    def _delete_form(self, base_const, form_const):
        """Remove an alternate form: codegen cleanup + model + tree + dropdowns."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        if not proj or not getattr(self, "source_data", None):
            return
        data = self.source_data.get_pokemon_data() or {}
        finfo = (data.get(base_const, {}).get("forms") or {}).get(form_const, {})
        is_linked = bool(finfo.get("linked"))
        short = form_const[len("SPECIES_"):]
        base_short = base_const[len("SPECIES_"):]
        if is_linked:
            prompt = (f"Unlink {short} from {base_short}?\n\n{short} stays in the "
                      f"dex with its own data — it just stops being a form of "
                      f"{base_short}.")
        else:
            prompt = (f"Delete {form_const}?\n\nThis removes the form species and "
                      f"all of its data from the project. It cannot be undone.")
        if QMessageBox.question(self, "Delete Form", prompt) != QMessageBox.StandardButton.Yes:
            return
        egg_undo = None
        if not is_linked:
            egg_undo = self._egg_review_deletion(form_const)
            if egg_undo is False:
                return
        try:
            from core.append_species import delete_form, unlink_form
            if is_linked:
                unlink_form(proj, base_const, form_const)   # keep the species
            else:
                delete_form(proj, form_const)               # remove the species
        except Exception as e:
            if egg_undo is not None and egg_undo is not True:
                # The form is still there: put the Egg Species settings back.
                self._egg_model.table = egg_undo
                self._show_egg_species(self._egg_current)
            QMessageBox.critical(self, "Delete Form",
                                 f"Could not remove the form:\n\n{e}")
            return
        if egg_undo is not None and egg_undo is not True:
            # The deletion is already on disk, so its Egg Species update is
            # written now too (otherwise the game would not build).
            egg_errs = self._egg_model.flush()
            if egg_errs:
                if getattr(self, "_write_failures", None) is None:
                    self._write_failures = []
                self._write_failures.extend(egg_errs)
                QMessageBox.warning(self, "Delete Form",
                                    "\n\n".join(egg_errs))
            self._show_egg_species(self._egg_current)
        (data.get(base_const, {}).get("forms") or {}).pop(form_const, None)
        base_item = self._find_species_tree_item(base_const)
        if base_item is not None:
            for i in range(base_item.childCount()):
                if base_item.child(i).text(1) == form_const:
                    base_item.removeChild(base_item.child(i))
                    break
        for combo in (getattr(self.ui, "evo_species", None),
                      getattr(self.ui, "starter1_species", None),
                      getattr(self.ui, "starter2_species", None),
                      getattr(self.ui, "starter3_species", None)):
            try:
                if combo is not None:
                    idx = combo.findData(form_const)
                    if idx >= 0:
                        combo.removeItem(idx)
            except Exception:
                pass
        # Always land on the base after a delete/unlink so the dropdown drops the
        # removed form and the Forms tab reloads — whether or not that form was the
        # one being viewed.
        if getattr(self, "previous_selected_form", None) == form_const:
            self.previous_selected_form = None
        tree = getattr(self.ui, "tree_pokemon", None)
        if base_item is not None and tree is not None and tree.currentItem() is not base_item:
            tree.setCurrentItem(base_item)          # fires the full reload path
        else:
            self.update_data(base_const)
            self._sync_form_bar(base_const, None)
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)

    # Advance Map's weather option labels, keyed by the weather VALUE (the byte
    # stored in a map header — AM indexes its list by that byte). Using AM's exact
    # wording so a rule reads the same as what the user sees in their map editor:
    # notably value 2 is "Regular weather" (the normal everyday outdoor weather most
    # maps use), NOT a special "sunny" effect. Any value not listed (custom weather,
    # or higher ids AM doesn't label) falls back to the prettified constant name.
    _ADVANCEMAP_WEATHER_LABELS = {
        0: "In-house weather",
        1: "Sunny weather with clouds in water",
        2: "Regular weather",
        3: "Rainy weather",
        4: "Three snow flakes",
        5: "Rain with thunder storm",
        6: "Steady mist",
        7: "Steady snowing",
        8: "Sand storm",
        9: "Mist from top right corner",
        10: "Dense bright mist",
        11: "Cloudy",
        12: "Underground flashes",
    }

    @staticmethod
    def _parse_weather_constants(proj):
        """[(WEATHER_* const, label), …] parsed from include/constants/weather.h
        (no get_constant category for weather). Labels match Advance Map's weather
        option names by value; an unrecognised value falls back to the prettified
        constant name. Empty list if absent."""
        out = []
        path = os.path.join(proj, "include", "constants", "weather.h")
        labels = MainWindow._ADVANCEMAP_WEATHER_LABELS
        try:
            with open(path, encoding="utf-8") as f:
                for m in re.finditer(r"#define\s+(WEATHER_\w+)\s+(\d+)", f.read()):
                    c, val = m.group(1), int(m.group(2))
                    label = labels.get(val, c[len("WEATHER_"):].replace("_", " ").title())
                    out.append((c, label))
        except Exception:
            pass
        return out

    @staticmethod
    def _parse_flag_constants(proj):
        """[(FLAG_* const, label), …] from include/constants/flags.h for the story-
        flag form trigger. Lists every FLAG_* the project defines — the user picks
        the progress flag their scripts set; a combo type-ahead makes the long list
        navigable. Project-parsed; no hardcoding. Empty list if absent."""
        out, seen = [], set()
        path = os.path.join(proj, "include", "constants", "flags.h")
        try:
            with open(path, encoding="utf-8") as f:
                for m in re.finditer(r"#define\s+(FLAG_\w+)\b", f.read()):
                    c = m.group(1)
                    if c not in seen:
                        seen.add(c)
                        out.append((c, c[len("FLAG_"):]))
        except Exception:
            pass
        return out

    def _form_change_param_options(self, proj):
        """Build {FORM_CHANGE_* : [(value_const, label), …]} for the dynamic
        Parameter dropdowns, loaded from the project — real items, real weather,
        real story flags, the conventional time-of-day periods. All project-parsed;
        no hardcoding."""
        opts = {}
        items = [("ITEM_NONE", "None")]
        try:
            for k, v in (self.source_data.get_pokemon_items() or {}).items():
                name = (v.get("english") or v.get("name") or k) if isinstance(v, dict) else k
                items.append((k, name))
        except Exception:
            pass
        opts["FORM_CHANGE_ITEM_HOLD"] = items
        opts["FORM_CHANGE_ITEM_USE"] = items
        opts["FORM_CHANGE_WEATHER"] = self._parse_weather_constants(proj)
        opts["FORM_CHANGE_FLAG"] = self._parse_flag_constants(proj)
        # Status conditions — the standard pokefirered STATUS1_* masks (engine
        # constants, like the time-of-day periods, so a curated list is fine). The
        # mon shows the form while afflicted and reverts when cured.
        opts["FORM_CHANGE_STATUS"] = [
            ("STATUS1_POISON", "Poisoned"),
            ("STATUS1_TOXIC_POISON", "Badly poisoned"),
            ("STATUS1_BURN", "Burned"),
            ("STATUS1_PARALYSIS", "Paralyzed"),
            ("STATUS1_SLEEP", "Asleep"),
            ("STATUS1_FREEZE", "Frozen"),
            ("STATUS1_ANY", "Any status"),
        ]
        # Time of day is RTC-dependent (PorySuite adds no clock); offer the
        # conventional periods a project's PorySuite_GetTimeOfDay would report.
        opts["FORM_CHANGE_TIME_OF_DAY"] = [("0", "Morning"), ("1", "Day"), ("2", "Night")]
        moves = []
        try:
            for k, v in (self.source_data.get_pokemon_moves() or {}).items():
                name = v.get("name") if isinstance(v, dict) else None
                moves.append((k, name or k))
        except Exception:
            logging.getLogger(__name__).exception("form rules: moves")
        opts["FORM_CHANGE_BATTLE_MOVE"] = moves
        opts["FORM_CHANGE_BATTLE_STANCE_SHIELD"] = [("0", "Any status move")] + moves
        opts["FORM_CHANGE_BATTLE_WEATHER"] = [
            (c, c[len("B_WEATHER_"):].replace("_", " ").capitalize())
            for c in self._header_defines(proj, "battle.h", "B_WEATHER_")]
        opts["FORM_CHANGE_BATTLE_HIT"] = [
            (c, c[len("FORM_HIT_"):].replace("_", " ").capitalize())
            for c in self._header_defines(proj, "form_change_types.h", "FORM_HIT_")]
        for method in ("FORM_CHANGE_BATTLE_STANCE_BLADE", "FORM_CHANGE_BATTLE_KO",
                       "FORM_CHANGE_BATTLE_SWITCH_OUT"):
            opts[method] = [("0", "—")]
        return opts

    @staticmethod
    def _header_defines(proj, header, prefix):
        """The names starting with *prefix* that the project defines in
        include/constants/*header*, in order."""
        try:
            with open(os.path.join(proj or "", "include", "constants", header),
                      encoding="utf-8") as f:
                return re.findall(rf"^#define\s+({prefix}\w+)\s+\S", f.read(), re.M)
        except OSError:
            return []

    # What the further fields of a project's `struct FormChange` hold, for the
    # names PorySuite knows. Any other field is offered as a number to type.
    _FORM_FIELD_TEXT = {
        "ability": ("Needs ability", "Only while it has this ability."),
        "fromSpecies": ("Only from", "Only from this form."),
        "minLevel": ("From level", "Only from this level. 0 = any level."),
        "maxHpPercent": ("HP at most %",
                         "Only while it has at most this share of its HP. 0 = it does not matter."),
    }

    def _form_change_fields(self, proj, species_choices):
        """The columns for the fields a rule has past its parameter, read from
        the project's own struct."""
        from core.append_species import form_change_fields
        out = []
        for name in form_change_fields(proj) if proj else []:
            label, tip = self._FORM_FIELD_TEXT.get(
                name, (re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).capitalize(), name))
            options = None
            if name == "ability":
                options = [("0", "Any")]
                abilities = self.source_data.get_pokemon_abilities() or {}
                options += [(k, (v.get("name") if isinstance(v, dict) else None) or k)
                            for k, v in abilities.items() if k != "ABILITY_NONE"]
            elif name.lower().endswith("species"):
                options = [("0", "Any form")] + [(c, label_.strip())
                                                 for label_, c in species_choices]
            out.append({"label": label, "tip": tip, "options": options})
        return out

    @staticmethod
    def _form_method_notes(proj):
        """{FORM_CHANGE_*: the comment behind it in the project's header}: what
        the parameter means there, in the project's own words."""
        out = {}
        last = None
        try:
            with open(os.path.join(proj or "", "include", "constants",
                                   "form_change_types.h"), encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            return out
        for line in lines:
            m = re.match(r"#define\s+(FORM_CHANGE_\w+)\s+\d+\s*//\s*(.+)", line)
            go_on = re.match(r"\s+//\s*(.+)", line)
            if m:
                last = m.group(1)
                out[last] = m.group(2).strip()
            elif go_on and last:
                out[last] += " " + go_on.group(1).strip()
            else:
                last = None
        return out

    # Triggers PorySuite has a dedicated, guided UI for (friendly label + a real
    # Parameter dropdown). Everything else the project's engine defines is offered
    # generically as "Undefined: …" with a free-typed parameter.
    _FORM_METHOD_FRIENDLY = [
        ("FORM_CHANGE_ITEM_HOLD", "Holds an item"),
        ("FORM_CHANGE_TIME_OF_DAY", "Time of day"),
        ("FORM_CHANGE_WEATHER", "Overworld weather"),
        ("FORM_CHANGE_FLAG", "After a story flag is set"),
        ("FORM_CHANGE_STATUS", "Has a status condition"),
        ("FORM_CHANGE_HP_BELOW", "In battle: HP below %"),
        ("FORM_CHANGE_BATTLE_HP_ABOVE", "In battle: HP at least %"),
        ("FORM_CHANGE_BATTLE_TURN_HP_BELOW", "In battle, turn end: HP at most %"),
        ("FORM_CHANGE_BATTLE_TURN_HP_ABOVE", "In battle, turn end: HP above %"),
        ("FORM_CHANGE_BATTLE_HP_BELOW_STAYS", "In battle: once HP is at most %"),
        ("FORM_CHANGE_BATTLE_WEATHER", "In battle: weather"),
        ("FORM_CHANGE_BATTLE_TURN", "In battle: every turn end"),
        ("FORM_CHANGE_BATTLE_STANCE_BLADE", "In battle: before a damaging move"),
        ("FORM_CHANGE_BATTLE_STANCE_SHIELD", "In battle: before a status move"),
        ("FORM_CHANGE_BATTLE_MOVE", "In battle: after using a move"),
        ("FORM_CHANGE_BATTLE_HIT", "In battle: when it is hit"),
        ("FORM_CHANGE_BATTLE_KO", "In battle: after a knock-out"),
        ("FORM_CHANGE_BATTLE_SWITCH_OUT", "In battle: after leaving the field"),
    ]
    # Not offered for NEW rules: END is the list terminator; ITEM_USE has no in-game
    # dispatch hook yet (a dead option).
    _FORM_METHOD_EXCLUDE = {"FORM_CHANGE_END", "FORM_CHANGE_ITEM_USE"}

    def _form_change_methods(self, proj):
        """Trigger choices for the form-rule dropdowns, PARSED from THIS project's
        include/constants/form_change_types.h — so a hack only ever sees the triggers
        its own engine actually defines (nothing PorySuite-specific is forced on a
        vanilla project). The ones we have a guided UI for get a friendly label; any
        other FORM_CHANGE_* the engine defines is still offered, labelled
        'Undefined: NAME' with a free-typed parameter, so a code-only trigger can be
        selected instead of being unusable. Returns [(label, const)]."""
        import os, re
        friendly = dict(self._FORM_METHOD_FRIENDLY)
        present = []
        try:
            path = os.path.join(proj or "", "include", "constants", "form_change_types.h")
            with open(path, encoding="utf-8") as f:
                for m in re.finditer(r"#define\s+(FORM_CHANGE_[A-Z0-9_]+)", f.read()):
                    if m.group(1) not in present:
                        present.append(m.group(1))
        except Exception:
            present = []
        out = []
        for const, label in self._FORM_METHOD_FRIENDLY:      # guided ones first, in order
            if const in present:
                out.append((label, const))
        for const in present:                                # engine-defined extras
            if const in self._FORM_METHOD_EXCLUDE or const in friendly:
                continue
            nice = const[len("FORM_CHANGE_"):].replace("_", " ").title()
            out.append((f"Undefined: {nice}", const))
        if not out:                                          # parse failed → guided set
            out = [(label, const) for const, label in self._FORM_METHOD_FRIENDLY
                   if "_BATTLE_" not in const and const != "FORM_CHANGE_HP_BELOW"]
        return out

    def _edit_form_changes(self, species_const):
        """Open the in-game form-change editor for *species_const* — its rules for
        turning into ANOTHER species under a trigger (the expansion model: a form
        change is a species swap, target = any mon). On OK, write to the engine
        (Layer B). Edits THIS species' table, so opening it on a form edits that
        form's rules."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        if not proj or not getattr(self, "source_data", None):
            return
        data = self.source_data.get_pokemon_data() or {}
        # "Becomes" choices: every species in the dex + its forms (target any mon)
        choices = []
        for b in sorted(data.keys()):
            choices.append((b[len("SPECIES_"):], b))
            for fc in (data[b].get("forms") or {}):
                choices.append(("    " + fc[len("SPECIES_"):], fc))
        who = species_const[len("SPECIES_"):].replace("_", " ").title()
        try:
            from core.append_species import read_form_changes, set_form_change
            from ui.dialogs.form_change_dialog import FormChangeDialog
        except Exception as e:
            QMessageBox.critical(self, "Form Changes",
                                 f"Could not open the editor:\n\n{e}")
            return
        try:
            entries = read_form_changes(proj, species_const)
        except Exception:
            entries = []
        # The dialog open is wrapped so a runtime error can never fail silently
        # (Qt swallows slot exceptions to stderr): log the full traceback to a
        # dedicated diag file + show the cause instead of "nothing happens".
        try:
            dlg = FormChangeDialog(self, who, choices,
                                   self._form_change_param_options(proj), entries,
                                   self._form_change_methods(proj),
                                   self._form_change_fields(proj, choices),
                                   self._form_method_notes(proj))
            accepted = dlg.exec()
        except Exception as exc:
            import traceback
            logging.getLogger(__name__).exception(
                "Form-change editor failed to open for %s", species_const)
            try:
                from core.app_info import state_path
                diag = state_path("diag_formchange.log")
                with open(diag, "a", encoding="utf-8", newline='\n') as f:
                    f.write(f"\n[{species_const}] {exc!r}\n{traceback.format_exc()}\n")
            except Exception:
                pass
            QMessageBox.critical(
                self, "Form Changes",
                f"The form-change editor hit an error and couldn't open:\n\n{exc}\n\n"
                f"The full details were written to diag_formchange.log.")
            return
        if accepted:
            entries = dlg.entries()
            if not self._run_form_engine_patch(
                    "Form Changes", lambda: set_form_change(proj, species_const, entries)):
                return
            self.setWindowModified(True)
            self.sectionDirtyChanged.emit("species", True)

    # ── In-page form selector bar (above the species sub-tabs) ────────────
    # The form dropdown swaps the displayed form (driving the tree's existing
    # save-then-load flow); Add / Delete / Form Changes sit right next to it, so
    # the whole feature lives on the main page instead of a right-click menu.

    def _setup_form_bar(self):
        """Build the form-selector bar and slot it above the species editor tabs."""
        from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                                      QComboBox, QPushButton)
        from ui.custom_widgets.scroll_guard import install_scroll_guard
        splitter = getattr(self.ui, "pokemon_list_splitter", None)
        tabs = getattr(self.ui, "tab_pokemon_data", None)
        if splitter is None or tabs is None:
            return

        bar = QWidget()
        h = QHBoxLayout(bar)
        h.setContentsMargins(6, 4, 6, 2)
        h.setSpacing(6)
        h.addWidget(QLabel("Form:"))
        self._form_combo = QComboBox()
        self._form_combo.setMinimumWidth(170)
        self._form_combo.setToolTip(
            "Switch between the base species and its alternate forms.\n"
            "Stats, graphics and everything else update to the selected form.")
        install_scroll_guard(self._form_combo)
        h.addWidget(self._form_combo)
        h.addStretch(1)

        container = QWidget()
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(bar)
        v.addWidget(tabs)            # reparents the tab widget into the container
        splitter.insertWidget(1, container)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)

        self._form_combo.currentIndexChanged.connect(self._on_form_combo_changed)
        # All form management (Add / Delete / Modernize + the in-game form-change
        # editor) now lives in the Pokémon "Forms" sub-tab; the bar keeps only the
        # form switcher.
        self._setup_forms_tab()

    # Help text shown beside the form-change rules table (Forms sub-tab). Plain
    # English; lays out how each trigger behaves + the caveats so the user doesn't
    # have to learn them by trial and error.
    _FORMS_HELP_HTML = """
<h3>How form changes work</h3>
<p>A rule makes this species turn into <b>another</b> species while a condition is true,
and turn back to <b>this</b> species when it stops. Rules are read top to bottom &mdash;
the first match wins.</p>
<p><b>Picking a species under &ldquo;Becomes&rdquo; links it as a form of this one.</b>
You don&rsquo;t set it up separately; choosing it here makes it part of this species&rsquo;
form family.</p>

<h3>Triggers (&ldquo;When&rdquo;)</h3>
<ul>
<li><b>Holds an item</b> &mdash; while the mon holds that item; reverts the moment it&rsquo;s
taken off.</li>
<li><b>Time of day</b> &mdash; needs a clock in your project. PorySuite doesn&rsquo;t add
one, so this only fires if your hack has its own day/night system.</li>
<li><b>Overworld weather</b> &mdash; while that weather is active. Names match Advance Map.
&ldquo;Rainy weather&rdquo; also covers thunderstorms and downpours. Note that
<b>&ldquo;Regular weather&rdquo; is the normal everyday outdoor weather</b> most maps use,
so a form set on it shows almost everywhere outdoors.</li>
<li><b>After a story flag is set</b> &mdash; while that flag is on (a flag your scripts set,
e.g. after clearing a dungeon). Use a <b>permanent</b> flag, not a TEMP one &mdash; TEMP
flags reset every time you change maps.</li>
<li><b>Has a status condition</b> &mdash; while the mon is poisoned / burned / asleep / etc.;
reverts when cured. Works both walking around <b>and during battle</b> (it re-checks at the
end of each turn).</li>
<li><b>In battle: &hellip;</b> &mdash; only offered when your project&rsquo;s engine has them: a share of
HP, the battle weather, a move, a knock-out, every other turn. Rest the mouse on a rule to read what
your project says about its trigger and parameter. These forms end with the battle.</li>
</ul>
<p>When your project&rsquo;s rules have more conditions (an ability, a level, a form to start from),
each has a column of its own. &ldquo;Any&rdquo; and 0 mean it does not matter.</p>

<h3>When it updates</h3>
<p>Outside battle, forms re-check at safe moments: opening the Pok&eacute;mon menu, entering
a battle, the weather changing, and walking to a new map. It is <b>not</b> the exact instant
a flag or status flips between those &mdash; the next of those moments catches up (usually
immediate in practice). In battle, status forms re-check at the end of each turn.</p>

<h3>Reverting</h3>
<p>When no rule&rsquo;s condition is true, the mon returns to its <b>base</b> form (this
species).</p>

<h3>Heads-up: linking a real species</h3>
<p>If &ldquo;Becomes&rdquo; points at a <b>real species you also use normally</b> (say a
legendary), that species becomes a form of this one too &mdash; so if you ever carry it on
its own, it will also turn back into this species when its condition isn&rsquo;t met. To
keep a species usable on its own, use <b>Add Form &rarr; &ldquo;create a new form&rdquo;</b>
(a private copy) instead of pointing at the real one.</p>

<h3>Don&rsquo;t forget to build</h3>
<p>Click <b>Save form changes</b>, then <b>Make</b> / rebuild for the change to take effect
in the game.</p>
"""

    def _setup_forms_tab(self):
        """Build the Pokémon 'Forms' sub-tab — Add / Delete / Modernize a form plus
        the inline in-game form-change rules editor — and insert it right after
        the tab holding Evolutions. The form dropdown stays in the bar for
        switching."""
        from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                                      QPushButton, QSplitter, QTextBrowser)
        from PyQt6.QtCore import Qt
        from ui.dialogs.form_change_dialog import FormChangePanel
        tabs = getattr(self.ui, "tab_pokemon_data", None)
        evos = getattr(self.ui, "tab_pokemon_evos", None)
        if tabs is None:
            return
        page = QWidget()
        v = QVBoxLayout(page)
        self._forms_header = QLabel("Forms")
        self._forms_header.setWordWrap(True)
        v.addWidget(self._forms_header)

        row = QHBoxLayout()
        self._form_add_btn = QPushButton("+ Add Form")
        self._form_del_btn = QPushButton("Delete Form")
        self._form_modernize_btn = QPushButton("Modernize Forms…")
        self._form_add_btn.setToolTip(
            "Create a new form, or link an existing mon — with its in-game trigger.")
        self._form_del_btn.setToolTip(
            "Delete (or unlink) the form currently shown in the Form dropdown.")
        self._form_modernize_btn.setToolTip(
            "This species still uses pokefirered's legacy build-time form system.\n"
            "Convert its forms into real, fully-editable species (opt-in, reversible).")
        self._form_modernize_btn.setStyleSheet(
            "QPushButton { background:#3d2e00; border:1px solid #ffb74d; "
            "border-radius:4px; padding:2px 8px; } QPushButton:hover { background:#4d3a00; }")
        self._form_modernize_btn.setVisible(False)
        row.addWidget(self._form_add_btn)
        row.addWidget(self._form_del_btn)
        row.addStretch(1)
        row.addWidget(self._form_modernize_btn)
        v.addLayout(row)

        v.addWidget(QLabel("In-game form changes — what makes this species morph:"))
        # Rules editor (left) + a help panel (right) in a resizable splitter — the help
        # lays out how triggers behave + the caveats in the space beside the rules.
        split = QSplitter(Qt.Orientation.Horizontal)
        self._form_changes_panel = FormChangePanel(split)
        split.addWidget(self._form_changes_panel)
        help_box = QTextBrowser()
        help_box.setOpenExternalLinks(False)
        help_box.setStyleSheet("QTextBrowser { background: transparent; }")
        help_box.setHtml(self._FORMS_HELP_HTML)
        help_box.setMinimumWidth(280)
        split.addWidget(help_box)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        v.addWidget(split, 1)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        self._form_save_btn = QPushButton("Save form changes")
        self._form_save_btn.setToolTip("Write these form-change rules to the engine.")
        save_row.addWidget(self._form_save_btn)
        v.addLayout(save_row)

        host = self._pokemon_subtab_of(evos) if evos is not None else None
        idx = (tabs.indexOf(host) + 1) if host is not None else tabs.count()
        tabs.insertTab(idx, page, "Forms")

        self._form_add_btn.clicked.connect(lambda *_: self._form_bar_add())
        self._form_del_btn.clicked.connect(lambda *_: self._form_bar_delete())
        self._form_modernize_btn.clicked.connect(lambda *_: self._form_bar_modernize())
        self._form_save_btn.clicked.connect(lambda *_: self._save_form_changes())
        # Editing a rule marks the section dirty so the unsaved state is visible
        # (the panel guards programmatic load() so this only fires on real edits).
        self._form_changes_panel.modified.connect(self._on_form_rules_edited)
        self._form_rules_dirty = False

    def _pokemon_subtab_of(self, widget):
        """The Pokémon sub-tab page that holds *widget* (the widget itself,
        or the page it was moved into, such as Evolutions inside Evo
        Family); None when it is in none of them."""
        tabs = self.ui.tab_pokemon_data
        w = widget
        while w is not None:
            if tabs.indexOf(w) >= 0:
                return w
            w = w.parentWidget()
        return None

    def _on_form_rules_edited(self):
        self._form_rules_dirty = True
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)

    def _load_forms_tab(self, species):
        """Populate the Forms sub-tab (header + form-change rules) for the selected
        species, and enable Delete only when a deletable form is shown."""
        panel = getattr(self, "_form_changes_panel", None)
        if panel is None or not getattr(self, "source_data", None) or not species:
            return
        # Flush unsaved rule edits for the PREVIOUSLY-loaded species before we
        # repopulate the panel — otherwise switching species silently discards them.
        prev = getattr(self, "_forms_tab_species", None)
        if getattr(self, "_form_rules_dirty", False) and prev and prev != species:
            prev_entries = panel.entries()
            if not self._save_form_changes(notify=False):
                # Not written (refused or cancelled). Keep the rules instead of
                # letting the reload below throw them away: Save tries them
                # again, and coming back to that species shows them.
                if getattr(self, "_pending_form_rules", None) is None:
                    self._pending_form_rules = {}
                self._pending_form_rules[prev] = prev_entries
        proj = (self.project_info or {}).get("dir")
        data = self.source_data.get_pokemon_data() or {}
        who = species[len("SPECIES_"):].replace("_", " ").title()
        if hasattr(self, "_forms_header"):
            self._forms_header.setText(
                f"<b>{who}</b> — add forms, and set what makes it morph in-game.")
        choices = []
        for b in sorted(data.keys()):
            choices.append((b[len("SPECIES_"):], b))
            for fc in (data[b].get("forms") or {}):
                choices.append(("    " + fc[len("SPECIES_"):], fc))
        try:
            from core.append_species import read_form_changes
            entries = read_form_changes(proj, species) if proj else []
        except Exception:
            entries = []
        # Rules the user edited here earlier that could not be written yet
        # come back as they were left, still unsaved.
        pending = (getattr(self, "_pending_form_rules", None) or {}).pop(
            species, None)
        if pending is not None:
            entries = [dict(e) for e in pending]
        # Auto-populate the table with the forms this species ALREADY has: any form in
        # the family that doesn't yet have a rule gets a pre-filled row (Becomes = that
        # form, trigger blank for the user to set) — so an existing form is never absent
        # from the table and never has to be re-added by hand. Blank-trigger rows aren't
        # saved (entries() skips them) until a trigger is chosen.
        covered = {e.get("target") for e in entries}
        for fc in (data.get(species, {}).get("forms") or {}):
            if fc not in covered:
                entries.append({"method": "", "target": fc, "param": ""})
        opts = self._form_change_param_options(proj) if proj else {}
        methods = self._form_change_methods(proj)   # project-parsed triggers (+ 'Undefined:' extras)
        panel.load(who, choices, opts, entries, methods,   # load() is _loading-guarded
                   self._form_change_fields(proj, choices),
                   self._form_method_notes(proj))
        self._forms_tab_species = species
        # Freshly loaded = clean, unless these are kept unsaved rules.
        self._form_rules_dirty = pending is not None

    def _save_form_changes(self, notify=True, species=None, entries=None):
        """Write the Forms sub-tab's edited rules to the engine for the species
        currently loaded in the tab, or *species* / *entries* when given (rules
        kept from a species the user left while they could not be written).
        *notify* shows a confirmation dialog (button save); it's suppressed on
        the silent auto-flush when switching species and on Save All.
        Returns True when the rules were written."""
        from PyQt6.QtWidgets import QMessageBox
        proj = (self.project_info or {}).get("dir")
        from_panel = species is None
        if from_panel:
            species = getattr(self, "_forms_tab_species", None)
            panel = getattr(self, "_form_changes_panel", None)
            if panel is None:
                return False
            entries = panel.entries()
        if not proj or not species:
            return False
        from core.append_species import set_form_change
        if not self._run_form_engine_patch(
                "Form Changes", lambda: set_form_change(proj, species, entries)):
            return False                 # rules stay dirty: nothing is lost
        getattr(self, "_pending_form_rules", {}).pop(species, None)
        if not from_panel:
            return True
        self._form_rules_dirty = False
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)
        if notify:
            QMessageBox.information(
                self, "Form Changes",
                f"Saved in-game form changes for {species[len('SPECIES_'):]}. "
                f"Build with Make to play them.")
        return True

    def _run_form_engine_patch(self, title, action):
        """Run a form engine write (*action*, no arguments) and report any
        failure. Returns True when it completed.

        A generated form file (src/form_change.c, src/in_battle_forms.c,
        src/form_species.c) that holds the project's own changes stops the
        write before anything is touched; the user then chooses, per file, to
        KEEP it (left exactly as it is; everything else saves) or to BACK IT UP
        and regenerate it. "Keep" is remembered for the rest of the session. A
        cancel or any other failure is shown and recorded in
        ``_write_failures`` so a save that depends on it is not reported as
        complete."""
        from PyQt6.QtWidgets import QMessageBox
        from core.form_system_patch import (
            GeneratedFileEdited, generated_file_decisions, KEEP_FILE)
        kept = getattr(self, "_kept_form_files", None)
        if kept is None:
            kept = self._kept_form_files = set()
        decisions = {p: KEEP_FILE for p in kept}
        asked = set()
        while True:
            try:
                with generated_file_decisions(decisions):
                    action()
                return True
            except GeneratedFileEdited as e:
                new = [p for p in e.paths if p not in asked]
                choice = self._ask_generated_form_files(title, new) if new else None
                if choice is None:
                    names = ", ".join(os.path.basename(p) for p in e.paths)
                    msg = (f"nothing was saved because {names} holds your own "
                           f"changes and no choice was made (keep it, or back it "
                           f"up and regenerate it). Save again to choose.")
                    self._record_form_failure(title, msg)
                    QMessageBox.warning(self, title, f"{title}: NOT saved - {msg}")
                    return False
                asked.update(new)
                for p in new:
                    decisions[p] = choice
                    if choice == KEEP_FILE:
                        kept.add(p)
            except Exception as e:
                logging.getLogger(__name__).exception("%s failed", title)
                self._record_form_failure(title, f"failed: {e}")
                QMessageBox.critical(
                    self, title,
                    f"{title} failed:\n\n{e}\n\nThe details are in the crash log. "
                    f"If part of it was written, you can revert it from the Git panel.")
                return False

    def _flush_form_rules_for_save(self):
        """Write the Forms sub-tab's unsaved rules, and any kept from a species
        the user left while they could not be written."""
        if getattr(self, "_form_rules_dirty", False):
            self._save_form_changes(notify=False)
        for sp, ents in list((getattr(self, "_pending_form_rules", None)
                              or {}).items()):
            self._save_form_changes(notify=False, species=sp, entries=ents)

    def _record_form_failure(self, title, message):
        failures = getattr(self, "_write_failures", None)
        if failures is None:
            failures = self._write_failures = []
        failures.append(f"{title}: {message}")
        try:
            self.logSignal.emit(f"{title}: {message}")
        except Exception:
            pass

    def _ask_generated_form_files(self, title, paths):
        """Ask what to do with generated form files that hold the project's
        own changes. Returns KEEP_FILE, BACKUP_AND_REGENERATE or None (cancel)."""
        from PyQt6.QtWidgets import QMessageBox
        from core.form_system_patch import (
            KEEP_FILE, BACKUP_AND_REGENERATE, backup_path_for)
        listing = "\n".join(
            f"  • {p}\n      backup would be: {os.path.basename(backup_path_for(p))}"
            for p in paths)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(
            "PorySuite-Z normally writes these engine files itself, but they hold "
            "changes PorySuite did not make (or are your own files with the same "
            "name). Nothing has been written yet.\n\n" + listing)
        box.setInformativeText(
            "Keep my file: PorySuite leaves the file exactly as it is and saves "
            "everything else (your form-change rules included). PorySuite's own "
            "updates to that file will not reach it.\n\n"
            "Back up and regenerate: your version is copied next to it under the "
            "backup name above (the build ignores it), then PorySuite writes its "
            "own version. Your changes leave the game until you copy them back.\n\n"
            "Cancel: nothing is written; your edits stay in the editor.")
        keep_btn = box.addButton("Keep my file", QMessageBox.ButtonRole.AcceptRole)
        backup_btn = box.addButton("Back up and regenerate",
                                   QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(keep_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is keep_btn:
            return KEEP_FILE
        if clicked is backup_btn:
            return BACKUP_AND_REGENERATE
        return None

    def _sync_form_bar(self, base, form):
        """Repopulate + select the form dropdown to match the loaded species.

        Entries:
          • DETECTED vanilla formes (int data = forme index) — read from the
            engine's graphics encoding by core.forme_detect. Deoxys lists
            Normal / Attack / Defense (engine-named via OBJ_EVENT_GFX_DEOXYS_N/A/D
            + ShouldIgnoreDeoxysForm's "normal Deoxys form").
          • APPENDED form species (str const data) — user-added forms; shown
            under a "Normal" base entry.
        A mon with only ONE form gets an EMPTY, disabled dropdown — there's
        nothing to pick, so it shows nothing (no stray "Base — NAME").
        Signal-blocked so it never re-triggers a load."""
        from PyQt6.QtCore import QSignalBlocker
        combo = getattr(self, "_form_combo", None)
        if combo is None or not getattr(self, "source_data", None) or not base:
            return
        data = self.source_data.get_pokemon_data() or {}
        appended = list((data.get(base, {}).get("forms") or {}).keys())
        formes = self._formes_for(base)
        with QSignalBlocker(combo):
            combo.clear()
            combo.setProperty("base_const", base)
            if formes:
                for i, fm in enumerate(formes):            # Normal / Attack / Defense
                    combo.addItem(fm["name"], i)
            elif appended:
                # No vanilla formes, but user-added forms exist → the base is the
                # default/unchanged form ("Normal") that the appended forms sit under.
                combo.addItem("Normal", 0)
            # else: a single-form mon — leave the dropdown empty (nothing to pick).
            for fc in appended:                            # appended species
                # show just the form part ("DEOXYS_ATTACK" → "Attack"), falling
                # back to the bare const name if it isn't prefixed by the base.
                if fc.startswith(base + "_"):
                    label = fc[len(base) + 1:]
                else:
                    label = fc[len("SPECIES_"):] if fc.startswith("SPECIES_") else fc
                combo.addItem(label.replace("_", " ").title(), fc)
            if isinstance(form, str) and form:
                sel = form
            else:
                af = getattr(self, "_active_forme", None)
                sel = (af["index"] if (af and af.get("species") == base and formes)
                       else 0)
            i = combo.findData(sel)
            combo.setCurrentIndex(i if i >= 0 else 0)
        # Nothing to choose for a single-form mon → inert, empty dropdown.
        combo.setEnabled(combo.count() > 1)
        # Offer "Modernize" only on a mon still using the legacy build-time forme
        # system (forme_detect found formes); once modernized it detects none.
        if hasattr(self, "_form_modernize_btn"):
            self._form_modernize_btn.setVisible(bool(formes))
        # Keep the active-forme state consistent with the shown selection (no
        # re-render — the current load already painted this species).
        if formes and not (isinstance(form, str) and form):
            cur = combo.currentData()
            if isinstance(cur, int):
                self._set_active_forme(base, formes, cur)
        # Delete is enabled when the dropdown is showing a real (appended/linked)
        # form — driven by the actual selection, not the passed-in form, so it's
        # right whether the form was picked in the tree or the dropdown.
        sel = combo.currentData()
        if hasattr(self, "_form_del_btn"):
            self._form_del_btn.setEnabled(isinstance(sel, str) and bool(sel))
        # Load the Forms sub-tab for the selected species (its form-change rules).
        self._load_forms_tab(sel if (isinstance(sel, str) and sel) else base)

    def _on_form_combo_changed(self, idx):
        """User picked a form in the bar.

        A DETECTED forme (int = forme index) re-renders the current species with
        that forme's sheet / icon / frame — no species change. An APPENDED form
        (str const) selects the matching tree row, reusing the tree's save-then-
        load flow."""
        if getattr(self, "_is_updating_selection", False) or idx < 0:
            return
        combo = self._form_combo
        base = combo.property("base_const")
        val = combo.itemData(idx)
        if not base:
            return
        if isinstance(val, int):
            # a detected vanilla forme of this species (e.g. a Deoxys forme)
            formes = self._formes_for(base)
            # Persist base edits before update_data() overwrites the widgets — but
            # ONLY when we're currently on the base (no active forme). A forme view
            # shows READ-ONLY forme stats; saving that back would corrupt the base.
            if getattr(self, "_active_forme", None) is None and self.previous_selected_species:
                if self.save_species_data(self.previous_selected_species, form=None):
                    self.setWindowModified(True)
                    self.sectionDirtyChanged.emit("species", True)
            self._set_active_forme(base, formes, val)
            self.update_data(base)
            return
        # appended-species form → drive the existing tree save/load flow
        self._active_forme = None
        base_item = self._find_species_tree_item(base)
        if base_item is None:
            return
        base_item.setExpanded(True)
        for i in range(base_item.childCount()):
            if base_item.child(i).text(1) == val:
                self.ui.tree_pokemon.setCurrentItem(base_item.child(i))
                break

    def _form_bar_add(self):
        combo = getattr(self, "_form_combo", None)
        base = combo.property("base_const") if combo is not None else None
        if base:
            self._add_form(base)

    def _form_bar_delete(self):
        combo = getattr(self, "_form_combo", None)
        if combo is None:
            return
        base = combo.property("base_const")
        fc = combo.itemData(combo.currentIndex())
        # only appended-species forms (str const) are deletable — sheet frames aren't
        if base and isinstance(fc, str) and fc:
            self._delete_form(base, fc)

    def _form_bar_modernize(self):
        """Opt-in: convert a mon's legacy build-time formes (e.g. Deoxys) into
        real, fully-editable forme-species, then reload so they appear as forms.
        Previewed + confirmed; the migration keeps the original art and is
        reversible from the Git panel."""
        from PyQt6.QtWidgets import QMessageBox
        combo = getattr(self, "_form_combo", None)
        proj = (self.project_info or {}).get("dir")
        base = combo.property("base_const") if combo is not None else None
        formes = self._formes_for(base) if base else []
        if not proj or not base or not formes:
            return
        short = base[len("SPECIES_"):]
        alt_names = ", ".join(fm["name"] for fm in formes[1:])
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setWindowTitle("Modernize Forms")
        msg.setText(f"Convert {short}'s forms to editable species?")
        msg.setInformativeText(
            f"{short} uses pokefirered's legacy build-time form system, so only "
            f"one form works per ROM and its alternate stats and graphics are "
            f"locked.\n\n"
            f"This creates {len(formes) - 1} real, fully-editable forms "
            f"({alt_names}) — each with its own sprite (sliced from the existing "
            f"art), palette and stats — all reachable in one game.\n\n"
            f"• The original sheets are kept; this is reversible from the Git panel.\n"
            f"• It rewrites engine files and reloads the project, so save any other "
            f"unsaved work first.\n"
            f"• Build with Make afterwards to see it in-game.")
        msg.setStandardButtons(QMessageBox.StandardButton.Ok
                               | QMessageBox.StandardButton.Cancel)
        ok_btn = msg.button(QMessageBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("Modernize")
        if msg.exec() != QMessageBox.StandardButton.Ok:
            return
        from core.legacy_forme_patch import modernize_forme
        created = []
        if not self._run_form_engine_patch(
                "Modernize Forms",
                lambda: created.extend(modernize_forme(proj, base))):
            return
        # The forme cache + the whole in-memory model are now stale vs disk.
        if getattr(self, "_species_formes", None) is not None:
            self._species_formes.clear()
        self._active_forme = None
        self._refresh_project()          # re-parse C headers → formes become species
        try:
            self._select_species_in_tree(base)
        except Exception:
            pass
        QMessageBox.information(
            self, "Modernize Forms",
            f"Done — {short} now has {len(created)} editable forms.\n\n"
            f"Pick a form in the Form dropdown to edit its stats and graphics, then "
            f"use “Form Changes…” to set what makes each form appear in-game "
            f"(held item, weather, …). Build with Make to play it.")

    @contextmanager
    def _loading_guard(self):
        """Context manager: suppress dirty-marking while a load runs.

        Use around any code that programmatically populates UI widgets
        (selecting a species, switching tabs, loading a project, etc.) so
        the window isn't falsely marked modified just for viewing data.

        Re-entrant via a counter — nested `with self._loading_guard():` blocks
        compose correctly.
        """
        self._loading_depth += 1
        try:
            yield
        finally:
            self._loading_depth -= 1
            if self._loading_depth < 0:
                self._loading_depth = 0

    # Amber used to highlight list/tree items with unsaved edits. Replaces
    # the old "append '*' to the name" pattern — a colored row is both more
    # visible and doesn't tamper with the displayed text.
    DIRTY_ITEM_COLOR = QColor("#ffb74d")
    # UserRole slot used to flag an individual list/tree row as dirty so the
    # DirtyHighlightDelegate can paint the amber tint. Using a high UserRole
    # offset avoids clashing with per-tab data (moves store type at +1, etc).
    DIRTY_FLAG_ROLE = Qt.ItemDataRole.UserRole + 500

    def _install_dirty_delegate(self, widget):
        """Install the amber-tint delegate on a list/tree whose parent widget
        has a QSS stylesheet (which would otherwise override setBackground).
        Safe to call repeatedly — installs at most once per widget."""
        if getattr(widget, "_dirty_delegate_installed", False):
            return
        from PyQt6.QtWidgets import QStyledItemDelegate
        main_self = self

        class _DirtyDelegate(QStyledItemDelegate):
            def paint(self, painter, option, index):
                if index.data(main_self.DIRTY_FLAG_ROLE):
                    painter.save()
                    painter.fillRect(option.rect, QColor(255, 183, 77, 90))
                    painter.restore()
                super().paint(painter, option, index)

        widget.setItemDelegate(_DirtyDelegate(widget))
        widget._dirty_delegate_installed = True

    def _mark_list_item_dirty(self, widget, dirty: bool, *, match_col: int = 1, match_value=None, match_role=None):
        """Color (or uncolor) one row of a QTreeWidget or QListWidget to
        indicate unsaved changes. Pass `match_col=1, match_value=species`
        for tree_pokemon. Pass `match_role=Qt.ItemDataRole.UserRole,
        match_value=dex_const` for a QListWidget. If `match_value` is None,
        apply to every row.
        """
        try:
            from PyQt6.QtWidgets import QTreeWidget, QListWidget
            fg_brush = QBrush(self.DIRTY_ITEM_COLOR) if dirty else QBrush()
            # Many tabs (moves, items, etc.) style their list items via QSS,
            # which overrides setForeground. A semi-opaque amber background
            # is not overridden by QSS color rules and makes the dirty marker
            # visible everywhere.
            bg_brush = (QBrush(QColor(255, 183, 77, 90))  # ~35% amber tint
                        if dirty else QBrush())
            flag_val = True if dirty else None
            if isinstance(widget, QTreeWidget):
                cols = widget.columnCount()
                for i in range(widget.topLevelItemCount()):
                    item = widget.topLevelItem(i)
                    if match_value is not None and item.text(match_col) != match_value:
                        continue
                    for col in range(cols):
                        item.setForeground(col, fg_brush)
                        item.setBackground(col, bg_brush)
                        item.setData(col, self.DIRTY_FLAG_ROLE, flag_val)
                    if match_value is not None:
                        break
            elif isinstance(widget, QListWidget):
                for i in range(widget.count()):
                    item = widget.item(i)
                    if match_value is not None:
                        if match_role is not None:
                            if item.data(match_role) != match_value:
                                continue
                        elif item.text() != match_value:
                            continue
                    item.setForeground(fg_brush)
                    item.setBackground(bg_brush)
                    item.setData(self.DIRTY_FLAG_ROLE, flag_val)
                    if match_value is not None:
                        break
        except Exception:
            pass

    def _clear_all_dirty_markers(self):
        """Called after a successful save — clears amber coloring from every
        list/tree that uses the dirty-item marker, and tells the unified
        window to wipe every section-dirty dot."""
        try:
            self._mark_list_item_dirty(self.ui.tree_pokemon, False)
        except Exception:
            pass
        for list_name in ("list_pokedex_national", "list_pokedex_regional"):
            lst = getattr(self.ui, list_name, None)
            if lst is not None:
                try:
                    self._mark_list_item_dirty(lst, False)
                except Exception:
                    pass
        # Moves widget owns its own QListWidget — wipe its amber rows too.
        try:
            mw = getattr(self.ui, "moves_widget", None)
            if mw is not None:
                lst = getattr(mw, "_list", None)
                if lst is not None:
                    self._mark_list_item_dirty(lst, False)
        except Exception:
            pass
        # Items editor's QListWidget — same treatment.
        try:
            ie = getattr(self, "items_editor", None)
            if ie is not None:
                lst = getattr(ie, "_list", None)
                if lst is not None:
                    self._mark_list_item_dirty(lst, False)
        except Exception:
            pass
        # Abilities editor's QListWidget — same treatment, plus the
        # widget's own `clear_all_dirty` helper which also resets the
        # internal `_dirty_consts` set that survives rebuilds (used by
        # the add/duplicate path so newly-added unsaved abilities show
        # amber even after `_rebuild_list` destroys and recreates every
        # QListWidgetItem).
        try:
            ab = getattr(self, "abilities_tab", None)
            if ab is not None:
                lst = getattr(ab, "_list", None)
                if lst is not None:
                    self._mark_list_item_dirty(lst, False)
                if hasattr(ab, "clear_all_dirty"):
                    ab.clear_all_dirty()
        except Exception:
            pass
        # Trainers editor has its own custom delegate, so it needs a
        # widget-specific API to wipe amber (the stock _mark_list_item_dirty
        # targets foreground/background brushes, which the custom delegate
        # ignores). clear_all_dirty also resets the external _dirty_consts
        # set that survives search-filter rebuilds.
        try:
            te = getattr(self, "trainers_editor", None)
            if te is not None and hasattr(te, "clear_all_dirty"):
                te.clear_all_dirty()
        except Exception:
            pass
        # Trainer Classes uses the stock _DirtyDelegate, so the shared
        # helper applies cleanly.
        try:
            tce = getattr(self, "trainer_class_editor", None)
            if tce is not None:
                lst = getattr(tce, "_list", None)
                if lst is not None:
                    self._mark_list_item_dirty(lst, False)
        except Exception:
            pass
        # Clear starter groupbox amber tints.
        for _gb_name in ("groupBox_starter1", "groupBox_starter2", "groupBox_starter3"):
            try:
                gb = getattr(self.ui, _gb_name, None)
                if gb is not None:
                    gb.setStyleSheet("")
            except Exception:
                pass
        # Clear every known section's dot indicator.
        for section in ("species", "pokedex", "items", "moves", "abilities",
                        "trainers", "starters", "encounters", "credits",
                        "title", "sound", "overworld", "trainer_graphics",
                        "battle_anim"):
            try:
                self.sectionDirtyChanged.emit(section, False)
            except Exception:
                pass

    def setWindowModified(self, modified: bool) -> None:
        """Override: swallow dirty marks while a load is in progress.

        There are ~50 scattered `setWindowModified(True)` call sites across
        this file (signal lambdas, direct calls in handlers that fire during
        population, etc.). Intercepting at the one Qt method catches every
        path at once, instead of whack-a-mole-ing each call site.

        Clearing the modified state (passing False) always goes through —
        only spurious "mark dirty" calls during load are suppressed.
        """
        if modified and self._loading_depth > 0:
            return
        super().setWindowModified(modified)

    def update_data(self, species, form=None):
        """
        Update the data displayed in the UI for a given species and form.

        Parameters:
        - species (str): The name of the species.
        - form (str, optional): The form of the species. Defaults to None.

        Returns:
        None
        """
        with self._loading_guard():
            self._update_data_impl(species, form)

    def _update_data_impl(self, species, form=None):
        # Active detected forme for THIS species (e.g. Deoxys Attack/Defense),
        # set by the Form bar. Drives the per-forme sprite/icon/frame AND the
        # per-forme base stats below. Guarded by species so a stale selection
        # from another mon never leaks in.
        af = getattr(self, "_active_forme", None)
        af = af if (af and af.get("species") == species) else None
        af_stats = af.get("stats") if af else None
        # The "Normalize this species…" button shows for any species this tool
        # knows how to collapse (Unown/Deoxys/Castform), so it stays discoverable:
        # enabled + normalize label when it still needs it, disabled + a "done"
        # label once collapsed. Hidden for ordinary single-sprite mons.
        if getattr(self, "_normalize_btn", None) is not None:
            known = species in getattr(self, "_known_multiform_species", set())
            self._normalize_btn.setVisible(known)
            if known:
                can = species in getattr(self, "_normalizable_species", set())
                self._normalize_btn.setEnabled(can)
                self._normalize_btn.setText(
                    "Normalize this species…" if can
                    else "✓ Already a single sprite")
        # Update species information
        self.ui.species_name.setText(
            self.source_data.get_species_info(species, "speciesName", form) or ""
        )
        dex_num = self.source_data.get_species_data(species, "dex_num", form)
        if not isinstance(dex_num, int):
            dex_num = 0
        self.ui.dex_num.setText(f"{dex_num:0>4}")
        self.ui.species_category.setText(
            self.source_data.get_species_info(species, "categoryName", form) or ""
        )
        self.ui.species_description.setPlainText(
            self.source_data.get_species_info(species, "description", form) or ""
        )
        # Base stats. When a detected alt-forme is shown (Deoxys Attack/Defense),
        # display ITS stats from the engine source and lock the fields read-only
        # — those values live in pokemon.c, not the base species, so editing them
        # here would clobber the base. The Normal/base forme stays fully editable.
        for _w, _k in (
            (self.ui.base_hp, "baseHP"), (self.ui.base_atk, "baseAttack"),
            (self.ui.base_def, "baseDefense"), (self.ui.base_speed, "baseSpeed"),
            (self.ui.base_spatk, "baseSpAttack"), (self.ui.base_spdef, "baseSpDefense"),
        ):
            if af_stats and _k in af_stats:
                _w.setValue(int(af_stats[_k]))
            else:
                _w.setValue(self.source_data.get_species_info(species, _k, form) or 0)
            _w.setReadOnly(bool(af_stats))
            _w.setToolTip(
                f"{af['name']} form stats (from the engine source — read-only here)"
                if af_stats else ""
            )

        # Update types
        types = self.source_data.get_species_info(species, "types", form)
        if not isinstance(types, list):
            types = []
        # Normalize: handle legacy numeric entries by mapping value->const.
        # Prefer `get_constant` when available; fall back to empty map when
        # test stubs only provide `get_constant_data`.
        try:
            const_map = self.source_data.get_constant("types") or {}
        except AttributeError:
            const_map = {}
        value_to_const = {}
        for k, v in const_map.items():
            val = v.get("value") if isinstance(v, dict) else None
            if isinstance(val, int):
                value_to_const[val] = k
        norm = []
        for t in types:
            # Accept either constant identifiers (e.g. "TYPE_GRASS"), numeric
            # values, or human-readable names (e.g. "Grass"). Prefer the
            # canonical constant name for the combo boxes.
            if isinstance(t, str):
                # already a constant like TYPE_GRASS
                if t in const_map:
                    norm.append(t)
                    continue
                # maybe a human-readable name; map to constant if possible
                try:
                    key = self.type_name_map.get(t.lower())
                except Exception:
                    key = None
                if key:
                    norm.append(key)
                    continue
                # fallback: append the original string so lookup can fail later
                norm.append(t)
            elif isinstance(t, int) and t in value_to_const:
                norm.append(value_to_const[t])
        while len(norm) < 2:
            norm.append("TYPE_NONE")
        # Avoid signal storms while programmatically updating
        # Prefer robust fallbacks in tests where combo boxes are stubs without
        # findData/findText: use type_index_map to set indices directly.
        if not hasattr(self.ui.type1, "findData") or not hasattr(self.ui.type2, "findData"):
            idx0 = 0
            idx1 = 0
            try:
                idx0 = (self.type_index_map or {}).get(norm[0], 0)
                idx1 = (self.type_index_map or {}).get(norm[1], 0)
            except Exception:
                pass
            self.ui.type1.setCurrentIndex(idx0)
            self.ui.type2.setCurrentIndex(idx1)
        else:
            try:
                from PyQt6.QtCore import QSignalBlocker
                b1 = QSignalBlocker(self.ui.type1)
                b2 = QSignalBlocker(self.ui.type2)
            except Exception:
                b1 = b2 = None
            # Try to find index by stored userData (constant), fall back to display name
            try:
                i1 = self.ui.type1.findData(norm[0], Qt.ItemDataRole.UserRole)
            except Exception:
                i1 = -1
            try:
                i2 = self.ui.type2.findData(norm[1], Qt.ItemDataRole.UserRole)
            except Exception:
                i2 = -1
            # Fallback: map constant -> display name and search by text
            try:
                if i1 < 0:
                    name0 = (
                        const_map.get(norm[0], {}).get("name")
                        if isinstance(const_map.get(norm[0]), dict)
                        else const_map.get(norm[0])
                    )
                    if not name0:
                        # maybe norm[0] is already a display name
                        name0 = norm[0]
                    i1 = self.ui.type1.findText(name0)
            except Exception:
                pass
            try:
                if i2 < 0:
                    name1 = (
                        const_map.get(norm[1], {}).get("name")
                        if isinstance(const_map.get(norm[1]), dict)
                        else const_map.get(norm[1])
                    )
                    if not name1:
                        name1 = norm[1]
                    i2 = self.ui.type2.findText(name1)
            except Exception:
                pass

            try:
                self.ui.type1.setCurrentIndex(0 if i1 < 0 else i1)
                self.ui.type2.setCurrentIndex(0 if i2 < 0 else i2)
            except Exception:
                pass
            try:
                del b1, b2
            except Exception:
                pass

        # Update abilities
        ability_constants = []
        for i in range(2):
            try:
                ability = self.source_data.get_species_ability(species, i, form)
            except IndexError:
                ability = None
            if not ability:
                ability = "ABILITY_NONE"
            ability_constants.append(ability)
        ability_boxes = [self.ui.ability1, self.ui.ability2]
        for box, ability_const in zip(ability_boxes, ability_constants):
            # Select by CONSTANT. The combo is sorted by id, so an index equal
            # to the id is only right while the ids have no gaps; a project
            # with gaps showed (and then saved) a neighbouring ability.
            found = (box.findData(ability_const)
                     if hasattr(box, "findData") else None)
            if isinstance(found, int):
                # A real combo: the constant's row, or the first row when
                # the list lacks it (an untouched field is never written).
                idx = max(found, 0)
            else:
                # A combo that cannot look up by constant: fall back to the id.
                idx = self.source_data.get_ability_data(ability_const, "id")
                if not isinstance(idx, int):
                    idx = 0
            box.setCurrentIndex(idx)
        # Hidden ability (FireRed typically has none; default to NONE/0)
        hidden_const = None
        try:
            hidden_const = self.source_data.get_species_ability(species, 2, form)
        except IndexError:
            hidden_const = None
        hidden_id = 0
        try:
            if hidden_const:
                hid = self.source_data.get_ability_data(hidden_const, "id")
                if isinstance(hid, int):
                    hidden_id = hid
        except Exception:
            pass
        try:
            self.ui.ability_hidden.setCurrentIndex(hidden_id)
        except Exception:
            pass

        # Load innate abilities. Innates are a BASE-species property — the engine keys
        # GetBattlerInnate on the base form and the codegen emits base rows only, so a
        # form inherits its base's innates. We therefore always show the BASE species'
        # innates (form=None) and, on a non-base form, DISABLE the group so a form-level
        # edit can't silently no-op (it would save to the form and never reach the game).
        # Selection is resolved by the ABILITY_* const (item userData), robust to id gaps.
        innate_boxes = self._innate_combos()
        if innate_boxes:
            innates = self.source_data.get_species_info(species, "innates", None) or []
            for idx, box in enumerate(innate_boxes):
                const = innates[idx] if idx < len(innates) else "ABILITY_NONE"
                if not const:
                    const = "ABILITY_NONE"
                j = box.findData(const)
                box.setCurrentIndex(j if j >= 0 else 0)
        _innate_grp = getattr(self.ui, "groupBox_innates", None)
        if _innate_grp is not None:
            _is_base = not form
            _innate_grp.setEnabled(_is_base)
            _innate_grp.setToolTip(
                "" if _is_base
                else "Innate abilities are set on the base form (shown here, read-only).")

        # Update EVs
        self.ui.evs_hp.setValue(
            self.source_data.get_species_info(species, "evYield_HP", form) or 0
        )
        self.ui.evs_atk.setValue(
            self.source_data.get_species_info(species, "evYield_Attack", form) or 0
        )
        self.ui.evs_def.setValue(
            self.source_data.get_species_info(species, "evYield_Defense", form) or 0
        )
        self.ui.evs_speed.setValue(
            self.source_data.get_species_info(species, "evYield_Speed", form) or 0
        )
        self.ui.evs_spatk.setValue(
            self.source_data.get_species_info(species, "evYield_SpAttack", form) or 0
        )
        self.ui.evs_spdef.setValue(
            self.source_data.get_species_info(species, "evYield_SpDefense", form) or 0
        )

        # Update other attributes
        self.ui.catch_rate.setValue(
            self.source_data.get_species_info(species, "catchRate", form) or 0
        )
        self.ui.exp_yield.setValue(
            self.source_data.get_species_info(species, "expYield", form) or 0
        )
        gender_ratio = self.source_data.get_species_info(species, "genderRatio", form)
        # Normalize gender ratio: accept numbers or header macros like
        # PERCENT_FEMALE(12.5) or MON_GENDERLESS. If JSON lacks a usable
        # value, fall back to reading the header's .genderRatio entry.
        def _parse_gender_token(tok: str):
            try:
                t = str(tok).strip()
            except Exception:
                return None
            if not t:
                return None
            # numeric literal
            try:
                return int(t)
            except Exception:
                pass
            # macros
            if t == "MON_GENDERLESS":
                return 255
            if t == "MON_MALE":
                return 0
            if t == "MON_FEMALE":
                return 254
            import re
            m = re.search(r"PERCENT_FEMALE\(\s*([0-9.]+)\s*\)", t)
            if m:
                try:
                    return from_percent(m.group(1))
                except Exception:
                    return None
            return None

        if not isinstance(gender_ratio, int):
            parsed = None
            try:
                parsed = _parse_gender_token(gender_ratio)
            except Exception:
                parsed = None
            gender_ratio = parsed

        # Gender ratio should already be synced from the header at project
        # load time.  If it's still not an int, default to 0 rather than
        # re-reading the entire 11k-line species_info.h on every click.

        if not isinstance(gender_ratio, int):
            gender_ratio = 0
        # Update the Genderless checkbox and slider enablement
        try:
            for i in range(self.ui.species_flags.count()):
                item = self.ui.species_flags.item(i)
                key = item.data(Qt.ItemDataRole.UserRole)
                if key == "GENDERLESS":
                    if gender_ratio == 255:
                        item.setCheckState(Qt.CheckState.Checked)
                        self.ui.gender_ratio.setEnabled(False)
                        self.update_gender_ratio(255)
                    else:
                        item.setCheckState(Qt.CheckState.Unchecked)
                        self.ui.gender_ratio.setEnabled(True)
                        percent = int(round((gender_ratio * 100) / 254)) if isinstance(gender_ratio, int) else 0
                        try:
                            # Force slider to percent range and set
                            try:
                                self.ui.gender_ratio.setMaximum(100)
                            except Exception:
                                pass
                            with QSignalBlocker(self.ui.gender_ratio):
                                self.ui.gender_ratio.setValue(percent)
                            pass  # slider set
                            # Re-apply on next event loop tick and again after a short delay
                            # (use QSignalBlocker so setValue doesn't trigger setWindowModified)
                            try:
                                def _reapply_slider(p=percent, g=gender_ratio):
                                    with QSignalBlocker(self.ui.gender_ratio):
                                        self.ui.gender_ratio.setValue(p)
                                    self.update_gender_ratio(g)
                                QTimer.singleShot(0, _reapply_slider)
                                QTimer.singleShot(50, _reapply_slider)
                            except Exception:
                                pass
                        except Exception:
                            pass
                        self.update_gender_ratio(gender_ratio)
                    break
        except Exception:
            try:
                percent = int(round((gender_ratio * 100) / 254)) if isinstance(gender_ratio, int) else 0
                with QSignalBlocker(self.ui.gender_ratio):
                    self.ui.gender_ratio.setValue(percent)
            except Exception:
                pass
            try:
                self.update_gender_ratio(gender_ratio)
            except Exception:
                pass
        item_common = self.source_data.get_species_info(species, "itemCommon", form)
        try:
            idx_common = self.ui.held_item_common.findData(item_common)
        except Exception:
            idx_common = 0
        try:
            self.ui.held_item_common.setCurrentIndex(0 if idx_common < 0 else idx_common)
        except Exception:
            pass
        item_rare = self.source_data.get_species_info(species, "itemRare", form)
        try:
            idx_rare = self.ui.held_item_rare.findData(item_rare)
        except Exception:
            idx_rare = 0
        try:
            self.ui.held_item_rare.setCurrentIndex(0 if idx_rare < 0 else idx_rare)
        except Exception:
            pass
        self.ui.egg_cycles.setValue(
            self.source_data.get_species_info(species, "eggCycles", form) or 0
        )
        egg_groups = self.source_data.get_species_info(species, "eggGroups", form)
        if not isinstance(egg_groups, list):
            egg_groups = []
        while len(egg_groups) < 2:
            egg_groups.append("EGG_GROUP_NONE")
        # Update egg groups; fall back to numeric IDs via get_constant_data when
        # combo boxes don't support findData in tests.
        if not hasattr(self.ui.egg_group_1, "findData") or not hasattr(self.ui.egg_group_2, "findData"):
            try:
                eg1_idx = 0
                eg2_idx = 0
                try:
                    eg1 = self.source_data.get_constant_data("egg_groups", egg_groups[0])
                    eg1_idx = eg1.get("value", 0) if isinstance(eg1, dict) else int(eg1)
                except Exception:
                    pass
                try:
                    eg2 = self.source_data.get_constant_data("egg_groups", egg_groups[1])
                    eg2_idx = eg2.get("value", 0) if isinstance(eg2, dict) else int(eg2)
                except Exception:
                    pass
                self.ui.egg_group_1.setCurrentIndex(eg1_idx)
                self.ui.egg_group_2.setCurrentIndex(eg2_idx)
            except Exception:
                pass
        else:
            try:
                b3 = QSignalBlocker(self.ui.egg_group_1)
                b4 = QSignalBlocker(self.ui.egg_group_2)
            except Exception:
                b3 = b4 = None
            try:
                eg1_idx = self.ui.egg_group_1.findData(egg_groups[0])
            except Exception:
                eg1_idx = -1
            try:
                eg2_idx = self.ui.egg_group_2.findData(egg_groups[1])
            except Exception:
                eg2_idx = -1
            try:
                self.ui.egg_group_1.setCurrentIndex(0 if eg1_idx < 0 else eg1_idx)
                self.ui.egg_group_2.setCurrentIndex(0 if eg2_idx < 0 else eg2_idx)
            except Exception:
                pass
            try:
                del b3, b4
            except Exception:
                pass
        growth_rate = self.source_data.get_species_info(species, "growthRate", form)
        # Growth rate
        if not hasattr(self.ui.exp_growth_rate, "findData"):
            try:
                self.ui.exp_growth_rate.setCurrentIndex(0)
            except Exception:
                pass
        else:
            try:
                b5 = QSignalBlocker(self.ui.exp_growth_rate)
            except Exception:
                b5 = None
            try:
                gr_idx = self.ui.exp_growth_rate.findData(growth_rate)
            except Exception:
                gr_idx = -1
            try:
                self.ui.exp_growth_rate.setCurrentIndex(0 if gr_idx < 0 else gr_idx)
            except Exception:
                pass
            try:
                del b5
            except Exception:
                pass
        self.ui.base_friendship.setValue(
            self.source_data.get_species_info(species, "friendship", form) or 0
        )
        self.ui.safari_zone_flee_rate.setValue(
            self.source_data.get_species_info(species, "safariZoneFleeRate", form) or 0
        )
        # Update species flags (checkboxes)
        if hasattr(self.ui, "species_flags"):
            try:
                # Read concrete fields and set checkbox states for every species
                # Build quick membership sets for dex lists
                natdex_species = set()
                for d in self.source_data.get_national_dex() or []:
                    if isinstance(d, dict):
                        sp = d.get("species")
                        if sp:
                            natdex_species.add(sp)
                regdex_consts = set()
                for d in self.source_data.get_regional_dex() or []:
                    if isinstance(d, dict):
                        dc = d.get("dex_constant")
                        if dc:
                            regdex_consts.add(dc)
                    elif isinstance(d, str):
                        regdex_consts.add(d)
                nat_const = self.source_data.get_species_data(species, "dex_constant", form)
                reg_const = nat_const.replace("NATIONAL_DEX_", "HOENN_DEX_") if isinstance(nat_const, str) else None
                for i in range(self.ui.species_flags.count()):
                    item = self.ui.species_flags.item(i)
                    key = None
                    try:
                        key = item.data(Qt.ItemDataRole.UserRole)
                    except Exception:
                        pass
                    if key == "NO_FLIP":
                        orig = self.source_data.get_species_info(species, "noFlip", form)
                        item.setData(1000, orig)
                        item.setCheckState(Qt.CheckState.Checked if str(orig)=="TRUE" else Qt.CheckState.Unchecked)
                    elif key == "GENDERLESS":
                        orig = self.source_data.get_species_info(species, "genderRatio", form)
                        item.setData(1000, orig)
                        try:
                            item.setCheckState(Qt.CheckState.Checked if int(orig)==255 else Qt.CheckState.Unchecked)
                        except Exception:
                            item.setCheckState(Qt.CheckState.Unchecked)
                    elif key in ("UNBREEDABLE", "LEGENDARY"):
                        orig = self.source_data.get_species_info(species, "eggGroups", form) or []
                        item.setData(1000, orig)
                        item.setCheckState(Qt.CheckState.Checked if isinstance(orig, list) and "EGG_GROUP_UNDISCOVERED" in orig else Qt.CheckState.Unchecked)
                    elif key == "IN_NATDEX":
                        item.setData(1000, None)
                        item.setCheckState(Qt.CheckState.Checked if species in natdex_species else Qt.CheckState.Unchecked)
                    elif key == "IN_REGDEX":
                        # Read from the engine's real Hoenn ordering: a Pokemon
                        # is in the Regional Pokedex when its position is
                        # within the membership boundary.
                        #
                        # This used to compare its NATIONAL dex position
                        # against KANTO_DEX_COUNT, which is a different list
                        # entirely -- it ticked the wrong Pokemon.
                        present = False
                        _model = self._hoenn_model()
                        if _model is not None and isinstance(nat_const, str):
                            _order, _count = _model
                            for _i, _e in enumerate(_order):
                                if _e.get("dex_constant") == nat_const:
                                    present = _i < _count
                                    break
                        item.setData(1000, None)
                        item.setCheckState(Qt.CheckState.Checked if present else Qt.CheckState.Unchecked)
                    else:
                        item.setData(1000, None)
                        item.setCheckState(Qt.CheckState.Unchecked)
            except Exception:
                pass

        # Update graphics (slot 0 = normal, slot 1 = shiny when available)
        front_pic = self.source_data.get_species_image_path(
            species, "frontPic", form=form
        )
        # A detected vanilla forme (e.g. Deoxys Normal/Attack/Defense) overrides
        # the sheet / icon / frame for THIS species' render (af computed above).
        if af and af.get("front_png"):
            _fp = self._forme_abs(af["front_png"])
            if _fp:
                front_pic = _fp
        # Store the graphics folder for the Open Folder button
        if front_pic:
            self._current_species_gfx_folder = os.path.dirname(
                front_pic.replace("/", os.sep)
            )
        else:
            self._current_species_gfx_folder = ""
        shiny_pic = None
        try:
            shiny_pic = self.source_data.get_species_shiny_image_path(
                species, "frontPic", form=form
            )
        except AttributeError:
            shiny_pic = None
        self.ui.frontPic_0.setStyleSheet(
            ""
            if front_pic is None
            else f"background-image: url({front_pic}); background-position: top;"
        )
        other_front = shiny_pic or front_pic
        self.ui.frontPic_1.setStyleSheet(
            ""
            if other_front is None
            else f"background-image: url({other_front}); background-position: bottom;"
        )
        if front_pic:
            logging.debug(
                "Loaded image URL for %s[%s]: %s", species, "frontPic", front_pic
            )
        if shiny_pic:
            logging.debug(
                "Loaded SHINY image path for %s[%s]: %s", species, "frontPic", shiny_pic
            )

        back_pic = self.source_data.get_species_image_path(
            species, "backPic", form=form
        )
        if af and af.get("back_png"):
            _bp = self._forme_abs(af["back_png"])
            if _bp:
                back_pic = _bp
        self.ui.backPic.setStyleSheet(
            ""
            if back_pic is None
            else f"background-image: url({back_pic}); background-position: center;"
        )
        if back_pic:
            logging.debug(
                "Loaded image URL for %s[%s]: %s", species, "backPic", back_pic
            )

        icon_pic = self.source_data.get_species_image_path(
            species, "iconSprite", form=form
        )
        if af and af.get("icon_png"):
            _ip = self._forme_abs(af["icon_png"])
            if _ip:
                icon_pic = _ip
        self.ui.iconPic.setStyleSheet(
            ""
            if icon_pic is None
            else f"background-image: url({icon_pic}); background-position: center;"
        )
        if icon_pic:
            logging.debug(
                "Loaded image URL for %s[%s]: %s", species, "iconSprite", icon_pic
            )

        footprint_pic = self.source_data.get_species_image_path(
            species, "footprint", form=form
        )
        self.ui.footprintPic.setStyleSheet(
            ""
            if footprint_pic is None
            else f"background-image: url({footprint_pic}); background-position: center;"
        )
        if footprint_pic:
            logging.debug(
                "Loaded image URL for %s[%s]: %s", species, "footprint", footprint_pic
            )

        # Which frame of the sheet to show: a detected forme's own frame wins
        # (e.g. Deoxys Attack = bottom frame of front.png); otherwise an appended
        # form uses its table index, and a plain base species uses frame 0
        # (mon_sheet_frame no-ops).
        if af is not None:
            form_frame = af.get("frame", 0)
        elif getattr(self, "_frame_override", None) is not None:
            form_frame = self._frame_override
        else:
            form_frame = self._form_frame_index(species, form)
        self._current_form_frame = form_frame

        # Update Info-tab sprite thumbnails, constant label, and animated icon
        self._update_species_info_sprites(front_pic, icon_pic, species=species)

        # Update Graphics tab widget with sprites + per-species data
        # Key the Graphics tab by the FORM's own const for an OWN-IMAGE form (its
        # sprites live in its own folder, e.g. graphics/pokemon/<form_slug>/). If
        # such a form were keyed by the BASE const, its staging would share the
        # base's key — editing the form and the base back-to-back without saving
        # could bake the form's sprite into the base's file. A stacked-frame form
        # (Deoxys-style: a frame of the base's SHARED sheet, folder == base slug)
        # stays keyed by base + frame.
        gfx_key = species
        gfx_frame = form_frame
        try:
            from ui.graphics_data import species_slug_from_const as _slug
            if form and front_pic and os.path.dirname(front_pic):
                if os.path.basename(os.path.dirname(front_pic)) == _slug(form):
                    gfx_key = form
                    gfx_frame = 0  # its own sheet is a single frame at index 0
        except Exception:
            pass
        try:
            if getattr(self, "graphics_tab_widget", None) is not None:
                self.graphics_tab_widget.load_species(
                    gfx_key,
                    front_path=front_pic or "",
                    back_path=back_pic or "",
                    icon_path=icon_pic or "",
                    footprint_path=footprint_pic or "",
                    frame=gfx_frame,
                )
        except Exception:
            logging.exception("graphics_tab_widget.load_species failed")
        if getattr(self, "cry_tab", None) is not None:
            self.cry_tab.load_species(form or species)
        if getattr(self, "family_tab", None) is not None:
            self.family_tab.load_species(species)
        self._show_egg_species(form or species)
        if hasattr(self, "_icon_timer"):
            self._set_icon_animation(icon_pic, species=species)

        # Update evolutions
        self.ui.evolutions.clear()
        self._evo_species_shown = species
        self._relabel_evo_species()
        evo_types = {}
        getter = getattr(self.source_data, "get_constant", None)
        if callable(getter):
            evo_types = getter("evolution_types") or {}
        evolutions = self.source_data.get_evolutions(species)
        if isinstance(evolutions, list):
            for evo in evolutions:
                method_const = evo.get("method")
                info = evo_types.get(method_const)
                if info is None:
                    info = self.source_data.get_constant_data(
                        "evolution_types", method_const
                    )
                if isinstance(info, dict):
                    method_name = info.get("name", str(method_const))
                elif info is not None:
                    method_name = str(info)
                else:
                    method_name = str(method_const)
                # Flag a method this engine never acts on, the same way the
                # dropdown does, so an evolution that can never fire is visible
                # on the row ITSELF — not only while it is being picked. The
                # stored data is not touched; this is display text.
                if method_const in self._EVO_UNSUPPORTED_METHODS:
                    method_name = f"{method_name} — not supported by this engine"
                try:
                    item = QTreeWidgetItem(
                        [
                            self._evo_species_label(
                                evo.get("targetSpecies", "")),
                            method_name,
                            str(evo.get("param", "")),
                        ]
                    )
                except Exception:
                    try:
                        item = QTreeWidgetItem()
                    except Exception:
                        item = None
                if item is not None:
                    if hasattr(item, "setData"):
                        try:
                            item.setData(1, Qt.ItemDataRole.UserRole, method_const)
                        except Exception:
                            pass
                        try:
                            # Carry the target CONSTANT in column 0's user data
                            # as well, so the save no longer has to read the
                            # displayed TEXT, which is the species' NAME and
                            # may be indented (form rows). Reading the text
                            # would store that name in targetSpecies.
                            item.setData(0, Qt.ItemDataRole.UserRole,
                                         str(evo.get("targetSpecies", "")).strip())
                        except Exception:
                            pass
                        if method_const in self._EVO_UNSUPPORTED_METHODS:
                            try:
                                _tip = (
                                    "This game's code never acts on this "
                                    "evolution method, so this evolution will "
                                    "never happen in play. It is kept exactly "
                                    "as it is — nothing has been changed for "
                                    "you. Pick a different method if you want "
                                    "it to work."
                                )
                                for _c in range(3):
                                    item.setToolTip(_c, _tip)
                            except Exception:
                                pass
                    try:
                        self.ui.evolutions.addTopLevelItem(item)
                    except Exception:
                        pass
        try:
            self.ui.evolutions.addTopLevelItem(QTreeWidgetItem(["Add New Evolution..."]))
        except Exception:
            try:
                self.ui.evolutions.addTopLevelItem(QTreeWidgetItem())
            except Exception:
                pass
        # Ensure the widgets reflect the newly loaded data
        if hasattr(self.ui.evolutions, "selectedItems"):
            self.update_evolutions()

        # Resize all columns to fit the contents
        for i in range(self.ui.evolutions.columnCount()):
            self.ui.evolutions.resizeColumnToContents(i)

        self.load_species_learnset_table(species)

        # Snapshot the values the fields were JUST loaded with. save_species_data
        # compares against this first, so a widget still holding its loaded value
        # is never counted as an edit. This kills the "view = amber" false-dirty
        # for species that OMIT fields in the source (a de-shared OLD_UNOWN slot,
        # say): an omitted field loads as the widget's clamped/default value,
        # which differs from the missing-sentinel the source reads back — the old
        # compare-vs-source then flagged a phantom edit on every click-through.
        # A genuine change (current != snapshot) still falls through and saves.
        # Read expressions MUST mirror save_species_data's exactly.
        try:
            _u = self.ui
            _snap = {
                "baseHP": _u.base_hp.value(), "baseAttack": _u.base_atk.value(),
                "baseDefense": _u.base_def.value(), "baseSpeed": _u.base_speed.value(),
                "baseSpAttack": _u.base_spatk.value(), "baseSpDefense": _u.base_spdef.value(),
                "evYield_HP": _u.evs_hp.value(), "evYield_Attack": _u.evs_atk.value(),
                "evYield_Defense": _u.evs_def.value(), "evYield_Speed": _u.evs_speed.value(),
                "evYield_SpAttack": _u.evs_spatk.value(), "evYield_SpDefense": _u.evs_spdef.value(),
                "catchRate": _u.catch_rate.value(), "expYield": _u.exp_yield.value(),
                "eggCycles": _u.egg_cycles.value(), "friendship": _u.base_friendship.value(),
                "growthRate": _u.exp_growth_rate.currentData(),
                "eggGroups": [_u.egg_group_1.currentData(), _u.egg_group_2.currentData()],
                "itemCommon": _u.held_item_common.currentData(),
                "itemRare": _u.held_item_rare.currentData(),
                "types": [_u.type1.currentData(), _u.type2.currentData()],
            }
            if hasattr(_u, "species_flags"):
                for _i in range(_u.species_flags.count()):
                    _it = _u.species_flags.item(_i)
                    if _it.data(Qt.ItemDataRole.UserRole) == "NO_FLIP":
                        _snap["noFlip"] = ("TRUE"
                            if _it.checkState() == Qt.CheckState.Checked else "FALSE")
                        break
            self._species_ui_snapshot = _snap
            # Fields whose widget may not be able to show the stored value
            # exactly (a name longer than the box's limit, an ability the
            # combo lacks, a gender ratio between slider steps). Kept apart
            # from `_snap` so one failing read cannot drop the rest.
            for _k, _read in self._species_snapshot_extra_readers().items():
                try:
                    _snap[_k] = _read()
                except Exception:
                    pass
        except Exception:
            self._species_ui_snapshot = {}

        self.ui.tab_pokemon_data.setEnabled(True)

        # Stat Balance Assistant: tell the panel which creature is now on
        # screen, then feed it the freshly loaded spinbox values. Display
        # only — the panel never writes species data or dirty state.
        try:
            self._refresh_stat_balance_context(species, form)
        except Exception:
            logging.exception("Stat Balance context refresh failed")

    def _refresh_stat_balance_stats(self, *_a):
        """Live BST feed: the six base-stat spinboxes → the balance panel.
        Runs on every spinbox change (and during loads, harmlessly — it
        only repaints labels, it cannot touch data or dirty tracking)."""
        panel = getattr(self, "_stat_balance_panel", None)
        if panel is None:
            return
        _u = self.ui
        panel.update_stats({
            "hp": _u.base_hp.value(), "attack": _u.base_atk.value(),
            "defense": _u.base_def.value(),
            "sp_attack": _u.base_spatk.value(),
            "sp_defense": _u.base_spdef.value(),
            "speed": _u.base_speed.value(),
        })

    def _refresh_stat_balance_context(self, species, form=None):
        """Species/form switch → reload that creature's stored design
        intent and the project roster/evolution context."""
        panel = getattr(self, "_stat_balance_panel", None)
        if panel is None:
            return
        try:
            proj = (self.project_info or {}).get("dir", "")
        except Exception:
            proj = ""
        panel.update_context(proj, self.source_data, species, form)
        self._refresh_stat_balance_stats()

    def _on_suggest_ev_yield(self):
        """Open the Suggest EV Yield preview for the creature on screen.

        Read-only toward the project while computing: it reads the live
        spinboxes (unsaved edits included) and the evolution data, builds
        the recommendation, and only an explicit Apply writes — through
        the same EV spinboxes a manual edit uses, so dirty tracking and
        Save behave identically."""
        species = getattr(self, "previous_selected_species", None)
        if not species or getattr(self, "source_data", None) is None:
            return
        try:
            from PyQt6.QtWidgets import QDialog
            from core.ev_yield import classify_project_stage
            from core.stat_balance import classify_evolution_edges
            from ui.ev_suggest_dialog import EvSuggestDialog
            _u = self.ui
            form = getattr(self, "previous_selected_form", None)
            stats = {
                "hp": _u.base_hp.value(), "attack": _u.base_atk.value(),
                "defense": _u.base_def.value(),
                "sp_attack": _u.base_spatk.value(),
                "sp_defense": _u.base_spdef.value(),
                "speed": _u.base_speed.value(),
            }
            current = {
                "hp": _u.evs_hp.value(), "attack": _u.evs_atk.value(),
                "defense": _u.evs_def.value(),
                "sp_attack": _u.evs_spatk.value(),
                "sp_defense": _u.evs_spdef.value(),
                "speed": _u.evs_speed.value(),
            }
            raw = {}
            for sp in (self.source_data.get_pokemon_data() or {}):
                try:
                    rows = [e for e in (self.source_data.get_evolutions(sp)
                                        or []) if isinstance(e, dict)]
                    if rows:
                        raw[sp] = rows
                except Exception:
                    continue
            edges = classify_evolution_edges(raw)
            category, basis = classify_project_stage(species, edges)
            name = (self.source_data.get_species_info(
                species, "speciesName", form)
                or species.replace("SPECIES_", "").title())
            dlg = EvSuggestDialog(str(name), stats, current, category,
                                  basis, _u.evs_hp.maximum(), self)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return  # Cancel: nothing was touched.
            evs = dlg.selected_evs()
            if not evs:
                return
            # The normal edit path — identical to the user typing these
            # values, so the usual dirty marking and Save apply.
            _u.evs_hp.setValue(evs["hp"])
            _u.evs_atk.setValue(evs["attack"])
            _u.evs_def.setValue(evs["defense"])
            _u.evs_spatk.setValue(evs["sp_attack"])
            _u.evs_spdef.setValue(evs["sp_defense"])
            _u.evs_speed.setValue(evs["speed"])
        except Exception:
            logging.exception("Suggest EV Yield failed")

    def update_gender_ratio(self, value):
        """
        Update the gender ratio label based on the given value.

        Args:
            value (int): The value out of 255 representing the gender ratio.

        Returns:
            None
        """
        if value == 0:
            self.ui.gender_ratio_label.setText("Male Only")
        elif value == 254:
            self.ui.gender_ratio_label.setText("Female Only")
        elif value == 255:
            self.ui.gender_ratio_label.setText("Genderless")
        else:
            # Use 254 as the denominator so 254 maps to 100% (Female Only).
            # Reserve 255 for Genderless. This gives correct percent mapping
            # for UI display where the slider represents 0-100% female.
            percent = (value / 254) * 100
            self.ui.gender_ratio_label.setText(f"{percent:.1f}% Female")

    @staticmethod
    def _merge_evo_extras(rows: list, stored: list) -> list:
        """Carry every key the evolution table does not show from the stored
        row into the row read back off the table.

        The table shows target, method and parameter only. A stored row that
        still matches one of the new rows on those three (else the row at the
        same position) gives it its other keys, so editing one evolution does
        not strip data from it or its siblings.
        """
        def _key(e):
            p = e.get("param")
            return (str(e.get("targetSpecies", "")).strip(),
                    str(e.get("method", "")),
                    "" if p in (None, "", "None") else str(p))

        stored = [e for e in (stored or []) if isinstance(e, dict)]
        unused = list(range(len(stored)))
        out = []
        for pos, row in enumerate(rows):
            match = next((i for i in unused if _key(stored[i]) == _key(row)),
                         None)
            if match is None and pos in unused:
                match = pos
            if match is None:
                out.append(row)
                continue
            unused.remove(match)
            merged = dict(stored[match])
            merged.update(row)
            out.append(merged)
        return out

    def _species_snapshot_extra_readers(self) -> dict:
        """Readers for the snapshot fields `save_species_data` checks before
        writing a field back. Each MUST read the widget exactly the way
        `save_species_data` reads it, so 'still showing what was loaded' is
        recognised and the stored value is left alone."""
        _u = self.ui

        def _text(w):
            fn = getattr(w, "toPlainText", None) or getattr(w, "text")
            return fn() or ""

        def _gender():
            genderless = False
            for i in range(_u.species_flags.count()):
                it = _u.species_flags.item(i)
                if it.data(Qt.ItemDataRole.UserRole) == "GENDERLESS":
                    genderless = it.checkState() == Qt.CheckState.Checked
                    break
            return [genderless, int(_u.gender_ratio.value())]

        return {
            "speciesName": lambda: _text(_u.species_name).strip(),
            "categoryName": lambda: _text(_u.species_category).strip(),
            "description": lambda: _text(_u.species_description),
            "abilities": lambda: [_u.ability1.currentData(),
                                  _u.ability2.currentData()],
            "_gender": _gender,
        }

    def save_species_data(self, species, form=None):
        """
        Saves the data for a specific species.

        Parameters:
        - species (str): The name of the species.
        - form (str, optional): The form of the species. Defaults to None.

        Returns:
        - bool: True if the data was updated, False otherwise.
        """
        updated = False

        def _diag(tag, stored, ui):
            # Diagnostic for the false-dirty hunt: records WHICH field the
            # dirty-check flagged. OFF BY DEFAULT since 2026-10-29 — it used to
            # append on every species save, with no rotation and no size cap,
            # writing the project's own species constants and field values into
            # the application folder for a diagnostic nobody was running.
            # Turn it on for a session with PORYSUITE_DIAG=1 (see
            # core/diag_log.py). Nothing reads the file; it is for eyeballing.
            from core import diag_log
            if not diag_log.enabled():
                return
            from core.app_info import state_path
            p = state_path("diag_dirty.log")
            diag_log.append(p, f"{species} form={form} DIRTY[{tag}] "
                               f"stored={stored!r} ui={ui!r}")

        def _normalize(v):
            # Normalize for comparison: strip, coerce numeric-looking strings to int,
            # normalize None/missing to a sentinel, compare lists element-wise via
            # the same normalization.
            if v is None:
                return None
            if isinstance(v, (list, tuple)):
                return tuple(_normalize(x) for x in v)
            if isinstance(v, bool):
                return v
            if isinstance(v, int):
                return v
            if isinstance(v, str):
                s = v.strip()
                try:
                    return int(s)
                except (TypeError, ValueError):
                    return s
            return v

        def update_if_needed(attribute, ui_value):
            nonlocal updated
            # A widget still holding its just-loaded value is NOT a user edit —
            # even when the source omits the field (so `stored` is the missing
            # sentinel and differs from the widget's loaded default). Compare
            # against the load snapshot first so a plain view never dirties.
            _snap = getattr(self, "_species_ui_snapshot", None)
            if (_snap is not None and attribute in _snap
                    and _normalize(ui_value) == _normalize(_snap[attribute])):
                return
            stored = self.source_data.get_species_info(species, attribute, form)
            if _normalize(stored) != _normalize(ui_value):
                _diag(attribute, stored, ui_value)
                self.source_data.set_species_info(
                    species, attribute, ui_value, form=form
                )
                updated = True

        # Basic identity fields
        def _get_text(widget):
            for attr in ("text", "toPlainText"):
                try:
                    fn = getattr(widget, attr)
                except Exception:
                    continue
                try:
                    val = fn()
                    return val if isinstance(val, str) else str(val or "")
                except Exception:
                    continue
            return ""
        # A field whose widget still shows exactly what it was loaded with was
        # not edited, and is not written back — even when the widget could
        # not show the stored value faithfully (too long for the box, a
        # combo entry that does not exist, a slider between steps).
        _snap_all = getattr(self, "_species_ui_snapshot", None) or {}
        _readers = self._species_snapshot_extra_readers()

        def _untouched(key):
            if key not in _snap_all or key not in _readers:
                return False
            try:
                return _readers[key]() == _snap_all[key]
            except Exception:
                return False

        name_text = _get_text(self.ui.species_name).strip()
        update_if_needed("speciesName", name_text)
        category_text = _get_text(self.ui.species_category).strip()
        try:
            desc_text = self.ui.species_description.toPlainText() or ""
        except Exception:
            desc_text = _get_text(self.ui.species_description)
        # For categoryName and description, get_species_info falls back to the
        # Pokédex cache when species_info doesn't have the key.  That fallback
        # makes update_if_needed think "no change" even when the user edited the
        # field — because the UI was loaded from the same fallback.
        #
        # Fix: compare the UI value against the fallback.  If they differ the
        # user edited it → store in species_info so parse_to_c_code writes it
        # to the C header.  If they match but species_info already has a stale
        # value (from a previous edit), update that too.
        def _norm_txt(s):
            # Round-trip guard for the dirty CHECK only (the real value is still
            # what gets written). categoryName is loaded unstripped but read back
            # stripped, and description round-trips through setPlainText/
            # toPlainText which can normalize line endings — so a pure view would
            # otherwise look like an edit. Normalize both sides before comparing.
            return (s or "").replace("\r\n", "\n").replace("\r", "\n").strip()

        def _dex_aware_set(attr, val):
            nonlocal updated
            fallback = self.source_data.get_species_info(species, attr, form)
            try:
                raw = self.source_data.data["species_data"].data[species]["species_info"].get(attr)
            except Exception:
                raw = None
            if _norm_txt(val) != _norm_txt(fallback):
                # User changed it — always write
                _diag(attr + "/fallback", fallback, val)
                self.source_data.set_species_info(species, attr, val, form=form)
                updated = True
            elif raw is None and val:
                # Value matches the pokedex fallback but isn't stored in
                # species_info yet — write it so parse_to_c_code can
                # persist it to the header files.
                self.source_data.set_species_info(species, attr, val, form=form)
            elif raw is not None and _norm_txt(raw) != _norm_txt(val):
                _diag(attr + "/raw", raw, val)
                self.source_data.set_species_info(species, attr, val, form=form)
                updated = True
        cat_edited = not _untouched("categoryName")
        desc_edited = not _untouched("description")
        if cat_edited:
            _dex_aware_set("categoryName", category_text)
        if desc_edited:
            _dex_aware_set("description", desc_text)

        # Sync category and description into the pokedex data structure
        # so the Pokedex tab shows the same values as the stats page.
        try:
            natdex = self.source_data.data["pokedex"].data.get("national_dex", [])
            for entry in natdex:
                if entry.get("species") == species:
                    if category_text and cat_edited:
                        entry["categoryName"] = category_text
                    if desc_text and desc_edited:
                        entry["descriptionText"] = desc_text
                    break
        except Exception:
            pass

        # Keep pokedex panel widgets in sync so _flush_pokedex_panel
        # doesn't clobber these values with stale widget text. This is a
        # programmatic sync — suppress the panel's `changed` signal so it
        # doesn't look like a user edit (which would dirty-mark the row).
        if hasattr(self, "_pokedex_panel") and hasattr(self, "_current_dex_const"):
            try:
                nat_const = "NATIONAL_DEX_" + species[len("SPECIES_"):]
                if self._current_dex_const == nat_const:
                    panel = self._pokedex_panel
                    prev_loading = getattr(panel, "_loading", False)
                    panel._loading = True
                    try:
                        if category_text and cat_edited:
                            panel.f_category.setText(category_text)
                        if desc_text and desc_edited:
                            panel.f_description.setPlainText(desc_text)
                    finally:
                        panel._loading = prev_loading
            except Exception:
                pass

        # Check and update base stats — BUT skip when a detected alt-forme is
        # shown: the spinboxes then hold the forme's (read-only) stats from the
        # engine source, not the base's, so writing them would clobber the base
        # species. The Normal/base forme has stats=None → saves normally.
        _afs = getattr(self, "_active_forme", None)
        _afs = _afs if (_afs and _afs.get("species") == species
                        and _afs.get("stats")) else None
        if not _afs:
            update_if_needed("baseHP", self.ui.base_hp.value())
            update_if_needed("baseAttack", self.ui.base_atk.value())
            update_if_needed("baseDefense", self.ui.base_def.value())
            update_if_needed("baseSpeed", self.ui.base_speed.value())
            update_if_needed("baseSpAttack", self.ui.base_spatk.value())
            update_if_needed("baseSpDefense", self.ui.base_spdef.value())

        # Check and update types
        types = [self.ui.type1.currentData(), self.ui.type2.currentData()]
        update_if_needed("types", types)

        # Check and update abilities. Only the first two slots are editable;
        # every further slot the source has is kept exactly as stored (and
        # none is invented for a species that has only two).
        # Store ability CONSTANTS (e.g. "ABILITY_OVERGROW"), not numeric ids.
        # The source data holds constants; writing numeric ids created a
        # permanent shape mismatch where every click-away re-saved the species
        # with a different representation and reported updated=True.
        def _ab_const(data):
            if isinstance(data, str) and data:
                return data
            return "ABILITY_NONE"
        if not _untouched("abilities"):
            stored_ab = self.source_data.get_species_info(
                species, "abilities", form)
            extra_ab = (list(stored_ab[2:])
                        if isinstance(stored_ab, (list, tuple)) else [])
            abilities = [
                _ab_const(self.ui.ability1.currentData()),
                _ab_const(self.ui.ability2.currentData()),
            ] + extra_ab
            update_if_needed("abilities", abilities)

        # Innate abilities — only persisted on a project whose engine supports them (so a
        # vanilla project never gains an "innates" key) AND only on the BASE form (form is
        # falsy): the engine + codegen are base-species-only, so writing a form's innates
        # would be a silent no-op. Constants (not ids), padded to 3 slots.
        if not form and self._project_supports_innates():
            innates = [_ab_const(b.currentData()) for b in self._innate_combos()]
            while len(innates) < 3:
                innates.append("ABILITY_NONE")
            # Slots past the three the page shows (a project with more
            # innate slots) are kept as stored, not dropped.
            _stored_inn = self.source_data.get_species_info(species, "innates", form)
            if isinstance(_stored_inn, (list, tuple)):
                innates += list(_stored_inn[len(innates):])
            # Compare canonically: a species with no innates comes back as a
            # missing/0/None value, but the UI always shows 3 ABILITY_NONE slots.
            # A raw compare (update_if_needed) would read 0 != [ABILITY_NONE x3]
            # and flag EVERY viewed species dirty. Strip ABILITY_NONE from both
            # sides (exactly what the codegen does) so "no innates" == "all NONE".
            def _clean_innates(v):
                if not isinstance(v, (list, tuple)):
                    return ()
                return tuple(a for a in v if a and a != "ABILITY_NONE")
            stored_innates = self.source_data.get_species_info(species, "innates", form)
            if _clean_innates(stored_innates) != _clean_innates(innates):
                _diag("innates", stored_innates, innates)
                self.source_data.set_species_info(species, "innates", innates, form=form)
                updated = True

        # Check and update EV yields
        update_if_needed("evYield_HP", self.ui.evs_hp.value())
        update_if_needed("evYield_Attack", self.ui.evs_atk.value())
        update_if_needed("evYield_Defense", self.ui.evs_def.value())
        update_if_needed("evYield_Speed", self.ui.evs_speed.value())
        update_if_needed("evYield_SpAttack", self.ui.evs_spatk.value())
        update_if_needed("evYield_SpDefense", self.ui.evs_spdef.value())

        # Check and update other attributes
        update_if_needed("catchRate", self.ui.catch_rate.value())
        update_if_needed("expYield", self.ui.exp_yield.value())
        # Determine genderRatio to save: if Genderless flag checked -> 255,
        # otherwise convert slider percent (0-100) -> engine byte (0-255)
        try:
            genderless_checked = False
            for i in range(self.ui.species_flags.count()):
                item = self.ui.species_flags.item(i)
                key = item.data(Qt.ItemDataRole.UserRole)
                if key == "GENDERLESS":
                    genderless_checked = item.checkState() == Qt.CheckState.Checked
                    break
        except Exception:
            genderless_checked = False

        try:
            cur = self.source_data.get_species_info(species, "genderRatio", form)
        except Exception:
            cur = None
        gender_edited = not _untouched("_gender")
        # Slider and Genderless tick still as loaded: keep the stored ratio
        # exactly, including one the percent slider cannot show
        # (PERCENT_FEMALE(12.5)) or a value it could not parse.
        if not gender_edited:
            gr_val = None
        elif genderless_checked:
            gr_val = 255
        else:
            try:
                pct = int(self.ui.gender_ratio.value())
            except Exception:
                pct = 0
            # Map UI percent 0-100 -> engine byte 0-254. Reserve 255 for Genderless.
            gr_val = from_percent(pct)
            # Lossless round-trip: if the stored byte maps back to the same percent
            # the UI currently shows, reuse the stored byte to avoid a spurious
            # dirty mark from a pure view-only click-through.
            try:
                if isinstance(cur, int) and cur != 255:
                    cur_pct = int(round((cur * 100) / 254))
                    if cur_pct == pct:
                        gr_val = cur
            except Exception:
                pass
        if gr_val is not None:
            update_if_needed("genderRatio", gr_val)
            # Ensure underlying data dictionary also reflects the value so
            # JSON serialization does not miss it if set_species_info wrappers
            # behave differently. This is a defensive direct write.
            try:
                dd = getattr(self.source_data, 'data', None)
                if isinstance(dd, dict) and species in dd:
                    si = dd[species].get('species_info')
                    if isinstance(si, dict):
                        si['genderRatio'] = gr_val
            except Exception:
                pass
        update_if_needed("itemCommon", self.ui.held_item_common.currentData())
        update_if_needed("itemRare", self.ui.held_item_rare.currentData())
        update_if_needed("eggCycles", self.ui.egg_cycles.value())

        egg_groups = [
            self.ui.egg_group_1.currentData(),
            self.ui.egg_group_2.currentData(),
        ]
        update_if_needed("eggGroups", egg_groups)

        update_if_needed("growthRate", self.ui.exp_growth_rate.currentData())
        update_if_needed("friendship", self.ui.base_friendship.value())
        # Species flags: collect checked items and persist into concrete fields (in-memory only)
        if hasattr(self.ui, "species_flags"):
            try:
                # Update concrete fields from flag checkboxes
                for i in range(self.ui.species_flags.count()):
                    item = self.ui.species_flags.item(i)
                    try:
                        key = item.data(Qt.ItemDataRole.UserRole)
                    except Exception:
                        key = None
                    checked = item.checkState() == Qt.CheckState.Checked
                    try:
                        if key == "NO_FLIP":
                            val = "TRUE" if checked else "FALSE"
                            update_if_needed("noFlip", val)
                        elif key == "GENDERLESS":
                            # If checked, explicitly set genderless; if unchecked
                            # do not force male-only — the slider is authoritative
                            if checked:
                                update_if_needed("genderRatio", 255)
                        elif key in ("UNBREEDABLE",):
                            if checked:
                                # eggGroups is stored as TWO slots; write both so
                                # a checked Undiscovered flag matches the stored
                                # [UNDISCOVERED, UNDISCOVERED] and doesn't falsely
                                # mark the species dirty just from viewing it.
                                update_if_needed("eggGroups",
                                                 ["EGG_GROUP_UNDISCOVERED",
                                                  "EGG_GROUP_UNDISCOVERED"])
                            else:
                                orig = item.data(1000)
                                # Only restore a REAL original egg-group pair.
                                # An empty list means the source had none (the
                                # field is omitted) — writing [] there just
                                # oscillated the value and re-flagged the species
                                # dirty on every view.
                                if isinstance(orig, list) and orig:
                                    update_if_needed("eggGroups", orig)
                        elif key in ("IN_NATDEX", "IN_REGDEX"):
                            pd = getattr(self.source_data, 'data', {}).get('pokedex')
                            pdata = getattr(pd, 'data', {}) if pd else {}
                            if not isinstance(pdata, dict):
                                continue
                            # National Dex membership
                            if key == "IN_NATDEX":
                                lst = list(pdata.get('national_dex', []))
                                present = False
                                changed_natdex = False
                                for entry in lst:
                                    if isinstance(entry, dict) and entry.get('species') == species:
                                        present = True
                                        if not checked:
                                            lst = [e for e in lst if e is not entry]
                                            changed_natdex = True
                                        break
                                if checked and not present:
                                    const = self.source_data.get_species_data(species, 'dex_constant')
                                    # minimal entry; update_save will normalize order/fields
                                    lst.append({
                                        'dex_num': len(lst) + 1,
                                        'species': species,
                                        'dex_constant': const,
                                        'categoryName': self.source_data.get_species_info(species, 'categoryName') or '',
                                    })
                                    changed_natdex = True
                                    # Also reflect in the UI list if not present
                                    try:
                                        # Add display text "Name - Category"
                                        name = self.source_data.get_species_data(species, 'name') or species
                                        cat = self.source_data.get_species_info(species, 'categoryName') or ''
                                        text = name if not cat else f"{name} - {cat}"
                                        it = QListWidgetItem(text)
                                        it.setData(Qt.ItemDataRole.UserRole, const)
                                        self.ui.list_pokedex_national.addItem(it)
                                    except Exception:
                                        pass
                                if not checked and present:
                                    # Remove from the UI list as well
                                    try:
                                        const = self.source_data.get_species_data(species, 'dex_constant')
                                        for i in range(self.ui.list_pokedex_national.count() - 1, -1, -1):
                                            it = self.ui.list_pokedex_national.item(i)
                                            if it.data(Qt.ItemDataRole.UserRole) == const:
                                                self.ui.list_pokedex_national.takeItem(i)
                                                break
                                    except Exception:
                                        pass
                                # Only mark as updated if the list actually changed.
                                # Previously this always set updated=True, which falsely
                                # reported every species in the natdex as "edited" on
                                # every tab switch.
                                if changed_natdex:
                                    _diag("national_dex", "(list changed)", checked)
                                    pdata['national_dex'] = lst
                                    updated = True
                            # Regional Dex membership. This tick and the
                            # Regional Dex list drive the SAME ordering and
                            # boundary, so neither can disagree with the other.
                            # Ticking moves the Pokemon into the included
                            # section; unticking moves it out. Neither deletes
                            # it from the game's ordering, and neither reorders
                            # anything else.
                            if key == "IN_REGDEX":
                                model = self._hoenn_model()
                                if model is None:
                                    _diag("regional_dex",
                                          "(engine dex unreadable)", checked)
                                else:
                                    order, count = model
                                    nat = self.source_data.get_species_data(
                                        species, 'dex_constant')
                                    index = next(
                                        (i for i, e in enumerate(order)
                                         if e.get('dex_constant') == nat), None)
                                    if index is None:
                                        _diag("regional_dex",
                                              "(not in the Hoenn ordering)",
                                              checked)
                                    elif checked and index >= count:
                                        order = list(order)
                                        order.insert(count, order.pop(index))
                                        self._set_hoenn_model(order, count + 1)
                                        self._populate_regional_dex_list()
                                        _diag("regional_dex", "(added)", checked)
                                        updated = True
                                    elif not checked and index < count:
                                        order = list(order)
                                        order.insert(count - 1,
                                                     order.pop(index))
                                        self._set_hoenn_model(order, count - 1)
                                        self._populate_regional_dex_list()
                                        _diag("regional_dex", "(removed)",
                                              checked)
                                        updated = True
                        else:
                            pass
                    except Exception:
                        pass
            except Exception:
                pass
        # Collect evolutions from the tree widget
        evolutions: list[dict] | None = []
        evo_problems: list[str] = []
        evo_types = {}
        getter = getattr(self.source_data, "get_constant", None)
        if callable(getter):
            evo_types = getter("evolution_types") or {}
        for i in range(self.ui.evolutions.topLevelItemCount()):
            item = self.ui.evolutions.topLevelItem(i)
            if item.text(0) == "Add New Evolution...":
                continue
            # Prefer the method CONST stashed in UserRole when the row was built;
            # fall back to reverse-looking-up the display name.
            method_const = None
            try:
                method_const = item.data(1, Qt.ItemDataRole.UserRole)
            except Exception:
                method_const = None
            if not method_const:
                method_name = item.text(1)
                # Strip the "— not supported by this engine" suffix the display
                # carries for the three methods this engine never acts on, so
                # the name lookup still matches.
                method_name = method_name.split(" — not supported")[0].strip()
                for const, info in evo_types.items():
                    name = info.get("name") if isinstance(info, dict) else info
                    if name == method_name:
                        method_const = const
                        break
                method_const = method_const or method_name
            # Target: the CONSTANT from column 0's user data. Reading the
            # displayed text stored the form rows' display indent into
            # targetSpecies, which then failed to match on rename and left a
            # dangling reference that would not build. `.strip()` on the
            # fallback repairs a row that predates this.
            target = None
            try:
                target = item.data(0, Qt.ItemDataRole.UserRole)
            except Exception:
                target = None
            if not (isinstance(target, str) and target.strip()):
                target = (item.text(0) or "").strip()
            else:
                target = target.strip()

            param_txt = item.text(2)
            try:
                param_val = int(param_txt)
            except ValueError:
                param_val = param_txt if param_txt else None
            row = {
                "targetSpecies": target,
                "method": method_const,
                "param": param_val,
            }
            problem = self._evo_row_problem(row)
            if problem:
                evo_problems.append(problem)
                # Keep whatever is CURRENTLY stored for this row rather than
                # writing something the engine cannot use. Nothing the user
                # already had is changed by a refusal.
                continue
            evolutions.append(row)
        if evo_problems:
            # The row(s) that failed were dropped from `evolutions`, so the
            # comparison below sees a shorter list and would WRITE that —
            # silently deleting the user's evolution. Abandon the evolution
            # write entirely and tell them instead.
            self._report_evo_problems(species, evo_problems)
            evolutions = None
        elif len(evolutions) > self._evos_per_mon():
            self._report_evo_problems(species, [
                f"this species has {len(evolutions)} evolutions but the game "
                f"has room for {self._evos_per_mon()}. Remove "
                f"{len(evolutions) - self._evos_per_mon()} before saving — the "
                f"extra one(s) would either fail the build or be dropped "
                f"without warning."
            ])
            evolutions = None
        current = self.source_data.get_evolutions(species) or []
        # Compare CANONICALLY on the meaningful fields (targetSpecies, method,
        # param) so representation/order differences don't falsely flag an edit:
        #  * a null param renders as the string "None" and reads back as "None",
        #    which an exact compare sees as != the stored None → false dirty;
        #  * the stored dict may carry extra keys the UI read-back doesn't;
        #  * evolution order isn't meaningful.
        # The WRITE below still persists the freshly-read `evolutions` list.
        def _canon_evos(lst):
            out = []
            for e in (lst or []):
                if not isinstance(e, dict):
                    continue
                p = e.get("param")
                ps = "" if p in (None, "", "None") else str(p)
                out.append((str(e.get("targetSpecies", "")),
                            str(e.get("method", "")), ps))
            return sorted(out)
        # `evolutions is None` means validation refused the whole set. Skip the
        # write so the stored evolutions stay exactly as they were — a refusal
        # must never change the user's data.
        if evolutions is not None and _canon_evos(evolutions) != _canon_evos(current):
            _diag("evolutions", current, evolutions)
            updated = True
            self.source_data.set_evolutions(
                species, self._merge_evo_extras(evolutions, current))
        if self.save_species_learnset_table(species):
            _diag("learnset", "(moves changed)", species)
            updated = True

        if updated:
            # Do not write changes to disk automatically while browsing.
            # Mark in-memory data as modified and mark window modified so the user is prompted to save.
            try:
                self.source_data.pending_changes = True
            except Exception:
                pass
            try:
                self.setWindowModified(True)
            except Exception:
                pass

        return updated

    def update(self):
        origin = self.sender()
        if origin == self.ui.gender_ratio:
            # Slider stores percent 0-100; convert to engine byte 0-254 (255 reserved)
            try:
                pct = int(self.ui.gender_ratio.value())
            except Exception:
                pct = 0
            eng = from_percent(pct)
            self.update_gender_ratio(eng)
            # Persist slider changes immediately into in-memory species data
            try:
                species = getattr(self, 'previous_selected_species', None)
                if species:
                    self.source_data.set_species_info(species, 'genderRatio', eng)
                    try:
                        self.source_data.pending_changes = True
                    except Exception:
                        pass
                    try:
                        self.setWindowModified(True)
                    except Exception:
                        pass
            except Exception:
                pass

    def on_species_flag_changed(self, item):
        """Handle immediate changes when a species flag checkbox is toggled.

        We only mirror the GENDERLESS flag into `genderRatio` immediately so the
        editor reflects state and Save persists it. The change is marked as
        pending so the user must Save to persist to disk.
        """
        try:
            key = item.data(Qt.ItemDataRole.UserRole)
        except Exception:
            key = None
        if key != "GENDERLESS":
            return
        # Loading a species sets this tick to match the data; that is not the
        # user toggling it, and must not write the ratio back (it used to
        # re-quantise every viewed species' ratio through the percent slider).
        if getattr(self, "_loading_depth", 0) > 0:
            return
        species = getattr(self, 'previous_selected_species', None)
        if not species:
            return
        checked = item.checkState() == Qt.CheckState.Checked
        if checked:
            # Mark genderless in-memory and disable slider
            try:
                self.source_data.set_species_info(species, 'genderRatio', 255)
                try:
                    self.source_data.pending_changes = True
                except Exception:
                    pass
            except Exception:
                pass
            try:
                self.ui.gender_ratio.setEnabled(False)
                self.update_gender_ratio(255)
            except Exception:
                pass
        else:
            # Unset genderless: restore slider and numeric value from data (or default)
            try:
                val = self.source_data.get_species_info(species, 'genderRatio')
            except Exception:
                val = None
            if isinstance(val, int) and val != 255:
                percent = int(round(val * 100 / 254))
            else:
                percent = 50
            try:
                self.ui.gender_ratio.setEnabled(True)
                self.ui.gender_ratio.setValue(percent)
                eng = int(round(percent * 254 / 100))
                self.source_data.set_species_info(species, 'genderRatio', eng)
                try:
                    self.source_data.pending_changes = True
                except Exception:
                    pass
                self.update_gender_ratio(eng)
            except Exception:
                pass
        try:
            self.setWindowModified(True)
        except Exception:
            pass

    def _species_item_matches(self, item, q: str) -> bool:
        """True if a species tree item matches the query (name, SPECIES_ constant,
        or dex number). Empty query matches everything."""
        if not q:
            return True
        hay = (item.text(0) or "").lower() + " " + (item.text(1) or "").lower()
        try:
            sp = item.text(1)
            if sp and self.source_data:
                dex = self.source_data.get_species_data(sp, "dex_num")
                if isinstance(dex, int):
                    hay += f" #{dex} {dex}"
        except Exception:
            pass
        return q in hay

    def _filter_species_tree(self, text: str = "") -> None:
        """Hide species/form rows that don't match the Species search box. A base
        row shows if it OR any of its forms match; a matching base shows all forms.

        Signals are BLOCKED while hiding rows: hiding the currently-selected row
        makes Qt fire itemSelectionChanged → update_tree_pokemon → save_species_data,
        which would falsely mark the species amber just from searching/clearing.
        Filtering must be selection-neutral."""
        q = (text or "").strip().lower()
        tree = self.ui.tree_pokemon
        _blocked = tree.blockSignals(True)
        try:
            for i in range(tree.topLevelItemCount()):
                top = tree.topLevelItem(i)
                top_match = self._species_item_matches(top, q)
                any_child = False
                for j in range(top.childCount()):
                    ch = top.child(j)
                    ch_match = top_match or self._species_item_matches(ch, q)
                    ch.setHidden(not ch_match)
                    any_child = any_child or ch_match
                top.setHidden(not (top_match or any_child))
        finally:
            tree.blockSignals(_blocked)

    def _filter_list_widget(self, list_widget, text: str = "") -> None:
        """Hide rows of a QListWidget whose visible text doesn't contain the query
        (used by the Pokédex national/regional search boxes). Signals are blocked
        so hiding the selected row can't fire a spurious selection-changed save."""
        q = (text or "").strip().lower()
        _blocked = list_widget.blockSignals(True)
        try:
            for i in range(list_widget.count()):
                it = list_widget.item(i)
                if it is not None:
                    it.setHidden(bool(q) and q not in (it.text() or "").lower())
        finally:
            list_widget.blockSignals(_blocked)

    def update_tree_pokemon(self):
        """
        Updates the tree view with the selected Pokemon's data.

        If a single species is selected, it saves the data of the previously selected species (if it exists),
        adds "*" to the displayed name of the previously selected species, and updates the data of the selected Pokemon.
        If a form of a species is selected, it saves the data of the base species, updates the data of the base species
        with the selected form, and updates the tree view with the data of the base species.
        """
        if getattr(self, "_is_updating_selection", False):
            return
        self._is_updating_selection = True
        # NOTE: no outer loading-guard here. `save_species_data(previous)` runs
        # below and legitimately needs to report real edits by marking the
        # window modified + adding the '*' tree marker. The load portion
        # (update_data / _refresh_pokedex_display) carries its own guard,
        # and the `setWindowModified` override handles stray dirty marks
        # fired by widget signals during population.
        try:
            selected_species = self.ui.tree_pokemon.selectedItems()
            if len(selected_species) != 1:
                return
            # Save previously selected species if any
            if self.previous_selected_species is not None:
                updated = self.save_species_data(
                    self.previous_selected_species, form=self.previous_selected_form
                )
                # Do NOT persist to disk here. Only mark in-memory changes and
                # set the window modified flag so the user can Save explicitly.
                if updated:
                    # Color the previous species amber to signal unsaved edits.
                    self._mark_list_item_dirty(
                        self.ui.tree_pokemon, True,
                        match_col=1, match_value=self.previous_selected_species,
                    )
                    self.setWindowModified(True)
                    self.sectionDirtyChanged.emit("species", True)

            # Determine selected species/form
            pokemon = selected_species[0].text(1)
            if pokemon in self.source_data.get_pokemon_data():
                self.previous_selected_species = pokemon
                self.previous_selected_form = None
                # Fresh species → start on its Normal forme (or no forme).
                self._init_active_forme(pokemon)
                self.update_data(pokemon)
                self._select_pokedex_item(pokemon)
                self._refresh_pokedex_display(pokemon)
            else:
                base_species = selected_species[0].text(2)
                self.previous_selected_species = base_species
                self.previous_selected_form = pokemon
                # An appended-species form renders via its own form= graphics.
                self._active_forme = None
                self.update_data(base_species, pokemon)
                self._select_pokedex_item(base_species)
                self._refresh_pokedex_display(base_species)

            # Keep the in-page form dropdown in sync with the tree selection.
            self._sync_form_bar(self.previous_selected_species,
                                self.previous_selected_form)

            # Note: update_data() was already called above for the newly
            # selected species, so we do NOT call refresh_current_species()
            # here — that would redundantly reload the same data.
        finally:
            self._is_updating_selection = False

    def _open_species_from_family(self, species):
        """Open *species* as if it were clicked in the species list (the
        Family tab's findings and Balance Report jump there)."""
        tree = getattr(self.ui, "tree_pokemon", None)
        if tree is None or not species:
            return
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.text(1) == species:
                tree.setCurrentItem(item)
                tree.scrollToItem(item)
                return

    def _select_species_in_tree(self, species):
        """Select the pokemon tree item corresponding to ``species``."""
        if not species:
            return
        tree = self.ui.tree_pokemon
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            if item.text(1) == species:
                from PyQt6.QtCore import QSignalBlocker
                with QSignalBlocker(tree):
                    tree.setCurrentItem(item)
                break

    def _select_pokedex_item(self, species):
        """Select Pokédex list items corresponding to ``species``.

        The species' ``dex_constant`` is looked up from ``source_data``. If it
        isn't found directly, the fallback ``species_by_dex`` mapping is used.
        The resulting ``NATIONAL_DEX_*`` constant is converted to its
        ``HOENN_DEX_*`` counterpart, matching the value stored in each list
        widget. Both the national and regional Pokédex lists are scanned and the
        first item whose ``UserRole`` data matches the constant is selected.
        """
        if not self.source_data or not species:
            return

        const = self.source_data.get_species_data(species, "dex_constant")
        if not const:
            # fallback via pokedex mapping
            for nat, sp in getattr(self.source_data, "species_by_dex", {}).items():
                if sp == species:
                    const = nat
                    break
        if not const:
            return

        dex_const_nat = const
        dex_const_reg = const.replace("NATIONAL_DEX_", "HOENN_DEX_")
        for lst in (self.ui.list_pokedex_national, self.ui.list_pokedex_regional):
            if not hasattr(lst, "count"):
                continue
            for i in range(lst.count()):
                item = lst.item(i)
                data = item.data(Qt.ItemDataRole.UserRole)
                if data == dex_const_reg or data == dex_const_nat:
                    # Avoid re-entrant selection updates
                    try:
                        from PyQt6.QtCore import QSignalBlocker
                        with QSignalBlocker(lst):
                            if hasattr(lst, "setCurrentItem"):
                                lst.setCurrentItem(item)
                            else:
                                lst.setSelected(item)
                    except Exception:
                        if hasattr(lst, "setCurrentItem"):
                            lst.setCurrentItem(item)
                        else:
                            lst.setSelected(item)
                    break

    def _refresh_pokedex_display(self, species):
        """Update the Pokédex panel fields for *species* without triggering
        any selection changes, saves, or data reloads.  Used by
        ``update_tree_pokemon`` to keep the dex panel in sync cheaply."""
        if not species or not self.source_data:
            return
        with self._loading_guard():
            self._refresh_pokedex_display_impl(species)

    def _refresh_pokedex_display_impl(self, species):
        # Resolve the national dex constant for this species
        dex_const = self.source_data.get_species_data(species, "dex_constant")
        if not dex_const:
            for nat, sp in getattr(self.source_data, "species_by_dex", {}).items():
                if sp == species:
                    dex_const = nat
                    break
        nat_const = (dex_const or "").replace("HOENN_DEX_", "NATIONAL_DEX_")

        # Name / dex number
        name = self.source_data.get_species_data(species, "name")
        if name is not None:
            self.ui.species_name.setText(name)
        dex_num = self.source_data.get_species_data(species, "dex_num")
        if isinstance(dex_num, int):
            self.ui.dex_num.setText(f"{dex_num:0>4}")

        # Category
        sp_cat = self.source_data.get_species_info(species, "categoryName")
        if isinstance(sp_cat, str) and sp_cat.strip():
            self.ui.species_category.setText(sp_cat)
        else:
            entry = {}
            try:
                for d in self.source_data.data["pokedex"].data.get("national_dex", []):
                    if d.get("dex_constant") == nat_const:
                        entry = d
                        break
            except Exception:
                pass
            cat = entry.get("categoryName")
            if cat is not None:
                self.ui.species_category.setText(cat)

        # Description
        sp_text = self.source_data.get_species_info(species, "description")
        if isinstance(sp_text, str) and sp_text != "":
            self.ui.species_description.setPlainText(sp_text)
        else:
            entry = {}
            try:
                for d in self.source_data.data["pokedex"].data.get("national_dex", []):
                    if d.get("dex_constant") == nat_const:
                        entry = d
                        break
            except Exception:
                pass
            text = entry.get("descriptionText")
            if text is None and entry.get("description"):
                text = (
                    self.source_data.data["pokedex"]
                    .data.get("pokedex_text", {})
                    .get(entry["description"], "")
                )
            self.ui.species_description.setPlainText(text or "")

        # Detail panel
        if hasattr(self, "_pokedex_panel"):
            pokedex_entry: dict = {}
            try:
                for d in self.source_data.data["pokedex"].data.get("national_dex", []):
                    if d.get("dex_constant") == nat_const:
                        pokedex_entry = d
                        break
            except Exception:
                pass
            species_name = self.source_data.get_species_data(species, "name") or ""
            sprite_path = self.source_data.get_species_image_path(species, "frontPic")
            self._pokedex_panel.load_entry(
                pokedex_entry,
                species_name=species_name,
                sprite_path=sprite_path,
                species_const=species,
            )
            # Wild encounters for this species
            enc_db = getattr(self, "_encounter_db", None)
            if enc_db:
                self._pokedex_panel.set_encounters(enc_db.get(species))
            self._current_dex_const = nat_const

    def update_pokedex_entry(self):
        """Update displayed Pokédex info when a dex entry is selected."""
        if getattr(self, "_is_updating_selection", False):
            return
        self._is_updating_selection = True
        # Guard against the auto-`_dirty` lambda firing on every programmatic
        # setText/setCurrentIndex in this method — viewing a dex entry must
        # never mark the project modified.
        self._loading_depth += 1
        try:
            item = None
            origin = self.sender()
            if origin == self.ui.list_pokedex_national:
                selected = self.ui.list_pokedex_national.selectedItems()
                if selected:
                    item = selected[0]
            elif origin == self.ui.list_pokedex_regional:
                selected = self.ui.list_pokedex_regional.selectedItems()
                if selected:
                    item = selected[0]
            else:
                selected = (
                    self.ui.list_pokedex_national.selectedItems()
                    or self.ui.list_pokedex_regional.selectedItems()
                )
                if selected:
                    item = selected[0]

            if not item or not self.source_data:
                return

            dex_const = item.data(Qt.ItemDataRole.UserRole)
            nat_const = dex_const.replace("HOENN_DEX_", "NATIONAL_DEX_")
            species = self.source_data.get_species_by_dex_constant(nat_const)
            if not species:
                return

            # Sync pokemon tree to match pokedex selection
            self._select_species_in_tree(species)

            # Keep previous_selected_species in sync so that switching back
            # to the pokemon tab doesn't save the wrong species' data.
            if self.previous_selected_species and self.previous_selected_species != species:
                self.save_species_data(
                    self.previous_selected_species, form=self.previous_selected_form
                )
            self.previous_selected_species = species
            self.previous_selected_form = None

            # Flush edits for the previously selected entry before loading new one
            self._flush_pokedex_panel()

            # Refresh all displayed data for the selected species
            self.update_data(species)

            # Basic species info
            name = self.source_data.get_species_data(species, "name")
            if name is not None:
                self.ui.species_name.setText(name)

            dex_num = self.source_data.get_species_data(species, "dex_num")
            if isinstance(dex_num, int):
                self.ui.dex_num.setText(f"{dex_num:0>4}")

            # Prefer species_info values when present; fall back to Pokédex cache
            # to avoid UI reverting after a Save that updates headers/JSONs.
            # Category
            sp_cat = self.source_data.get_species_info(species, "categoryName")
            if isinstance(sp_cat, str) and sp_cat.strip():
                self.ui.species_category.setText(sp_cat)
            else:
                entry = None
                for d in self.source_data.data["pokedex"].data.get("national_dex", []):
                    if d.get("dex_constant") == nat_const:
                        entry = d
                        break
                if not entry:
                    entry = {}
                category = entry.get("categoryName")
                if category is not None:
                    self.ui.species_category.setText(category)

            # Description
            sp_text = self.source_data.get_species_info(species, "description")
            if isinstance(sp_text, str) and sp_text != "":
                self.ui.species_description.setPlainText(sp_text)
            else:
                # Use cached Pokédex entry text if available
                entry = None
                for d in self.source_data.data["pokedex"].data.get("national_dex", []):
                    if d.get("dex_constant") == nat_const:
                        entry = d
                        break
                if not entry:
                    entry = {}
                text = entry.get("descriptionText")
                if text is None and entry.get("description"):
                    text = (
                        self.source_data.data["pokedex"]
                        .data.get("pokedex_text", {})
                        .get(entry["description"], "")
                    )
                self.ui.species_description.setPlainText(text or "")

            # ── Populate the detail panel ──────────────────────────────────
            if hasattr(self, "_pokedex_panel"):
                # Find the full entry dict from national_dex
                pokedex_entry: dict = {}
                try:
                    for d in self.source_data.data["pokedex"].data.get(
                        "national_dex", []
                    ):
                        if d.get("dex_constant") == nat_const:
                            pokedex_entry = d
                            break
                except Exception:
                    pass

                species_name = self.source_data.get_species_data(species, "name") or ""
                sprite_path  = self.source_data.get_species_image_path(
                    species, "frontPic"
                )
                self._pokedex_panel.load_entry(
                    pokedex_entry,
                    species_name=species_name,
                    sprite_path=sprite_path,
                    species_const=species,
                )
                # Wild encounters for this species
                enc_db = getattr(self, "_encounter_db", None)
                if enc_db:
                    self._pokedex_panel.set_encounters(enc_db.get(species))
                self._current_dex_const = nat_const

        finally:
            self._is_updating_selection = False
            self._loading_depth -= 1
            if self._loading_depth < 0:
                self._loading_depth = 0

    def update_gender_ratio_minus1(self):
        """
        Decreases the gender ratio value by 1 and updates the gender ratio.

        This method retrieves the current value of the gender ratio from the UI,
        substracts 1 from it, and sets the updated value back to the UI. It then calls
        the `update_gender_ratio` method to update the gender ratio label.
        """
        value = max(0, self.ui.gender_ratio.value() - 1)
        self.ui.gender_ratio.setValue(value)
        # convert percent -> engine and update label
        eng = int(round(value * 254 / 100))
        self.update_gender_ratio(eng)
        self.setWindowModified(True)

    def update_gender_ratio_plus1(self):
        """
        Increases the gender ratio value by 1 and updates the gender ratio.

        This method retrieves the current value of the gender ratio from the UI,
        adds 1 to it, and sets the updated value back to the UI. It then calls
        the `update_gender_ratio` method to update the gender ratio label.
        """
        value = min(100, self.ui.gender_ratio.value() + 1)
        self.ui.gender_ratio.setValue(value)
        eng = int(round(value * 254 / 100))
        self.update_gender_ratio(eng)
        self.setWindowModified(True)

    def update_evolutions(self):
        """
        Sync the evolution widgets with the currently selected tree item.

        With "Add New Evolution..." selected, or nothing selected, the boxes
        hold the evolution being added. Clicking away therefore keeps what was
        picked, and Add stays available.
        """
        selected = self.ui.evolutions.selectedItems()
        item = selected[0] if len(selected) == 1 else None
        self.ui.evo_species.setEnabled(True)
        self.ui.evo_method.setEnabled(True)
        if item is None or item.text(0) == "Add New Evolution...":
            self.ui.evoDeleteButton.setEnabled(False)
            self.ui.pushButton_7.setEnabled(True)
            self._show_evo_draft()
            return
        self.ui.evoDeleteButton.setEnabled(True)
        self.ui.pushButton_7.setEnabled(False)

        with QSignalBlocker(self.ui.evo_species), QSignalBlocker(
            self.ui.evo_method
        ):
            self._show_evo_row_species(item)
            const_val = (
                item.data(1, Qt.ItemDataRole.UserRole)
                if hasattr(item, "data")
                else None
            )
            self.ui.evo_method.setCurrentIndex(
                self.ui.evo_method.findData(const_val)
            )
        self.refresh_evo_param_choices()
        with QSignalBlocker(self.ui.evo_param):
            if not self.ui.evo_param.isEnabled():
                # No-param method (friendship/trade) — leave as-is
                pass
            elif self.ui.evo_param.isEditable():
                # Level / beauty / numeric — paste the raw text value
                self.ui.evo_param.setEditText(item.text(2))
            else:
                # Item dropdown — locate by stored item constant
                param_const = item.text(2)
                idx = self.ui.evo_param.findData(param_const)
                if idx == -1:
                    # Fallback: search by display text
                    idx = self.ui.evo_param.findText(param_const)
                if idx != -1:
                    self.ui.evo_param.setCurrentIndex(idx)

    def _show_evo_row_species(self, item) -> None:
        """Show a stored evolution's target in the species box. Found by its
        CONSTANT, never by name; a target this project's list does not have
        shows as the constant."""
        target = (item.data(0, Qt.ItemDataRole.UserRole)
                  if hasattr(item, "data") else None) or item.text(0)
        idx = self.ui.evo_species.findData(target)
        self.ui.evo_species.setCurrentIndex(idx)
        if idx == -1:
            self.ui.evo_species.setEditText(target)

    def _settle_evo_species(self) -> None:
        """Leaving the species box with text that is no species: a stored
        evolution kept its target, so show that again. A new evolution keeps
        the text, to be finished later."""
        selected = self.ui.evolutions.selectedItems()
        if (len(selected) != 1 or selected[0].text(0) == "Add New Evolution..."
                or self._selected_evo_target()):
            self._egg_check_pending_target()
            return
        with QSignalBlocker(self.ui.evo_species):
            self._show_evo_row_species(selected[0])

    # ── The evolution being added ────────────────────────────────────────────
    # One per species, in memory only, until Add is pressed.

    def _keep_evo_draft(self) -> None:
        """Remember what the boxes hold for the evolution being added."""
        if self._loading_depth > 0:
            return      # the app is filling the boxes, not the user
        self.__dict__.setdefault("_evo_drafts", {})[
                getattr(self, "_evo_species_shown", None)] = {
            "target": self._selected_evo_target(),
            "species_text": self.ui.evo_species.currentText(),
            "method": self.ui.evo_method.currentData(),
            "param": self._read_evo_param(),
        }

    def _show_evo_draft(self) -> None:
        """Put the evolution being added back in the boxes; blank if none."""
        draft = getattr(self, "_evo_drafts", {}).get(
            getattr(self, "_evo_species_shown", None)) or {}
        with QSignalBlocker(self.ui.evo_species), QSignalBlocker(
            self.ui.evo_method
        ):
            target = draft.get("target")
            idx = self.ui.evo_species.findData(target) if target else -1
            self.ui.evo_species.setCurrentIndex(idx)
            if idx == -1:
                self.ui.evo_species.setEditText(draft.get("species_text", ""))
            method = draft.get("method")
            self.ui.evo_method.setCurrentIndex(
                max(0, self.ui.evo_method.findData(method)) if method else 0)
        self.refresh_evo_param_choices()
        with QSignalBlocker(self.ui.evo_param):
            param = draft.get("param", "")
            if self.ui.evo_param.isEditable():
                self.ui.evo_param.setEditText(str(param))
            elif param:
                idx = self.ui.evo_param.findData(param)
                if idx != -1:
                    self.ui.evo_param.setCurrentIndex(idx)

    # ── Species names in the evolution boxes ─────────────────────────────────

    def _evo_species_label(self, const: str) -> str:
        """The name shown for a species constant; the constant if unknown."""
        return getattr(self, "_evo_labels", {}).get(const) or const

    def _relabel_evo_species(self) -> None:
        """Show species by NAME in the evolution dropdown.

        The constant stays each row's data. A name several species share gets
        its constant behind it, so the rows can be told apart.
        """
        getter = getattr(self.source_data, "get_pokemon_data", None)
        data = (getter() if callable(getter) else None) or {}
        names: dict[str, str] = {}
        for const, entry in data.items():
            info = entry.get("species_info") or {}
            names[const] = str(
                info.get("speciesName") or entry.get("name") or const)
        for entry in data.values():
            for form, info in (entry.get("forms") or {}).items():
                names.setdefault(form, str(info.get("name") or form))
        seen: dict[str, int] = {}
        for name in names.values():
            seen[name.strip().lower()] = seen.get(name.strip().lower(), 0) + 1
        self._evo_labels = {
            const: (name if seen[name.strip().lower()] == 1
                    else f"{name} ({const})")
            for const, name in names.items()}
        combo = getattr(self.ui, "evo_species", None)
        if combo is None or not names:
            return
        with QSignalBlocker(combo):
            for i in range(combo.count()):
                old = combo.itemText(i)
                new = (old[:len(old) - len(old.lstrip())]
                       + self._evo_species_label(combo.itemData(i)))
                if new != old:
                    combo.setItemText(i, new)

    # ── Evolution method reference panel ────────────────────────────────────

    _EVO_METHOD_DESCRIPTIONS: dict[str, tuple[str, str]] = {
        "EVO_FRIENDSHIP": (
            "Friendship",
            "Evolves when leveled up with high friendship (220+). "
            "Works any time of day. Parameter is ignored.",
        ),
        "EVO_FRIENDSHIP_DAY": (
            "Friendship (Day)",
            "Evolves when leveled up with high friendship (220+) "
            "during the daytime only. Parameter is ignored.\n\n"
            "Note: FireRed has no day/night cycle by default, "
            "so this behaves the same as regular Friendship "
            "unless a day/night system has been added.",
        ),
        "EVO_FRIENDSHIP_NIGHT": (
            "Friendship (Night)",
            "Evolves when leveled up with high friendship (220+) "
            "during nighttime only. Parameter is ignored.\n\n"
            "Note: FireRed has no day/night cycle by default, "
            "so this will NEVER trigger unless a day/night "
            "system has been added.",
        ),
        "EVO_LEVEL": (
            "Level Up",
            "Evolves when the Pokémon reaches the specified level. "
            "Parameter = the minimum level required.\n\n"
            "Example: Set to 16 and the Pokémon evolves when it "
            "hits level 16 or above.",
        ),
        "EVO_TRADE": (
            "Trade",
            "Evolves when traded to another player. No item needed. "
            "Parameter is ignored.\n\n"
            "The evolution happens immediately when the trade completes.",
        ),
        "EVO_TRADE_ITEM": (
            "Trade w/ Item",
            "Evolves when traded while HOLDING a specific item. "
            "Parameter = the held item required.\n\n"
            "The item is consumed during the evolution. "
            "Example: Onix holding Metal Coat → Steelix.",
        ),
        "EVO_ITEM": (
            "Use Item",
            "Evolves when a specific item is USED ON the Pokémon "
            "from the Bag (like a stone). Parameter = the item.\n\n"
            "This is NOT 'hold the item and level up' — the player "
            "must open the Bag, select the item, and use it directly "
            "on the Pokémon.\n\n"
            "Example: Use a Moon Stone on Nidorina → Nidoqueen.",
        ),
        "EVO_LEVEL_ATK_GT_DEF": (
            "Level (Atk > Def)",
            "Evolves at the specified level, but ONLY if the Pokémon's "
            "Attack stat is higher than its Defense stat at that moment.\n\n"
            "Used by: Tyrogue → Hitmonlee.",
        ),
        "EVO_LEVEL_ATK_EQ_DEF": (
            "Level (Atk = Def)",
            "Evolves at the specified level, but ONLY if the Pokémon's "
            "Attack stat equals its Defense stat at that moment.\n\n"
            "Used by: Tyrogue → Hitmontop.",
        ),
        "EVO_LEVEL_ATK_LT_DEF": (
            "Level (Atk < Def)",
            "Evolves at the specified level, but ONLY if the Pokémon's "
            "Defense stat is higher than its Attack stat at that moment.\n\n"
            "Used by: Tyrogue → Hitmonchan.",
        ),
        "EVO_LEVEL_SILCOON": (
            "Level (Silcoon PV)",
            "Evolves at the specified level based on the Pokémon's "
            "hidden personality value (PV). This is a coin-flip "
            "the game decides when the Pokémon is generated.\n\n"
            "Used by: Wurmple → Silcoon (50% chance at level 7).",
        ),
        "EVO_LEVEL_CASCOON": (
            "Level (Cascoon PV)",
            "Evolves at the specified level based on the Pokémon's "
            "hidden personality value (PV) — the opposite coin-flip "
            "from the Silcoon path.\n\n"
            "Used by: Wurmple → Cascoon (50% chance at level 7).",
        ),
        "EVO_LEVEL_NINJASK": (
            "Level (Ninjask)",
            "Normal level-up evolution. Parameter = level.\n\n"
            "Used by: Nincada → Ninjask at level 20. "
            "If the player also has an empty party slot AND a "
            "spare Poké Ball, a Shedinja appears too.",
        ),
        "EVO_LEVEL_SHEDINJA": (
            "Level (Shedinja)",
            "Special: this evolution does NOT happen on its own. "
            "When Nincada evolves into Ninjask, the game checks "
            "for an empty party slot + spare Poké Ball and creates "
            "a Shedinja automatically.\n\n"
            "You generally don't need to use this method manually.",
        ),
        "EVO_BEAUTY": (
            "Beauty",
            "Evolves when leveled up with a Beauty contest stat "
            "at or above the specified value.\n\n"
            "Used by: Feebas → Milotic (Beauty ≥ 170).\n\n"
            "Note: FireRed has no contest stats by default. "
            "This method won't trigger unless contest stats "
            "have been implemented.",
        ),
    }

    def _setup_evo_reference_panel(self):
        """Add a scrollable method-reference column to the right side of the evolutions tab."""
        from PyQt6.QtWidgets import QScrollArea, QLabel, QFrame, QVBoxLayout, QWidget
        from PyQt6.QtCore import Qt

        ref_scroll = QScrollArea()
        ref_scroll.setWidgetResizable(True)
        ref_scroll.setFrameShape(QFrame.Shape.NoFrame)
        ref_scroll.setMinimumWidth(220)
        ref_scroll.setMaximumWidth(280)

        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(8, 8, 8, 4)
        lay.setSpacing(12)

        title = QLabel("Method Reference")
        title.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #e0e0e0; "
            "border-bottom: 1px solid #444; padding-bottom: 4px;"
        )
        lay.addWidget(title)

        for const, (short_name, desc) in self._EVO_METHOD_DESCRIPTIONS.items():
            name_lbl = QLabel(short_name)
            name_lbl.setStyleSheet(
                "font-weight: bold; font-size: 11px; color: #58a6ff; margin-top: 2px;"
            )
            name_lbl.setWordWrap(True)
            lay.addWidget(name_lbl)

            const_lbl = QLabel(const)
            const_lbl.setStyleSheet(
                "font-family: 'Courier New'; font-size: 9px; color: #666;"
            )
            lay.addWidget(const_lbl)

            desc_lbl = QLabel(desc)
            desc_lbl.setStyleSheet("font-size: 10px; color: #aaa;")
            desc_lbl.setWordWrap(True)
            lay.addWidget(desc_lbl)

        lay.addStretch()
        ref_scroll.setWidget(inner)

        # Insert into the evolutions tab grid at column 1
        self.ui.tab_pokemon_evos_grid.addWidget(ref_scroll, 0, 1, 1, 1)

    # Evolution methods whose param is an item constant → show item dropdown
    _EVO_ITEM_METHODS = frozenset({
        "EVO_ITEM", "EVO_TRADE_ITEM",
    })
    # Evolution methods that need no meaningful param → disable field
    _EVO_NO_PARAM_METHODS = frozenset({
        "EVO_FRIENDSHIP", "EVO_FRIENDSHIP_DAY", "EVO_FRIENDSHIP_NIGHT", "EVO_TRADE",
    })
    #: Methods whose param the engine compares against the mon's LEVEL with
    #: `param <= level` (pokefirered/src/pokemon.c:5470-5504). A param of 0 is
    #: therefore ALWAYS TRUE — the mon would evolve on its very next level-up —
    #: so a blank here must be REFUSED, never defaulted to zero.
    _EVO_LEVEL_METHODS = frozenset({
        "EVO_LEVEL", "EVO_LEVEL_ATK_GT_DEF", "EVO_LEVEL_ATK_EQ_DEF",
        "EVO_LEVEL_ATK_LT_DEF", "EVO_LEVEL_SILCOON", "EVO_LEVEL_CASCOON",
        "EVO_LEVEL_NINJASK", "EVO_LEVEL_SHEDINJA",
    })
    #: `param <= beauty`; beauty starts at 0, so 0 is always true here too.
    _EVO_BEAUTY_METHODS = frozenset({"EVO_BEAUTY"})
    #: Declared by the engine but unreachable in pokefirered. The two
    #: friendship/time methods have their switch bodies commented out
    #: ("FR/LG removed the time of day evolutions due to having no RTC",
    #: src/pokemon.c:5455-5469) and EVO_LEVEL_SHEDINJA has no case in the
    #: switch at all. Rows using them are left ALONE — existing data is never
    #: rewritten — but the editor says so rather than implying they work.
    _EVO_UNSUPPORTED_METHODS = frozenset({
        "EVO_FRIENDSHIP_DAY", "EVO_FRIENDSHIP_NIGHT", "EVO_LEVEL_SHEDINJA",
    })

    def _evos_per_mon(self) -> int:
        """`EVOS_PER_MON` from the project's own header, read every time.

        Read rather than hardcoded: `gEvolutionTable` is declared
        `[NUM_SPECIES][EVOS_PER_MON]`, so one row too many is an "excess
        elements in array initializer" error on the default build (-Werror,
        pokefirered/Makefile:83) and a silently dropped evolution under
        MODERN=1. Verified by compiling an 8-row case on 2026-10-29. Not
        cached: Engine Patches → "Evolutions per species" can change it while
        the project is open.
        """
        from core import evolution_capacity as ec
        root = (self.project_info or {}).get("dir")
        value = None
        try:
            value = ec.read_capacity(root) if root else None
        except Exception:
            logging.exception("Could not read EVOS_PER_MON")
        # Stock pokefirered's value, only when the header cannot be read.
        return value if value else ec.VANILLA_CAPACITY

    def _max_level(self) -> int:
        """`MAX_LEVEL` from the project's own header, cached."""
        cached = getattr(self, "_max_level_cache", None)
        if isinstance(cached, int) and cached > 0:
            return cached
        value = 100
        try:
            root = (self.project_info or {}).get("dir")
            if root:
                path = os.path.join(root, "include", "constants", "pokemon.h")
                with open(path, encoding="utf-8", errors="ignore") as fh:
                    for raw in fh:
                        line = raw.split("//")[0].strip()
                        if line.startswith("#define MAX_LEVEL"):
                            parts = line.split()
                            if len(parts) >= 3 and parts[1] == "MAX_LEVEL":
                                value = int(parts[2], 0)
                            break
        except Exception:
            logging.exception("Could not read MAX_LEVEL; using %s", value)
        self._max_level_cache = value
        return value

    def _evo_row_problem(self, row: dict) -> str | None:
        """Plain-English reason this evolution row cannot be saved, or None.

        Per-method, against what the ENGINE actually reads. Deliberately does
        NOT substitute a default for a missing value: for the nine level and
        beauty methods the engine tests `param <= level`, so a 0 means "evolves
        on the very next level-up", and for EVO_TRADE_ITEM `param == heldItem`
        with ITEM_NONE (0) means "any trade holding nothing". Guessing would
        silently change how the game plays.
        """
        target = str(row.get("targetSpecies") or "").strip()
        method = str(row.get("method") or "").strip()
        param = row.get("param")
        ptxt = "" if param is None else str(param).strip()

        if not target:
            return ("an evolution row has no target species. Pick what it "
                    "evolves into, or delete the row.")
        if not method:
            return (f"the evolution into {target} has no method. Pick how it "
                    f"evolves, or delete the row.")

        if method in self._EVO_NO_PARAM_METHODS:
            return None          # the engine never reads param for these

        if method in self._EVO_ITEM_METHODS:
            if not ptxt or ptxt in ("None", "0", "ITEM_NONE"):
                return (f"the evolution into {target} needs an item, but none "
                        f"is chosen. Pick the item from the Param list.")
            if not ptxt.startswith("ITEM_"):
                return (f"the evolution into {target} has \"{ptxt}\" where an "
                        f"item is needed. Pick the item from the Param list.")
            return None

        if method in self._EVO_LEVEL_METHODS or method in self._EVO_BEAUTY_METHODS:
            is_level = method in self._EVO_LEVEL_METHODS
            what = "level" if is_level else "beauty value"
            lo, hi = (1, self._max_level()) if is_level else (0, 255)
            if not ptxt or ptxt == "None":
                return (f"the evolution into {target} has no {what}. Type one "
                        f"between {lo} and {hi} — leaving it empty would make "
                        f"it evolve immediately, which is not what an empty "
                        f"box means.")
            try:
                n = int(ptxt)
            except ValueError:
                return (f"the evolution into {target} has \"{ptxt}\" where a "
                        f"{what} is needed. Type a whole number between {lo} "
                        f"and {hi}.")
            if not (lo <= n <= hi):
                return (f"the evolution into {target} has a {what} of {n}, "
                        f"outside the usable range {lo}-{hi}.")
            return None

        # An unknown / project-added method: accept anything numeric or an
        # engine constant, but refuse free text that would land in the C as-is.
        if ptxt and not ptxt.isdigit() and not ptxt.replace("_", "").isalnum():
            return (f"the evolution into {target} has \"{ptxt}\" as its "
                    f"parameter, which is not a number or a constant name.")
        return None

    def _report_evo_problems(self, species: str, problems: list[str]) -> None:
        """Tell the user why the evolutions were not saved, and log it."""
        name = species
        try:
            name = self.source_data.get_species_data(species, "name") or species
        except Exception:
            pass
        body = "\n\n".join(f"• {p}" for p in problems)
        logging.warning("Evolutions not saved for %s: %s", species, problems)
        # Never pop a dialog while the app is populating widgets itself or
        # discarding edits for an F5 — the user did not do anything then, and
        # the refusal has already been logged and has changed no data.
        if getattr(self, "_loading_depth", 0) > 0 \
                or getattr(self, "_refresh_discarding", False):
            return
        try:
            QMessageBox.warning(
                self, "Evolutions not saved",
                f"{name}'s evolutions were left exactly as they were, because:"
                f"\n\n{body}\n\n"
                "Nothing else on this screen was affected. Fix the row(s) above "
                "and save again — saving as-is would have produced game code "
                "that does not build, or an evolution that behaves differently "
                "from what the boxes show.")
        except Exception:
            pass

    def refresh_evo_param_choices(self, *_):
        """Update ``evo_param`` items/mode based on the selected method constant."""
        method_const = self.ui.evo_method.currentData()  # e.g. "EVO_ITEM", "EVO_LEVEL", None

        items_data: dict = {}
        if self.source_data:
            try:
                items_data = getattr(self.source_data, "get_pokemon_items", lambda: {})() or {}
            except Exception:
                items_data = {}

        # Snapshot the current param value so we can restore it after repopulation.
        # Block signals while repopulating so that clearing/adding items doesn't
        # fire edit_evolution and overwrite the tree item with stale values.
        old_data = self.ui.evo_param.currentData()
        old_text = self.ui.evo_param.currentText()

        self.ui.evo_param.blockSignals(True)

        if method_const in self._EVO_ITEM_METHODS:
            # Item dropdown – non-editable combo
            self.ui.evo_param.setEditable(False)
            self.ui.evo_param.setEnabled(True)
            self.ui.evo_param.clear()
            for const_key, info in sorted(items_data.items()):
                name = info.get("english") or info.get("name") or const_key
                self.ui.evo_param.addItem(name, const_key)
            # Try to restore the previously selected item constant
            restore_key = old_data if old_data else old_text
            if restore_key:
                idx = self.ui.evo_param.findData(restore_key)
                if idx == -1:
                    idx = self.ui.evo_param.findData(str(restore_key))
                if idx != -1:
                    self.ui.evo_param.setCurrentIndex(idx)

        elif method_const in self._EVO_NO_PARAM_METHODS:
            # No meaningful parameter for this method
            self.ui.evo_param.setEditable(False)
            self.ui.evo_param.clear()
            self.ui.evo_param.addItem("N/A", 0)
            self.ui.evo_param.setCurrentIndex(0)
            self.ui.evo_param.setEnabled(False)

        else:
            # Level, beauty, or unknown – plain numeric/text editable field
            self.ui.evo_param.setEnabled(True)
            self.ui.evo_param.setEditable(True)
            self.ui.evo_param.clear()
            if old_text:
                self.ui.evo_param.setEditText(old_text)

        self.ui.evo_param.blockSignals(False)

    def edit_evolution(self, *_):
        """Update the selected tree item when any evolution field changes."""
        selected = self.ui.evolutions.selectedItems()
        if len(selected) != 1 or selected[0].text(0) == "Add New Evolution...":
            self._keep_evo_draft()
            return
        item = selected[0]
        item.setText(1, self.ui.evo_method.currentText())
        if hasattr(item, "setData"):
            item.setData(1, Qt.ItemDataRole.UserRole, self.ui.evo_method.currentData())
        # Half-typed text is no species yet: the row keeps the one it has.
        target = self._selected_evo_target()
        if target:
            self._egg_note_target_change(item, target)
            item.setText(0, self._evo_species_label(target))
            if hasattr(item, "setData"):
                item.setData(0, Qt.ItemDataRole.UserRole, target)
        param = self._read_evo_param()
        item.setText(2, str(param))
        self._on_species_field_edited()

    def _selected_evo_target(self) -> str:
        """The species CONSTANT the `evo_species` box stands for, or "".

        The rows show names (form rows indented), so only a row's data may
        become `targetSpecies`, never the text. While the user types, the
        current row is still the old one, so it counts only when its text is
        what the box says; otherwise the text is looked up among the rows.
        """
        combo = self.ui.evo_species
        text = (combo.currentText() or "").strip().lower()
        if not text:
            return ""
        rows = [combo.currentIndex(), *range(combo.count())]
        for i in rows:
            if i >= 0 and combo.itemText(i).strip().lower() == text:
                return str(combo.itemData(i) or "").strip()
        return ""

    def _read_evo_param(self):
        """Return the current evo_param value for saving to the tree/data."""
        # Use the method constant directly so we don't depend on widget enabled-state
        # (which can lag behind signal handlers in test environments).
        method_const = self.ui.evo_method.currentData()
        if method_const in self._EVO_NO_PARAM_METHODS:
            return 0
        if not self.ui.evo_param.isEditable():
            # Item dropdown → return the stored item constant
            return self.ui.evo_param.currentData() or ""
        return self.ui.evo_param.currentText()

    def add_evolution(self):
        """Insert a new evolution row above the placeholder entry."""
        target = self._selected_evo_target()
        if not target or not self.ui.evo_method.currentData():
            QMessageBox.information(
                self, "Add Evolution",
                "Pick how it evolves first." if target
                else "Pick the Pokémon it evolves into from the list first.")
            return
        param = self._read_evo_param()
        me = getattr(self, "_evo_species_shown", "") or ""
        before = self._egg_tree_rows()
        if not self._egg_review_evolutions(
                before, before + [{"targetSpecies": target,
                                   "method": self.ui.evo_method.currentData(),
                                   "param": param}],
                f"You added an evolution: {self._egg_name(me)} → "
                f"{self._egg_name(target)}. A new evolution can join two "
                "families into one, or change which Pokémon a family starts "
                "with."):
            return
        new_item = QTreeWidgetItem(
            [
                self._evo_species_label(target),
                self.ui.evo_method.currentText(),
                str(param),
            ]
        )
        if hasattr(new_item, "setData"):
            new_item.setData(
                1, Qt.ItemDataRole.UserRole, self.ui.evo_method.currentData()
            )
            # The target CONSTANT, not the name shown — see the note in
            # update_data where rows are built from stored data.
            new_item.setData(0, Qt.ItemDataRole.UserRole, target)
        count = self.ui.evolutions.topLevelItemCount()
        if count:
            self.ui.evolutions.insertTopLevelItem(count - 1, new_item)
        else:
            self.ui.evolutions.addTopLevelItem(new_item)
        # Added, so the next one starts blank.
        getattr(self, "_evo_drafts", {}).pop(
            getattr(self, "_evo_species_shown", None), None)
        self.ui.evolutions.setCurrentItem(new_item)
        self._on_species_field_edited()

    def delete_evolution(self):
        """Remove the selected evolution from the tree."""
        items = [it for it in self.ui.evolutions.selectedItems()
                 if it.text(0) != "Add New Evolution..."]
        if items:
            me = getattr(self, "_evo_species_shown", "") or ""
            gone = [self._egg_row_target(it) for it in items]
            before = self._egg_tree_rows()
            after = [r for r, it in zip(before, self._egg_tree_items())
                     if it not in items]
            if not self._egg_review_evolutions(
                    before, after,
                    "You removed the evolution "
                    + ", ".join(f"{self._egg_name(me)} → {self._egg_name(t)}"
                                for t in gone)
                    + ". Removing an evolution can split a family in two, "
                    "so some Pokémon may no longer be in the family their "
                    "eggs hatch from."):
                return
        for item in items:
            index = self.ui.evolutions.indexOfTopLevelItem(item)
            if index != -1:
                self.ui.evolutions.takeTopLevelItem(index)
        self.update_evolutions()
        self._on_species_field_edited()

    def refresh_current_species(self, *_):
        """Reload the data for the currently selected species/form."""
        try:
            items = self.ui.tree_pokemon.selectedItems()
        except AttributeError:
            items = []

        if items:
            item = items[0]
            species = item.text(1)
            form = None
            if self.source_data and species not in self.source_data.get_pokemon_data():
                form = species
                species = item.text(2)
            self.update_data(species, form)
        elif self.previous_selected_species is not None:
            self.update_data(
                self.previous_selected_species, self.previous_selected_form
            )

    def update_main_tabs(self):
        """
        Updates source data based on the previous main tab.
        """
        try:
            if self.previous_main_tab == 0:  # Pokedex
                self._flush_pokedex_panel()
            elif self.previous_main_tab == 1:  # Pokemon
                if self._is_learnset_tab(self.previous_pokemon_tab):
                    self.save_species_learnset_table()
                # Skip if update_save already captured species data before
                # processEvents could clobber the widgets.
                if getattr(self, "_species_already_captured", False):
                    pass
                elif self.previous_selected_species is not None:
                    self.save_species_data(
                        self.previous_selected_species,
                        form=self.previous_selected_form,
                    )
            elif getattr(self, "moves_main_tab_index", -1) == self.previous_main_tab:
                self.save_moves_defs_table()
            elif self.previous_main_tab == 2:  # Items
                # Not inside the blanket `except AttributeError: pass` below:
                # switching away from the Items tab must not silently discard
                # pending edits. _flush_items_for_save records any failure.
                self._flush_items_for_save()
            elif self.previous_main_tab == 3:  # Starters
                self._flush_starter_widgets()
            elif self.previous_main_tab == 4:  # Trainers
                self._save_trainers_editor()
                self._save_trainer_classes()
                self._save_trainer_graphics()
            elif self.previous_main_tab == 5:  # UI
                pass
            elif self.previous_main_tab == 6:  # Config
                pass
        except AttributeError:
            pass

        # Ensure the current species data is reloaded so the Graphics tab repaints
        self.refresh_current_species()

        # Update the previous main tab
        self.previous_main_tab = self.ui.mainTabs.currentIndex()

    # ── Species info tab enhancements ────────────────────────────────────────

    def _setup_species_info_enhancements(self):
        """
        Restructure the species Info tab to show:
          • Front sprite + icon thumbnail on the right
          • Species constant label (SPECIES_*) below Dex #
          • Name field made read-only
          • Rename… button beside the name field
        All existing widget names (species_name, dex_num, …) remain intact so
        the rest of mainwindow.py needs no changes.
        """
        try:
            _counter_style = "color: #888888; font-size: 10px; font-family: 'Courier New';"

            def _make_lineedit_counter(line_edit, max_chars):
                """
                Return a QLabel counter wired to *line_edit*.
                Enforces setMaxLength and updates 'X/N' on every keystroke.
                Turns red when at the limit.
                """
                line_edit.setMaxLength(max_chars)
                lbl = QLabel("{0}/{1}".format(len(line_edit.text()), max_chars))
                lbl.setStyleSheet(_counter_style)
                lbl.setToolTip(
                    "Characters used / character limit.\n"
                    "The GBA engine cannot display more than {0} characters here.".format(max_chars)
                )
                def _update(_text=""):
                    used = len(line_edit.text())
                    lbl.setText("{0}/{1}".format(used, max_chars))
                    lbl.setStyleSheet(
                        _counter_style + " color: #cc3333;" if used >= max_chars
                        else _counter_style
                    )
                line_edit.textChanged.connect(_update)
                return lbl

            # ── 1. Make species_name read-only (rename via dedicated button) ───
            #       POKEMON_NAME_LENGTH = 10  (include/constants/global.h)
            self.ui.species_name.setReadOnly(True)

            # ── 2. Wrap species_name + counter + rename button in an HBox ──────
            name_container = QWidget(self.ui.tab_pokemon_info)
            name_hbox = QHBoxLayout(name_container)
            name_hbox.setContentsMargins(0, 0, 0, 0)
            name_hbox.setSpacing(6)
            name_hbox.addWidget(self.ui.species_name)

            # Counter sits between the field and the Rename button
            self._species_name_counter = _make_lineedit_counter(self.ui.species_name, 10)
            name_hbox.addWidget(self._species_name_counter)

            self._species_rename_btn = QPushButton("Rename...")
            self._species_rename_btn.setFixedWidth(70)
            self._species_rename_btn.setToolTip(
                "Rename this species constant and display name across the whole project.\n"
                "Changes are staged in memory and written to disk on File -> Save."
            )
            self._species_rename_btn.clicked.connect(
                lambda: self.rename_entity(
                    species=getattr(self, "previous_selected_species", None)
                )
            )
            name_hbox.addWidget(self._species_rename_btn)

            # Replace the FieldRole widget at row 0 with our container
            self.ui.formLayout.setWidget(
                0, QFormLayout.ItemRole.FieldRole, name_container
            )

            # ── 3. Insert a "Constant" row after dex_num (row 1) ──────────────
            self._species_const_lbl = QLabel("—")
            self._species_const_lbl.setStyleSheet(
                "color: #888888; font-family: 'Courier New'; font-size: 10px;"
            )
            const_row_lbl = QLabel("Constant")
            self.ui.formLayout.insertRow(2, const_row_lbl, self._species_const_lbl)

            # ── 3b. Enforce category limit + add inline counter ────────────────
            #        PokedexEntry.categoryName is u8[12] (null-terminated) = 11 usable chars
            #        The generated UI incorrectly had setMaxLength(12); fix it here.
            self._species_cat_counter = _make_lineedit_counter(self.ui.species_category, 11)
            self.ui.species_category.textChanged.connect(lambda *_: self.setWindowModified(True))
            # Wrap category field + counter in an HBox so the counter sits inline
            cat_container = QWidget(self.ui.tab_pokemon_info)
            cat_hbox = QHBoxLayout(cat_container)
            cat_hbox.setContentsMargins(0, 0, 0, 0)
            cat_hbox.setSpacing(6)
            cat_hbox.addWidget(self.ui.species_category)
            cat_hbox.addWidget(self._species_cat_counter)
            # species_category is at form row 2 in the original UI; after inserting the
            # Constant row above it shifts to row 3.
            self.ui.formLayout.setWidget(
                3, QFormLayout.ItemRole.FieldRole, cat_container
            )

            # ── 4. Add sprite panel at column 2 of tab_pokemon_info_grid ──────
            sprite_panel = QWidget(self.ui.tab_pokemon_info)
            sprite_panel.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            sprite_panel.setFixedWidth(80)
            sp_vbox = QVBoxLayout(sprite_panel)
            sp_vbox.setContentsMargins(4, 4, 4, 4)
            sp_vbox.setSpacing(8)
            sp_vbox.setAlignment(
                Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter
            )

            # Front sprite — native 64×64, transparent (alpha composited over tab bg)
            self._info_front_lbl = QLabel()
            self._info_front_lbl.setFixedSize(64, 64)
            self._info_front_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._info_front_lbl.setStyleSheet(
                "background: transparent; border: none;"
            )
            sp_vbox.addWidget(self._info_front_lbl)

            # Icon sprite — 64×64 display, animated (same as Graphics tab)
            self._info_icon_lbl = QLabel()
            self._info_icon_lbl.setFixedSize(64, 64)
            self._info_icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._info_icon_lbl.setStyleSheet(
                "background: transparent; border: none;"
            )
            sp_vbox.addWidget(
                self._info_icon_lbl, 0, Qt.AlignmentFlag.AlignHCenter
            )

            # Play Cry button — sits directly under the sprites on the Info tab
            self.play_cry_button = QPushButton("\u25B6 Play Cry")
            self.play_cry_button.setToolTip(
                "Play this species' saved cry the way the game plays it."
            )
            self.play_cry_button.setFixedWidth(80)
            self.play_cry_button.clicked.connect(self._on_play_current_cry)
            sp_vbox.addWidget(
                self.play_cry_button, 0, Qt.AlignmentFlag.AlignHCenter
            )
            sp_vbox.addStretch(1)

            self.ui.tab_pokemon_info_grid.addWidget(sprite_panel, 0, 2, 1, 1)

            # Let the form column (0) stretch to fill width; flags (1) and
            # sprites (2) stay at their natural size.
            self.ui.tab_pokemon_info_grid.setColumnStretch(0, 1)
            self.ui.tab_pokemon_info_grid.setColumnStretch(1, 0)
            self.ui.tab_pokemon_info_grid.setColumnStretch(2, 0)

            # ── 5. Animated icon: replace iconPic button with an animated QLabel ──
            self._icon_anim_lbl = QLabel(self.ui.tab_pokemon_graphics)
            self._icon_anim_lbl.setFixedSize(64, 64)
            self._icon_anim_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._icon_anim_lbl.setStyleSheet(
                "background: transparent; border: none;"
            )
            self.ui.horizontalLayout_11.replaceWidget(
                self.ui.iconPic, self._icon_anim_lbl
            )
            self.ui.iconPic.hide()
            self._icon_anim_lbl.show()

            self._icon_anim_path  = None
            self._icon_anim_frame = 0
            self._icon_timer = QTimer(self)
            self._icon_timer.setInterval(400)   # ~2.5 fps
            self._icon_timer.timeout.connect(self._tick_icon_animation)

            # ── 6. Species tree: icon size + pre-warm cache dict ─────────────────
            self.ui.tree_pokemon.setIconSize(QSize(32, 32))
            self._species_icon_cache: dict[str, QIcon] = {}

            # ── 7. Description character counter below species_description ───────
            self._species_desc_counter = QLabel("")
            self._species_desc_counter.setStyleSheet(
                "color: #555555; font-size: 10px; font-family: 'Courier New';"
            )
            # Let the description box expand to fill available space
            try:
                self.ui.species_description.setMinimumSize(0, 90)
                self.ui.species_description.setMaximumSize(16777215, 16777215)
                self.ui.species_description.setSizePolicy(
                    QSizePolicy.Policy.Expanding,
                    QSizePolicy.Policy.Expanding,
                )
            except Exception:
                pass
            # Add counter as the last row of the form (no label column)
            self.ui.formLayout.addRow(self._species_desc_counter)
            # Wire up limit enforcement — default 42 cpl / 3 lines;
            # _configure_description_limits will call _apply_description_limits
            # with the real per-project value after load.
            self._species_desc_attachment = attach_dex_limit_ui(
                self.ui.species_description,
                self._species_desc_counter,
                max_chars_per_line=42,
                max_lines=3,
            )
            self.ui.species_description.textChanged.connect(lambda: self.setWindowModified(True))

        except Exception as exc:
            # Non-fatal — don't crash if UI structure differs
            import logging
            logging.warning("_setup_species_info_enhancements failed: %s", exc)

    # ── Animated icon helpers ─────────────────────────────────────────────────

    def _set_icon_animation(self, png_path: str | None,
                            species: str = ""):
        """Start or stop the icon sprite animation for a new species.

        *species* (SPECIES_*) is remembered so the tick can resolve the
        shared icon palette (0/1/2) through the SpritePaletteBus.
        """
        self._icon_timer.stop()
        self._icon_anim_path   = png_path
        self._icon_anim_species = species or ""
        self._icon_anim_frame  = 0
        if png_path and os.path.isfile(png_path):
            self._tick_icon_animation()   # show frame 0 immediately
            self._icon_timer.start()
        else:
            blank = QPixmap()
            if hasattr(self, "_icon_anim_lbl"):
                self._icon_anim_lbl.setPixmap(blank)
            if hasattr(self, "_info_icon_lbl"):
                self._info_icon_lbl.setPixmap(blank)

    def _tick_icon_animation(self):
        """Advance one frame of the icon sprite animation.

        Updates both the Graphics-tab label and the Info-tab label.
        The icon PNG is indexed and colored by one of three SHARED icon
        palettes (``gMonIconPaletteIndices[species]`` → 0/1/2); we
        reskin through the live palette so Icon Palette edits on the
        Graphics tab show up across both labels immediately.
        """
        path = getattr(self, "_icon_anim_path", None)
        if not path or not os.path.isfile(path):
            self._icon_timer.stop()
            return
        pm: QPixmap | None = None
        species = getattr(self, "_icon_anim_species", "")
        try:
            idx = 0
            gcache = self._graphics_cache()
            if gcache is not None and species:
                idx = max(0, min(2, gcache.get_icon_idx(species)))
            root = self.project_info.get("dir", "")
            pal = None
            if root:
                from core.sprite_palette_bus import get_bus as _spbus
                pal = _spbus().ensure_icon_palette(root, idx)
            from core.sprite_render import load_sprite_pixmap
            pm = load_sprite_pixmap(path, pal)
        except Exception:
            pm = None
        if pm is None or pm.isNull():
            pm = QPixmap(path)
        if pm.isNull() or pm.height() < 32:
            self._icon_timer.stop()
            return
        # Each frame is the top or bottom 32×32 of the 32×64 sprite sheet
        y = 0 if self._icon_anim_frame == 0 else 32
        frame = pm.copy(0, y, 32, 32).scaled(
            64, 64,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        if hasattr(self, "_icon_anim_lbl"):
            self._icon_anim_lbl.setPixmap(frame)
        if hasattr(self, "_info_icon_lbl"):
            self._info_icon_lbl.setPixmap(frame)
        self._icon_anim_frame ^= 1   # toggle 0 ↔ 1

    # ── Starter sprite helpers ───────────────────────────────────────────────

    def _setup_starter_sprites(self):
        """Add front-sprite previews and type labels to each starter GroupBox."""
        from PyQt6.QtWidgets import QLabel, QVBoxLayout, QHBoxLayout, QWidget, QFormLayout
        from PyQt6.QtGui import QPixmap
        from PyQt6.QtCore import Qt

        # If already set up, just refresh the sprites
        if hasattr(self, "_starter_sprite_labels") and self._starter_sprite_labels:
            for i in range(3):
                self._update_starter_sprite(i)
            return

        self._starter_sprite_labels = []
        self._starter_type_labels = []

        starter_groups = [
            (self.ui.groupBox_starter1, self.ui.groupBox_starter1_form,
             self.ui.starter1_species),
            (self.ui.groupBox_starter2, self.ui.groupBox_starter2_form,
             self.ui.starter2_species),
            (self.ui.groupBox_starter3, self.ui.groupBox_starter3_form,
             self.ui.starter3_species),
        ]

        for i, (group_box, form_layout, species_combo) in enumerate(starter_groups):
            # Create a container for sprite + types above the form
            sprite_container = QWidget()
            sprite_container.setStyleSheet("background: transparent;")
            sc_layout = QVBoxLayout(sprite_container)
            sc_layout.setContentsMargins(0, 4, 0, 4)
            sc_layout.setSpacing(4)
            sc_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

            # Front sprite label — 64×64 scaled up 2× for visibility
            sprite_lbl = QLabel()
            sprite_lbl.setFixedSize(128, 128)
            sprite_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sprite_lbl.setStyleSheet(
                "background: qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 #2a2a3a, stop:1 #1a1a2a); "
                "border: 1px solid #444; border-radius: 8px;"
            )
            sc_layout.addWidget(sprite_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
            self._starter_sprite_labels.append(sprite_lbl)

            # Type label row
            type_lbl = QLabel()
            type_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            type_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #ccc;")
            sc_layout.addWidget(type_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
            self._starter_type_labels.append(type_lbl)

            # Insert the sprite container at the top of the form layout
            form_layout.insertRow(0, sprite_container)

            # Connect species change to update sprite.
            species_combo.currentIndexChanged.connect(
                lambda *_a, idx=i: self._update_starter_sprite(idx)
            )

            # Initial update
            self._update_starter_sprite(i)

        # After all three sprite containers are built, add Shiny Chance and
        # Ball fields to each groupbox form layout.
        self._setup_starter_extra_fields()

    def _setup_starter_extra_fields(self):
        """Add Shiny Chance (QDoubleSpinBox) and Ball (QComboBox) rows to
        each starter groupbox. Called once from _setup_starter_sprites; on
        re-entry (project reload) the widgets already exist so we just
        restore saved values."""
        from PyQt6.QtWidgets import QDoubleSpinBox, QComboBox, QLabel
        from PyQt6.QtCore import Qt

        _gb_names   = ["groupBox_starter1", "groupBox_starter2", "groupBox_starter3"]
        _form_names = ["groupBox_starter1_form", "groupBox_starter2_form", "groupBox_starter3_form"]

        # Build ball list from the project's item data, filtered to throw-able
        # ball items only.  Falls back to a hardcoded list if no item data yet.
        _KNOWN_BALLS = [
            ("ITEM_POKE_BALL",    "Poké Ball"),
            ("ITEM_GREAT_BALL",   "Great Ball"),
            ("ITEM_ULTRA_BALL",   "Ultra Ball"),
            ("ITEM_MASTER_BALL",  "Master Ball"),
            ("ITEM_SAFARI_BALL",  "Safari Ball"),
            ("ITEM_NET_BALL",     "Net Ball"),
            ("ITEM_DIVE_BALL",    "Dive Ball"),
            ("ITEM_NEST_BALL",    "Nest Ball"),
            ("ITEM_REPEAT_BALL",  "Repeat Ball"),
            ("ITEM_TIMER_BALL",   "Timer Ball"),
            ("ITEM_LUXURY_BALL",  "Luxury Ball"),
            ("ITEM_PREMIER_BALL", "Premier Ball"),
        ]
        # Try to get display names from the project's items data.
        ball_entries = []  # list of (const, display_name)
        try:
            items_data = self.source_data.get_pokemon_items() if self.source_data else {}
            for const, fallback_name in _KNOWN_BALLS:
                name = None
                if const in items_data:
                    name = (self.source_data.get_item_data(const, "display_name")
                            or self.source_data.get_item_data(const, "name"))
                ball_entries.append((const, name or fallback_name))
        except Exception:
            ball_entries = list(_KNOWN_BALLS)

        starters = self.source_data.get_pokemon_starters() if self.source_data else []

        # If widgets already exist from a previous load, just restore values.
        if hasattr(self, "_starter_shiny_spins") and self._starter_shiny_spins:
            with self._loading_guard():
                for i, spin in enumerate(self._starter_shiny_spins):
                    val = starters[i].get("shiny_chance", 0.0) if i < len(starters) else 0.0
                    spin.setValue(val)
                for i, combo in enumerate(self._starter_ball_combos):
                    saved = starters[i].get("ball_item") if i < len(starters) else None
                    _select_or_add(combo, saved)
            return

        self._starter_shiny_spins  = []
        self._starter_ball_combos  = []

        for i, (gb_name, form_name) in enumerate(zip(_gb_names, _form_names)):
            gb   = getattr(self.ui, gb_name, None)
            form = getattr(self.ui, form_name, None)
            if gb is None or form is None:
                continue

            # ── Shiny Chance row ─────────────────────────────────────────────
            shiny_spin = QDoubleSpinBox(gb)
            shiny_spin.setRange(0.0, 100.0)
            shiny_spin.setDecimals(2)
            shiny_spin.setSingleStep(1.0)
            shiny_spin.setSuffix(" %")
            # Special-value text replaces the entire display at minimum, so
            # don't include a number — it previously read "0.00 % (Game Default)"
            # which looked like the game's natural rate was 0%.
            shiny_spin.setSpecialValueText("Off  (use natural rate)")
            shiny_spin.setToolTip(
                "Force this starter to have a set chance of being shiny.\n"
                "Off = the game's normal shiny rate applies (very rare).\n"
                "Any value above 0 overrides that rate for this starter only.\n"
                "100 % = always shiny.\n\n"
                "The shiny check still uses the player's own Trainer / Secret ID,\n"
                "so the personality is legitimate — not a cheater flag."
            )
            saved_shiny = starters[i].get("shiny_chance", 0.0) if i < len(starters) else 0.0
            with self._loading_guard():
                shiny_spin.setValue(saved_shiny)
            shiny_spin.valueChanged.connect(
                lambda *_, idx=i: self._on_starter_edited(idx))
            shiny_label = QLabel(
                "<small><i>Overrides the natural shiny rate for this starter only.</i></small>",
                gb,
            )
            shiny_label.setWordWrap(True)
            form.addRow("Forced Shiny", shiny_spin)
            form.addRow(shiny_label)
            self._starter_shiny_spins.append(shiny_spin)

            # ── Ball row ─────────────────────────────────────────────────────
            ball_combo = QComboBox(gb)
            ball_combo.addItem("— Game Default —", None)
            for const, name in ball_entries:
                ball_combo.addItem(name, const)
            ball_combo.setToolTip(
                "Which Poké Ball this starter is registered as caught in.\n"
                "Shown on the summary screen and party screen.\n"
                "Game Default leaves the field unset."
            )
            saved_ball = starters[i].get("ball_item") if i < len(starters) else None
            with self._loading_guard():
                _select_or_add(ball_combo, saved_ball)
            ball_combo.currentIndexChanged.connect(
                lambda *_, idx=i: self._on_starter_edited(idx))
            ball_label = QLabel(
                "<small><i>Ball shown on the party/summary screen for this starter.</i></small>",
                gb,
            )
            ball_label.setWordWrap(True)
            form.addRow("Starter Ball", ball_combo)
            form.addRow(ball_label)
            self._starter_ball_combos.append(ball_combo)

    def _update_starter_sprite(self, starter_idx: int):
        """Refresh the sprite and type labels for the given starter index."""
        from PyQt6.QtGui import QPixmap
        from PyQt6.QtCore import Qt

        combos = [
            self.ui.starter1_species,
            self.ui.starter2_species,
            self.ui.starter3_species,
        ]
        if starter_idx >= len(combos):
            return

        species_combo = combos[starter_idx]
        species = species_combo.currentData()
        if not species:
            return

        # Update sprite — re-index through the live palette so unsaved
        # Graphics-tab edits show up on the starter card immediately.
        try:
            sprite_lbl = self._starter_sprite_labels[starter_idx]
            front_pic = self.source_data.get_species_image_path(
                species, "frontPic"
            )
            if front_pic:
                from core.sprite_palette_bus import get_bus as _spbus
                from core.sprite_render import load_sprite_pixmap
                root = self.project_info.get("dir", "")
                pal = None
                if root:
                    pal = _spbus().ensure_pokemon_palette(
                        root, species, "normal",
                        sprite_png_path=front_pic,
                    )
                pm = load_sprite_pixmap(front_pic, pal)
                if pm is not None and not pm.isNull():
                    # Scale to 128×128 with smooth transform for crisp pixel art
                    scaled = pm.scaled(
                        128, 128,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.FastTransformation
                    )
                    sprite_lbl.setPixmap(scaled)
                else:
                    sprite_lbl.setPixmap(QPixmap())
            else:
                sprite_lbl.setPixmap(QPixmap())
        except Exception:
            pass
        # Remember this slot so the bus subscriber can refresh in place
        # when the Graphics tab edits this starter's palette.
        try:
            if not hasattr(self, "_starter_sprite_species"):
                self._starter_sprite_species = [""] * 3
            if 0 <= starter_idx < len(self._starter_sprite_species):
                self._starter_sprite_species[starter_idx] = species or ""
        except Exception:
            pass

        # Update type labels
        try:
            type_lbl = self._starter_type_labels[starter_idx]
            types = self.source_data.get_species_info(species, "types")
            if isinstance(types, list) and types:
                type_colors = {
                    "TYPE_NORMAL": "#A8A878", "TYPE_FIRE": "#F08030",
                    "TYPE_WATER": "#6890F0", "TYPE_ELECTRIC": "#F8D030",
                    "TYPE_GRASS": "#78C850", "TYPE_ICE": "#98D8D8",
                    "TYPE_FIGHTING": "#C03028", "TYPE_POISON": "#A040A0",
                    "TYPE_GROUND": "#E0C068", "TYPE_FLYING": "#A890F0",
                    "TYPE_PSYCHIC": "#F85888", "TYPE_BUG": "#A8B820",
                    "TYPE_ROCK": "#B8A038", "TYPE_GHOST": "#705898",
                    "TYPE_DRAGON": "#7038F8", "TYPE_DARK": "#705848",
                    "TYPE_STEEL": "#B8B8D0", "TYPE_FAIRY": "#EE99AC",
                }
                parts = []
                for t in types:
                    name = t.replace("TYPE_", "").capitalize() if isinstance(t, str) else str(t)
                    color = type_colors.get(t, "#aaa")
                    parts.append(
                        f'<span style="background:{color}; color:#fff; '
                        f'padding:1px 6px; border-radius:3px;">{name}</span>'
                    )
                type_lbl.setText("  ".join(parts))
                type_lbl.setTextFormat(Qt.TextFormat.RichText)
            else:
                type_lbl.setText("")
        except Exception:
            pass

    # ── Species tree icon helpers ─────────────────────────────────────────────

    def _graphics_cache(self):
        """Return a lazily-loaded :class:`GraphicsDataCache` for this project.

        Used by viewer code (species tree, animated icon, Info tab) to
        look up ``gMonIconPaletteIndices[species]`` without reaching
        across into the Graphics tab's private state. Returns ``None``
        if no project is open.
        """
        try:
            if getattr(self, "_graphics_cache_obj", None) is None:
                root = self.project_info.get("dir", "")
                if not root:
                    return None
                from ui.graphics_data import GraphicsDataCache
                cache = GraphicsDataCache(root)
                cache.load()
                self._graphics_cache_obj = cache
            return self._graphics_cache_obj
        except Exception:
            return None

    def _species_list_icon(self, species: str, form: str | None = None) -> QIcon:
        """Return a QIcon showing frame 0 of the species icon sprite.

        The icon PNG is indexed and rides on ONE of three shared icon
        palettes (``gMonIconPaletteIndices[species]`` → 0/1/2).  We
        re-index through the live palette from the SpritePaletteBus so
        mid-edit changes on the Graphics tab show up across the whole
        species tree without reloading the project.

        Cache is invalidated by ``_on_sprite_palette_changed`` when an
        icon palette (or pokemon palette for the form in use) moves.
        """
        cache_key = f"{species}:{form or ''}"
        cache = getattr(self, "_species_icon_cache", {})
        if cache_key in cache:
            return cache[cache_key]
        icon = QIcon()
        try:
            if self.source_data:
                path = self.source_data.get_species_image_path(
                    species, "iconSprite", form=form
                )
                if path and os.path.isfile(path):
                    pm: QPixmap | None = None
                    # Resolve the shared icon palette via the bus so
                    # unsaved edits show up live.
                    try:
                        from core.sprite_palette_bus import get_bus as _spbus
                        from core.sprite_render import load_sprite_pixmap
                        idx = 0
                        gcache = self._graphics_cache()
                        if gcache is not None:
                            idx = max(0, min(2, gcache.get_icon_idx(species)))
                        root = self.project_info.get("dir", "")
                        pal = None
                        if root:
                            pal = _spbus().ensure_icon_palette(root, idx)
                        pm = load_sprite_pixmap(path, pal)
                    except Exception:
                        pm = None
                    if pm is None or pm.isNull():
                        # Final fallback — flat load keeps the UI from
                        # going blank if the palette pipeline fails.
                        pm = QPixmap(path)
                    if pm is not None and not pm.isNull() and pm.height() >= 32:
                        icon = QIcon(pm.copy(0, 0, 32, 32))
        except Exception:
            pass
        cache[cache_key] = icon
        if hasattr(self, "_species_icon_cache"):
            self._species_icon_cache[cache_key] = icon
        return icon

    def _open_species_gfx_folder(self):
        """Open the graphics folder for the currently selected species."""
        from ui.open_folder_util import open_folder
        if self._current_species_gfx_folder:
            open_folder(self._current_species_gfx_folder)

    def _update_species_info_sprites(self, front_pic: str | None, icon_pic: str | None,
                                     species: str = ""):
        """
        Update the sprite labels on the Info tab.
        Called from update_data() after graphics paths are resolved.

        The front pic is rendered through the live Pokemon palette so
        unsaved Graphics-tab edits show up immediately (pokefirered
        sprites are indexed PNGs with a separate .pal file).
        """
        try:
            if hasattr(self, "_species_const_lbl"):
                self._species_const_lbl.setText(species or "—")

            if hasattr(self, "_info_front_lbl"):
                if front_pic:
                    # Re-index through the live palette so mid-edit
                    # palette changes propagate to the Info tab header.
                    pal = None
                    if species:
                        try:
                            from core.sprite_palette_bus import get_bus
                            root = self.project_info.get("dir", "")
                            if root:
                                pal = get_bus().ensure_pokemon_palette(
                                    root, species, "normal",
                                    sprite_png_path=front_pic,
                                )
                        except Exception:
                            pal = None
                    from core.sprite_render import load_sprite_pixmap, mon_sheet_frame
                    pm = load_sprite_pixmap(front_pic, pal)
                    if pm is not None:
                        pm = mon_sheet_frame(pm, getattr(self, "_current_form_frame", 0))
                    self._show_front_sprite(pm)
                    # Remember what we're displaying so a palette edit on
                    # another tab can refresh it without a full reload.
                    self._info_front_species = species or ""
                    self._info_front_path = front_pic or ""
                else:
                    self._show_front_sprite(None)
                    self._info_front_species = ""
                    self._info_front_path = ""

            # _info_icon_lbl is driven by _tick_icon_animation via the shared
            # timer — no static pixmap assignment needed here
        except Exception:
            pass

    def _show_front_sprite(self, pm: QPixmap | None) -> None:
        """The selected species' front sprite, on the Info and Cry tabs."""
        self._info_front_lbl.setPixmap(pm or QPixmap())
        if getattr(self, "cry_tab", None) is not None:
            self.cry_tab.show_sprite(pm)

    def _on_sprite_palette_changed(self, category: str, key: str) -> None:
        """React to a live palette edit broadcast by the SpritePaletteBus.

        Currently wired sinks:

        * Info and Cry tab front pic — reskin on ``"pokemon"`` edits to the
          currently-displayed species (normal variant only; the Info
          tab does not show shiny).
        * Starter sprites (up to three) — reskin the matching slot
          whenever its species' normal palette moves.
        * Icon palettes (shared 0/1/2) — species-tree rows are rebuilt
          on the next selection change; no per-row re-render here as
          the tree is bulk-refreshed elsewhere.
        """
        try:
            # Shared icon palettes (0/1/2) — one edit can affect many
            # species-tree rows.  Drop the icon cache and force the
            # tree to repaint; each row's icon will be regenerated
            # lazily through the bus on next paint.
            if category == "icon_palette":
                if hasattr(self, "_species_icon_cache"):
                    self._species_icon_cache.clear()
                try:
                    tree = getattr(self.ui, "tree_pokemon", None)
                    if tree is not None:
                        tree.viewport().update()
                except Exception:
                    pass
                # Animated icon preview on the Info tab also depends on
                # the shared palette — refresh its current frame.
                try:
                    self._tick_icon_animation()
                except Exception:
                    pass
                return

            if category != "pokemon":
                return

            from core.sprite_render import load_sprite_pixmap, mon_sheet_frame
            from core.sprite_palette_bus import get_bus

            # Info tab front pic ------------------------------------------
            want = f"{getattr(self, '_info_front_species', '')}:normal"
            if key == want and want != ":normal":
                path = getattr(self, "_info_front_path", "")
                if path:
                    pal = get_bus().get_pokemon_palette(
                        self._info_front_species, "normal",
                    )
                    if pal and hasattr(self, "_info_front_lbl"):
                        pm = load_sprite_pixmap(path, pal)
                        if pm is not None:
                            self._show_front_sprite(
                                mon_sheet_frame(pm, getattr(self, "_current_form_frame", 0)))

            # Starter sprites ---------------------------------------------
            species_list = getattr(self, "_starter_sprite_species", [])
            for idx, sp in enumerate(species_list):
                if not sp:
                    continue
                if key != f"{sp}:normal":
                    continue
                try:
                    self._update_starter_sprite(idx)
                except Exception:
                    pass

            # Species-tree row icon (uses the icon sprite, not the
            # front pic — icon sprite is colored by the SHARED icon
            # palette, not the per-species normal palette).  Nothing to
            # invalidate here; pokemon-normal edits don't touch icons.
        except Exception:
            pass

    # ── Pokédex tab setup ─────────────────────────────────────────────────────

    def _setup_pokedex_tab(self):
        """Replace two-column dex lists with a QTabWidget; add detail panel."""
        try:
            # ── Hide original column headers (no longer needed) ───────────────
            self.ui.label_2.hide()   # "National Dex"
            self.ui.label_3.hide()   # "Regional Dex"

            # ── Remove reset button from its grid slot (goes into Regional tab) ─
            self.ui.tab_pokedex_grid.removeWidget(self.reset_pokedex_button)

            # ── Styled tab widget ────────────────────────────────────────────────
            _TAB_SS = """
QTabWidget::pane {
    border: 1px solid #2e2e2e;
    background: #1a1a1a;
    border-radius: 0px;
}
QTabBar::tab {
    background: #222222;
    color: #777777;
    padding: 6px 18px;
    border: 1px solid #2e2e2e;
    border-bottom: none;
    margin-right: 2px;
    font-size: 11px;
}
QTabBar::tab:selected {
    background: #1a1a1a;
    color: #dddddd;
    border-bottom: 1px solid #1a1a1a;
}
QTabBar::tab:hover:!selected {
    background: #282828;
    color: #aaaaaa;
}
"""
            list_tabs = QTabWidget()
            list_tabs.setStyleSheet(_TAB_SS)
            list_tabs.setDocumentMode(True)

            # Icon sizes
            self.ui.list_pokedex_national.setIconSize(QSize(32, 32))
            self.ui.list_pokedex_regional.setIconSize(QSize(32, 32))

            # ── National Dex tab ─────────────────────────────────────────────────
            nat_page = QWidget()
            nat_page.setStyleSheet("background: transparent;")
            nat_vbox = QVBoxLayout(nat_page)
            nat_vbox.setContentsMargins(4, 4, 4, 4)
            nat_vbox.setSpacing(4)
            # Reparent the search box out of its old grid container (which now
            # sits hidden behind the splitter) into the tab, above the list.
            nat_vbox.addWidget(self.ui.pokedex_national_search)
            nat_vbox.addWidget(self.ui.list_pokedex_national)
            list_tabs.addTab(nat_page, "National Dex")
            # The old national container is now empty (both its children moved
            # into the tab pages). Pull it out of the grid so it stops painting
            # behind the splitter.
            self.ui.tab_pokedex_grid.removeWidget(self.ui.pokedex_nat_container)
            self.ui.pokedex_nat_container.hide()

            # ── Regional Dex tab ─────────────────────────────────────────────────
            reg_page = QWidget()
            reg_page.setStyleSheet("background: transparent;")
            reg_vbox = QVBoxLayout(reg_page)
            reg_vbox.setContentsMargins(4, 4, 4, 4)
            reg_vbox.setSpacing(4)
            # Reparent the regional search box out of the old grid layout into
            # the tab, above the list (it was left orphaned behind the splitter).
            reg_vbox.addWidget(self.ui.pokedex_regional_search)
            reg_vbox.addWidget(self.ui.list_pokedex_regional)
            # ── Regional Dex: the engine's real Hoenn ordering ───────────────
            # An earlier note here said membership was worked out from the
            # National Dex and KANTO_DEX_COUNT. That was wrong, and the list it
            # described was the first 151 entries of the NATIONAL dex wearing a
            # regional label. The engine keeps a real HOENN_DEX_* ordering whose
            # first HOENN_DEX_COUNT entries are the dex; see core/hoenn_dex.py.
            #
            # The list now shows that whole ordering in two sections with the
            # membership boundary drawn between them, and editing is real.
            reg_note = QLabel(
                "Drag a Pokemon <b>across the dividing line</b> to add it to or "
                "remove it from the Regional Pokedex.<br>"
                "Drag it <b>within a section</b> to change the order it appears "
                "in.<br>"
                "Pokemon below the line keep their place in the game's ordering "
                "— removing one from the Pokedex never deletes it."
            )
            reg_note.setWordWrap(True)
            reg_note.setTextFormat(Qt.TextFormat.RichText)
            reg_note.setStyleSheet(
                "QLabel { color: #aaaaaa; font-size: 10px; padding: 4px; "
                "border: 1px solid #3a3a3a; border-radius: 3px; "
                "background: #242424; }"
            )
            reg_vbox.addWidget(reg_note)
            self._regional_note = reg_note
            reg_vbox.addWidget(self.reset_pokedex_button)
            list_tabs.addTab(reg_page, "Regional Dex")

            self._dex_list_tabs = list_tabs

            # ── Detail panel ─────────────────────────────────────────────────────
            dex_scroll = QScrollArea()
            dex_scroll.setWidgetResizable(True)
            dex_scroll.setFrameShape(QFrame.Shape.NoFrame)
            dex_scroll.setStyleSheet(
                "QScrollArea { background: #1a1a1a; border: none; }"
                "QScrollBar:vertical { background: #1a1a1a; width: 8px; border: none; }"
                "QScrollBar::handle:vertical { background: #444; border-radius: 4px; min-height: 20px; }"
                "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            )

            self._pokedex_panel = PokedexDetailPanel()
            self._pokedex_panel.setStyleSheet(
                "PokedexDetailPanel { background-color: #1a1a1a; }"
            )
            self._pokedex_panel.changed.connect(self._on_pokedex_panel_edited)
            self._pokedex_panel.play_cry_requested.connect(
                self._on_play_current_pokedex_cry
            )
            dex_scroll.setWidget(self._pokedex_panel)

            # ── Splitter: list tabs | detail panel ───────────────────────────────
            from PyQt6.QtWidgets import QSplitter
            dex_splitter = QSplitter(Qt.Orientation.Horizontal)
            dex_splitter.setObjectName("dex_splitter")
            list_tabs.setMinimumWidth(180)
            dex_splitter.addWidget(list_tabs)
            dex_splitter.addWidget(dex_scroll)
            dex_splitter.setStretchFactor(0, 0)
            dex_splitter.setStretchFactor(1, 1)
            self.ui.tab_pokedex_grid.addWidget(dex_splitter, 0, 0, 3, 3)

            # Regional dex Add / Remove, and drag across the boundary. All
            # three drive the same ordering-plus-boundary model.
            for _name, _slot in (("pushButton_4", self._regional_dex_add),
                                 ("pushButton_5", self._regional_dex_remove)):
                _btn = getattr(self.ui, _name, None)
                if _btn is not None:
                    try:
                        _btn.clicked.disconnect()
                    except (TypeError, RuntimeError):
                        pass
                    _btn.clicked.connect(_slot)
            # NOT the model's `rowsMoved`: a dropped row never emits it, so a
            # handler wired there never runs and the list silently drifts away
            # from the data. The promoted list refuses the drop and reports
            # where the rows were headed instead. See
            # ui/custom_widgets/reorderable_list.py.
            try:
                self.ui.list_pokedex_regional.rows_move_requested.connect(
                    self._on_regional_rows_moved)
            except Exception:
                logging.exception("Could not wire regional dex drag handling")

            # Track which dex constant is currently in the panel
            self._current_dex_const: str | None = None

        except Exception as exc:
            # No local "import logging" here: it would shadow the
            # module-level import for the WHOLE function, so the inner
            # "logging.exception(...)" handlers above would raise
            # UnboundLocalError instead of logging (the same bug class
            # that killed every launch on 2026-11-22).
            logging.warning("_setup_pokedex_tab failed: %s", exc)

    # ── Regional (Hoenn) Pokedex ─────────────────────────────────────────────
    #
    # The list shows the engine's COMPLETE Hoenn ordering in two sections, with
    # a boundary row between them:
    #
    #     Included — N Pokemon          order[:regional_count]
    #     ---- boundary ----
    #     Not included — M Pokemon      order[regional_count:]
    #
    # There is one model behind both sections -- the ordered list and the
    # boundary -- never two lists that can disagree. Moving a row across the
    # boundary changes membership; moving it within a section changes only
    # order. Nothing is ever deleted from the ordering: removing a Pokemon from
    # the dex moves it below the line, where its Hoenn identity survives.
    #
    # See core/hoenn_dex.py for why this is the engine's real shape and why
    # src/pokemon.c is not rewritten for these edits.

    HOENN_CONST_ROLE = Qt.ItemDataRole.UserRole + 1
    ROW_KIND_ROLE = Qt.ItemDataRole.UserRole + 2
    ROW_ENTRY = "entry"
    ROW_HEADER = "header"
    ROW_BOUNDARY = "boundary"

    def _hoenn_model(self) -> tuple[list, int] | None:
        """The authoritative ordering and boundary, or ``None`` if unavailable.

        ``None`` means the engine's Hoenn dex could not be read, so the
        regional dex must stay read-only rather than fall back to anything.
        """
        try:
            dex = self.source_data.data.get("pokedex")
            data = getattr(dex, "data", None) or {}
        except Exception:
            return None
        order = data.get("hoenn_order") or []
        count = data.get("regional_count")
        if not order or not isinstance(count, int):
            return None
        return order, count

    def _hoenn_dex_error(self) -> str | None:
        try:
            dex = self.source_data.data.get("pokedex")
            return (getattr(dex, "data", None) or {}).get("hoenn_dex_error")
        except Exception:
            return None

    def _regional_row_label(self, entry: dict, number: int) -> tuple[str, str]:
        """``(display text, species constant or "")`` for one ordering entry."""
        nat_const = entry.get("dex_constant") or ""
        species = ""
        name = None
        if nat_const:
            try:
                species = self.source_data.get_species_by_dex_constant(
                    nat_const) or ""
            except Exception:
                species = ""
        if species:
            try:
                name = self.source_data.get_species_data(species, "name")
            except Exception:
                name = None
        if not name:
            name = species or entry.get("hoenn_constant") or nat_const
        return f"#{number:03d}  {name}", species

    def _make_regional_header(self, text: str,
                              kind: str | None = None) -> QListWidgetItem:
        """A section divider: visible, but never a Pokemon.

        The divider between the two sections is tagged ``ROW_BOUNDARY`` so
        reading the list back can tell which side of the line a row landed on.
        """
        item = QListWidgetItem(text)
        item.setData(self.ROW_KIND_ROLE, kind or self.ROW_HEADER)
        # Not selectable, not draggable, not a drop target. Dragging onto the
        # boundary is how membership changes, so the row itself must never
        # behave like an entry.
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setForeground(QColor("#9bbcff"))
        item.setBackground(QColor("#20262f"))
        return item

    def _populate_regional_dex_list(self) -> None:
        """Rebuild the regional list from the model, preserving the selection."""
        lst = getattr(self.ui, "list_pokedex_regional", None)
        if lst is None:
            return

        previous = None
        try:
            cur = lst.currentItem()
            if cur is not None:
                previous = cur.data(self.HOENN_CONST_ROLE)
        except Exception:
            previous = None

        lst.blockSignals(True)
        try:
            lst.clear()
            model = self._hoenn_model()
            if model is None:
                self._apply_regional_dex_editable(False)
                err = self._hoenn_dex_error()
                lst.addItem(self._make_regional_header(
                    "Regional Pokedex unavailable"))
                msg = QListWidgetItem(
                    err or "The game's regional Pokedex could not be read, so "
                    "it cannot be edited here. No game file has been changed."
                )
                msg.setFlags(Qt.ItemFlag.ItemIsEnabled)
                msg.setForeground(QColor("#d08a6a"))
                lst.addItem(msg)
                return

            order, count = model
            self._apply_regional_dex_editable(True)

            lst.addItem(self._make_regional_header(
                f"In the Regional Pokedex — {count}"))
            restore = None
            for i, entry in enumerate(order):
                if i == count:
                    lst.addItem(self._make_regional_header(
                        "Not in the Regional Pokedex — "
                        f"{len(order) - count}", self.ROW_BOUNDARY))
                text, species = self._regional_row_label(entry, i + 1)
                item = QListWidgetItem(text)
                # UserRole keeps the NATIONAL constant: other readers already
                # expect that there.
                item.setData(Qt.ItemDataRole.UserRole,
                             entry.get("dex_constant"))
                item.setData(self.HOENN_CONST_ROLE,
                             entry.get("hoenn_constant"))
                item.setData(self.ROW_KIND_ROLE, self.ROW_ENTRY)
                if i >= count:
                    item.setForeground(QColor("#8d8d8d"))
                if species:
                    try:
                        item.setIcon(self._species_list_icon(species))
                    except Exception:
                        pass
                lst.addItem(item)
                if previous and entry.get("hoenn_constant") == previous:
                    restore = item

            if count >= len(order):
                lst.addItem(self._make_regional_header(
                    "Not in the Regional Pokedex — 0",
                    self.ROW_BOUNDARY))
            if restore is not None:
                lst.setCurrentItem(restore)
        finally:
            lst.blockSignals(False)

    def _apply_regional_dex_editable(self, editable: bool) -> None:
        """Turn regional editing on or off to match whether a model exists."""
        lst = getattr(self.ui, "list_pokedex_regional", None)
        if lst is not None:
            try:
                from PyQt6.QtWidgets import QAbstractItemView
                if editable:
                    lst.setDragDropMode(
                        QAbstractItemView.DragDropMode.InternalMove)
                    lst.setDragEnabled(True)
                    lst.setAcceptDrops(True)
                    lst.setDropIndicatorShown(True)
                    lst.setToolTip(
                        "Drag a Pokemon across the dividing line to add it to "
                        "or remove it from the Regional Pokedex. Drag within a "
                        "section to change the order."
                    )
                else:
                    lst.setDragDropMode(
                        QAbstractItemView.DragDropMode.NoDragDrop)
                    lst.setDragEnabled(False)
                    lst.setAcceptDrops(False)
                    lst.setDropIndicatorShown(False)
                lst.setEditTriggers(
                    QAbstractItemView.EditTrigger.NoEditTriggers)
            except Exception:
                logging.exception("Could not set regional dex drag state")

        for name in ("pushButton_4", "pushButton_5"):
            btn = getattr(self.ui, name, None)
            if btn is not None:
                try:
                    btn.setEnabled(editable)
                except RuntimeError:
                    pass

    def _set_hoenn_model(self, order: list, count: int) -> None:
        """Store a new ordering and boundary, and mark the project modified."""
        try:
            self.source_data.data["pokedex"].data["hoenn_order"] = order
            self.source_data.data["pokedex"].data["regional_count"] = count
            # The flat regional list is a DERIVED view, kept in step so the
            # other readers of it do not go stale. It is never the thing that
            # gets serialized.
            self.source_data.data["pokedex"].data["regional_dex"] = [
                {"dex_constant": e.get("dex_constant"),
                 "hoenn_constant": e.get("hoenn_constant")}
                for e in order[:count]
            ]
        except Exception:
            logging.exception("Could not store the regional dex model")
            return
        if self._loading_depth <= 0:
            self.setWindowModified(True)
            try:
                self.sectionDirtyChanged.emit("pokedex", True)
            except Exception:
                pass

    def _read_regional_list(self) -> tuple[list, int] | None:
        """Read the widget back into an ordering and a boundary.

        Rows above the boundary divider are in the dex, rows below are not --
        so a drag across the line IS the membership change, with no separate
        bookkeeping that could disagree with what the user sees.
        """
        lst = getattr(self.ui, "list_pokedex_regional", None)
        model = self._hoenn_model()
        if lst is None or model is None:
            return None
        order, _old_count = model
        by_const = {e.get("hoenn_constant"): e for e in order}

        new_order: list = []
        count = None
        for row in range(lst.count()):
            item = lst.item(row)
            kind = item.data(self.ROW_KIND_ROLE)
            if kind == self.ROW_BOUNDARY:
                count = len(new_order)
                continue
            if kind != self.ROW_ENTRY:
                continue
            const = item.data(self.HOENN_CONST_ROLE)
            entry = by_const.get(const)
            if entry is None:
                # An unknown row would mean writing an entry the engine has no
                # identity for. Refuse the whole read rather than drop it.
                logging.warning(
                    "Regional dex row %r is not in the Hoenn ordering; "
                    "ignoring this reorder.", const)
                return None
            new_order.append(entry)

        if count is None:
            count = len(new_order)
        if len(new_order) != len(order):
            logging.warning(
                "Regional dex read back %d of %d entries; ignoring this "
                "reorder rather than dropping any.",
                len(new_order), len(order))
            return None
        return new_order, count

    def _on_regional_rows_moved(self, rows, dest: int) -> None:
        """A drag landed: work out the new ordering and boundary, then redraw.

        The move is done on the DATA and the list is repainted from it, so
        there is only ever one order. The widget is never asked to move its own
        rows -- `ui/custom_widgets/reorderable_list.py` measured what that does
        (it overwrites the landing row, duplicates one entry and loses
        another, and reports success).

        Where the rows land relative to the dividing row IS the membership
        change: drag above the line to add, below it to remove. No separate
        bookkeeping, so the two cannot disagree.
        """
        if self._loading_depth > 0:
            return
        model = self._hoenn_model()
        lst = getattr(self.ui, "list_pokedex_regional", None)
        if model is None or lst is None:
            return

        from ui.custom_widgets.reorderable_list import reorder_rows

        # Describe every widget row, headers included, so the simulated move
        # tells us which side of the divider each entry ended up on.
        descriptors = []
        for r in range(lst.count()):
            item = lst.item(r)
            descriptors.append((item.data(self.ROW_KIND_ROLE),
                                item.data(self.HOENN_CONST_ROLE)))

        # A header is not a Pokemon. They are not draggable, but a dragged
        # selection is not something to take on trust.
        sources = [r for r in rows
                   if 0 <= r < len(descriptors)
                   and descriptors[r][0] == self.ROW_ENTRY]
        if not sources:
            return

        moved, landed = reorder_rows(descriptors, sources, dest)
        if not landed:
            return                      # dropped where it already was

        order, _old_count = model
        by_const = {e.get("hoenn_constant"): e for e in order}
        new_order = []
        count = None
        for kind, const in moved:
            if kind == self.ROW_BOUNDARY:
                count = len(new_order)
                continue
            if kind != self.ROW_ENTRY:
                continue
            entry = by_const.get(const)
            if entry is None:
                logging.warning(
                    "Regional dex row %r is not in the Hoenn ordering; "
                    "leaving the order as it was.", const)
                self._populate_regional_dex_list()
                return
            new_order.append(entry)

        if count is None:
            count = len(new_order)
        if len(new_order) != len(order):
            # Refuse rather than write an ordering that lost an entry.
            logging.warning(
                "Regional dex reorder produced %d of %d entries; leaving the "
                "order as it was.", len(new_order), len(order))
            self._populate_regional_dex_list()
            return

        self._set_hoenn_model(new_order, count)
        self._populate_regional_dex_list()

    def _selected_regional_entry(self) -> tuple[list, int, int] | None:
        """``(order, count, index)`` for the selected Pokemon, or ``None``."""
        lst = getattr(self.ui, "list_pokedex_regional", None)
        model = self._hoenn_model()
        if lst is None or model is None:
            return None
        item = lst.currentItem()
        if item is None or item.data(self.ROW_KIND_ROLE) != self.ROW_ENTRY:
            return None
        const = item.data(self.HOENN_CONST_ROLE)
        order, count = model
        for i, entry in enumerate(order):
            if entry.get("hoenn_constant") == const:
                return order, count, i
        return None

    def _regional_dex_add(self):
        """Put the selected Pokemon into the Regional Pokedex.

        It lands at the end of the included section. Nothing is created and
        nothing moves out of the overall ordering.
        """
        try:
            sel = self._selected_regional_entry()
            if sel is None:
                self._regional_dex_hint(
                    "Select a Pokemon below the line first, then press Add to "
                    "put it in the Regional Pokedex.")
                return
            order, count, index = sel
            if index < count:
                self._regional_dex_hint(
                    "That Pokemon is already in the Regional Pokedex.")
                return
            order = list(order)
            entry = order.pop(index)
            order.insert(count, entry)
            self._set_hoenn_model(order, count + 1)
            self._populate_regional_dex_list()
        except Exception:
            logging.exception("_regional_dex_add failed")

    def _regional_dex_remove(self):
        """Take the selected Pokemon out of the Regional Pokedex.

        It moves to the start of the section below the line and KEEPS its place
        in the game's ordering. Removing from the Pokedex is not deleting.
        """
        try:
            sel = self._selected_regional_entry()
            if sel is None:
                self._regional_dex_hint(
                    "Select a Pokemon above the line first, then press Remove "
                    "to take it out of the Regional Pokedex.")
                return
            order, count, index = sel
            if index >= count:
                self._regional_dex_hint(
                    "That Pokemon is already out of the Regional Pokedex.")
                return
            order = list(order)
            entry = order.pop(index)
            order.insert(count - 1, entry)
            self._set_hoenn_model(order, count - 1)
            self._populate_regional_dex_list()
        except Exception:
            logging.exception("_regional_dex_remove failed")

    def _regional_dex_hint(self, text: str) -> None:
        """Say why nothing happened, instead of appearing to ignore the click."""
        try:
            self.statusBar().showMessage(text, 6000)
        except Exception:
            logging.info("Regional dex: %s", text)

    def _on_pokedex_panel_edited(self):
        """Wired to `_pokedex_panel.changed`. Marks the project modified AND
        colors the currently-selected dex list entry amber so the user can
        see which entry has unsaved edits. Suppressed while a load or
        programmatic sync is in flight."""
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("pokedex", True)
        # Color whichever dex list row is currently selected — that's the
        # entry the panel is displaying.
        const = getattr(self, "_current_dex_const", None)
        if not const:
            return
        for list_name in ("list_pokedex_national", "list_pokedex_regional"):
            lst = getattr(self.ui, list_name, None)
            if lst is None:
                continue
            # National list uses nat const directly; regional list stores the
            # HOENN_DEX_* form. Match by dex_const stored on each item's UserRole.
            self._mark_list_item_dirty(
                lst, True,
                match_role=Qt.ItemDataRole.UserRole, match_value=const,
            )
            # Regional items store a different const — also try the HOENN form.
            hoenn = const.replace("NATIONAL_DEX_", "HOENN_DEX_")
            if hoenn != const:
                self._mark_list_item_dirty(
                    lst, True,
                    match_role=Qt.ItemDataRole.UserRole, match_value=hoenn,
                )

    #: Carried from the generated list to its replacement. Everything else
    #: is either a default or set again later by `_setup_pokedex_tab`.
    _DEX_LIST_PROPS = (
        "objectName", "font", "iconSize", "uniformItemSizes",
        "selectionMode", "viewMode", "alternatingRowColors", "styleSheet",
        "toolTip", "sizePolicy", "minimumWidth",
    )

    def _promote_dex_list(self, name: str):
        """Swap a generated dex list for one that owns its own drops.

        `ui/ui_mainwindow.py` is generated and must not be edited, so the
        widget is replaced here instead: a `ReorderableListWidget` takes its
        place in the layout, under the same name, carrying its properties
        over. Everything wired up afterwards sees the replacement.

        Done this way because a list cannot be made to own its drop from the
        outside — an event filter never sees a drop at all, since Qt routes
        drag-and-drop events past the receiver's filters. Overriding
        `dropEvent` is the only way in, and that needs the class.
        """
        from ui.custom_widgets.reorderable_list import ReorderableListWidget
        old = getattr(self.ui, name, None)
        if old is None or isinstance(old, ReorderableListWidget):
            return None
        parent = old.parentWidget()
        new = ReorderableListWidget(parent)
        for prop in self._DEX_LIST_PROPS:
            try:
                getattr(new, "set" + prop[0].upper() + prop[1:])(
                    getattr(old, prop)())
            except Exception:
                pass
        # The delegate is a CHILD of the old list, so it would be destroyed
        # along with it.
        try:
            delegate = old.itemDelegate()
            if delegate is not None:
                delegate.setParent(new)
                new.setItemDelegate(delegate)
        except Exception:
            pass
        # Carry any rows across. In practice this runs before the lists are
        # filled, but a promotion that silently emptied a populated list
        # would be a nasty trap to leave lying around.
        for _ in range(old.count()):
            new.addItem(old.takeItem(0))
        layout = parent.layout() if parent is not None else None
        if layout is not None:
            # Searches nested layouts too, which is where these lists live.
            layout.replaceWidget(old, new)
        old.setParent(None)
        old.deleteLater()
        setattr(self.ui, name, new)
        return new

    def _on_dex_rows_move_requested(self, lst, rows, dest: int):
        """Move the dragged dex rows, then mark what changed.

        The order of a dex is held nowhere but this list — the save walks it
        row by row and stamps each row's position on as its dex number — so
        the rows are moved here, with the item objects themselves, rather
        than by the drop. `move_list_rows` says what a drop does to them.
        """
        from ui.custom_widgets.reorderable_list import move_list_rows
        landed = move_list_rows(lst, rows, dest)
        if not landed:
            return                      # dropped where it already was
        # setCurrentRow clears an extended selection, so it goes first.
        lst.setCurrentRow(landed[0])
        for r in landed:
            item = lst.item(r)
            if item is not None:
                item.setSelected(True)
        lo = min(min(rows), min(landed))
        hi = max(max(rows), max(landed))
        self._on_dex_reordered(lst, lo, hi, hi)

    def _on_dex_reordered(self, lst, source_start: int,
                          source_end: int, destination_row: int):
        """Marks what a dex reorder changed. Called by
        `_on_dex_rows_move_requested` once the rows have actually moved.

        It used to be wired to the list model's `rowsMoved` signal, which a
        dropped row never emits — so none of this ran on a drag. The save
        blocks rebuild both dex lists from the list order, so a reorder does
        persist on Save, which is exactly why it has to be marked here.

        Visual feedback:
          - title bar asterisk via `setWindowModified(True)`
          - Pokédex sidebar dot via `sectionDirtyChanged("pokedex", True)`
          - amber tint on every row whose index changed as a result of the
            move. That's the range `min(source_start, destination_row)` to
            `max(source_end, destination_row)` inclusive — dragging row 3
            to position 8 changes the effective dex_num for rows 3 through
            8, not just the dragged row.

        Short-circuits during `_loading_depth > 0` so programmatic
        population (project load, Refresh) doesn't falsely dirty the list.
        """
        if self._loading_depth > 0:
            return
        try:
            self.setWindowModified(True)
        except Exception:
            pass
        try:
            self.sectionDirtyChanged.emit("pokedex", True)
        except Exception:
            pass
        # Paint the affected range amber, row by row, using the existing
        # per-row helper so the QSS-overriding delegate picks it up.
        try:
            lo = max(0, min(source_start, destination_row))
            hi = min(lst.count() - 1, max(source_end, destination_row))
            for i in range(lo, hi + 1):
                item = lst.item(i)
                if item is None:
                    continue
                const = item.data(Qt.ItemDataRole.UserRole)
                if not const:
                    continue
                self._mark_list_item_dirty(
                    lst, True,
                    match_role=Qt.ItemDataRole.UserRole,
                    match_value=const,
                )
        except Exception:
            pass

    def _dex_order_is_sane(self, which: str, dex_list, previous) -> bool:
        """True if *dex_list* is safe to write over the saved dex.

        The order of a dex is read straight off a list widget, which means a
        list that has gone wrong is written out as the user's real dex with
        nothing to contradict it: a species listed twice under two numbers,
        another gone from the dex altogether, and the same wrong numbers
        stamped onto the species table. Nothing downstream can tell, so the
        check happens here, before anything is written.

        It compares against what was loaded rather than against any rule
        about what a dex should contain, so adding and removing entries stays
        possible — only LOSING one silently, or ending up with the same entry
        twice, is refused.
        """
        from collections import Counter
        consts = [e.get("dex_constant") for e in dex_list]
        counts = Counter(c for c in consts if c)
        dupes = sorted(c for c, n in counts.items() if n > 1)
        before = {e.get("dex_constant") for e in (previous or [])
                  if e.get("dex_constant")}
        missing = sorted(before - set(consts))
        if not dupes and not missing:
            return True
        log = logging.getLogger(__name__)
        log.error("%s dex order refused: duplicates=%s missing=%s",
                  which, dupes, missing)
        lines = [f"The {which} Pokédex list is not in a state that can be "
                 "saved, so it has been left exactly as it was. "
                 "Nothing else in this save was affected."]
        if dupes:
            lines.append("Listed more than once: "
                         + ", ".join(dupes[:8])
                         + (" …" if len(dupes) > 8 else ""))
        if missing:
            lines.append("Missing from the list: "
                         + ", ".join(missing[:8])
                         + (" …" if len(missing) > 8 else ""))
        lines.append("Close the project without saving again and reopen it "
                     "to get the dex back as it was on disk.")
        try:
            QMessageBox.warning(self, f"{which} Pokédex not saved",
                                "\n\n".join(lines))
        except Exception:
            pass
        return False

    def _on_family_settings_edited(self):
        """Family settings changed: the project has unsaved changes, but no
        species row is marked — the settings belong to a family, not to the
        species on screen."""
        if self._loading_depth > 0:
            return
        try:
            self.setWindowModified(True)
            self.sectionDirtyChanged.emit("species", True)
        except Exception:
            logging.exception("Family settings dirty marking failed")

    def _on_species_field_edited(self):
        """Unified dirty handler for every editable field under the Pokemon
        Data tab (Stats, Evolutions, Learnsets, Graphics, Abilities sub-panel).

        Does three things in sequence:
          1. Marks the project modified (title-bar `*`).
          2. Colors the currently-selected species row amber in the tree.
          3. Emits sectionDirtyChanged("species", True) so the Pokémon
             sidebar tab icon gets the amber dot.
        Suppressed while `_loading_depth > 0` (programmatic populate)."""
        if self._loading_depth > 0:
            return
        try:
            self.setWindowModified(True)
        except Exception:
            pass
        try:
            self.sectionDirtyChanged.emit("species", True)
        except Exception:
            pass
        try:
            species = getattr(self, "previous_selected_species", None)
            tree = getattr(self.ui, "tree_pokemon", None)
            if species and tree is not None:
                self._mark_list_item_dirty(
                    tree, True, match_col=1, match_value=species,
                )
        except Exception:
            pass

    def _item_anim_species_list(self):
        """[(SPECIES_CONST, name)] in the species tree's order, for the
        Item Animation Positions window's Previous/Next navigation."""
        out = []
        tree = getattr(self.ui, "tree_pokemon", None)
        if tree is None:
            return out
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            const = item.text(1)
            if const and const.startswith("SPECIES_") and const != "SPECIES_NONE":
                out.append((const, item.text(0) or const))
        return out

    def _item_anim_front_path(self, species: str) -> str:
        try:
            return self.source_data.get_species_image_path(
                species, "frontPic") or ""
        except Exception:
            return ""

    def _on_item_anim_positions_applied(self, species_list):
        """The Item Animation Positions window staged values for several
        species at once: mark each one's tree row, the Pokemon section dot
        and the title-bar asterisk, like any other species field edit."""
        if not species_list:
            return
        try:
            self.setWindowModified(True)
            self.sectionDirtyChanged.emit("species", True)
        except Exception:
            pass
        tree = getattr(self.ui, "tree_pokemon", None)
        if tree is None:
            return
        for sp in species_list:
            try:
                self._mark_list_item_dirty(tree, True, match_col=1,
                                           match_value=sp)
            except Exception:
                pass

    # ── Species data JSON export / import (core/species_json.py) ───────────

    def _build_species_json_buttons(self) -> None:
        """Add "Export JSON…" / "Import JSON…" under the species list."""
        vbox = getattr(self.ui, "species_list_vbox", None)
        if vbox is None:
            return
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.species_json_export_btn = QPushButton("Export JSON…")
        self.species_json_export_btn.setToolTip(
            "Export species data to a JSON file: the species shown, its "
            "evolution family, a selection, or the whole roster. Unsaved edits are included.")
        self.species_json_export_btn.clicked.connect(
            lambda: self.export_species_json())
        self.species_json_import_btn = QPushButton("Import JSON…")
        self.species_json_import_btn.setToolTip(
            "Import species data from a JSON file. Every change is checked "
            "and previewed first, and arrives as unsaved edits.")
        self.species_json_import_btn.clicked.connect(
            lambda: self.import_species_json())
        row.addWidget(self.species_json_export_btn, 1)
        row.addWidget(self.species_json_import_btn, 1)
        vbox.addLayout(row)
        self.dex_reports_btn = QPushButton("Overview and Reports…")
        self.dex_reports_btn.setToolTip(
            "Every species in one table you can sort and filter, what "
            "changed between two exports, and which trainers' automatic "
            "movesets a learnset edit alters. Changes nothing.")
        self.dex_reports_btn.clicked.connect(lambda: self.open_dex_reports())
        vbox.addWidget(self.dex_reports_btn)

    def open_dex_reports(self) -> None:
        """Dex Overview and Reports. Reads only; unsaved edits included."""
        from ui.dialogs.dex_reports_dialog import DexReportsDialog
        if not getattr(self, "source_data", None):
            QMessageBox.information(self, "Dex Overview and Reports",
                                    "No project is open.")
            return
        old = getattr(self, "_dex_reports_dialog", None)
        if old is not None:
            old.close()
            old.deleteLater()
        self._dex_reports_dialog = DexReportsDialog(
            self, self._dex_report_data, self._open_species_from_family)
        self._dex_reports_dialog.show()

    def _dex_report_data(self) -> dict:
        """What the Dex Overview and Reports window draws."""
        from core import species_json as sj
        from core import trainer_impact as ti
        from core.app_info import VERSION
        self._flush_species_page_for_json()
        root = self.project_info.get("dir", "")
        saved = _plugin_baseline(self.source_data, "pokemon_moves")
        if saved is None:
            saved = self.source_data.data["pokemon_moves"].data
        trainers, parties = self.trainers_editor.trainers_and_parties(
            root, self.source_data.get_pokemon_trainers())
        return {
            "document": sj.export_species(
                self.source_data, root, app_version=VERSION,
                project_name=self.project_info.get("name", ""),
                check_source=False),
            "saved_learnsets": ti.learnsets_from_entries(
                (saved or {}).get("species_moves")),
            "trainers": trainers, "parties": parties,
            "trainer_name": lambda c: self.trainers_editor.stored_name(
                trainers.get(c))
            or c[len("TRAINER_"):].replace("_", " ").title(),
            "slots": ti.moves_per_mon(root),
        }

    def _species_json_entries(self) -> list:
        """The species as the editor's species list shows them (its order,
        icons, Pokedex numbers, forms under their base), for the JSON
        dialogs. Anything the list lacks is added after it by name."""
        from core import species_json as sj
        from ui.dialogs.species_json_dialog import (
            SpeciesEntry, entries_from_tree)

        def dex_of(const):
            v = self.source_data.get_species_data(const, "dex_num")
            return v if isinstance(v, int) else None
        tree = getattr(self.ui, "tree_pokemon", None)
        entries = entries_from_tree(tree, dex_of) if tree is not None else []
        seen = {e.const for e in entries}
        names, parents = {}, {}
        for base, rec in (self.source_data.get_pokemon_data() or {}).items():
            if not isinstance(rec, dict):
                continue
            names[base] = rec.get("name")
            for fc, frec in (rec.get("forms") or {}).items():
                if isinstance(frec, dict):
                    names.setdefault(fc, frec.get("name"))
                    parents.setdefault(fc, base)
        for c in sj.species_constants(self.source_data):
            if c not in seen:
                entries.append(SpeciesEntry(
                    c, names.get(c) or c, dex_of(c),
                    parents.get(c) if parents.get(c) in seen else None))
                seen.add(c)
        return entries

    def _flush_species_page_for_json(self) -> None:
        """Put what the species page and Pokedex panel show into the data,
        exactly as switching to another species would, so an export sees the
        user's unsaved edits and an import is not overwritten by stale
        widgets at the next save."""
        sp = getattr(self, "previous_selected_species", None)
        if sp is not None:
            try:
                if self.save_species_data(sp, self.previous_selected_form):
                    self._mark_list_item_dirty(
                        self.ui.tree_pokemon, True, match_col=1,
                        match_value=self.previous_selected_form or sp)
                    self.setWindowModified(True)
                    self.sectionDirtyChanged.emit("species", True)
            except Exception:
                logging.exception("species page flush before JSON failed")
        try:
            self._flush_pokedex_panel()
        except Exception:
            logging.exception("Pokedex panel flush before JSON failed")

    def _species_json_family(self, const) -> list:
        """The evolution family of *const* (a species or a form) as the Evo
        Family tab groups it, unsaved edits included, each member followed by
        its forms. Empty when it cannot be worked out."""
        from core.family_config import (FamilyConfig, FamilyConfigStore,
                                        network_from_manager)
        try:
            forms = {base: [f for f in (rec.get("forms") or {})]
                     for base, rec in
                     (self.source_data.get_pokemon_data() or {}).items()
                     if isinstance(rec, dict)}
            base = const if const in forms else next(
                (b for b, fs in forms.items() if const in fs), None)
            config = getattr(getattr(self, "family_tab", None), "_config",
                             None)
            if config is None:
                root = str(self.project_info.get("dir") or "")
                config = FamilyConfigStore(root).load() or FamilyConfig()
            fam = network_from_manager(self.source_data,
                                       config).family_of(base)
        except Exception:
            logging.exception("family for the species JSON export failed")
            return []
        return list(dict.fromkeys(
            c for m in (fam.members if fam else [])
            for c in (m, *forms.get(m, []))))

    def export_species_json(self, preselect=None):
        """File > Tools: export species data to a JSON file the user picks.
        Reads only; the project is not changed."""
        from core import species_json as sj
        from core.app_info import VERSION
        from ui.dialogs.species_json_dialog import SpeciesExportDialog
        from ui import project_file_dialogs
        if not getattr(self, "source_data", None):
            QMessageBox.information(self, "Export Species Data",
                                    "No project is open.")
            return
        self._flush_species_page_for_json()
        entries = self._species_json_entries()
        current = preselect or getattr(self, "previous_selected_form", None) \
            or getattr(self, "previous_selected_species", None)
        family = self._species_json_family(current) if current else []
        dlg = SpeciesExportDialog(self, entries, current, family)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = dlg.selection
        root = self.project_info.get("dir", "")
        is_family = bool(chosen) and len(chosen) > 1 and chosen == family
        first = chosen[0][len("SPECIES_"):].lower() if chosen else ""
        default = ("species_data.json" if chosen is None else
                   f"{first}.json" if len(chosen) == 1 else
                   f"{first}_family.json" if is_family else
                   "species_selection.json")
        path = project_file_dialogs.get_save_file_name(
            self, "Export Species Data", "species_json", default,
            "Species data (*.json)", root=root)
        if not path:
            return
        try:
            doc = sj.export_species(
                self.source_data, root, chosen, app_version=VERSION,
                family=is_family,
                project_name=self.project_info.get("name", ""))
            problem = sj.source_check_text(doc["source_check"])
            if problem and QMessageBox.warning(
                    self, "Export Species Data",
                    f"This export would not be complete.\n\n{problem}\n\n"
                    "Export anyway?",
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) \
                    != QMessageBox.StandardButton.Yes:
                return
            sj.write_export(doc, path)
        except Exception as exc:
            logging.exception("species JSON export failed")
            QMessageBox.critical(self, "Export Species Data",
                                 f"The export failed:\n\n{exc}")
            return
        QMessageBox.information(
            self, "Export Species Data",
            f"Exported {len(doc['species'])} species to:\n{path}\n\n"
            "Reference lists in the file: "
            + ", ".join(f"{n} {k}" for k, n in
                        doc["source_check"]["exported"].items()) + ".\n\n"
            "The file's format is described in the PorySuite-Z docs "
            "(SPECIES_JSON_SCHEMA.md).")

    def import_species_json(self):
        """Import species data from a JSON file: validate everything, show a
        preview, then put the chosen changes into the editor as UNSAVED edits
        (File > Save writes them; F5 discards them)."""
        from core import species_json as sj
        from ui.dialogs.species_json_dialog import SpeciesImportDialog
        from ui import project_file_dialogs
        if not getattr(self, "source_data", None):
            QMessageBox.information(self, "Import Species Data",
                                    "No project is open.")
            return
        root = self.project_info.get("dir", "")
        path = project_file_dialogs.get_open_file_name(
            self, "Import Species Data", "species_json",
            "Species data (*.json)", root=root)
        if not path:
            return
        try:
            doc = sj.load_document(path)
        except sj.ImportFileError as exc:
            QMessageBox.warning(self, "Import Species Data",
                                f"The file cannot be imported: {exc}.")
            return
        self._flush_species_page_for_json()
        facts = sj.ProjectFacts(root)
        drift = sj.source_drift(self.source_data)

        def _plan(species, groups, allow):
            return sj.plan_import(self.source_data, root, doc,
                                  species=species, groups=groups,
                                  allow_conflicts=allow, facts=facts,
                                  drift=drift)
        dlg = SpeciesImportDialog(self, doc, _plan,
                                  entries=self._species_json_entries(),
                                  path=os.path.basename(path))
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.plan is None:
            return
        plan = dlg.plan
        try:
            changed = sj.apply_import(self.source_data, root, plan,
                                      facts=facts)
        except Exception as exc:
            logging.exception("species JSON import failed")
            QMessageBox.critical(
                self, "Import Species Data",
                f"Nothing was imported:\n\n{exc}")
            return
        self._after_species_json_import(plan, changed)

    def _apply_family_suggestions(self, doc, species, groups, *,
                                  title: str = "Normalize family",
                                  quiet: bool = False) -> bool:
        """Apply the Evo Family tab's changes (a species JSON document)
        through the import path: checked like an import, refused whole if
        anything is wrong, applied as unsaved edits. *quiet* (a single edit
        made in a table) skips the "applied" message; refusals and errors
        are always shown."""
        from core import species_json as sj
        root = self.project_info.get("dir", "")
        try:
            facts = sj.ProjectFacts(root)
            plan = sj.plan_import(self.source_data, root, doc,
                                  species=species, groups=groups,
                                  facts=facts)
            if not plan.ok:
                QMessageBox.warning(
                    self, title,
                    "Nothing was changed. These changes cannot be "
                    "applied:\n\n" + "\n".join(
                        p.text() for p in plan.errors[:12]))
                return False
            changed = sj.apply_import(self.source_data, root, plan,
                                      facts=facts)
        except Exception as exc:
            logging.exception("%s failed", title)
            QMessageBox.critical(self, title,
                                 f"Nothing was changed:\n\n{exc}")
            return False
        self._after_species_json_import(plan, changed, title=title,
                                        quiet=quiet)
        return True

    def _after_species_json_import(self, plan, changed,
                                   title: str = "Import Species Data",
                                   quiet: bool = False) -> None:
        """Show an applied import like any other edit: amber rows, section
        dots, title asterisk, and the open species page reloaded from the
        data so its widgets do not write old values back at Save."""
        if not changed:
            return
        groups = {g for sp in changed for g in plan.changed_groups(sp)}
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)
        if groups & {"pokedex_entry", "pokedex_size", "dex_membership"}:
            self.sectionDirtyChanged.emit("pokedex", True)
        if "dex_membership" in groups:
            try:
                self._populate_regional_dex_list()
            except Exception:
                logging.exception("regional dex list refresh after import "
                                  "failed")
        tree = getattr(self.ui, "tree_pokemon", None)
        if tree is not None:
            for sp in changed:
                try:
                    self._mark_list_item_dirty(tree, True, match_col=1,
                                               match_value=sp)
                except Exception:
                    pass
        sp = getattr(self, "previous_selected_species", None)
        if sp is not None:
            try:
                self.update_data(sp, self.previous_selected_form)
                self._refresh_pokedex_display(sp)
            except Exception:
                logging.exception("species page reload after import failed")
        logging.info("Species JSON import applied to %d species: %s",
                     len(changed), ", ".join(changed))
        if quiet:
            return
        QMessageBox.information(
            self, title,
            f"Applied {len(plan.changes)} change(s) to {len(changed)} "
            "species. They are unsaved edits: File > Save writes them to the "
            "project, F5 discards them.")

    # Amber stylesheet applied to a starter groupbox when it has unsaved edits.
    _STARTER_DIRTY_SS = (
        "QGroupBox {"
        "  background-color: rgba(255, 183, 77, 40);"
        "  border: 1px solid rgba(255, 183, 77, 160);"
        "  border-radius: 3px;"
        "}"
    )

    def _on_starter_edited(self, starter_idx: int = -1):
        """Wired to every starter combo/spinbox change. Marks the project
        modified, lights up the Starters sidebar dot (not the Pokemon dot),
        and applies an amber tint to the edited starter's groupbox.
        Suppressed while _loading_depth > 0 so programmatic population on
        project load doesn't falsely mark dirty."""
        if self._loading_depth > 0:
            return
        try:
            self.setWindowModified(True)
        except Exception:
            pass
        try:
            self.sectionDirtyChanged.emit("starters", True)
        except Exception:
            pass
        # Amber the specific groupbox that owns the edited field.
        _gb_names = ["groupBox_starter1", "groupBox_starter2", "groupBox_starter3"]
        if 0 <= starter_idx < len(_gb_names):
            gb = getattr(self.ui, _gb_names[starter_idx], None)
            if gb is not None:
                try:
                    gb.setStyleSheet(self._STARTER_DIRTY_SS)
                except Exception:
                    pass

    def _flush_starter_widgets(self):
        """Write the starter fields the user CHANGED into source_data RAM.
        Called on tab-leave and on Save. Handles the five core fields plus
        shiny_chance and ball_item from the dynamically-created widgets.

        A widget still showing what loading would show for the stored value
        was not edited, and its field is left alone — so a value a widget
        cannot show exactly (a level above the box's maximum, a species or
        item the list lacks) survives viewing the page.
        """
        try:
            starters = self.source_data.get_pokemon_starters() or []
        except Exception:
            starters = []

        def _stored(i, key):
            st = starters[i] if i < len(starters) else None
            return st.get(key) if isinstance(st, dict) else None

        def _combo_shown(box, stored):
            # What the loaders select: the stored entry, else the first.
            idx = box.findData(stored) if stored is not None else -1
            return box.itemData(idx if idx >= 0 else 0) if box.count() else None

        def _spin_shown(spin, stored):
            if not isinstance(stored, (int, float)) or isinstance(stored, bool):
                return None
            return min(max(stored, spin.minimum()), spin.maximum())

        def _put(i, key, value, shown):
            if value != shown:
                self.source_data.set_starter_data(i, key, value)

        _prefixes = ["starter1", "starter2", "starter3"]
        for i, pfx in enumerate(_prefixes):
            sp = getattr(self.ui, f"{pfx}_species", None)
            lv = getattr(self.ui, f"{pfx}_level", None)
            it = getattr(self.ui, f"{pfx}_item", None)
            mv = getattr(self.ui, f"{pfx}_move", None)
            if sp:
                _put(i, "species", sp.currentData(),
                     _combo_shown(sp, _stored(i, "species")))
            if lv:
                _put(i, "level", lv.value(),
                     _spin_shown(lv, _stored(i, "level")))
            if it:
                _put(i, "item", it.currentData(),
                     _combo_shown(it, _stored(i, "item")))
            if mv:
                _put(i, "custom_move", mv.currentData(),
                     _combo_shown(mv, _stored(i, "custom_move")))
        # Dynamic widgets (shiny spinboxes and ball combos).
        shiny_spins = getattr(self, "_starter_shiny_spins", [])
        ball_combos = getattr(self, "_starter_ball_combos", [])
        for i, spin in enumerate(shiny_spins):
            stored = _stored(i, "shiny_chance")
            shown = _spin_shown(spin, 0.0 if stored is None else stored)
            _put(i, "shiny_chance", spin.value(),
                 None if shown is None else round(shown, spin.decimals()))
        for i, combo in enumerate(ball_combos):
            _put(i, "ball_item", combo.currentData(),
                 _combo_shown(combo, _stored(i, "ball_item")))

    def _on_item_edited(self):
        """Wired to `items_editor.item_modified`. Marks the project modified,
        emits sectionDirtyChanged("items", True) so the Items sidebar icon
        gets the amber dot, and colors the currently-selected item's row."""
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("items", True)
        try:
            ie = getattr(self, "items_editor", None)
            if ie is None:
                return
            const = getattr(ie, "_current", None)
            lst = getattr(ie, "_list", None)
            if lst is None or not const:
                return
            self._mark_list_item_dirty(
                lst, True,
                match_role=Qt.ItemDataRole.UserRole, match_value=const,
            )
        except Exception:
            pass

    def _on_move_edited(self):
        """Wired to `moves_widget.data_changed`. Marks the project modified,
        emits the sectionDirtyChanged signal so the Moves tab icon shows the
        amber dot, and colors the currently-selected move's row amber."""
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("moves", True)
        try:
            mw = getattr(self.ui, "moves_widget", None)
            if mw is None:
                return
            const = getattr(mw, "_current_move", None)
            lst = getattr(mw, "_list", None)
            if lst is None or not const:
                return
            self._mark_list_item_dirty(
                lst, True,
                match_role=Qt.ItemDataRole.UserRole, match_value=const,
            )
        except Exception:
            pass

    def _on_ability_edited(self):
        """Wired to `abilities_tab.data_changed`. Marks the project modified,
        emits sectionDirtyChanged("abilities", True) so the Abilities sidebar
        icon gets the amber dot, and colors the currently-selected ability's
        row amber in the tab's list. Short-circuits during programmatic loads
        so switching ability selection doesn't falsely mark rows dirty."""
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("abilities", True)
        try:
            ab = getattr(self, "abilities_tab", None)
            if ab is None:
                return
            const = getattr(ab, "_current_ability", None)
            lst = getattr(ab, "_list", None)
            if lst is None or not const:
                return
            self._mark_list_item_dirty(
                lst, True,
                match_role=Qt.ItemDataRole.UserRole, match_value=const,
            )
        except Exception:
            pass

    def _on_trainer_edited(self):
        """Wired to `trainers_editor.changed`. Marks the project modified,
        emits sectionDirtyChanged("trainers", True) so the Trainers sidebar
        icon gets the amber dot, and paints the currently-selected trainer's
        row amber via the widget's own mark_dirty() helper (the Trainers
        list uses a custom delegate, so the stock _mark_list_item_dirty
        path won't reach it — the widget's API bakes the DIRTY_ROLE logic
        into its own delegate). Short-circuits during programmatic loads
        so switching trainer selection doesn't falsely mark rows dirty.
        """
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("trainers", True)
        try:
            ed = getattr(self, "trainers_editor", None)
            if ed is None:
                return
            const = ed.current_const()
            if not const:
                return
            ed.mark_dirty(const)
        except Exception:
            pass

    def _on_trainer_class_edited(self):
        """Wired to `trainer_class_editor.changed`. Trainer Classes lives in
        the same sidebar icon group as Trainers — both emit the "trainers"
        section so a single dot represents any unsaved edit across the
        Trainers / Classes / Graphics sub-tabs. Also amber-tints the
        selected class row via the stock _DirtyDelegate (no custom
        delegate on this list, so the shared helper applies cleanly)."""
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("trainers", True)
        try:
            tce = getattr(self, "trainer_class_editor", None)
            if tce is None:
                return
            const = getattr(tce, "_current_class", None)
            lst = getattr(tce, "_list", None)
            if lst is None or not const:
                return
            self._mark_list_item_dirty(
                lst, True,
                match_role=Qt.ItemDataRole.UserRole, match_value=const,
            )
        except Exception:
            pass

    def _on_trainer_graphics_edited(self):
        """Wired to `trainer_graphics_tab.modified`. Trainer Graphics shares
        the "trainers" sidebar icon, so a single amber dot covers palette
        edits as well as identity/class edits. Per the user instruction
        (palette widget has no per-row list to tint), the signal is used
        purely for the title-bar asterisk + sidebar dot — the combo box
        itself is not decorated. Short-circuits during programmatic loads.
        """
        if self._loading_depth > 0:
            return
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("trainers", True)

    def _flush_pokedex_panel(self):
        """Write panel edits back into the in-memory pokedex data,
        and sync category/description into species_info so the stats
        page and C header writer see the same values."""
        # During a programmatic load OR a refresh-discard, the panel
        # widgets hold stale values that must NOT be written back into
        # the freshly-reset source data.  Short-circuit in those cases.
        if getattr(self, "_loading_depth", 0) > 0:
            return
        if getattr(self, "_refresh_discarding", False):
            return
        try:
            if not (hasattr(self, "_pokedex_panel") and
                    hasattr(self, "_current_dex_const") and
                    self._current_dex_const and
                    self.source_data):
                return
            natdex = self.source_data.data["pokedex"].data.get("national_dex", [])
            for i, entry in enumerate(natdex):
                if entry.get("dex_constant") == self._current_dex_const:
                    before = dict(entry)
                    updated = self._pokedex_panel.collect(entry)
                    natdex[i] = updated
                    if updated != before:
                        try:
                            self.source_data.data["pokedex"].pending_changes = True
                        except Exception:
                            pass
                        self.setWindowModified(True)
                    # Sync an EDITED category / description back to
                    # species_info (an unedited one is left where it is).
                    sp = updated.get("species")
                    if sp:
                        cat = updated.get("categoryName")
                        if cat and cat != before.get("categoryName"):
                            self.source_data.set_species_info(sp, "categoryName", cat)
                        desc = updated.get("descriptionText")
                        if desc and desc != before.get("descriptionText"):
                            self.source_data.set_species_info(sp, "description", desc)
                    break
        except Exception:
            pass

    def on_main_tab_changed(self, index: int):
        """Handle switching between main tabs without auto-persisting edits."""
        # Do not call update_main_tabs() here; consolidation happens on Save.
        if index == self.items_tab_index:
            self.load_items_table()
        elif index == self.trainers_tab_index:
            self._load_trainers_editor()
        elif getattr(self, "moves_main_tab_index", -1) == index:
            self.load_moves_defs_table()

    def _deferred_load_items(self):
        """Called via QTimer.singleShot after load_data so the QListWidget
        already has valid geometry when items are inserted — avoids the Qt
        rendering bug where setUniformItemSizes caches a blank first-render."""
        try:
            self.load_items_table()
        except Exception:
            pass

    def load_items_table(self):
        """Populate the items editor with item data from source_data."""
        if not self.source_data:
            return
        raw = self.source_data.get_pokemon_items()
        # Normalise list → dict keyed by constant
        if isinstance(raw, list):
            items: dict = {}
            for entry in raw:
                const = entry.get("itemId") or entry.get("constant") or ""
                if const:
                    items[const] = entry
        else:
            items = raw or {}
        # Resolve project root so icons can be found in graphics/items/icons/
        project_path = ""
        try:
            project_path = str(self.project_info.get("dir", "") or "")
        except Exception:
            pass
        self.items_editor.load_items(items, project_path=project_path)

    def save_items_table(self):
        """Flush items editor edits back into source_data."""
        if not self.source_data:
            return
        updated = self.items_editor.collect_all()
        raw = self.source_data.get_pokemon_items()
        if isinstance(raw, list):
            # Preserve list format — update in-place by constant
            for entry in raw:
                const = entry.get("itemId") or entry.get("constant") or ""
                if const in updated:
                    entry.update(updated[const])
            self.source_data.data["pokemon_items"].data = raw
        else:
            self.source_data.data["pokemon_items"].data = updated

    def load_moves_defs_table(self):
        """Populate the global moves widget.

        Wrapped in _loading_guard: setting values on the detail panel during
        populate emits data_changed for any signal that escapes the panel's
        own _loading flag (DexDescriptionEdit's textChanged, spinbox
        valueChanged-from-0-to-nonzero, etc.). The guard suppresses the
        resulting _on_move_edited → sectionDirtyChanged chain so a fresh
        open of the Moves tab doesn't amber-highlight the first row."""
        if not self.source_data or not hasattr(self.ui, "moves_widget"):
            return
        with self._loading_guard():
            moves = self.source_data.get_pokemon_moves() or {}
            descriptions = {}
            for mv in moves:
                desc = self.source_data.get_move_description(mv)
                if not desc:
                    # For new moves, the description lives in the move data dict
                    # (written there by set_move_data) but not yet in the
                    # move_descriptions overlay or C file.
                    desc = (moves[mv].get("description") or "")
                if desc:
                    descriptions[mv] = desc

            # Extract animation labels and per-move animation mapping from
            # battle_anim_scripts.s so the detail panel can show/edit them.
            anim_labels, move_anims = self._extract_move_animations()
            # Coming back to the tab keeps animations picked but not saved yet.
            # (F5 empties the widget first, so it still reverts them.)
            root = self.project_info.get("dir", "")
            at_load = getattr(self, "_move_anims_at_load", None) or {}
            shown = self.ui.moves_widget.get_moves_data()
            unsaved = {} if getattr(self, "_move_anims_root", None) != root else {
                mv: shown[mv]["animation"] for mv, was in at_load.items()
                if shown.get(mv, {}).get("animation") not in (None, "", was)}
            self._move_anims_root = root
            for mv, anim in move_anims.items():
                if mv in moves:
                    moves[mv]["animation"] = unsaved.get(mv, anim)
            # Read from the game's animation script for DISPLAY; the save
            # stores an animation only when the user changed it.
            self._move_anims_at_load = dict(move_anims)

            from core.move_enums import read_move_enums
            self.ui.moves_widget.set_project_enums(
                read_move_enums(root))
            self.ui.moves_widget.load_moves(moves, descriptions)
            if anim_labels:
                self.ui.moves_widget.populate_animations(anim_labels)

    def save_moves_defs_table(self):
        """Flush the moves widget edits back to the data manager."""
        if not self.source_data or not hasattr(self.ui, "moves_widget"):
            return
        # Skip the entire writeback when the user hasn't touched the
        # Moves tab since load. Without this, every Save All re-wrote
        # every move back into the plugin (via set_move_data) — which
        # mutates the in-memory data with normalised types, making the
        # snapshot signature drift and dirtying battle_moves.h on the
        # next save.
        mw = self.ui.moves_widget
        if hasattr(mw, "has_unsaved_changes") and not mw.has_unsaved_changes():
            return
        # Save the currently-displayed move before reading data
        mw.save_current()
        moves_data = mw.get_moves_data()
        descriptions = mw.get_descriptions()

        # If the moves widget was never loaded (user never visited the tab),
        # moves_data will be empty — skip to avoid wiping data.
        if not moves_data:
            return

        # Write back only values that differ from the project data. The
        # editor holds a copy of EVERY move; writing them all back stamped
        # the display-only `animation` key onto every move and re-typed
        # untouched values whenever a single move was edited.
        int_fields = {"power", "accuracy", "pp", "priority", "secondaryEffectChance"}
        anims_at_load = getattr(self, "_move_anims_at_load", None) or {}
        try:
            live_moves = self.source_data.get_pokemon_moves() or {}
        except Exception:
            live_moves = {}
        for const, data in moves_data.items():
            live = live_moves.get(const)
            for key, val in data.items():
                if key in int_fields:
                    try:
                        val = int(val)
                    except (TypeError, ValueError):
                        pass
                if isinstance(live, dict):
                    if key in live and str(live[key]) == str(val):
                        continue
                    if (key == "animation" and key not in live
                            and anims_at_load.get(const) == val):
                        continue
                self.source_data.set_move_data(const, key, val)

        # Write descriptions back (only if we have data to write)
        if descriptions:
            try:
                pm = self.source_data.data.get("pokemon_moves")
                if pm and pm.data:
                    pm.data.setdefault("move_descriptions", {}).update(descriptions)
            except Exception:
                pass

    # ── Abilities editor load / save ────────────────────────────────────────

    def load_abilities_editor(self):
        """Populate the abilities editor with ability data + species cross-refs.

        Wrapped in `_loading_guard`: populating the list + panel triggers
        the detail panel's edit signals, which escape its own `_loading`
        flag for fields like DexDescriptionEdit (textChanged fires on every
        setPlainText). The guard suppresses the resulting
        `_on_ability_edited → sectionDirtyChanged` chain so a fresh open of
        the Abilities tab doesn't amber-highlight the first ability."""
        if not self.source_data or not hasattr(self, "abilities_tab") or not self.abilities_tab:
            return
        with self._loading_guard():
            abilities = self.source_data.get_pokemon_abilities() or {}

            # The JSON cache only has {name, id} — read display names and
            # descriptions directly from src/data/text/abilities.h (the same
            # file the name decapitalizer reads/writes).
            root = ""
            try:
                root = self.local_util.repo_root()
            except Exception:
                pass
            if root:
                self._enrich_abilities_from_text(root, abilities)

            # Build species data dict for cross-reference.
            # get_species_ability() resolves numeric IDs to ABILITY_* constants.
            species_data = {}
            pokemon = self.source_data.get_pokemon_data() or {}
            for sp_const in pokemon:
                resolved = []
                stored = self.source_data.get_species_info(
                    sp_const, "abilities", None) or []
                for i in range(max(2, len(stored))):
                    try:
                        ab = self.source_data.get_species_ability(sp_const, i)
                    except Exception:
                        ab = "ABILITY_NONE"
                    resolved.append(ab or "ABILITY_NONE")
                sp_name = self.source_data.get_species_data(sp_const, "name") or sp_const
                species_data[sp_const] = {
                    "abilities": resolved,
                    # Only projects with innates have any.
                    "innates": self.source_data.get_species_info(
                        sp_const, "innates", None) or [],
                    "name": sp_name,
                }

            self.abilities_tab.load_abilities(abilities, species_data, project_root=root)

    @staticmethod
    def _enrich_abilities_from_text(root: str, abilities: dict):
        """Read display names + descriptions from src/data/text/abilities.h."""
        import re as _re
        text_path = os.path.join(root, "src", "data", "text", "abilities.h")
        if not os.path.isfile(text_path):
            return
        try:
            with open(text_path, encoding="utf-8") as f:
                content = f.read()
        except OSError:
            return

        # Display names from gAbilityNames:  [ABILITY_XXX] = _("Display Name"),
        name_rx = _re.compile(
            r'\[(ABILITY_[A-Z0-9_]+)\]\s*=\s*_\("((?:[^"\\\r\n]|\\.)*)"\)'
        )
        # Description strings:  static const u8 sXxxDescription[] = _("...");
        desc_var_rx = _re.compile(
            r'static\s+const\s+u8\s+(s\w+Description)\[\]\s*=\s*_\("((?:[^"\\\r\n]|\\.)*)"\)\s*;'
        )
        # Pointer table:  [ABILITY_XXX] = sXxxDescription,
        desc_ptr_rx = _re.compile(
            r'\[(ABILITY_[A-Z0-9_]+)\]\s*=\s*(s\w+Description)\s*,'
        )

        # Variable → text mapping
        desc_vars: dict[str, str] = {}
        for m in desc_var_rx.finditer(content):
            desc_vars[m.group(1)] = m.group(2)

        # Constant → description via pointer table
        for m in desc_ptr_rx.finditer(content):
            const, var = m.group(1), m.group(2)
            if var in desc_vars and const in abilities:
                abilities[const]["description"] = desc_vars[var]

        # Display names — only from the gAbilityNames array
        names_start = content.find("gAbilityNames")
        for m in name_rx.finditer(content, names_start if names_start >= 0 else 0):
            const, display_name = m.group(1), m.group(2)
            if const in abilities:
                abilities[const]["display_name"] = display_name

    def save_abilities_editor(self):
        """Flush abilities editor edits back to source data and write files."""
        if not self.source_data or not hasattr(self, "abilities_tab") or not self.abilities_tab:
            return
        # Skip the entire writeback if no edits happened in the abilities
        # tab since load. Prevents `include/constants/abilities.h` and
        # `src/data/text/abilities.h` from being rewritten on every Save All.
        if not self.abilities_tab.has_unsaved_changes():
            return
        self.abilities_tab.save_current()
        abilities = self.abilities_tab.get_abilities_data()
        if not abilities:
            return

        # Register new abilities in the data layer so they persist on reload
        new_abs = self.abilities_tab.get_new_abilities()
        for const in new_abs:
            data = abilities.get(const)
            if data and not self.source_data.get_ability_data(const, "id"):
                self.source_data.add_ability(
                    const,
                    data.get("id", 0),
                    data.get("display_name", ""),
                    data.get("description", ""),
                )
        self.abilities_tab.clear_new_abilities()

        # Remove deleted abilities from the data layer
        deleted_abs = list(self.abilities_tab.get_deleted_abilities())
        for const in deleted_abs:
            existing = self.source_data.get_pokemon_abilities()
            if const in existing:
                del existing[const]
        self.abilities_tab.clear_deleted_abilities()

        # Update in-memory data layer
        for const, data in abilities.items():
            self.source_data.set_ability_data(const, "display_name",
                                              data.get("display_name", ""))
            self.source_data.set_ability_data(const, "description",
                                              data.get("description", ""))

        # Write to disk: abilities.h (constants) + src/data/text/abilities.h (names + descriptions)
        root = self.source_data.data.get("repo_root") or ""
        if not root:
            try:
                root = self.local_util.repo_root()
            except Exception:
                pass
        if not root:
            return
        self._write_abilities_constants(root, abilities, deleted_abs)
        self._write_abilities_text(root, abilities, deleted_abs)

        # Write battle/field effect code changes to C source files
        try:
            effect_msgs = self.abilities_tab.apply_effect_changes()
            if effect_msgs:
                self.log(f"Abilities: wrote effect code — "
                         + "; ".join(effect_msgs))
            # A refused effect change the user kept for later is not saved.
            self._record_flush_errors(
                "Ability effects",
                getattr(self.abilities_tab, "kept_effect_refusals", []))
        except Exception as e:
            self.log(f"Abilities: error writing effect code — {e}")
            self._record_flush_errors("Ability effects", [str(e)])

    def _write_abilities_constants(self, root: str, abilities: dict,
                                   deleted=()):
        """Patch include/constants/abilities.h in place.

        Only what the editor changed is touched: an ability whose number
        differs gets its number replaced, a new ability gets a #define line,
        a deleted one loses its line, and a plain-number ABILITIES_COUNT is
        raised when needed. Comments, #if blocks, alias defines and every
        other line stay byte-identical (the file used to be regenerated
        from the editor's list, which dropped all of them).
        """
        path = os.path.join(root, "include", "constants", "abilities.h")
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                text = f.read()
        except OSError:
            logging.getLogger(__name__).exception("reading %s failed", path)
            _record_ability_write_failure(self, path)
            return
        eol = "\r\n" if "\r\n" in text else "\n"
        define_rx = r"(?m)^([ \t]*#define[ \t]+{}[ \t]+)(\d+)\b"

        for const in deleted or ():
            if const in abilities:
                continue
            text = re.sub(r"(?m)^[ \t]*#define[ \t]+" + re.escape(const)
                          + r"[ \t]+\d+\b[^\r\n]*\r?\n", "", text, count=1)

        new_lines = []
        for const, data in sorted(abilities.items(),
                                  key=lambda kv: (kv[1].get("id") if isinstance(kv[1].get("id"), int) else 0)):
            aid = data.get("id", 0)
            if not isinstance(aid, int):
                continue        # a number the editor does not know: leave it
            rx = re.compile(define_rx.format(re.escape(const)))
            m = rx.search(text)
            if m:
                if int(m.group(2)) != aid:
                    text = text[:m.start(2)] + str(aid) + text[m.end(2):]
            elif not re.search(r"(?m)^[ \t]*#define[ \t]+" + re.escape(const)
                               + r"\b", text):
                new_lines.append(f"#define {const} {aid}{eol}")

        if new_lines:
            # After the last numeric ABILITY_ define, else before the count.
            last = None
            for last in re.finditer(r"(?m)^[ \t]*#define[ \t]+ABILITY_\w+[ \t]+\d+\b[^\r\n]*\r?\n",
                                    text):
                pass
            if last is not None:
                at = last.end()
            else:
                cm = re.search(r"(?m)^[ \t]*#define[ \t]+ABILITIES_COUNT\b", text)
                at = cm.start() if cm else len(text)
            text = text[:at] + "".join(new_lines) + text[at:]

        ids = [d.get("id") for d in abilities.values()
               if isinstance(d.get("id"), int)]
        cm = re.search(r"(?m)^([ \t]*#define[ \t]+ABILITIES_COUNT[ \t]+)(\d+)\b", text)
        if cm and ids and int(cm.group(2)) < max(ids) + 1:
            text = text[:cm.start(2)] + str(max(ids) + 1) + text[cm.end(2):]

        try:
            write_text_if_changed(path, text)
        except OSError:
            logging.getLogger(__name__).exception("writing %s failed", path)
            _record_ability_write_failure(self, path)

    def _write_abilities_text(self, root: str, abilities: dict, deleted=()):
        """Patch src/data/text/abilities.h (names + descriptions) in place.

        A name or description is rewritten only where it differs from what
        the file holds, and only the text inside its `_("...")` changes. An
        entry the editor cannot read (several joined strings, a macro) is
        never matched and so never touched. New abilities get their three
        lines; deleted ones lose them. Everything else stays byte-identical.
        """
        path = os.path.join(root, "src", "data", "text", "abilities.h")
        if not os.path.isfile(path):
            return
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                text = f.read()
        except OSError:
            logging.getLogger(__name__).exception("reading %s failed", path)
            _record_ability_write_failure(self, path)
            return
        eol = "\r\n" if "\r\n" in text else "\n"
        lit = r'_\("((?:[^"\\\r\n]|\\.)*)"\)'

        def _table(name):
            """(start, end) of the `{ ... };` body of the named table."""
            m = re.search(re.escape(name) + r"\b[^=;]*=\s*\{", text)
            if not m:
                return None
            end = text.find("};", m.end())
            return (m.end(), end) if end != -1 else None

        def _var_for(const):
            suffix = const.replace("ABILITY_", "")
            return "s" + "".join(p.capitalize() for p in suffix.split("_")) + "Description"

        # Deleted abilities: their pointer and name lines, and a description
        # variable no other ability points at.
        for const in deleted or ():
            if const in abilities:
                continue
            row = r"(?m)^[ \t]*\[" + re.escape(const) + r"\][ \t]*=[^\r\n]*\r?\n"
            pm = re.search(r"(?m)^[ \t]*\[" + re.escape(const)
                           + r"\][ \t]*=[ \t]*(s\w+)[ \t]*,", text)
            text = re.sub(row, "", text)
            if pm and not re.search(r"=\s*" + re.escape(pm.group(1)) + r"\s*,", text):
                text = re.sub(r"(?m)^[ \t]*static[ \t]+const[ \t]+u8[ \t]+"
                              + re.escape(pm.group(1)) + r"\[\][^\r\n]*\r?\n",
                              "", text, count=1)

        new_desc, new_ptr, new_name = [], [], []
        for const, data in sorted(abilities.items(),
                                  key=lambda kv: (kv[1].get("id") if isinstance(kv[1].get("id"), int) else 0)):
            display = data.get("display_name", data.get("name", "-------"))
            desc = data.get("description")

            # Name
            names = _table("gAbilityNames")
            if names:
                m = re.compile(r"\[" + re.escape(const) + r"\]\s*=\s*" + lit).search(
                    text, names[0], names[1])
                if m and m.group(1) != display:
                    text = text[:m.start(1)] + display + text[m.end(1):]
                elif not m and not re.search(r"\[" + re.escape(const) + r"\]",
                                             text[names[0]:names[1]]):
                    new_name.append(f'    [{const}] = _("{display}"),{eol}')

            # Description: the variable the pointer table names for it.
            span = _table("gAbilityDescriptionPointers")
            pm = None
            if span:
                pm = re.compile(r"\[" + re.escape(const) + r"\]\s*=\s*(s\w+)\s*,").search(
                    text, span[0], span[1])
            if pm:
                vm = re.search(r"static\s+const\s+u8\s+" + re.escape(pm.group(1))
                               + r"\[\]\s*=\s*" + lit + r"\s*;", text)
                if vm and desc is not None and vm.group(1) != desc:
                    text = text[:vm.start(1)] + desc + text[vm.end(1):]
            elif span and not re.search(r"\[" + re.escape(const) + r"\]",
                                        text[span[0]:span[1]]):
                var = _var_for(const)
                new_desc.append(
                    f'static const u8 {var}[] = _("{desc or "No description."}");{eol}')
                new_ptr.append(f"    [{const}] = {var},{eol}")

        if new_desc:
            last = None
            for last in re.finditer(r"(?m)^[ \t]*static[ \t]+const[ \t]+u8[ \t]+s\w+Description\[\][^\r\n]*\r?\n", text):
                pass
            at = last.end() if last is not None else 0
            text = text[:at] + "".join(new_desc) + text[at:]
        for table, rows in (("gAbilityDescriptionPointers", new_ptr),
                            ("gAbilityNames", new_name)):
            span = _table(table) if rows else None
            if span:
                at = text.rfind("\n", span[0], span[1]) + 1 or span[1]
                text = text[:at] + "".join(rows) + text[at:]

        try:
            write_text_if_changed(path, text)
        except OSError:
            logging.getLogger(__name__).exception("writing %s failed", path)
            _record_ability_write_failure(self, path)

    def _refresh_ability_combos(self):
        """Repopulate ability dropdowns on the Pokemon tab after abilities change."""
        if not self.source_data:
            return
        # Preserve current selections (abilities + innates)
        cur1 = self.ui.ability1.currentData()
        cur2 = self.ui.ability2.currentData()
        innate_boxes = self._innate_combos()
        innate_cur = [b.currentData() for b in innate_boxes]

        boxes = [self.ui.ability1, self.ui.ability2] + innate_boxes
        for b in boxes:
            b.blockSignals(True)
            b.clear()

        abilities = self.source_data.get_pokemon_abilities()
        # Abilities data is already enriched with display_name at this point
        for ability in sorted(
            abilities.keys(),
            key=lambda x: self.source_data.get_ability_data(x, "id"),
        ):
            display = (abilities.get(ability, {}).get("display_name")
                        or abilities.get(ability, {}).get("name", ability))
            for b in boxes:
                b.addItem(display, ability)

        # Restore selections
        if cur1:
            idx = self.ui.ability1.findData(cur1)
            if idx >= 0:
                self.ui.ability1.setCurrentIndex(idx)
        if cur2:
            idx = self.ui.ability2.findData(cur2)
            if idx >= 0:
                self.ui.ability2.setCurrentIndex(idx)
        for box, cur in zip(innate_boxes, innate_cur):
            if cur:
                idx = box.findData(cur)
                if idx >= 0:
                    box.setCurrentIndex(idx)

        for b in boxes:
            b.blockSignals(False)

    def _staged_rename_for(self, dlg, kind: str, old_const: str):
        """If a rename of this entry is already staged, tell the Rename
        window, so it shows the staged constant and offers to cancel it.
        Returns the staged constant, or None."""
        svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
        staged = svc.staged_rename(kind, old_const) if svc is not None else None
        if staged:
            dlg.set_staged_rename(staged)
        return staged

    def _cancel_staged_rename(self, kind: str, old_const: str, staged: str) -> None:
        """Drop one staged rename and say so. Only that rename goes: no file
        is touched, and no other unsaved edit is discarded."""
        svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
        if svc is not None:
            svc.unstage_rename(kind, old_const)
        if kind == "trainer":
            self.trainers_editor.clear_rename_notice(old_const)
        maybe_exec(
            key="rename_unstaged",
            parent=self,
            title="Staged Rename Cancelled",
            text=(
                f"{old_const} keeps its constant — the staged change to "
                f"{staged} was dropped.\n\n"
                "Nothing else was discarded. Every other unsaved edit, a new "
                "name included, is still waiting for File → Save."
            ),
        )

    def _on_ability_rename(self, old_const: str):
        """Rename an ability: its display name, its constant, or both.

        A new NAME is ordinary ability data and goes into the Abilities
        editor at once. A new CONSTANT is staged with the rename service and
        applied to the files at the end of File → Save; until then the
        editor and the project data keep the old constant, for the reason
        given in _on_move_rename.
        """
        if not self.source_data or not old_const:
            return
        try:
            from ui.custom_widgets.rename_dialog import RenameDialog
            dlg = RenameDialog(self, prefix="ABILITY_", entity_type="Ability", show_display=True)
            dlg.set_old_constant(old_const)
            staged = self._staged_rename_for(dlg, "ability", old_const)
            # Pre-populate with the actual display name
            ab_name = ""
            try:
                abilities = self.source_data.get_pokemon_abilities() or {}
                ab_info = abilities.get(old_const, {})
                ab_name = (ab_info.get("display_name") or ab_info.get("name") or "").strip()
            except Exception:
                pass
            if not ab_name:
                base = old_const[len("ABILITY_"):] if old_const.startswith("ABILITY_") else old_const
                ab_name = base.replace("_", " ")
            dlg.set_display_name(ab_name)
            result = dlg.exec_with_preview(
                self.source_data.refactor_service,
                lambda new, name: self.source_data.refactor_service.rename_ability(
                    old_const, new, display_name=name, preview=True))
            if result == RenameDialog.CANCEL_STAGED:
                self._cancel_staged_rename("ability", old_const, staged)
                return
            if result != QDialog.DialogCode.Accepted:
                return
            _, new_const, display_name = dlg.get_values()
            if not new_const:
                return
            if staged and new_const == old_const:
                # The original constant was typed back: that cancels it.
                self._cancel_staged_rename("ability", old_const, staged)
                staged = None

            # Compared against what Save would do if nothing is changed now.
            const_changed = new_const != (staged or old_const)
            display_changed = display_name != ab_name
            if not const_changed and not display_changed:
                return

            previews = []
            if const_changed:
                svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
                if svc is None:
                    QMessageBox.warning(self, "Rename", "Refactor service unavailable.")
                    return
                try:
                    # No name is staged with it: the name is ordinary data and
                    # the editor's own save writes it. A name carried here
                    # would overwrite a newer one typed before the Save.
                    previews = svc.rename_ability(old_const, new_const,
                                                  display_name="")
                except UnsafeRenameError as exc:
                    QMessageBox.warning(self, "Rename blocked", str(exc))
                    return

            if display_changed:
                # Into the editor now — it is what Save writes — under the
                # constant the ability still has.
                tab = getattr(self, "abilities_tab", None)
                if tab:
                    tab.set_ability_name(old_const, display_name)
                # The Rename window and the Pokemon tab's ability lists read
                # the name from the project data.
                abilities = self.source_data.get_pokemon_abilities() or {}
                if old_const in abilities:
                    abilities[old_const]["display_name"] = display_name

            self.setWindowModified(True)
            self._refresh_ability_combos()

            if const_changed:
                # The list cannot show the new constant yet, so mark the row
                # as carrying an unsaved change.
                self._on_ability_edited()
                n = len(previews)
                maybe_exec(
                    key="rename_queued_ability",
                    parent=self,
                    title="Rename Queued",
                    text=(
                        f"Ability rename  {old_const}  \u2192  {new_const}  staged.\n"
                        f"{n} reference(s) found in source files.\n\n"
                        "Changes will be written to disk on File → Save. "
                        f"Until then the editor still shows {old_const}; to "
                        "cancel the rename before saving, open Rename on it "
                        "again."
                    ),
                )
            else:
                maybe_exec(
                    key="rename_queued_ability",
                    parent=self,
                    title="Name Updated",
                    text=f"Display name changed to \"{display_name}\".",
                )
        except Exception:
            logging.getLogger(__name__).exception("ability rename failed")

    def _jump_to_species(self, species_const: str):
        """Jump to a species in the Pokemon tab."""
        try:
            # Find the species in the species list and select it
            for i in range(self.ui.speciesList.count()):
                item = self.ui.speciesList.item(i)
                if item and item.data(Qt.ItemDataRole.UserRole) == species_const:
                    self.ui.speciesList.setCurrentItem(item)
                    # Switch to Pokemon page in unified window
                    parent = self.parent()
                    while parent:
                        if hasattr(parent, '_switch_page'):
                            parent._switch_page("pokemon")
                            break
                        parent = parent.parent()
                    return
        except Exception as e:
            print(f"[Abilities] Jump to species failed: {e}")

    def on_pokemon_tab_changed(self, index: int):
        """Handle switching between Pokémon sub-tabs, saving edits first."""
        previous = getattr(self, "previous_pokemon_tab", -1)

        # Save whatever was on the previous sub-tab before switching away.
        if self._is_learnset_tab(previous):
            self.save_species_learnset_table()

        # Always save species stats/info when leaving any sub-tab so edits
        # aren't lost when refresh_current_species reloads the data.
        if self.previous_selected_species is not None:
            try:
                self.save_species_data(
                    self.previous_selected_species,
                    form=self.previous_selected_form,
                )
            except Exception:
                pass

        if self._is_learnset_tab(index):
            self.load_species_learnset_table()
        self.previous_pokemon_tab = index

    def _is_learnset_tab(self, index) -> bool:
        """True when Pokémon sub-tab *index* is the Moves (learnset) tab.

        Looked up by widget, never by a cached position: sub-tabs are
        inserted after start-up (Forms goes in after Evolutions), so a
        position remembered earlier pointed at the wrong tab."""
        if not isinstance(index, int) or index < 0:
            return False
        return (self.ui.tab_pokemon_data.widget(index)
                is self.ui.tab_pokemon_moves)

    def _get_species_moves_table(self):
        """Return the table widget used for per-species learnsets."""

        table = getattr(self.ui, "species_moves_table", None)
        if table is None:
            table = getattr(self.ui, "moves_table", None)
        return table


    def _format_item_display(self, const: str, info: object) -> str:
        # Always show a clean label for the "no item" sentinel regardless of
        # what the game data says (pokefirered stores it as "????????").
        if const == "ITEM_NONE":
            return "— None —"
        if isinstance(info, dict):
            for key in ("english", "name", "desc"):
                value = info.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        if isinstance(info, str) and info.strip():
            return info.strip()
        base = const
        if isinstance(base, str) and base.startswith("ITEM_"):
            base = base[len("ITEM_") :]
        base = str(base).replace("_", " " ).title()
        base = base.replace("Tm", "TM").replace("Hm", "HM")
        return base

    def _fallback_item_choices(self) -> list[tuple[str, str, int]]:
        try:
            root = LocalUtil(self.project_info).repo_root()
        except Exception:
            root = self.project_info.get("dir")
        if not root:
            return [("None", "ITEM_NONE", 0)]
        header = os.path.join(root, "include", "constants", "items.h")
        choices: list[tuple[str, str, int]] = []
        try:
            with open(header, encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    line = line.strip()
                    if not line.startswith("#define ITEM_"):
                        continue
                    parts = line.split()
                    if len(parts) < 3:
                        continue
                    const = parts[1]
                    if const.endswith(('_COUNT', '_LAST', '_FIRST', '_MIN', '_MAX')):
                        continue
                    try:
                        value = int(parts[2], 0)
                    except Exception:
                        value = 9999
                    choices.append((self._format_item_display(const, None), const, value))
        except OSError:
            return [("None", "ITEM_NONE", 0)]
        if not choices:
            return [("None", "ITEM_NONE", 0)]
        seen: dict[str, tuple[str, str, int]] = {}
        for name, const, value in choices:
            if const not in seen:
                seen[const] = (name, const, value)
        ordered = sorted(seen.values(), key=lambda item: (item[2], item[1]))
        # Always pin — None — to the top regardless of sort position
        ordered = [t for t in ordered if t[1] != "ITEM_NONE"]
        ordered.insert(0, ("— None —", "ITEM_NONE", 0))
        return ordered

    def _get_item_choices(self) -> list[tuple[str, str, int]]:
        items = self.source_data.get_pokemon_items()
        choices: list[tuple[str, str, int]] = []
        if isinstance(items, dict) and items:
            def sort_key(item):
                const, info = item
                value = info.get("id") if isinstance(info, dict) else None
                try:
                    value = int(value)
                except Exception:
                    value = 9999
                return (value, const)
            for const, info in sorted(items.items(), key=sort_key):
                value = sort_key((const, info))[0]
                choices.append((self._format_item_display(const, info), const, value))
        elif isinstance(items, list) and items:
            for entry in items:
                if isinstance(entry, dict):
                    const = entry.get("itemId") or entry.get("constant")
                    if not const:
                        continue
                    try:
                        value = int(entry.get("id", 9999))
                    except Exception:
                        value = 9999
                    choices.append((self._format_item_display(const, entry), const, value))
                elif isinstance(entry, str):
                    choices.append((self._format_item_display(entry, entry), entry, 9999))
        if not choices:
            return self._fallback_item_choices()
        seen: dict[str, tuple[str, str, int]] = {}
        for name, const, value in choices:
            if const not in seen:
                seen[const] = (name, const, value)
        ordered = sorted(seen.values(), key=lambda item: (item[2], item[1]))
        # Always pin — None — to the top regardless of sort position
        ordered = [t for t in ordered if t[1] != "ITEM_NONE"]
        ordered.insert(0, ("— None —", "ITEM_NONE", 0))
        return ordered

    def _populate_item_comboboxes(self, combos: list) -> None:
        combos = [combo for combo in combos if combo is not None]
        if not combos:
            return
        choices = self._get_item_choices()
        for combo in combos:
            try:
                combo.clear()
            except Exception:
                pass
        for name, const, _ in choices:
            for combo in combos:
                try:
                    combo.addItem(name, const)
                except Exception:
                    pass

    def _build_learnset_ui(self) -> None:
        """Replace the flat moves_table with a 4-tab learnset editor."""
        # Always initialize attributes so load/save guards can use hasattr checks.
        self._learnset_tabs = None
        self._level_up_table = None
        self._tmhm_table = None
        self._tutor_table = None
        self._egg_table = None
        grid = getattr(self.ui, "tab_pokemon_moves_grid", None)
        if grid is None:
            return
        # Hide the old flat table
        try:
            grid.removeWidget(self.ui.moves_table)
            self.ui.moves_table.hide()
        except Exception:
            pass

        self._learnset_tabs = QTabWidget(self.ui.tab_pokemon_moves)
        grid.addWidget(self._learnset_tabs, 0, 0, 1, 1)

        # ── Tab 1: Level-Up ──────────────────────────────────────────
        tab_level = QWidget()
        vbox = QVBoxLayout(tab_level)
        self._level_up_table = QTableWidget(0, 3)
        self._level_up_table.setHorizontalHeaderLabels(["Level", "Move", "Notes"])
        self._level_up_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Interactive)
        self._level_up_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        self._level_up_table.horizontalHeader().setDefaultSectionSize(80)
        self._level_up_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._setup_move_labels(self._level_up_table, vbox)
        vbox.addWidget(self._level_up_table)
        hbox = QHBoxLayout()
        btn_add = QPushButton("+ Add Move")
        btn_rem = QPushButton("− Remove")
        btn_add.clicked.connect(self._level_up_add_row)
        btn_rem.clicked.connect(self._level_up_remove_row)
        hbox.addWidget(btn_add)
        hbox.addWidget(btn_rem)
        self._add_learnset_reorder(self._level_up_table, hbox, (
            "Moves are saved in level order. Moves at the SAME level keep "
            "the order you give them here, which is the order the game "
            "teaches them in (a newly caught monster keeps the last four "
            "it has reached)."))
        hbox.addStretch()
        btn_family = QPushButton("Plan the family's level-up moves…")
        btn_family.setToolTip(
            "Set up the level-up moves of this Pokémon's whole evolution "
            "family side by side (Evo Family → Level-up Moves).")
        btn_family.clicked.connect(self._plan_family_level_up)
        hbox.addWidget(btn_family)
        hbox.addWidget(self._learnset_clear_button(self._level_up_table, "level-up"))
        vbox.addLayout(hbox)
        self._level_up_limit_note = QLabel()
        self._level_up_limit_note.setWordWrap(True)
        self._level_up_limit_note.setStyleSheet("color: #ffb74d;")
        self._level_up_limit_note.hide()
        vbox.addWidget(self._level_up_limit_note)
        self._level_up_limit_timer = QTimer(self)
        self._level_up_limit_timer.setSingleShot(True)
        self._level_up_limit_timer.timeout.connect(self._show_level_up_limits)
        for changed in (self._level_up_table.model().rowsInserted,
                        self._level_up_table.model().rowsRemoved):
            changed.connect(lambda *_: self._level_up_limit_timer.start(0))
        self._learnset_tabs.addTab(tab_level, "Level-Up")

        # ── Tab 2: TM / HM ───────────────────────────────────────────
        tab_tmhm = QWidget()
        vbox2 = QVBoxLayout(tab_tmhm)
        self._tmhm_filter, self._tmhm_table = self._build_teachable_list(
            vbox2, "Search TM/HM or move name…",
            ["", "TM/HM", "Type", "Category", "Move", "Notes"],
            self._tmhm_apply_filter, self._tmhm_set_all_checked, "TMHM")
        self._setup_move_labels(self._tmhm_table, vbox2)
        vbox2.addWidget(self._tmhm_table)
        self._learnset_tabs.addTab(tab_tmhm, "TM / HM")

        # ── Tab 3: Tutor ─────────────────────────────────────────────
        tab_tutor = QWidget()
        vbox3 = QVBoxLayout(tab_tutor)
        # A tick list of the tutor moves the project has, not a free-form pick:
        # the game can only teach the moves its own tutor list holds.
        self._tutor_filter, self._tutor_table = self._build_teachable_list(
            vbox3, "Search tutor move name…",
            ["", "Type", "Category", "Move", "Notes"],
            self._tutor_apply_filter, self._tutor_set_all_checked, "TUTOR")
        self._setup_move_labels(self._tutor_table, vbox3)
        vbox3.addWidget(self._tutor_table)
        self._learnset_tabs.addTab(tab_tutor, "Tutor")

        # ── Tab 4: Egg Moves ─────────────────────────────────────────
        tab_egg = QWidget()
        vbox4 = QVBoxLayout(tab_egg)
        self._egg_table = QTableWidget(0, 2)
        self._egg_table.setHorizontalHeaderLabels(["Move", "Notes"])
        self._egg_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch)
        self._egg_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._setup_move_labels(self._egg_table, vbox4)
        vbox4.addWidget(self._egg_table)
        hbox4 = QHBoxLayout()
        btn_egg_add = QPushButton("+ Add Move")
        btn_egg_rem = QPushButton("− Remove")
        btn_egg_add.clicked.connect(self._egg_add_row)
        btn_egg_rem.clicked.connect(self._egg_remove_row)
        hbox4.addWidget(btn_egg_add)
        hbox4.addWidget(btn_egg_rem)
        hbox4.addStretch()
        hbox4.addWidget(self._learnset_clear_button(self._egg_table, "egg"))
        vbox4.addLayout(hbox4)
        self._learnset_tabs.addTab(tab_egg, "Egg Moves")

    # ── Move labels (Mid Lv 20–30, Strong, Rare, TM only ...) ─────────────
    # Display only, and judged by vanilla FireRed, never by the open project's
    # own move lists (only the type and PP are the project's). They are painted
    # beside the moves: no dropdown entry, stored move or saved value is
    # touched. Rules: core/move_labels.py.

    def _build_teachable_list(self, layout, search_text: str, columns: list,
                              apply_filter, set_all, kind: str):
        """The search/filter bar, buttons and tick list of one teaching tab."""
        from ui.teachable_filter import TeachableFilterBar, make_sortable
        bar = TeachableFilterBar(search_text)
        bar.changed.connect(apply_filter)
        layout.addWidget(bar)
        row = QHBoxLayout()
        for text, on in (("Check All", True), ("Uncheck All", False)):
            button = QPushButton(text)
            button.setToolTip("Only the rows shown now: search or filter "
                              "first to change just those.")
            button.clicked.connect(lambda _=False, on=on: set_all(on))
            row.addWidget(button)
        row.addStretch(1)
        family = QPushButton("Edit the whole family…")
        family.setToolTip("The same list for every member of this Pokémon's "
                          "evolution family side by side.")
        family.clicked.connect(lambda: self._edit_family_teaching(kind))
        row.addWidget(family)
        if kind == "TMHM":
            machines = QPushButton("TM/HM assignments…")
            machines.setToolTip("Which move each machine of this project "
                                "teaches: change, add or remove.")
            machines.clicked.connect(self._open_machine_assignments)
            row.addWidget(machines)
        layout.addLayout(row)
        table = QTableWidget(0, len(columns))
        table.setHorizontalHeaderLabels(columns)
        header = table.horizontalHeader()
        # Interactive, so a fill does not measure every row again and again.
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(len(columns) - 2,
                                    QHeaderView.ResizeMode.Stretch)
        header.setDefaultSectionSize(80)
        header.setToolTip("Click a title to sort by it; click again to "
                          "reverse.")
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.itemChanged.connect(self._teachable_item_changed)
        make_sortable(table)
        return bar, table

    def _edit_family_teaching(self, kind: str) -> None:
        """Go to the evolution family's compatibility table."""
        if getattr(self, "family_tab", None) is None:
            return
        tabs = self.family_tab.parentWidget()
        while tabs is not None and not isinstance(tabs, QTabWidget):
            tabs = tabs.parentWidget()
        if tabs is not None:
            tabs.setCurrentWidget(self.family_tab)
        self.family_tab.open_compatibility(
            "tm_hm_moves" if kind == "TMHM" else "tutor_moves")

    def _open_machine_assignments(self) -> None:
        """Which move each machine teaches. The window writes the project's
        files and reloads it, so pending edits are saved or dropped first."""
        root = (self.project_info or {}).get("dir")
        if not root:
            return
        if self.isWindowModified():
            QMessageBox.information(
                self, "TM/HM Assignments",
                "There are unsaved changes. Changing a machine rewrites the "
                "project's files and reloads the project, so save your work "
                "first (File > Save), or press F5 to drop it.")
            return
        from core.app_info import state_path
        from ui.dialogs.machine_assignments_dialog import (
            MachineAssignmentsDialog)
        MachineAssignmentsDialog(
            self, root, self._move_display_name, self._move_facts,
            self._family_move_combo, self._refresh_project,
            state_path("machine_backups")).exec()

    def _open_move_distribution(self) -> None:
        """Who learns every move of the project, and how."""
        from ui.dialogs.move_distribution_dialog import MoveDistributionDialog
        root = (self.project_info or {}).get("dir")
        if not root:
            return
        names = {}

        def load():
            from core.move_distribution import (build_rows, find_sources,
                                                move_numbers)
            from core.teaching import load_teaching
            self._flush_species_page_for_json()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                names.update({e.const: e.name for e in
                              self._species_json_entries()})
                pm = self.source_data.data["pokemon_moves"].data
                teach = load_teaching(root)
                return build_rows(
                    pm.get("moves") or {}, pm.get("species_moves") or {},
                    teach, find_sources(root, teach), move_numbers(root),
                    self._move_display_name,
                    self._move_facts)
            finally:
                QApplication.restoreOverrideCursor()

        old = getattr(self, "_distribution_dialog", None)
        if old is not None:
            old.close()
        self._distribution_dialog = MoveDistributionDialog(
            self, load, lambda sp: names.get(sp) or sp,
            self._open_species_from_family)
        self._distribution_dialog.show()

    def _setup_move_labels(self, table, layout) -> None:
        """Give *table* its Notes column, dropdown notes and the bar above it."""
        from core.move_labels import vanilla_labels
        from ui.delegates.move_label_delegate import MoveLabelDelegate, MoveNotesPanel
        notes_col = table.columnCount() - 1
        try:
            labels = vanilla_labels()
        except (OSError, ValueError):
            # Without its data file the app still edits moves, just unlabelled.
            logging.getLogger(__name__).exception("move labels unavailable")
            table.setColumnHidden(notes_col, True)
            return
        table._move_label_popup = MoveLabelDelegate(table, labels, self._move_stat_tags)
        table.setItemDelegateForColumn(notes_col, MoveLabelDelegate(
            table, labels, self._move_stat_tags, column_only=True))
        table.horizontalHeaderItem(notes_col).setTextAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        panel = MoveNotesPanel(
            table, labels.LEGEND_INTRO, labels.legend(), self._describe_move)
        table._move_notes_panel = panel
        panel.shown.connect(lambda: self._refresh_move_notes(table))
        panel.notes_toggled.connect(lambda _on: self._show_move_notes(table))
        self._show_move_notes(table)
        layout.addWidget(panel)

    def _show_move_notes(self, table) -> None:
        """Show or hide the notes of *table*, as its bar says."""
        on = table._move_notes_panel.notes_on()
        notes_col = table.columnCount() - 1
        table._move_label_popup.enabled = on
        table.setColumnHidden(notes_col, not on)
        header = table.horizontalHeader()
        header.setSectionResizeMode(notes_col, QHeaderView.ResizeMode.ResizeToContents)
        # With notes the move names keep to a column of their own, so the
        # notes start right beside them; without, they fill the table.
        header.setSectionResizeMode(notes_col - 1, QHeaderView.ResizeMode.Interactive
                                    if on else QHeaderView.ResizeMode.Stretch)
        if on:
            header.resizeSection(notes_col - 1, 240)
        for row in range(table.rowCount()):
            self._fit_move_popup(table, table.cellWidget(row, notes_col - 1))

    @staticmethod
    def _fit_move_popup(table, combo) -> None:
        if isinstance(combo, QComboBox):
            combo.view().setMinimumWidth(table._move_label_popup.popup_width(combo.font()))

    def _project_move(self, move: str) -> dict:
        """The open project's own entry for a move, edits included."""
        pm = (getattr(self.source_data, "data", None) or {}).get("pokemon_moves")
        info = ((getattr(pm, "data", None) or {}).get("moves") or {}).get(move)
        return info if isinstance(info, dict) else {}

    def _move_stat_tags(self, move: str) -> tuple:
        from core.move_labels import stat_tags
        return stat_tags(self._project_move(move))

    def _describe_move(self, move: str) -> tuple:
        """A move's name and its details: what it does here, when vanilla's
        species learn it and how vanilla hands it out."""
        from core.move_labels import vanilla_labels
        from ui.moves_tab_widget import _gen3_category
        info = self._project_move(move)
        category = description = ""
        if info:
            category = str(info.get("category") or "")
            if category:
                category = category.replace("DAMAGE_CATEGORY_", "").title()
            else:
                category = _gen3_category(str(info.get("type")), info.get("power"))
            description = (self.source_data.get_move_description(move)
                           or info.get("description") or "")
        return (self._move_display_name(move),
                *vanilla_labels().detail(move, info, category, str(description)))

    def _move_tooltip(self, move: str) -> str:
        """A move's details as hover text: type, category, power, accuracy,
        PP and effect as this project has them, then when vanilla's species
        learn it and how vanilla hands it out (its rarity) — the same texts
        as the learnset tables' details panel."""
        try:
            name, here, levels, sources = self._describe_move(move)
        except Exception:
            logging.getLogger(__name__).exception("move details failed")
            return ""
        parts = [name, here]
        if levels:
            parts += ["", "When vanilla's species learn it:", levels]
        if sources:
            parts += ["", "How vanilla hands it out:", sources]
        return "\n".join(p for p in parts if p is not None)

    def _plan_family_level_up(self) -> None:
        """The Moves tab's way to the family planner."""
        tabs = self.family_tab.parentWidget()
        while tabs is not None and not isinstance(tabs, QTabWidget):
            tabs = tabs.parentWidget()
        if tabs is not None:
            here = tabs.currentWidget()
            tabs.setCurrentWidget(self.family_tab)

            def plan():
                self.family_tab.plan_level_up()
                tabs.setCurrentWidget(here)        # back where it was opened
            QTimer.singleShot(0, plan)

    def _family_move_combo(self, current: str = "MOVE_NONE") -> QComboBox:
        """An editable, scroll-guarded move dropdown like a learnset row's:
        every move of the project, typed names committed or refused, and
        the move notes in its popup when they are available."""
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._attach_move_text_commit(combo, mark_modified=False)
        for m in self.learnset_move_options:
            combo.addItem(self._move_display_name(m), m)
        self._select_learnset_move(combo, current)
        try:
            from core.move_labels import vanilla_labels
            from ui.delegates.move_label_delegate import MoveLabelDelegate
            popup = MoveLabelDelegate(combo, vanilla_labels(),
                                      self._move_stat_tags)
            popup.set_moves((self._move_display_name(m), m)
                            for m in self.learnset_move_options)
            combo.setItemDelegate(popup)
            combo.view().setMinimumWidth(popup.popup_width(combo.font()))
        except (OSError, ValueError):
            logging.getLogger(__name__).exception("move labels unavailable")
        combo.currentIndexChanged.connect(
            lambda *_: combo.setToolTip(
                self._move_tooltip(combo.currentData() or "")))
        combo.setToolTip(self._move_tooltip(combo.currentData() or ""))
        self._guard_wheel(combo)
        return combo

    # ── Egg Species (optional engine table: core/egg_species.py) ──────────
    def _build_egg_species_row(self) -> None:
        """A row in the Breeding box: what this species' eggs hatch as. It
        is only editable when the project's GetEggSpecies reads an Egg
        Species table; otherwise it explains what the project does."""
        from core.egg_species import EggSpeciesModel
        self._egg_model = EggSpeciesModel()
        self._egg_root = None
        self._egg_current = ""
        box = self.ui.groupBox_gender
        combo = QComboBox(box)
        combo.setObjectName("egg_species")
        # The same species list as the evolution target dropdown.
        combo.setModel(self.ui.evo_species.model())
        combo.activated.connect(self._on_egg_species_chosen)
        self._guard_wheel(combo)
        btn = QPushButton("Set up…", box)
        btn.setToolTip(
            "Give this project an Egg Species table: GetEggSpecies then reads "
            "one chosen species per Pokémon instead of stepping back through "
            "the evolution table. You review the starting choices (from the "
            "Evo Family stages) before anything is written.")
        btn.clicked.connect(self._open_egg_species_setup)
        row = QHBoxLayout()
        row.addWidget(combo, 1)
        row.addWidget(btn)
        lbl = QLabel("Egg species:", box)
        self.ui.formLayout_gender.addRow(lbl, row)
        self._egg_combo, self._egg_btn, self._egg_lbl = combo, btn, lbl
        self._show_egg_species("")

    def _load_egg_species(self, keep_edits: bool = True) -> None:
        """Read the project's table again (project load, F5, after a save).
        Unsaved edits are kept only after a save that could not write them,
        in the same project."""
        model = getattr(self, "_egg_model", None)
        if model is None:
            return
        root = str((self.project_info or {}).get("dir") or "")
        keep = keep_edits and root == self._egg_root and model.dirty()
        if not keep:
            model.load(root)
        self._egg_root = root
        if getattr(self, "source_data", None) is not None:
            from core.egg_species import attach
            attach(self.source_data, model)
        self._show_egg_species(self._egg_current)

    def _show_egg_species(self, const: str) -> None:
        combo = getattr(self, "_egg_combo", None)
        if combo is None:
            return
        from core import egg_species as es
        model = self._egg_model
        self._egg_current = const or ""
        st = model.status
        with QSignalBlocker(combo):
            if model.editable and const:
                target = model.egg_species(const)
                i = combo.findData(target)
                combo.setCurrentIndex(i)
                combo.setPlaceholderText(
                    "" if i >= 0 else f"{target} (not in this project)")
            else:
                combo.setCurrentIndex(-1)
                combo.setPlaceholderText({
                    es.NOT_INSTALLED: "Stock rule: from the evolution table",
                    es.PARTIAL: "Egg Species table unreadable",
                }.get(st.state, "" if model.editable
                      else "Decided by this project's own code"))
        combo.setEnabled(model.editable and bool(const))
        self._egg_btn.setVisible(st.state == es.NOT_INSTALLED)
        if model.editable:
            tip = ("What an egg decided by this Pokémon hatches as (it "
                   "decides when it is the mother, or when the other parent "
                   "is the Ditto-like species). Saved with File → Save into "
                   "src/data/pokemon/egg_species.h. Choosing the Pokémon "
                   "itself removes its entry: it hatches as itself.\n\n"
                   "Compatibility, gender, the Ditto rule, incense and egg "
                   "moves are not affected.")
        elif st.state == es.NOT_INSTALLED:
            tip = ("This project uses stock breeding: an egg's species is "
                   "found by stepping back through the evolution table (any "
                   "row counts, devolutions included). Nothing needs "
                   "setting up. To choose it per Pokémon instead, click "
                   "Set up….")
        else:
            tip = st.detail
        combo.setToolTip(tip)
        self._egg_lbl.setToolTip(tip)

    def _on_egg_species_chosen(self, index: int) -> None:
        const = self._egg_current
        target = self._egg_combo.itemData(index)
        if not const or not target:
            return
        try:
            changed = self._egg_model.set(const, target)
        except ValueError as e:
            QMessageBox.warning(self, "Egg species", str(e))
            self._show_egg_species(const)
            return
        self._egg_combo.setPlaceholderText("")
        if changed:
            self._on_species_field_edited()

    def _open_egg_species_setup(self) -> None:
        from core import egg_species as es
        from core.family_config import (FamilyConfig, FamilyConfigStore,
                                        network_from_manager)
        from ui.dialogs.egg_species_setup_dialog import ask
        root = str((self.project_info or {}).get("dir") or "")
        if not root or self.source_data is None:
            return
        st = es.status(root)
        if st.state != es.NOT_INSTALLED:
            QMessageBox.information(self, "Egg Species table", st.detail)
            self._load_egg_species()
            return
        try:
            self._flush_species_page_for_json()
        except Exception:
            logging.exception("species page flush before egg setup failed")
        ft = getattr(self, "family_tab", None)
        config = getattr(ft, "_config", None)
        if config is None:
            config = FamilyConfigStore(root).load() or FamilyConfig()
        net = network_from_manager(self.source_data, config)
        names = {sp: net.display(sp) for sp in net.species}
        mapping = ask(self, net, es.starting_mappings(net), names)
        if mapping is None:
            return
        try:
            summary = es.install(root, mapping, order=net.species)
        except (es.EggPatchError, OSError) as e:
            QMessageBox.warning(self, "Egg Species table",
                                f"Nothing was changed.\n\n{e}")
            return
        self.log(summary.splitlines()[0])
        self._load_egg_species(keep_edits=False)
        if ft is not None:
            ft.load(root, keep_edits=True)
        QMessageBox.information(self, "Egg Species table", summary)

    # ── Egg Species warnings: edits that leave the table out of step ──────
    def _on_egg_species_changed_elsewhere(self) -> None:
        """The Evo Family tab's egg warning changed some settings."""
        self._show_egg_species(getattr(self, "_egg_current", ""))
        self._on_family_settings_edited()

    def _egg_name(self, const: str) -> str:
        name = self._evo_species_label(const) if const else ""
        return (name or const or "?").strip()

    def _egg_tree_items(self) -> list:
        tree = self.ui.evolutions
        return [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                if tree.topLevelItem(i).text(0) != "Add New Evolution..."]

    @staticmethod
    def _egg_row_target(item) -> str:
        t = item.data(0, Qt.ItemDataRole.UserRole) if hasattr(
            item, "data") else None
        return (t if isinstance(t, str) and t.strip()
                else item.text(0)).strip()

    def _egg_tree_rows(self) -> list:
        """The evolution rows the Evolutions page shows (unsaved included),
        only as far as families need them: target and method."""
        return [{"targetSpecies": self._egg_row_target(it),
                 "method": it.data(1, Qt.ItemDataRole.UserRole),
                 "param": it.text(2)} for it in self._egg_tree_items()]

    def _egg_check_context(self):
        """(model, network, family config, known species) when the open
        project's engine reads an Egg Species table, else None — a project
        with stock breeding is never asked anything."""
        model = getattr(self, "_egg_model", None)
        if model is None or not model.editable or self.source_data is None:
            return None
        from core.family_config import (FamilyConfig, FamilyConfigStore,
                                        network_from_manager)
        ft = getattr(self, "family_tab", None)
        config = getattr(ft, "_config", None)
        if config is None:
            root = str((self.project_info or {}).get("dir") or "")
            config = FamilyConfigStore(root).load() or FamilyConfig()
        net = network_from_manager(self.source_data, config)
        data = self.source_data.get_pokemon_data() or {}
        known = {k for k in data if isinstance(k, str)}
        for entry in data.values():
            if isinstance(entry, dict) and isinstance(entry.get("forms"),
                                                      dict):
                known.update(k for k in entry["forms"] if isinstance(k, str))
        return model, net, config, known

    def _egg_review(self, before, after, change_text, net, model, config, *,
                    cancel_label="Cancel my edit", saved_now=False):
        from ui.dialogs.egg_species_review_dialog import KEEP, UPDATE, review
        names = {s: self._egg_name(s) for s in net.species}
        choice = review(self, before, after, change_text, model, config,
                        names, lambda s: self._species_list_icon(s, None),
                        net.species, cancel_label=cancel_label,
                        saved_now=saved_now)
        if choice == KEEP and getattr(self, "family_tab", None) is not None:
            self.family_tab.mark_settings_edited()
        elif choice == UPDATE:
            self._show_egg_species(getattr(self, "_egg_current", ""))
            self._on_species_field_edited()
        return choice

    def _egg_review_evolutions(self, before_rows, after_rows,
                               change_text) -> bool:
        """Ask when changing the shown species' evolution rows from
        *before_rows* to *after_rows* leaves Egg Species settings out of step
        with their families. False means the user cancelled the edit."""
        try:
            ctx = self._egg_check_context()
            if ctx is None:
                return True
            from core import egg_species as es
            from ui.dialogs.egg_species_review_dialog import CANCEL
            model, net, config, known = ctx
            me = getattr(self, "_evo_species_shown", "") or ""
            mapping, kept = model.mapping(), config.egg_kept()
            before = es.egg_issues(es.network_with(
                net, evolutions={me: before_rows}), mapping, kept, known)
            after = es.egg_issues(es.network_with(
                net, evolutions={me: after_rows}), mapping, kept, known)
            return self._egg_review(before, after, change_text, net, model,
                                    config) != CANCEL
        except Exception:
            logging.exception("Egg Species check of an evolution edit failed")
            return True

    def _egg_note_target_change(self, item, target: str) -> None:
        """An existing evolution row's target is changing: remember what it
        was, to check once the new target is picked."""
        if self._loading_depth > 0:
            return
        old = self._egg_row_target(item)
        pend = getattr(self, "_egg_pending_target", None)
        if pend is not None and pend[0] is item:
            return              # keep the target it had before this edit
        if target != old:
            self._egg_pending_target = (item, old, self._egg_tree_rows())

    def _egg_check_pending_target(self) -> None:
        pend = self.__dict__.pop("_egg_pending_target", None)
        if pend is None:
            return
        item, old, before = pend
        try:
            if item not in self._egg_tree_items():
                return           # another species is shown now
            new = self._egg_row_target(item)
        except RuntimeError:
            return               # the row was deleted
        if new == old:
            return
        me = getattr(self, "_evo_species_shown", "") or ""
        if self._egg_review_evolutions(
                before, self._egg_tree_rows(),
                f"You changed the evolution {self._egg_name(me)} → "
                f"{self._egg_name(old)} to {self._egg_name(me)} → "
                f"{self._egg_name(new)}. That can move Pokémon between "
                "families."):
            return
        item.setText(0, self._evo_species_label(old))
        item.setData(0, Qt.ItemDataRole.UserRole, old)
        with QSignalBlocker(self.ui.evo_species):
            self._show_evo_row_species(item)

    def _egg_review_deletion(self, const: str):
        """Before *const* is deleted: ask about Egg Species settings that
        name it (the game would not build with them) or whose family it
        changes. Returns True when there is nothing to ask, False when the
        user cancelled, else the table as it was before the answer (to put
        back if the deletion fails)."""
        try:
            ctx = self._egg_check_context()
            if ctx is None:
                return True
            import copy
            from core import egg_species as es
            from ui.dialogs.egg_species_review_dialog import CANCEL, UPDATE
            model, net, config, known = ctx
            mapping, kept = model.mapping(), config.egg_kept()
            before = es.egg_issues(net, mapping, kept, known)
            after = es.egg_issues(es.network_with(net, without=[const]),
                                  mapping, kept, known - {const})
            if not es.new_issues(before, after):
                return True
            undo = copy.deepcopy(model.table)
            choice = self._egg_review(
                before, after,
                f"You are deleting {self._egg_name(const)}. Egg Species "
                "settings that name it would stop the game building, and "
                "Pokémon in its family may now belong to a different one.",
                net, model, config, cancel_label="Cancel the deletion",
                saved_now=True)
            if choice == CANCEL:
                return False
            return undo if choice == UPDATE else True
        except Exception:
            logging.exception("Egg Species check of a deletion failed")
            return True

    def _attach_move_labels(self, table, combo) -> None:
        """Label the dropdown entries of a row, and its Notes cell."""
        popup = getattr(table, "_move_label_popup", None)
        if popup is None:
            return
        if table.rowCount() <= 1:       # once per list; every row has the same names
            popup.set_moves((self._move_display_name(m), m)
                            for m in self.learnset_move_options)
        combo.setItemDelegate(popup)
        self._fit_move_popup(table, combo)
        table._move_notes_panel.watch(combo)
        combo.currentIndexChanged.connect(
            lambda *_: self._refresh_move_notes(table, combo))
        self._refresh_move_notes(table, combo)

    def _refresh_move_notes(self, table, only=None) -> None:
        """Point the Notes cell of each row (or of the row holding the
        dropdown *only*) at the move it holds, and the open details too."""
        if getattr(table, "_move_notes_panel", None) is None:
            return
        notes_col = table.columnCount() - 1
        for row in range(table.rowCount()):
            if only is not None and table.cellWidget(row, notes_col - 1) is not only:
                continue
            move = table._move_notes_panel.move_in_row(row)
            tags = table._move_label_popup.tags_for(move)
            item = QTableWidgetItem(" \u00b7 ".join(t.text for t in tags))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setData(Qt.ItemDataRole.UserRole, move)
            table.setItem(row, notes_col, item)
        table._move_notes_panel.refresh()

    def _learnset_clear_button(self, table, kind: str) -> QPushButton:
        button = QPushButton("Clear All")
        button.clicked.connect(lambda: self._learnset_clear(table, kind))
        return button

    def _learnset_clear(self, table, kind: str) -> None:
        """Empty one move list of the open species, once the user agrees."""
        count = table.rowCount()
        if not count:
            return
        answer = QMessageBox.question(
            self, f"Clear {kind} moves",
            f"Remove all {count} {kind} moves of this species, so you can add "
            "your own?\n\nIts other move lists and every other species stay as "
            "they are. Nothing is written to your project until you save.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        table.setRowCount(0)
        self._refresh_move_notes(table)
        self.setWindowModified(True)

    def _add_learnset_reorder(self, table, hbox, note: str) -> None:
        """Move Up / Move Down buttons, and dragging a row by its number.

        Every cell is a number box or a move dropdown, so Qt's own row drag
        cannot carry them. A move swaps what the rows HOLD instead (the same
        values the save reads), which keeps the widgets and their wiring.
        """
        up = QPushButton("\u25b2 Move Up")
        down = QPushButton("\u25bc Move Down")
        for b in (up, down):
            b.setToolTip(note + " You can also drag a row by its number.")
        up.clicked.connect(lambda: self._learnset_step_row(table, -1))
        down.clicked.connect(lambda: self._learnset_step_row(table, 1))
        hbox.addWidget(up)
        hbox.addWidget(down)
        header = table.verticalHeader()
        header.setSectionsMovable(True)
        header.setToolTip("Drag a row number up or down to move that move.")
        header.sectionMoved.connect(
            lambda _logical, old, new, t=table:
            self._learnset_header_dragged(t, old, new))

    @staticmethod
    def _learnset_row_values(table, row: int) -> list:
        """What one learnset row holds, read exactly as the save reads it."""
        out = []
        for col in range(table.columnCount()):
            w = table.cellWidget(row, col)
            if isinstance(w, QSpinBox):
                out.append(w.value())
            elif isinstance(w, QComboBox):
                out.append((w.currentData() or w.currentText() or "").strip())
            else:
                out.append(None)
        return out

    def _learnset_put_row_values(self, table, row: int, values: list) -> None:
        for col, val in enumerate(values):
            w = table.cellWidget(row, col)
            if isinstance(w, QSpinBox) and val is not None:
                w.setRange(w.minimum(), max(w.maximum(), int(val)))
                w.setValue(int(val))
            elif isinstance(w, QComboBox) and val is not None:
                # The same chooser the load uses, so a constant this project
                # does not define is carried along, never turned into another
                # move.
                self._select_learnset_move(w, val)

    def _learnset_move_row(self, table, src: int, dst: int) -> bool:
        """Move row *src* to position *dst*; the rows between shift by one."""
        n = table.rowCount()
        if not (0 <= src < n and 0 <= dst < n) or src == dst:
            return False
        rows = [self._learnset_row_values(table, r) for r in range(n)]
        rows.insert(dst, rows.pop(src))
        for r in range(min(src, dst), max(src, dst) + 1):
            self._learnset_put_row_values(table, r, rows[r])
        self.setWindowModified(True)
        return True

    def _learnset_step_row(self, table, delta: int) -> None:
        """Move Up / Move Down: the chosen row by one place."""
        if table is None:
            return
        had_selection = bool(table.selectedIndexes())
        row = self._focused_row(table)
        if row < 0 or not self._learnset_move_row(table, row, row + delta):
            return
        dst = row + delta
        if had_selection:
            table.selectRow(dst)
        else:
            w = table.cellWidget(dst, 1)     # the move dropdown
            if w is not None:
                w.setFocus()
        table.scrollTo(table.model().index(dst, 0))

    def _learnset_header_dragged(self, table, old: int, new: int) -> None:
        """A row number was dragged from *old* to *new* (visual places).

        The header's own move is put back first, so the rows the save reads
        stay in screen order, then the row's contents move instead.
        """
        header = table.verticalHeader()
        with QSignalBlocker(header):
            header.moveSection(new, old)
        if self._learnset_move_row(table, old, new):
            table.selectRow(new)

    def _learnset_set_cell_widget(self, table, row: int, col: int, widget) -> None:
        """setCellWidget wrapper — sets _table_row property for focus-based removal."""
        widget.setProperty("_table_row", row)
        table.setCellWidget(row, col, widget)

    def _guard_wheel(self, *widgets) -> None:
        """Install the SHARED scroll guard on widgets built at runtime.

        `install_scroll_guard_recursive(self)` in __init__ is a one-time sweep:
        it only reaches widgets that already exist at that moment. The learnset
        tables build a spin box and a combo per ROW, per species, long after the
        sweep has run — so those were unguarded, and one wheel notch over the
        Level-Up list silently changed a move or a level. The save reads those
        widgets back as the ONLY record of the learnset, so the wrong data went
        straight into the game.

        This is deliberately the same `install_scroll_guard` the rest of the app
        uses (value never changes on the wheel, and the event still reaches the
        scroll area so the page scrolls) — not a second mechanism.
        """
        from ui.custom_widgets.scroll_guard import install_scroll_guard
        for w in widgets:
            if w is not None:
                install_scroll_guard(w)

    def _level_up_add_row(self) -> None:
        table = self._level_up_table
        row = table.rowCount()
        table.insertRow(row)
        spin = QSpinBox()
        spin.setRange(0, 100)
        spin.setValue(1)
        spin.valueChanged.connect(lambda *_: self.setWindowModified(True))
        self._learnset_set_cell_widget(table, row, 0, spin)
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._attach_move_text_commit(combo)   # F3
        for m in self.learnset_move_options:
            combo.addItem(self._move_display_name(m), m)
        self._select_learnset_move(combo, "MOVE_NONE")
        combo.currentTextChanged.connect(lambda *_: self.setWindowModified(True))
        self._learnset_set_cell_widget(table, row, 1, combo)
        self._attach_move_labels(table, combo)
        self._guard_wheel(spin, combo)
        table.scrollToBottom()
        self.setWindowModified(True)

    @staticmethod
    def _focused_row(table) -> int:
        """Return the row that currently has focus via a cell widget, or -1."""
        # First check normal table selection
        sel_rows = sorted({idx.row() for idx in table.selectedIndexes()}, reverse=True)
        if sel_rows:
            return sel_rows[0]
        # Fall back: find which cell widget has focus via _table_row property
        try:
            app = QApplication.instance()
            if app is None:
                return -1
            fw = app.focusWidget()
            # Walk up from the focus widget — it might be a child of the cell widget
            # (e.g. the line-edit inside a QComboBox)
            w = fw
            while w is not None:
                row = w.property("_table_row")
                if row is not None:
                    return int(row)
                w = w.parent()
        except Exception:
            pass
        return -1

    def _show_level_up_limits(self) -> None:
        """Say when the open project's game would not read the whole list."""
        from core import learnset_limits
        table = self._level_up_table
        moves = [str(self._learnset_row_values(table, row)[1])
                 for row in range(table.rowCount())]
        found = (learnset_limits.notes(moves, self._level_up_readers)
                 if self._level_up_readers else [])
        self._level_up_limit_note.setText(" ".join(found))
        self._level_up_limit_note.setVisible(bool(found))

    def _level_up_remove_row(self) -> None:
        table = self._level_up_table
        row = self._focused_row(table)
        if row >= 0:
            table.removeRow(row)
            self.setWindowModified(True)

    def _egg_add_row(self) -> None:
        table = self._egg_table
        row = table.rowCount()
        table.insertRow(row)
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self._attach_move_text_commit(combo)   # F3
        for m in self.learnset_move_options:
            combo.addItem(self._move_display_name(m), m)
        self._select_learnset_move(combo, "MOVE_NONE")
        combo.currentTextChanged.connect(lambda *_: self.setWindowModified(True))
        self._learnset_set_cell_widget(table, row, 0, combo)
        self._attach_move_labels(table, combo)
        self._guard_wheel(combo)
        table.scrollToBottom()
        self.setWindowModified(True)

    def _egg_remove_row(self) -> None:
        table = self._egg_table
        row = self._focused_row(table)
        if row >= 0:
            table.removeRow(row)
            self.setWindowModified(True)

    def _teachable_item_changed(self, item) -> None:
        if item.column() == 0:
            self.setWindowModified(True)

    def _tutor_apply_filter(self) -> None:
        self._filter_teachable(getattr(self, "_tutor_table", None),
                               getattr(self, "_tutor_filter", None))

    def _tutor_set_all_checked(self, checked: bool) -> None:
        self._check_teachable(getattr(self, "_tutor_table", None), checked)

    def _tmhm_apply_filter(self) -> None:
        self._filter_teachable(getattr(self, "_tmhm_table", None),
                               getattr(self, "_tmhm_filter", None))

    def _tmhm_set_all_checked(self, checked: bool) -> None:
        self._check_teachable(getattr(self, "_tmhm_table", None), checked)

    def _filter_teachable(self, table, bar) -> None:
        """Show the rows the filter bar accepts. Applied again after the list
        is refilled, so it stays while you go from species to species."""
        if table is None or bar is None:
            return
        for row in range(table.rowCount()):
            box = table.item(row, 0)
            texts = [table.item(row, c).text()
                     for c in range(1, table.columnCount() - 1)
                     if table.item(row, c) is not None]
            kind, category = box.data(self._TEACH_FACTS_ROLE) or ("", "")
            table.setRowHidden(row, not bar.accepts(
                texts, kind, category,
                box.checkState() == Qt.CheckState.Checked))

    def _check_teachable(self, table, checked: bool) -> None:
        """Tick or untick every row SHOWN, so a search or filter narrows what
        a button changes."""
        if table is None:
            return
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        changed = False
        with QSignalBlocker(table):
            for row in range(table.rowCount()):
                item = table.item(row, 0)
                if (not table.isRowHidden(row) and item is not None
                        and item.checkState() != state):
                    item.setCheckState(state)
                    changed = True
        if changed:
            table.viewport().update()
            self.setWindowModified(True)

    # On the tick box of a teaching list: its code or move, the move it
    # stands for, and its (type, category).
    _TEACH_MOVE_ROLE = int(Qt.ItemDataRole.UserRole) + 1
    _TEACH_FACTS_ROLE = int(Qt.ItemDataRole.UserRole) + 2

    def _move_facts(self, move: str) -> tuple:
        """(type constant, type name, category name) of a project move."""
        from ui.moves_tab_widget import move_facts
        return move_facts(self._project_move(move))

    def _fill_teachable(self, table, bar, rows, checked) -> None:
        """One row per (code, move) of *rows*; ticked when its code is in
        *checked*. *code* is the machine, or the move itself for a tutor."""
        from core.teaching import machine_sort_key
        from ui.teachable_filter import SortItem, apply_sort
        types, categories = {}, set()
        with QSignalBlocker(table):
            table.setRowCount(0)
            table.setRowCount(len(rows))
            for row, (code, move) in enumerate(rows):
                kind, kind_name, category = self._move_facts(move)
                if kind:
                    types[kind] = kind_name
                if category:
                    categories.add(category)
                box = SortItem()
                box.setFlags(Qt.ItemFlag.ItemIsUserCheckable
                             | Qt.ItemFlag.ItemIsEnabled)
                box.setCheckState(Qt.CheckState.Checked if code in checked
                                  else Qt.CheckState.Unchecked)
                box.setData(Qt.ItemDataRole.UserRole, code)
                box.setData(self._TEACH_MOVE_ROLE, move)
                box.setData(self._TEACH_FACTS_ROLE, (kind, category))
                cells = [box]
                if code != move:
                    cells.append(SortItem(code, machine_sort_key(code)))
                cells += [SortItem(kind_name), SortItem(category),
                          SortItem(self._move_display_name(move) if move else "")]
                cells[-1].setData(Qt.ItemDataRole.UserRole, move)
                for col, cell in enumerate(cells):
                    if col:
                        cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    table.setItem(row, col, cell)
            apply_sort(table)
        if bar is not None:
            bar.set_choices(sorted((n, t) for t, n in types.items()),
                            sorted(categories))
        self._refresh_move_notes(table)
        for col in range(table.columnCount() - 2):
            table.resizeColumnToContents(col)

    def _warn_unlisted_tutor_moves(self) -> None:
        """On project load: list per-species tutor assignments whose move is not
        in the project's tutor list (e.g. left by an older free-form
        Tutor editor, or a table edited by hand).

        Nothing is changed. The assignments stay in the project data and are
        saved back as they are; the learnset header writers already leave them
        out of tutor_learnsets.h (a move with no TUTOR_MOVE_* constant would
        not build), so they are kept but not compiled. The notice is
        non-blocking and appears once per project open. When the tutor table
        cannot be read at all, nothing is reported -- an unreadable table is
        not evidence that every move is invalid."""
        if not getattr(self, "source_data", None):
            return
        try:
            self._refresh_learnset_option_cache()
        except Exception:
            return
        valid = set(getattr(self, "learnset_tutor_moves", []) or [])
        if not valid:
            return  # no readable tutor table in this project -> nothing to check against
        pm = getattr(self.source_data, "data", {}).get("pokemon_moves")
        species_map = getattr(pm, "data", {}).get("species_moves") if pm is not None else None
        if not isinstance(species_map, dict):
            return
        unlisted = []  # (species_const, move_const)
        for sp, entries in species_map.items():
            if not isinstance(entries, list):
                continue
            for e in entries:
                if (isinstance(e, dict)
                        and str(e.get("method") or "").upper() == "TUTOR"
                        and str(e.get("move") or "") not in valid):
                    unlisted.append((sp, str(e.get("move") or "")))
        if not unlisted:
            return
        logging.getLogger(__name__).warning(
            "%d tutor assignment(s) not in the project's tutor table (kept, not "
            "compiled): %s", len(unlisted),
            ", ".join(f"{sp}:{mv}" for sp, mv in unlisted))
        lines = [
            f"\u2022 {self._move_display_name(mv)}  "
            f"({sp[len('SPECIES_'):] if sp.startswith('SPECIES_') else sp})"
            for sp, mv in unlisted[:30]
        ]
        extra = len(unlisted) - 30
        if extra > 0:
            lines.append(f"\u2026and {extra} more.")
        text = (
            f"{len(unlisted)} move-tutor assignment(s) in this project use a move "
            f"that is not in the project's tutor list:\n\n"
            + "\n".join(lines)
            + "\n\nThey have been KEPT in your data and nothing was changed. They are "
            "left out when the tutor learnsets are written, because the game cannot "
            "build a tutor move that has no entry in the tutor table. To use one, add "
            "the move to the tutor table; to drop one, remove it from the species."
        )

        def _show():
            try:
                box = QMessageBox(QMessageBox.Icon.Warning,
                                  "Move tutors not in the tutor table", text,
                                  QMessageBox.StandardButton.Ok, self)
                box.setWindowModality(Qt.WindowModality.NonModal)
                box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
                self._unlisted_tutor_notice = box
                box.show()
            except Exception:
                logging.getLogger(__name__).exception("tutor notice failed")
        try:
            QTimer.singleShot(0, _show)
        except Exception:
            _show()

    def _refresh_learnset_option_cache(self) -> None:
        """Build option lists for all 4 learnset editor tabs.

        Results are cached until _learnset_cache_valid is False (set on every
        new data load) so repeated species switches don't re-scan all moves.
        """
        if not self.source_data:
            self.learnset_move_options = []
            self.learnset_tmhm_options = []
            self.learnset_tmhm_move_map = {}
            self.learnset_tutor_moves = []
            self._learnset_cache_valid = False
            return
        if getattr(self, "_learnset_cache_valid", False):
            return  # cache is still fresh

        try:
            moves_map = self.source_data.get_pokemon_moves() or {}
        except Exception:
            moves_map = {}
        move_keys = sorted(moves_map.keys()) if isinstance(moves_map, dict) else []
        if "MOVE_NONE" not in move_keys:
            move_keys.insert(0, "MOVE_NONE")
        self.learnset_move_options = move_keys
        self.learnset_moves_map = moves_map  # kept for display-name lookup

        # Every machine and tutor move the project has, compatible or not, read
        # from its own tables (nothing about their number is assumed).
        from core.teaching import TeachingData, load_teaching, machine_sort_key
        proj = (self.project_info or {}).get("dir")
        try:
            teach = load_teaching(proj) if proj else TeachingData(root="")
        except Exception:
            logging.getLogger(__name__).exception(
                "TM/HM and tutor data could not be read")
            teach = TeachingData(root="")
        tmhm_map = teach.move_of        # "TM06" -> "MOVE_TOXIC"
        # A machine only a species' stored entry knows is still shown.
        try:
            pm = getattr(self.source_data, "data", {}).get("pokemon_moves")
            species_map = (getattr(pm, "data", None) or {}).get("species_moves") or {}
            for entries in species_map.values():
                for entry in entries or []:
                    code = str(entry.get("value") or "").strip().upper()
                    move = str(entry.get("move") or "").strip()
                    if (str(entry.get("method") or "").upper() in {"TM", "HM"}
                            and code and move):
                        tmhm_map.setdefault(code, move)
        except Exception:
            logging.getLogger(__name__).exception("stored machines not read")
        self.learnset_tmhm_options = sorted(tmhm_map, key=machine_sort_key)
        self.learnset_tmhm_move_map = tmhm_map
        self.learnset_tutor_moves = list(teach.tutor_moves)
        try:
            from core.learnset_limits import read_limits
            self._level_up_readers = read_limits(proj) if proj else None
        except Exception:
            self._level_up_readers = None
            logging.getLogger(__name__).exception("learnset readers not read")
        self._learnset_cache_valid = True

    # Marker shown on a learnset row whose move constant this project does
    # not define. The row stays selectable and the ORIGINAL constant is kept
    # as the item's data, so saving writes back what was there.
    _UNRESOLVED_MOVE_PREFIX = "⚠ "

    def _select_learnset_move(self, combo, move_const: str):
        """Point *combo* at *move_const*, preserving it if unknown.

        Finding F4. This used to be::

            idx = combo.findData(move_const)
            combo.setCurrentIndex(idx if idx >= 0 else 0)

        Index 0 is not a neutral fallback. The option list is
        `sorted(moves_map.keys())` with MOVE_NONE inserted only if missing —
        and it is never missing — so index 0 is MOVE_ABSORB and MOVE_NONE sits
        at 195. A learnset entry naming a move the project no longer has
        therefore loaded as Absorb, and the next save wrote Absorb into that
        species' learnset. The real move was gone with nothing said.

        Substituting MOVE_NONE instead would be no better: the save SKIPS rows
        whose move is MOVE_NONE, so that turns "wrong move written" into "row
        silently deleted".

        So an unknown constant is PRESERVED. A marked entry carrying it as its
        data is added to this combo, which keeps the value intact through the
        round trip and shows the user that something needs attention.

        Returns the unresolved constant, or None when it resolved normally.
        """
        if not move_const:
            move_const = "MOVE_NONE"
        idx = combo.findData(move_const)
        if idx >= 0:
            combo.setCurrentIndex(idx)
            return None
        # Not in this project — keep it rather than choosing for the user.
        combo.addItem(f"{self._UNRESOLVED_MOVE_PREFIX}{move_const} "
                      f"(not in this project)", move_const)
        combo.setCurrentIndex(combo.count() - 1)
        return move_const

    def _attach_move_text_commit(self, combo, mark_modified: bool = True
                                 ) -> None:
        """Make a typed move name commit, or visibly not stick.

        Finding F3. These combos are editable with InsertPolicy.NoInsert, so
        the UI invites typing — but typing does not move `currentIndex`, and
        the save reads `(currentData() or currentText())`. Measured with real
        key events: pressing RETURN committed correctly, while Tab and
        clicking away left the OLD move selected and silently threw the typed
        one away. A box that accepts a value on one exit path and discards it
        on two others is worse than one that never accepted typing at all.

        `editingFinished` covers Return AND focus-out, so Return keeps working
        through the SAME resolution routine rather than a second, divergent
        one. Choosing a completion with the mouse sets the line edit's text
        first, so that path resolves here too.

        Text matching nothing is REFUSED, not guessed at: the box snaps back
        to what is actually selected, so the user can see the edit did not
        take rather than believing a typo was saved.
        """
        line = combo.lineEdit()
        if line is None:
            return

        def _commit():
            typed = (combo.currentText() or "").strip()
            if not typed:
                combo.setCurrentIndex(combo.currentIndex())
                return
            idx = combo.findText(typed, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                if idx != combo.currentIndex():
                    combo.setCurrentIndex(idx)
                    if mark_modified:
                        self.setWindowModified(True)
                return
            # No such move — restore what is actually selected.
            current = combo.itemText(combo.currentIndex())
            if typed != current:
                combo.setCurrentText(current)
                logging.info(
                    "Learnset: %r does not match any move in this project; "
                    "the row was left on %r.", typed, current)

        line.editingFinished.connect(_commit)

    def _note_unresolved_move(self, species: str, move_const) -> None:
        """Record an unresolved learnset move so the user can be told once."""
        if not move_const:
            return
        store = getattr(self, "_unresolved_learnset_moves", None)
        if store is None:
            store = self._unresolved_learnset_moves = {}
        key = species or "(unknown species)"
        known = store.setdefault(move_const, set())
        if key not in known:
            known.add(key)
            # Not silent: the row itself carries the ⚠ marker, and this
            # records it for the log file. Deliberately not a modal — this
            # fires while browsing species, and a dialog per selection would
            # train the user to dismiss it without reading.
            logging.warning(
                "Learnset: %s refers to %s, which this project does not "
                "define. The value has been preserved, not replaced.",
                key, move_const)

    def _move_display_name(self, const: str) -> str:
        """Return a human-readable name for a move constant (e.g. 'Tackle' for 'MOVE_TACKLE')."""
        data = getattr(self, "learnset_moves_map", {}).get(const, {})
        name = (data.get("name") or "").strip()
        if name:
            return name
        return const.replace("MOVE_", "").replace("_", " ").title()

    def _populate_combo(self, combo: QComboBox, options: list[str], current: str, *, uppercase: bool = False, editable: bool | None = None) -> None:
        """Populate a combo box while preserving the current value."""

        if editable is not None:
            combo.setEditable(editable)
        combo.blockSignals(True)
        combo.clear()
        for option in options:
            combo.addItem(option)
        cur_text = (current or "").strip()
        if uppercase:
            cur_text = cur_text.upper()
        found_index = -1
        if cur_text:
            match_flag = getattr(getattr(Qt, "MatchFlag", None), "MatchFixedString", None)
            try:
                if match_flag is not None:
                    found_index = combo.findText(cur_text, match_flag)
                else:
                    found_index = combo.findText(cur_text)
            except TypeError:
                try:
                    found_index = combo.findText(cur_text)
                except Exception:
                    found_index = -1
            except AttributeError:
                found_index = -1
            if found_index == -1:
                combo.insertItem(0, cur_text)
        if cur_text:
            combo.setCurrentText(cur_text)
        elif options:
            combo.setCurrentIndex(0)
        combo.blockSignals(False)

    def _sync_learnset_item(self, row: int, column: int, text: str | None = None) -> None:
        """Ensure the underlying table item mirrors the widget's value."""

        table = self._get_species_moves_table()
        if table is None:
            return
        if text is None:
            text = self._get_learnset_cell_text(table, row, column)
        if text is None:
            text = ""
        item = table.item(row, column)
        if item is None:
            item = QTableWidgetItem(str(text))
            table.setItem(row, column, item)
        else:
            item.setText(str(text))

    def _get_learnset_cell_text(self, table, row: int, column: int) -> str:
        widget_getter = getattr(table, "cellWidget", None)
        widget = widget_getter(row, column) if callable(widget_getter) else None
        if isinstance(widget, QComboBox):
            return widget.currentText().strip()
        if isinstance(widget, QSpinBox):
            return str(widget.value())
        if isinstance(widget, QLineEdit):
            return widget.text().strip()
        item = table.item(row, column)
        return item.text().strip() if item else ""

    def _learnset_combo_changed(self, combo: QComboBox) -> None:
        table = self._get_species_moves_table()
        if table is None:
            return
        row = combo.property("_learnset_row")
        column = combo.property("_learnset_column")
        uppercase = bool(combo.property("_learnset_uppercase"))
        if row is None or column is None:
            index = table.indexAt(combo.pos())
            if not index.isValid():
                return
            row = index.row()
            column = index.column()
        text = combo.currentText().strip()
        if uppercase:
            text = text.upper()
            if combo.currentText() != text:
                combo.blockSignals(True)
                combo.setCurrentText(text)
                combo.blockSignals(False)
        self._sync_learnset_item(int(row), int(column), text)
        try:
            self._on_species_field_edited()
        except Exception:
            pass
        if int(column) == 1:
            self._update_learnset_value_widget(int(row), text)

    def _learnset_value_changed(self, widget) -> None:
        table = self._get_species_moves_table()
        if table is None:
            return
        row = widget.property("_learnset_row")
        column = widget.property("_learnset_column")
        uppercase = bool(getattr(widget, "property", lambda *_: None)("_learnset_uppercase")) if hasattr(widget, "property") else False
        if row is None or column is None:
            index = table.indexAt(widget.pos())
            if not index.isValid():
                return
            row = index.row()
            column = index.column()
        if isinstance(widget, QSpinBox):
            text = str(widget.value())
        elif isinstance(widget, QComboBox):
            text = widget.currentText().strip()
            if uppercase:
                text = text.upper()
                if widget.currentText() != text:
                    widget.blockSignals(True)
                    widget.setCurrentText(text)
                    widget.blockSignals(False)
        elif isinstance(widget, QLineEdit):
            text = widget.text().strip()
        else:
            text = ""
        self._sync_learnset_item(int(row), int(column), text)
        try:
            self._on_species_field_edited()
        except Exception:
            pass

    def _update_learnset_value_widget(self, row: int, method: str | None = None, value: str | None = None) -> None:
        table = self._get_species_moves_table()
        if table is None:
            return
        method_text = (method or self._get_learnset_cell_text(table, row, 1) or "LEVEL").upper()
        current_value = value if value is not None else self._get_learnset_cell_text(table, row, 2)
        if not hasattr(table, "setCellWidget") or not hasattr(table, "cellWidget"):
            self._sync_learnset_item(row, 1, method_text)
            self._sync_learnset_item(row, 2, str(current_value or ""))
            return
        widget = table.cellWidget(row, 2)

        if method_text == "LEVEL":
            if not isinstance(widget, QSpinBox):
                widget = QSpinBox(table)
                widget.setRange(0, 255)
                widget.setProperty("_learnset_column", 2)
                widget.valueChanged.connect(lambda _, w=widget: self._learnset_value_changed(w))
                table.setCellWidget(row, 2, widget)
            widget.setProperty("_learnset_row", row)
            try:
                level_value = int(current_value)
            except Exception:
                level_value = 0
            widget.blockSignals(True)
            widget.setValue(level_value)
            widget.blockSignals(False)
            self._sync_learnset_item(row, 2, str(widget.value()))
        elif method_text in {"TM", "HM"}:
            if not isinstance(widget, QComboBox):
                widget = QComboBox(table)
                widget.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                widget.setProperty("_learnset_column", 2)
                widget.setProperty("_learnset_uppercase", True)
                widget.currentTextChanged.connect(lambda *_: self._learnset_value_changed(widget))
                table.setCellWidget(row, 2, widget)
            widget.setEditable(True)
            widget.setProperty("_learnset_row", row)
            self._populate_combo(widget, self.learnset_tmhm_options, (current_value or "").upper(), uppercase=True)
            self._sync_learnset_item(row, 2, widget.currentText().strip())
        else:
            if not isinstance(widget, QLineEdit):
                widget = QLineEdit(table)
                widget.setProperty("_learnset_column", 2)
                widget.textChanged.connect(lambda *_: self._learnset_value_changed(widget))
                table.setCellWidget(row, 2, widget)
            widget.setProperty("_learnset_row", row)
            widget.blockSignals(True)
            widget.setText(current_value or "")
            widget.blockSignals(False)
            self._sync_learnset_item(row, 2, widget.text().strip())

    def _ensure_learnset_row_widgets(self, row: int) -> None:
        table = self._get_species_moves_table()
        if table is None:
            return
        if not hasattr(table, "setCellWidget") or not hasattr(table, "cellWidget"):
            return

        move_text = self._get_learnset_cell_text(table, row, 0) or "MOVE_NONE"
        move_combo = table.cellWidget(row, 0)
        if not isinstance(move_combo, QComboBox):
            move_combo = QComboBox(table)
            move_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            move_combo.setProperty("_learnset_column", 0)
            move_combo.setProperty("_learnset_uppercase", True)
            move_combo.currentTextChanged.connect(lambda *_: self._learnset_combo_changed(move_combo))
            table.setCellWidget(row, 0, move_combo)
        move_combo.setProperty("_learnset_row", row)
        self._populate_combo(move_combo, self.learnset_move_options, move_text, uppercase=True, editable=True)
        self._sync_learnset_item(row, 0, move_combo.currentText().strip())

        method_text = (self._get_learnset_cell_text(table, row, 1) or "LEVEL").upper()
        method_combo = table.cellWidget(row, 1)
        if not isinstance(method_combo, QComboBox):
            method_combo = QComboBox(table)
            method_combo.setProperty("_learnset_column", 1)
            method_combo.setProperty("_learnset_uppercase", True)
            method_combo.currentTextChanged.connect(lambda *_: self._learnset_combo_changed(method_combo))
            table.setCellWidget(row, 1, method_combo)
        method_combo.setEditable(False)
        method_combo.setProperty("_learnset_row", row)
        self._populate_combo(method_combo, self.learnset_methods, method_text, uppercase=True)
        self._sync_learnset_item(row, 1, method_combo.currentText().strip().upper())

        value_text = self._get_learnset_cell_text(table, row, 2)
        self._update_learnset_value_widget(row, method_combo.currentText(), value_text)

    def load_species_learnset_table(self, species=None):
        """Populate all 4 learnset tabs for the selected species."""
        if not self.source_data:
            return

        if species is None:
            species = getattr(self, "previous_selected_species", None)
            if not species:
                try:
                    sel = self.ui.tree_pokemon.selectedItems()
                    if sel:
                        candidate = sel[0].text(1)
                        if candidate and candidate.startswith("SPECIES_"):
                            species = candidate
                        else:
                            base = sel[0].text(2)
                            if base and base.startswith("SPECIES_"):
                                species = base
                except Exception:
                    species = None
        if not species:
            return
        if getattr(self, "_level_up_table", None) is None:
            return  # UI not built (test environment or __new__ bypass)

        try:
            moves = self.source_data.get_species_moves(species) or []
        except Exception:
            moves = []
        self._refresh_learnset_option_cache()

        # Split moves by method
        level_moves = sorted(
            [e for e in moves if str(e.get("method", "")).upper() == "LEVEL"],
            key=lambda e: int(e["value"]) if str(e.get("value", "")).lstrip('-').isdigit() else 0
        )
        tmhm_checked = {
            str(e.get("value", "")).strip().upper()
            for e in moves if str(e.get("method", "")).upper() in {"TM", "HM"}
        }
        tutor_checked = {
            str(e.get("move", ""))
            for e in moves if str(e.get("method", "")).upper() == "TUTOR"
        }
        egg_moves = [e for e in moves if str(e.get("method", "")).upper() == "EGG"]

        # ── Level-Up tab ────────────────────────────────────────────
        table = self._level_up_table
        with QSignalBlocker(table):
            table.setRowCount(0)
            for entry in level_moves:
                row = table.rowCount()
                table.insertRow(row)
                level_val = 0
                try:
                    level_val = int(entry.get("value", 0))
                except Exception:
                    pass
                spin = QSpinBox()
                # Widen for a stored level above 100 (a raised level cap)
                # so the box can SHOW it instead of clamping it to 100.
                spin.setRange(0, max(100, level_val))
                spin.setValue(level_val)
                spin.valueChanged.connect(lambda *_: self.setWindowModified(True))
                self._learnset_set_cell_widget(table, row, 0, spin)
                combo = QComboBox()
                combo.setEditable(True)
                combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                self._attach_move_text_commit(combo)   # F3
                for m in self.learnset_move_options:
                    combo.addItem(self._move_display_name(m), m)
                move_const = str(entry.get("move", "MOVE_NONE"))
                # F4: preserve a constant this project does not define rather
                # than silently selecting index 0 (MOVE_ABSORB).
                unresolved = self._select_learnset_move(combo, move_const)
                if unresolved:
                    self._note_unresolved_move(species, unresolved)
                combo.currentTextChanged.connect(lambda *_: self.setWindowModified(True))
                self._learnset_set_cell_widget(table, row, 1, combo)
                self._attach_move_labels(table, combo)
                self._guard_wheel(spin, combo)
        table.resizeColumnToContents(0)

        # ── TM/HM tab ───────────────────────────────────────────────
        self._fill_teachable(
            self._tmhm_table, getattr(self, "_tmhm_filter", None),
            [(code, self.learnset_tmhm_move_map.get(code, ""))
             for code in self.learnset_tmhm_options], tmhm_checked)
        self._tmhm_apply_filter()

        # ── Tutor tab ────────────────────────────────────────────────
        # The project's own tutor moves; one missing from its list never shows.
        self._fill_teachable(
            self._tutor_table, getattr(self, "_tutor_filter", None),
            [(mv, mv) for mv in self.learnset_tutor_moves], tutor_checked)
        self._tutor_apply_filter()

        # ── Egg Moves tab ────────────────────────────────────────────
        egg_table = self._egg_table
        with QSignalBlocker(egg_table):
            egg_table.setRowCount(0)
            for entry in egg_moves:
                row = egg_table.rowCount()
                egg_table.insertRow(row)
                combo = QComboBox()
                combo.setEditable(True)
                combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                self._attach_move_text_commit(combo)   # F3
                for m in self.learnset_move_options:
                    combo.addItem(self._move_display_name(m), m)
                move_const = str(entry.get("move", "MOVE_NONE"))
                # F4: preserve a constant this project does not define rather
                # than silently selecting index 0 (MOVE_ABSORB).
                unresolved = self._select_learnset_move(combo, move_const)
                if unresolved:
                    self._note_unresolved_move(species, unresolved)
                combo.currentTextChanged.connect(lambda *_: self.setWindowModified(True))
                self._learnset_set_cell_widget(egg_table, row, 0, combo)
                self._attach_move_labels(egg_table, combo)
                self._guard_wheel(combo)

        # What the four tabs show right now, read the way the save reads
        # them. A tab still showing this was not edited, so its stored
        # entries are kept exactly (extra keys, order, values the tabs
        # cannot show — tutor moves missing from the tutor table included).
        try:
            self._learnset_snapshot = (species, self._read_learnset_tabs())
        except Exception:
            self._learnset_snapshot = None

    # Which stored methods each learnset tab shows.
    _LEARNSET_TAB_METHODS = {
        "LEVEL": frozenset({"LEVEL"}),
        "TMHM": frozenset({"TM", "HM"}),
        "TUTOR": frozenset({"TUTOR"}),
        "EGG": frozenset({"EGG"}),
    }

    def _read_learnset_tabs(self) -> dict:
        """Read the four learnset tabs into {tab: [entry, ...]}."""
        tabs = {k: [] for k in self._LEARNSET_TAB_METHODS}

        # Level-up moves (sorted by level)
        table = self._level_up_table
        level_rows = []
        for row in range(table.rowCount()):
            spin = table.cellWidget(row, 0)
            combo = table.cellWidget(row, 1)
            level = spin.value() if isinstance(spin, QSpinBox) else 0
            move = (combo.currentData() or combo.currentText()).strip() if isinstance(combo, QComboBox) else ""
            if move and move != "MOVE_NONE":
                level_rows.append({"move": move, "method": "LEVEL", "value": level})
        level_rows.sort(key=lambda e: e["value"])
        tabs["LEVEL"] = level_rows

        # TM/HM and tutor moves: ticked rows, hidden ones included. In list
        # order, however the rows are sorted on screen.
        def ticked(table):
            out = {}
            for row in range(table.rowCount()):
                box = table.item(row, 0)
                if box and box.checkState() == Qt.CheckState.Checked:
                    out[str(box.data(Qt.ItemDataRole.UserRole) or "")] = str(
                        box.data(self._TEACH_MOVE_ROLE) or "")
            return out

        codes = ticked(self._tmhm_table)
        for code in self.learnset_tmhm_options:
            if codes.get(code):
                method = "HM" if code.upper().startswith("HM") else "TM"
                tabs["TMHM"].append({"move": codes[code], "method": method, "value": code})
        taught = ticked(self._tutor_table)
        for move in self.learnset_tutor_moves:
            if move in taught:
                tabs["TUTOR"].append({"move": move, "method": "TUTOR", "value": ""})

        # Egg moves
        egg_table = self._egg_table
        for row in range(egg_table.rowCount()):
            combo = egg_table.cellWidget(row, 0)
            move = (combo.currentData() or combo.currentText()).strip() if isinstance(combo, QComboBox) else ""
            if move and move != "MOVE_NONE":
                tabs["EGG"].append({"move": move, "method": "EGG", "value": ""})
        return tabs

    def load_moves_table(self):
        """Compat wrapper for legacy call sites/tests."""

        self.load_species_learnset_table()

    def save_species_learnset_table(self, species=None):
        """Collect all 4 learnset tabs and persist to source_data."""
        if not self.source_data:
            return False
        if getattr(self, "_level_up_table", None) is None:
            return False  # UI not built (test environment or __new__ bypass)
        if species is None:
            species = getattr(self, "previous_selected_species", None)
        if not species:
            return False

        try:
            current = self.source_data.get_species_moves(species) or []
        except Exception:
            current = []
        current = [e for e in current if isinstance(e, dict)]

        def _m(e):
            return str(e.get("method") or "").upper()

        def _canon_tab(lst, tab=None):
            rows = [(_m(e), str(e.get("move", "")), str(e.get("value", "")))
                    for e in lst]
            # Level-up moves sharing a level are taught in list order, so
            # moving one (Move Up / Move Down) is an edit. Both sides come
            # from the tab in level order, so viewing still compares equal.
            return rows if tab == "LEVEL" else sorted(rows)

        read = self._read_learnset_tabs()
        snap = getattr(self, "_learnset_snapshot", None)
        shown = snap[1] if snap and snap[0] == species else None

        moves: list = []
        for tab, methods in self._LEARNSET_TAB_METHODS.items():
            stored_tab = [e for e in current if _m(e) in methods]
            if shown is not None and (_canon_tab(shown.get(tab, []), tab)
                                      == _canon_tab(read[tab], tab)):
                # Tab not edited: keep the stored entries exactly.
                moves.extend(stored_tab)
                continue
            # Tab edited: take its rows, carrying over every key the tab does
            # not show from the stored entry it came from.
            unused = list(stored_tab)
            for row in read[tab]:
                key3 = (_m(row), row["move"], str(row["value"]))
                orig = (next((e for e in unused if (_m(e), str(e.get("move", "")),
                                                    str(e.get("value", ""))) == key3), None)
                        or next((e for e in unused if (_m(e), str(e.get("move", "")))
                                 == key3[:2]), None))
                if orig is not None:
                    unused.remove(orig)
                    merged = dict(orig)
                    merged.update(row)
                    row = merged
                moves.append(row)
            if tab == "TUTOR":
                # A stored tutor move the tab has no row for (not in the
                # project's tutor table) could not be shown, so it was not
                # unticked by anyone: keep it.
                listed = set(getattr(self, "learnset_tutor_moves", []) or [])
                moves.extend(e for e in unused
                             if str(e.get("move", "")) not in listed)
        # Entries of any method no tab shows are kept as they are.
        known = set().union(*self._LEARNSET_TAB_METHODS.values())
        moves.extend(e for e in current if _m(e) not in known)

        # Compare CANONICALLY (order-insensitive): a mon's TM/tutor/egg moves are
        # SETS, and the Tutor tab now lists them in the project's own order
        # rather than the stored order — an exact list compare would flag every
        # species that has tutor moves as "edited" just by viewing it. Sort both
        # sides by (method, move, value) so only a genuine add/remove/level-change
        # differs. The WRITE below still uses the collected order.
        def _canon_moves(lst):
            return sorted(
                (str(e.get("method", "")), str(e.get("move", "")),
                 str(e.get("value", "")))
                for e in (lst or []) if isinstance(e, dict)
            )
        def _level_order(lst):
            # The order the game sees: level order, ties kept as listed.
            rows = [(str(e.get("move", "")), str(e.get("value", "")))
                    for e in (lst or []) if isinstance(e, dict) and _m(e) == "LEVEL"]
            return sorted(rows, key=lambda r: int(r[1]) if r[1].lstrip("-").isdigit() else 0)
        if (_canon_moves(current) != _canon_moves(moves)
                or _level_order(current) != _level_order(moves)):
            try:
                self.source_data.set_species_moves(species, moves)
            except Exception:
                return False
            try:
                self.source_data.pending_changes = True
            except Exception:
                pass
            try:
                self.setWindowModified(True)
            except Exception:
                pass
            return True
        return False

    def save_moves_table(self):
        """Compat wrapper for legacy call sites/tests."""

        return self.save_species_learnset_table()

    def _reset_data_objects(self, keys: list[str] | None = None) -> None:
        """Restore the specified data objects to their original cache state."""

        if not self.source_data:
            return

        data_map = getattr(self.source_data, "data", {}) or {}
        targets = keys or list(data_map.keys())

        for key in targets:
            data_obj = data_map.get(key)
            if not data_obj:
                continue
            original = getattr(data_obj, "original_data", None)
            if original is None:
                continue
            try:
                data_obj.data = json.loads(json.dumps(original))
            except Exception:
                data_obj.data = copy.deepcopy(original)
            try:
                data_obj.pending_changes = False
            except Exception:
                pass

    @staticmethod
    def _app_settings():
        from PyQt6.QtCore import QSettings
        from app_info import get_settings_path
        return QSettings(get_settings_path(), QSettings.Format.IniFormat)

    def _on_species_picked(self) -> None:
        """Play the cry of a species the user picked in the list. The app
        also selects rows itself (loading, renaming); those stay silent."""
        tree = self.ui.tree_pokemon
        if (self._cry_on_select.isChecked() and tree.hasFocus()
                and len(tree.selectedItems()) == 1):
            self._cry_select_timer.start()
        else:
            self._cry_select_timer.stop()

    def _play_cry_of_current_species(self) -> bool:
        """False when the species shown has no cry file to play."""
        species = getattr(self, "previous_selected_species", None)
        if not species:
            return True
        from ui.audio_player import get_audio_player
        player = get_audio_player()
        root = (self.project_info or {}).get("dir")
        if root:
            player.set_project_root(root)
        return player.play_cry(species)

    def _on_play_current_cry(self) -> None:
        """Play the cry for the species currently shown in the Pokemon tab."""
        species = getattr(self, "previous_selected_species", None)
        try:
            if not self._play_cry_of_current_species():
                QMessageBox.information(
                    self, "Play Cry",
                    f"No cry sample found for {species}.\n"
                    f"Expected: sound/direct_sound_samples/cries/"
                    f"{species[len('SPECIES_'):].lower()}.wav",
                )
        except Exception as e:
            QMessageBox.warning(self, "Play Cry", f"Could not play cry: {e}")

    def _on_play_current_pokedex_cry(self) -> None:
        """Play the cry for the species currently shown in the Pokedex tab."""
        self._on_play_current_cry()

    def reset_current_species_view(self) -> None:
        """Discard unsaved edits for the currently selected species."""

        if not self.source_data:
            return

        species = getattr(self, "previous_selected_species", None)
        form = getattr(self, "previous_selected_form", None)

        self._reset_data_objects(
            [
                "species_data",
                "species_graphics",
                "pokemon_evolutions",
                "pokemon_moves",
            ]
        )

        # Clear FireRed learnset overlays so tables rebuild from the restored cache.
        if hasattr(self.source_data, "_fr_species_moves_overlay"):
            try:
                self.source_data._fr_species_moves_overlay.clear()
            except Exception:
                pass
        if hasattr(self.source_data, "_fr_move_desc_overlay"):
            try:
                self.source_data._fr_move_desc_overlay.clear()
            except Exception:
                pass
        if hasattr(self.source_data, "_fr_move_desc_ready"):
            self.source_data._fr_move_desc_ready = False

        # Reload UI for the active species/sub-tab.
        self.refresh_current_species()
        if species:
            self.load_species_learnset_table(species)
        else:
            self.load_species_learnset_table()
        try:
            self.setWindowModified(False)
        except Exception:
            pass

    # AI flags — single source of truth in ui.constants
    from ui.constants import AI_FLAGS as _AI_SCRIPT_FLAGS

    def _on_trainer_rename_double_clicked(self, row: int) -> None:
        """Open a simple rename dialog for a trainer constant (col 0 double-click)."""
        if not self.source_data:
            return
        const_item = self.ui.trainers_table.item(row, 0)
        if not const_item:
            return
        old_const = const_item.text().strip()
        if not old_const:
            return

        try:
            from ui.custom_widgets.rename_dialog import RenameDialog
            dlg = RenameDialog(self, prefix="TRAINER_", entity_type="Trainer", show_display=False)
            dlg.set_old_constant(old_const)
            def _preview_trainer():
                _, new_const, _ = dlg.get_values()
                if new_const and new_const != old_const:
                    try:
                        svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
                        if svc:
                            previews = svc.rename_trainer(old_const, new_const, preview=True)
                            dlg.set_preview(previews or [])
                    except Exception:
                        pass
            dlg.suffix_edit.textChanged.connect(_preview_trainer)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            _, new_const, _ = dlg.get_values()
            if not new_const or new_const == old_const:
                return

            # Queue the rename — actual file writes happen on File > Save
            svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
            if svc is None:
                from PyQt6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "Rename", "Refactor service unavailable.")
                return

            try:
                previews = svc.rename_trainer(old_const, new_const, preview=True)
            except UnsafeRenameError as exc:
                from PyQt6.QtWidgets import QMessageBox as _QMB
                _QMB.warning(self, "Rename blocked", str(exc))
                return
            svc.pending.append({
                "op": "rename_trainer",
                "old": old_const,
                "new": new_const,
                "old_party": svc._trainer_to_party_symbol(old_const),
                "new_party": svc._trainer_to_party_symbol(new_const),
            })

            # Update the table cell immediately so the UI reflects the pending rename
            const_item.setText(new_const)
            # Also update trainers data in memory so save_trainers_table writes the new key
            trainers = self.source_data.get_pokemon_trainers()
            if old_const in trainers:
                trainers[new_const] = trainers.pop(old_const)
                self.source_data.data["pokemon_trainers"].data = trainers

            self.setWindowModified(True)
            n = len(previews)
            maybe_exec(
                key="rename_queued_trainer",
                parent=self,
                title="Rename Queued",
                text=(
                    f"Trainer rename {old_const} → {new_const} staged.\n"
                    f"{n} reference(s) found in source files.\n\n"
                    "Changes will be written to disk on File → Save."
                ),
            )
        except Exception:
            import traceback
            traceback.print_exc()

    def _on_trainer_cell_double_clicked(self, row: int, col: int) -> None:
        """Handle trainer table double-clicks.

        - Col 0 (constant): open rename dialog → queues a rename_trainer op
        - Col 5 (AI flags): open checklist dialog to toggle AI script flags
        """
        _CONST_COL = 0
        _AI_FLAGS_COL = 5

        if col == _CONST_COL:
            self._on_trainer_rename_double_clicked(row)
            return

        if col != _AI_FLAGS_COL:
            return
        item = self.ui.trainers_table.item(row, col)
        current_raw = item.text() if item else ""
        active = {f.strip() for f in current_raw.split("|")} if current_raw.strip() else set()

        try:
            from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QScrollArea
            dlg = QDialog(self)
            dlg.setWindowTitle("Edit AI Flags")
            dlg_layout = QVBoxLayout(dlg)
            dlg_layout.setSpacing(4)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            container = QWidget()
            vbox = QVBoxLayout(container)
            vbox.setSpacing(2)

            checkboxes: list = []
            for flag_const, flag_desc in self._AI_SCRIPT_FLAGS:
                from PyQt6.QtWidgets import QCheckBox
                cb = QCheckBox(flag_desc)
                cb.setChecked(flag_const in active)
                cb.setProperty("flagConst", flag_const)
                vbox.addWidget(cb)
                checkboxes.append(cb)

            scroll.setWidget(container)
            dlg_layout.addWidget(scroll)

            btns = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            btns.accepted.connect(dlg.accept)
            btns.rejected.connect(dlg.reject)
            dlg_layout.addWidget(btns)

            dlg.resize(480, 400)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

            selected = [
                cb.property("flagConst")
                for cb in checkboxes
                if cb.isChecked()
            ]
            new_val = " | ".join(selected) if selected else ""
            if item:
                item.setText(new_val)
            self.setWindowModified(True)
        except Exception:
            pass  # Fallback: let the user edit the text cell directly

    # ── New trainer editor (TrainersTabWidget) ────────────────────────────────

    def _load_trainers_editor(self):
        """Load trainer data into the new TrainersTabWidget editor.

        Wrapped in `_loading_guard`: populating combos + detail panel +
        party slots fires `.changed` signals that would otherwise cascade
        into `_on_trainer_edited` → sectionDirtyChanged so the Trainers
        sidebar dot + title-bar asterisk light up on a fresh open even
        though the user has made no edits. The guard suppresses the
        dirty-mark chain for the duration of the load.
        """
        if not self.source_data:
            return
        with self._loading_guard():
            try:
                trainers = self.source_data.get_pokemon_trainers() or {}
                root     = self.project_info.get("dir", "") if self.project_info else ""

                # Build species list — national-dex order (the order the rest
                # of the app uses), not the data manager's raw parse order.
                species_list = [("SPECIES_NONE", "None")]
                try:
                    data = self.source_data.get_pokemon_data() or {}

                    def _sp_name(const, sp=None):
                        if sp is None:
                            sp = data.get(const)
                        return (sp.get("name") if isinstance(sp, dict) else None) \
                            or const.replace("SPECIES_", "").replace("_", " ").title()

                    seen = {"SPECIES_NONE"}
                    for entry in (self.source_data.get_national_dex() or []):
                        const = entry.get("species") if isinstance(entry, dict) \
                            else None
                        if not const or const in seen:
                            continue
                        seen.add(const)
                        species_list.append((const, _sp_name(const)))
                    for k, v in data.items():
                        if k not in seen:
                            species_list.append((k, _sp_name(k, v)))
                except Exception:
                    pass

                # Build items list
                items_list = [("ITEM_NONE", "None")]
                try:
                    for k, v in self.source_data.get_pokemon_items().items():
                        name = v.get("english") or v.get("name") or k
                        items_list.append((k, name))
                except Exception:
                    pass

                # Build moves list
                moves_list = [("MOVE_NONE", "None")]
                try:
                    raw_moves = self.source_data.get_pokemon_moves() or {}
                    for k in sorted(raw_moves.keys(),
                                     key=lambda x: (self.source_data.get_move_data(x, "id") or 0)):
                        v    = raw_moves[k]
                        name = v.get("name") or k.replace("MOVE_", "").replace("_", " ").title()
                        moves_list.append((k, name))
                except Exception:
                    pass

                self.trainers_editor.load(
                    trainers, root, species_list, items_list, moves_list,
                    species_icon_fn=self._species_list_icon,
                )

                # Load the trainer graphics tab with the same pic map
                try:
                    pic_map = getattr(self.trainers_editor, "_pic_map", {})
                    self.trainer_graphics_tab.load(root, pic_map)
                except Exception:
                    pass

                # Load the trainer back-sprite tab (parses back pics itself).
                try:
                    self.trainer_back_sprite_tab.load(root)
                except Exception:
                    pass

                # Also load the trainer class editor. Normally we skip reload
                # when there are unsaved edits (protecting against non-refresh
                # reloads clobbering the user's in-progress work) — but the
                # F5 refresh path is SUPPOSED to discard edits, so when
                # _refresh_discarding is True we bypass the has_edits() guard
                # and always reload from disk. Without this override, F5
                # silently keeps stale in-memory class edits visible.
                try:
                    tce = self.trainer_class_editor
                    discarding = getattr(self, "_refresh_discarding", False)
                    if discarding or not (
                        getattr(tce, "_loaded", False) and tce.has_edits()
                    ):
                        tce.load(root, trainers)
                        if discarding:
                            # Wipe amber + dirty flags in the class editor so
                            # the UI matches the freshly-reloaded disk state.
                            try:
                                tce.clear_dirty()
                            except Exception:
                                pass
                except Exception as exc2:
                    logging.getLogger(__name__).warning(
                        "_load_trainers_editor class editor: %s", exc2
                    )
            except Exception as exc:
                # No local "import logging": it would shadow the module-
                # level import for this whole function and turn the inner
                # "logging.getLogger(...).warning" above into an
                # UnboundLocalError (launch-killer bug class, 2026-11-22).
                logging.getLogger(__name__).warning("_load_trainers_editor: %s", exc)

    def _save_trainer_classes(self):
        """Flush TrainerClassEditor edits and write to C headers."""
        if not self.trainer_class_editor.has_edits():
            return
        try:
            root = self.project_info.get("dir", "") if self.project_info else ""
            edits = self.trainer_class_editor.flush()
            # Each writer returns the classes it could NOT write; those
            # edits stay pending instead of being marked saved.
            keep = {
                "names": write_trainer_class_names(root, edits.get("names", {})),
                "money": write_money_table(root, edits.get("money", {})),
                "pics": write_facility_pic_mapping(
                    root,
                    edits.get("pics", {}),
                    self.trainer_class_editor.get_class_to_fac(),
                ),
            }
            # Class-role flag edits — install/refresh the data-driven
            # trainer-class flags system and write the full class→flagset
            # table.  This drives battle BGM, victory music, arena terrain,
            # transition, Quest Log category, rival-name text and league
            # friendship — all rename-proof.  set_flags also (re)applies the
            # engine gate rewrites (PORYSUITE-fenced / idempotent).
            role_edits = edits.get("roles", {}) or {}
            try:
                from core.trainer_class_flags_patch import (
                    set_flags, apply as apply_class_flags, is_installed,
                )
                if role_edits:
                    # User toggled roles — write their explicit choices and
                    # (re)apply the engine gate rewrites.
                    _ok, _ap, errs_f = set_flags(root, role_edits)
                elif not is_installed(root):
                    # No role edits, but the rename-proof engine isn't
                    # installed yet — install it now with auto-detected flags
                    # so this project stops breaking on class rename/reassign.
                    _ok, _ap, errs_f = apply_class_flags(root)
                else:
                    errs_f = []
                if errs_f:
                    import logging
                    logging.getLogger(__name__).warning(
                        "_save_trainer_classes roles: %s", "; ".join(errs_f)
                    )
                    if role_edits:
                        keep["roles"] = list(self.trainer_class_editor._dirty_roles)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning(
                    "_save_trainer_classes roles: %s", exc
                )
                if role_edits:
                    keep["roles"] = list(self.trainer_class_editor._dirty_roles)
            self.trainer_class_editor.clear_dirty(keep)
            unsaved = sorted({c for v in keep.values() for c in v})
            if unsaved:
                QMessageBox.warning(
                    self, "Trainer Classes Not Fully Saved",
                    "These trainer classes' changes could not be written to "
                    "the project files and are still unsaved:\n\n"
                    + "\n".join(unsaved[:20])
                    + ("\n..." if len(unsaved) > 20 else "")
                    + "\n\nA class name cannot contain a double quote; a "
                    "class missing from the name, money or picture table "
                    "must be added there first.")
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("_save_trainer_classes: %s", exc)

    def _save_trainers_editor(self):
        """Flush TrainersTabWidget edits back to source_data and write party C code."""
        if not self.source_data:
            return
        try:
            updated = self.trainers_editor.flush()
            # Only push back if the editor was actually loaded with data;
            # an empty flush means the tab was never visited.
            if not updated:
                return
            # Push updated trainer dicts back to source_data
            self.source_data.data["pokemon_trainers"].data = updated

            # Write modified party declarations to trainer_parties.h
            pending = self.trainers_editor.get_pending_party_writes()
            if pending:
                root = self.project_info.get("dir", "") if self.project_info else ""
                import os
                parties_path = os.path.join(root, "src", "data", "trainer_parties.h")
                if os.path.isfile(parties_path):
                    try:
                        # Strict UTF-8 and newline="" so a byte the decoder
                        # does not understand is never rewritten as U+FFFD
                        # and a CRLF file stays CRLF (a decode error is
                        # caught below and nothing is written).
                        with open(parties_path, encoding="utf-8", newline="") as f:
                            text = f.read()
                        nl = "\r\n" if "\r\n" in text else "\n"
                        text = text.replace("\r\n", "\n")
                        for symbol, new_code in pending.items():
                            text = _replace_party_declaration(text, symbol, new_code)
                        write_text_if_changed(parties_path, text, newline=nl)
                        self.trainers_editor.clear_pending_party_writes()
                    except Exception as exc:
                        import logging
                        logging.getLogger(__name__).warning(
                            "_save_trainers_editor party write: %s", exc
                        )

            # Write edited dialogue text back to text.inc files
            try:
                written, problems = self.trainers_editor.save_dialogue_edits()
                if written:
                    self.log("Trainer dialogue text saved to text.inc files.")
                if problems:
                    self._record_flush_errors("Trainer dialogue", problems)
            except Exception as exc:
                self._record_flush_errors("Trainer dialogue", [str(exc)])
                import logging
                logging.getLogger(__name__).warning(
                    "_save_trainers_editor dialogue write: %s", exc
                )

            # Refresh the data-driven trainer-class flags table.  Reassigning a
            # trainer to a different class here can change which class a gym
            # leader / E4 / champion / rival now uses; re-running detection
            # (idempotent, preserves user role choices, no-ops the gate
            # rewrites) keeps gym music / victory / terrain / etc. correct
            # without the user needing to open the Trainer Classes tab.
            try:
                root = self.project_info.get("dir", "") if self.project_info else ""
                from core.trainer_class_flags_patch import apply as apply_class_flags, is_installed
                if root and is_installed(root):
                    apply_class_flags(root)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning(
                    "_save_trainers_editor class-flags refresh: %s", exc
                )
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("_save_trainers_editor: %s", exc)

    def _save_trainer_graphics(self):
        """Flush TrainerGraphicsTab palette edits to .pal files on disk."""
        # Back sprites share this save trigger — flush them first, independent
        # of whether the front-pic tab has unsaved edits (else the front's
        # early-return below would skip the back-sprite save).
        try:
            if self.trainer_back_sprite_tab.has_unsaved_changes():
                _bok, _berrs = self.trainer_back_sprite_tab.flush_to_disk()
                self._record_flush_errors("Trainer back sprites", _berrs)
        except Exception as _bexc:
            self._record_flush_errors("Trainer back sprites", [str(_bexc)])
        if not self.trainer_graphics_tab.has_unsaved_changes():
            return
        try:
            ok, errs = self.trainer_graphics_tab.flush_to_disk()
            self._record_flush_errors("Trainer graphics", errs)
        except Exception as exc:
            self._record_flush_errors("Trainer graphics", [str(exc)])

    def _save_overworld_graphics(self):
        """Flush OverworldGraphicsTab palette edits to .pal files on disk."""
        if not hasattr(self, "overworld_graphics_tab"):
            return
        if not self.overworld_graphics_tab.has_unsaved_changes():
            return
        try:
            ok, errs = self.overworld_graphics_tab.flush_to_disk()
            self._record_flush_errors("Overworld graphics", errs)
        except Exception as exc:
            self._record_flush_errors("Overworld graphics", [str(exc)])

    def _save_battle_anims(self):
        """Flush BattleAnimTab palette edits to .pal/.gbapal on disk."""
        if not hasattr(self, "battle_anim_tab"):
            return
        if not self.battle_anim_tab.has_unsaved_changes():
            return
        try:
            saved, errs = self.battle_anim_tab.flush_to_disk()
            self._record_flush_errors("Battle animations", errs)
        except Exception as exc:
            self._record_flush_errors("Battle animations", [str(exc)])

    def _record_flush_errors(self, section, errs):
        """Put a graphics / effect flush's errors and refusals (e.g. a palette
        bake refused on a non-indexed PNG) on ``_write_failures``, so Save All
        and the save-before-destructive check do not report a complete save.
        They used to go only to the log file."""
        errs = [str(e) for e in (errs or []) if e]
        if not errs:
            return
        import logging
        logging.getLogger(__name__).warning("%s: %s", section, errs)
        failures = getattr(self, "_write_failures", None)
        if failures is None:
            failures = self._write_failures = []
        failures.extend(f"{section}: {e}" for e in errs)

    def _on_trainer_rename_from_panel(self, old_const: str):
        """Rename a trainer: their in-game name, their constant, or both.

        Handles rename_requested from TrainersTabWidget. The dialog opens
        holding the trainer's current name and constant. The two boxes are
        independent — a trainer's constant carries their class as well as
        their name (TRAINER_LEADER_BROCK is named "BROCK"), so the name never
        drives it. A new name goes through the editor's own Name box. A new
        constant is STAGED and applied to the files at the end of File →
        Save; until then the editor and the project data keep the old
        constant (see _on_move_rename), so the editor is not reloaded and no
        other unsaved trainer edit is disturbed.
        """
        if not self.source_data or not old_const:
            return
        try:
            from ui.custom_widgets.rename_dialog import RenameDialog
            ed = self.trainers_editor
            old_display = ed.trainer_name(old_const)
            dlg = RenameDialog(
                self, prefix="TRAINER_", entity_type="Trainer",
                show_display=True, name_drives_constant=False,
                display_limit=ed.trainer_name_limit())
            dlg.set_old_constant(old_const)
            staged = self._staged_rename_for(dlg, "trainer", old_const)
            dlg.set_display_name(old_display)
            result = dlg.exec_with_preview(
                self.source_data.refactor_service,
                lambda new, _name: self.source_data.refactor_service.rename_trainer(
                    old_const, new, preview=True))
            if result == RenameDialog.CANCEL_STAGED:
                self._cancel_staged_rename("trainer", old_const, staged)
                return
            if result != QDialog.DialogCode.Accepted:
                return
            _, new_const, display_name = dlg.get_values()
            if not new_const:
                return
            if staged and new_const == old_const:
                # The original constant was typed back: that cancels it.
                self._cancel_staged_rename("trainer", old_const, staged)
                staged = None

            # Compared against what Save would do if nothing is changed now.
            const_changed = new_const != (staged or old_const)
            # A trainer may be nameless on purpose (grunts are), so an empty
            # box is a real value here and is compared as typed.
            display_changed = display_name != old_display.strip()
            if not const_changed and not display_changed:
                return  # truly nothing changed
            if '"' in display_name or "\\" in display_name:
                QMessageBox.warning(
                    self, "Rename",
                    "A trainer name cannot contain a double quote or a "
                    "backslash. Nothing was changed.")
                return

            previews = []
            if const_changed:
                if new_const in (self.source_data.get_pokemon_trainers() or {}):
                    QMessageBox.warning(
                        self, "Rename",
                        f"{new_const} already exists. Pick a different "
                        "constant.")
                    return
                svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
                if svc is None:
                    QMessageBox.warning(self, "Rename", "Refactor service unavailable.")
                    return
                # Stage it FIRST. The service refuses a rename whose replace
                # would rewrite other trainers; if it does, stop before
                # anything has changed.
                try:
                    previews = svc.rename_trainer(old_const, new_const)
                except UnsafeRenameError as exc:
                    QMessageBox.warning(self, "Rename blocked", str(exc))
                    return

            # The name: the same edit as typing it in the Name box, under the
            # constant the trainer still has.
            if display_changed and not ed.set_trainer_name(old_const, display_name):
                display_changed = False
                QMessageBox.warning(
                    self, "Rename",
                    f"The name \"{display_name}\" could not be applied. "
                    "The previous name was kept.")

            if not const_changed and not display_changed:
                return
            self.setWindowModified(True)
            if const_changed:
                # Say what Save will update, scripts included
                self.trainers_editor.show_rename_staged(
                    old_const, new_const, previews,
                    svc.rename_out_of_reach(old_const, previews))
                # The list cannot show the new constant yet, so mark the row
                # as carrying an unsaved change.
                self.trainers_editor.mark_dirty(old_const)
                self.sectionDirtyChanged.emit("trainers", True)
                n = len(previews)
                maybe_exec(
                    key="rename_queued_trainer",
                    parent=self,
                    title="Rename Queued",
                    text=(
                        f"Trainer rename {old_const} \u2192 {new_const} staged.\n"
                        f"{n} reference(s) found in source files.\n\n"
                        + (f"Name changed to \"{display_name}\".\n\n"
                           if display_changed else "")
                        +
                        "Changes will be written to disk on File → Save. "
                        f"Until then the editor still shows {old_const}; to "
                        "cancel the rename before saving, open Rename on it "
                        "again."
                    ),
                )
            else:
                maybe_exec(
                    key="rename_queued_trainer",
                    parent=self,
                    title="Name Updated",
                    text=f"Display name changed to \"{display_name}\".",
                )
        except Exception:
            logging.getLogger(__name__).exception("trainer rename failed")

    # ── Move rename ───────────────────────────────────────────────────────────

    def _on_move_rename(self, old_const: str) -> None:
        """Rename a move: its in-game name, its constant, or both."""
        if not self.source_data or not old_const:
            return
        try:
            from ui.custom_widgets.rename_dialog import RenameDialog
            from core.move_enums import read_move_enums
            dlg = RenameDialog(
                self, prefix="MOVE_", entity_type="Move", show_display=True,
                display_limit=read_move_enums(
                    self.project_info.get("dir", "")).name_length)
            dlg.set_old_constant(old_const)
            staged = self._staged_rename_for(dlg, "move", old_const)
            # Pre-populate with the actual in-game name. The Moves editor is
            # asked first: it is what Save writes, and it holds a name changed
            # earlier in this session that the project data does not have yet.
            move_name = ""
            try:
                editor_moves = (self.ui.moves_widget.get_moves_data()
                                if hasattr(self.ui, "moves_widget") else {})
                move_info = (editor_moves.get(old_const)
                             or (self.source_data.get_pokemon_moves() or {}).get(old_const, {}))
                move_name = (move_info.get("name") or "").strip()
            except Exception:
                pass
            if not move_name:
                base = old_const[len("MOVE_"):] if old_const.startswith("MOVE_") else old_const
                move_name = base.replace("_", " ")
            dlg.set_display_name(move_name)
            result = dlg.exec_with_preview(
                self.source_data.refactor_service,
                lambda new, name: self.source_data.refactor_service.rename_move(
                    old_const, new, display_name=name, preview=True))
            if result == RenameDialog.CANCEL_STAGED:
                self._cancel_staged_rename("move", old_const, staged)
                return
            if result != QDialog.DialogCode.Accepted:
                return
            _, new_const, display_name = dlg.get_values()
            if not new_const:
                return
            if staged and new_const == old_const:
                # The original constant was typed back: that cancels it.
                self._cancel_staged_rename("move", old_const, staged)
                staged = None

            # Compared against what Save would do if nothing is changed now.
            const_changed = new_const != (staged or old_const)
            # Case-sensitive: "POUND" → "Pound" IS a real change even though
            # the constant stays MOVE_POUND.
            display_changed = display_name != move_name

            if not const_changed and not display_changed:
                return  # truly nothing changed

            previews = []
            if const_changed:
                svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
                if svc is None:
                    QMessageBox.warning(self, "Rename", "Refactor service unavailable.")
                    return
                # Queue the rename (also returns preview list of source-file hits).
                # C1: the service refuses a rename whose substring replace
                # would rewrite other moves. Refusing is the whole point, so
                # show it and stop before anything has changed.
                try:
                    # No name is staged with it: the name is ordinary data and
                    # the editor's own save writes it. A name carried here
                    # would overwrite a newer one set before the Save.
                    previews = svc.rename_move(old_const, new_const,
                                               display_name="")
                except UnsafeRenameError as exc:
                    QMessageBox.warning(self, "Rename blocked", str(exc))
                    return

            # A constant rename is STAGED, never applied to memory. Until
            # File > Save the game files still call this move by its old
            # constant, and the writers that run during Save look moves up
            # by what is on disk (battle_moves.h is rebuilt slot by slot from
            # constants/moves.h; a description is found by a variable name
            # derived from the constant). Re-keying the Moves editor or the
            # project data here made those writers find "no data" for the
            # renamed slot: Save wrote a `{0}` placeholder over the move's
            # battle data and appended a second description entry. So every
            # file is written under the OLD constant, the rename step at the
            # end of Save converts them all together, and the reload that
            # follows shows the new constant. Every rename handler in this
            # file works this way.
            #
            # The NAME is ordinary move data, so it goes into the Moves
            # editor now — the editor is what Save writes — under the
            # constant the move still has.
            if display_changed and hasattr(self.ui, "moves_widget"):
                self.ui.moves_widget.set_move_name(old_const, display_name)

            self.setWindowModified(True)
            if const_changed:
                # The list cannot show the new constant yet, so mark the row
                # as carrying an unsaved change.
                self._on_move_edited()
                n = len(previews)
                maybe_exec(
                    key="rename_queued_move",
                    parent=self,
                    title="Rename Queued",
                    text=(
                        f"Move rename  {old_const}  →  {new_const}  staged.\n"
                        f"{n} reference(s) found in source files.\n\n"
                        "Changes will be written to disk on File → Save. "
                        f"Until then the editor still shows {old_const}; to "
                        "cancel the rename before saving, open Rename on it "
                        "again."
                    ),
                )
            else:
                maybe_exec(
                    key="rename_queued_move",
                    parent=self,
                    title="Name Updated",
                    text=f"Display name changed to \"{display_name}\".",
                )
        except Exception:
            logging.getLogger(__name__).exception("move rename failed")

    # ── Item rename ───────────────────────────────────────────────────────────

    def _on_item_rename(self, old_const: str) -> None:
        """Rename an item: its in-game name, its constant, or both.

        The dialog opens holding the item's current name and constant. The two
        boxes are independent — an item's constant is not derived from its name
        (ITEM_SAFARI_BALL is named "SAFARI BALL"), so nothing changes that the
        user did not edit. A name change goes through the Items editor exactly
        as if it had been typed into its Name box. A constant change is STAGED
        with the rename service and applied to the files at the end of
        File → Save; until then the editor and the project data keep the old
        constant (see _on_move_rename).
        """
        if not self.source_data or not old_const:
            return
        try:
            from ui.custom_widgets.rename_dialog import RenameDialog
            ie = self.items_editor
            old_display = ie.item_name(old_const)
            measure, name_cap = ie.item_name_limit()
            dlg = RenameDialog(
                self, prefix="ITEM_", entity_type="Item", show_display=True,
                name_drives_constant=False,
                display_limit=name_cap, display_measure=measure)
            dlg.set_old_constant(old_const)
            staged = self._staged_rename_for(dlg, "item", old_const)
            dlg.set_display_name(old_display)
            result = dlg.exec_with_preview(
                self.source_data.refactor_service,
                lambda new, _name: self.source_data.refactor_service.rename_item(
                    old_const, new, display_name="", preview=True))
            if result == RenameDialog.CANCEL_STAGED:
                self._cancel_staged_rename("item", old_const, staged)
                return
            if result != QDialog.DialogCode.Accepted:
                return
            _, new_const, display_name = dlg.get_values()
            if not new_const:
                return
            if staged and new_const == old_const:
                # The original constant was typed back: that cancels it.
                self._cancel_staged_rename("item", old_const, staged)
                staged = None

            # Compared against what Save would do if nothing is changed now.
            const_changed = new_const != (staged or old_const)
            # A capitalisation-only edit ("LETTER" → "Letter") IS a change.
            # An emptied box is not: an item cannot have a blank name, so
            # clearing the box means "leave the name alone".
            display_changed = (bool(display_name)
                               and display_name != old_display.strip())
            if not const_changed and not display_changed:
                return  # truly nothing changed

            previews = []
            if const_changed:
                if new_const in ie.collect_all():
                    QMessageBox.warning(
                        self, "Rename",
                        f"{new_const} already exists. Pick a different "
                        "constant.")
                    return
                svc = getattr(getattr(self, "source_data", None), "refactor_service", None)
                if svc is None:
                    QMessageBox.warning(self, "Rename", "Refactor service unavailable.")
                    return
                # Stage the rename FIRST. The service refuses a rename whose
                # replace would rewrite other items; if it does, stop before
                # anything has changed.
                try:
                    # No name is staged with it: the name is ordinary data and
                    # the editor's own save writes it. A name carried here
                    # would overwrite a newer one typed before the Save.
                    previews = svc.rename_item(
                        old_const, new_const, display_name="")
                except UnsafeRenameError as exc:
                    QMessageBox.warning(self, "Rename blocked", str(exc))
                    return

            # The name: same path as typing it in the Name box, under the
            # constant the item still has.
            if display_changed and not ie.set_item_name(old_const, display_name):
                display_changed = False
                QMessageBox.warning(
                    self, "Rename",
                    f"The name \"{display_name}\" could not be applied — it "
                    "is too long for the game's item-name buffer. The "
                    "previous name was kept.")

            if not const_changed and not display_changed:
                return
            self.setWindowModified(True)
            if const_changed:
                # Nothing in memory is re-keyed (items.json is positional, and
                # the icon table is written by constant). The list cannot show
                # the new constant yet, so mark the row as carrying an unsaved
                # change.
                self._on_item_edited()
                n = len(previews)
                maybe_exec(
                    key="rename_queued_item",
                    parent=self,
                    title="Rename Queued",
                    text=(
                        f"Item rename  {old_const}  →  {new_const}  staged.\n"
                        f"{n} reference(s) found in source files.\n\n"
                        + (f"Name changed to \"{display_name}\".\n\n"
                           if display_changed else "")
                        +
                        "Changes will be written to disk on File → Save. "
                        f"Until then the editor still shows {old_const}; to "
                        "cancel the rename before saving, open Rename on it "
                        "again."
                    ),
                )
            else:
                maybe_exec(
                    key="rename_queued_item",
                    parent=self,
                    title="Name Updated",
                    text=f"Display name changed to \"{display_name}\".",
                )
        except Exception:
            logging.getLogger(__name__).exception("item rename failed")

    # ── Legacy table-based trainer methods (kept for fallback compatibility) ──

    def load_trainers_table(self):
        """Populate the trainers table with trainer data."""
        if not self.source_data:
            return
        trainers = self.source_data.get_pokemon_trainers()
        ordered = sorted(trainers.keys())
        self.ui.trainers_table.setRowCount(len(ordered))
        for row, const in enumerate(ordered):
            info = trainers.get(const, {})
            values = [
                const,
                info.get("trainerClass", ""),
                info.get("trainerName", ""),
                info.get("items", ""),
                info.get("doubleBattle", ""),
                info.get("aiFlags", ""),
                info.get("party", ""),
            ]
            for col, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                if col == 0:
                    try:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    except AttributeError:
                        item.setFlags(item.flags())
                if col == 5:
                    # AI Flags — make non-editable via keyboard (dialog opened on double-click)
                    try:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    except AttributeError:
                        pass
                    # Build tooltip showing what each active flag does
                    raw_flags = str(val)
                    active = {f.strip() for f in raw_flags.split("|") if f.strip()}
                    tip_lines = []
                    for flag_const, flag_desc in self._AI_SCRIPT_FLAGS:
                        if flag_const in active:
                            tip_lines.append(f"• {flag_desc}")
                    if tip_lines:
                        item.setToolTip("\n".join(tip_lines))
                    else:
                        item.setToolTip("No AI flags set — double-click to edit")
                self.ui.trainers_table.setItem(row, col, item)

    def save_trainers_table(self):
        """Save edits from the trainers table back to the data manager."""
        if not self.source_data:
            return
        trainers = self.source_data.get_pokemon_trainers()
        for row in range(self.ui.trainers_table.rowCount()):
            const = self.ui.trainers_table.item(row, 0).text()
            cls = self.ui.trainers_table.item(row, 1).text()
            name = self.ui.trainers_table.item(row, 2).text()
            items = self.ui.trainers_table.item(row, 3).text()
            dbl = self.ui.trainers_table.item(row, 4).text()
            ai = self.ui.trainers_table.item(row, 5).text()
            party = self.ui.trainers_table.item(row, 6).text()
            entry = trainers.setdefault(const, {})
            entry.update(
                {
                    "trainerClass": cls,
                    "trainerName": name,
                    "items": items,
                    "doubleBattle": dbl,
                    "aiFlags": ai,
                    "party": party,
                }
            )
        self.source_data.data["pokemon_trainers"].data = trainers

    def update_action(self):
        """
        Performs an action based on the ui action.
        """
        origin = self.sender()
        if origin == self.ui.actionNew_Project:
            # Open dialog asking to save first
            qm = QMessageBox
            ret = qm.question(
                self,
                "Save Project",
                "Would you like to save your current project before creating a new one?",
                qm.StandardButton.Yes | qm.StandardButton.No,
            )
            if ret == qm.StandardButton.Yes:
                # Do not offer the New Project dialog if the save the user
                # asked for did not happen (2026-11-08).
                if not self._save_for_destructive_action(
                        "create the new project"):
                    return
            d = NewProject(parent=self)
            d.show()
        elif origin == self.ui.actionOpen_in_Terminal:
            self._open_terminal_in_project()
        elif origin == self.ui.actionChange_Plugin:
            self.change_plugin()
        elif origin == self.ui.actionRename_Entity:
            self.rename_entity()

    def change_plugin(self):
        """No-op — plugin system removed. Only pokefirered is supported."""
        pass

    def _show_species_name(self, species: str, display: str) -> None:
        """Show a species' new display name where the Pokemon tab is already
        showing that species: its row in the list — found by its constant,
        never "whichever row is selected" — and the Name box when it is the
        species on screen. The Name box matters beyond looks: Save reads it
        back for the species on screen, so a stale one would undo the
        change."""
        try:
            tree = self.ui.tree_pokemon
            for i in range(tree.topLevelItemCount()):
                top = tree.topLevelItem(i)
                rows = [top] + [top.child(j) for j in range(top.childCount())]
                for row in rows:
                    if row is not None and row.text(1) == species:
                        row.setText(0, display)
        except Exception:
            logging.getLogger(__name__).exception(
                "could not relabel %s in the species list", species)
        self._relabel_evo_species()
        on_screen = (getattr(self, "previous_selected_species", None) == species
                     and not getattr(self, "previous_selected_form", None))
        if on_screen:
            try:
                self.ui.species_name.setText(display)
            except Exception:
                logging.getLogger(__name__).exception(
                    "could not refresh the Name box for %s", species)

    def _apply_species_name_only(self, species: str, display: str) -> None:
        """Change a Pokemon's display name and nothing else.

        The name goes into the editor's data now and is staged for the
        files; File > Save writes it. No constant, graphics symbol or folder
        is involved, nothing is added to the rename history, and the project
        is not reloaded afterwards.
        """
        self.source_data.set_species_display_name(species, display)
        self.source_data.refactor_service.queue_species_name(species, display)
        self._show_species_name(species, display)
        # An unsaved edit to this species, marked the way every other one is.
        self._mark_list_item_dirty(
            self.ui.tree_pokemon, True, match_col=1, match_value=species)
        self.setWindowModified(True)
        self.sectionDirtyChanged.emit("species", True)
        maybe_exec(
            key="rename_name_updated_species",
            parent=self,
            title="Name Updated",
            text=(f'Display name changed to "{display}".\n\n'
                  "It will be written to disk on File → Save."),
        )

    def rename_entity(self, species: str | None = None):
        """
        Interactive species rename flow.

        If *species* is provided (e.g. called from the Rename button on the
        info panel while a species is already selected) the species-picker
        dropdown is skipped entirely.  When called from Tools → Rename Entity
        with no argument, the picker is shown so the user can choose any species.

        Queues the rename; actual file changes occur on Save.
        """
        if not self.source_data:
            return
        from ui.custom_widgets.rename_dialog import RenameDialog, _display_to_suffix

        chosen_species = species

        if chosen_species is None:
            # ── Species picker (only when not already on a specific species) ──
            from PyQt6.QtWidgets import QInputDialog
            species_data = self.source_data.get_pokemon_data() or {}
            dex = self.source_data.get_national_dex() or []
            ordered = [d.get("species") for d in dex if isinstance(d, dict) and d.get("species") in species_data]
            if not ordered:
                ordered = sorted(species_data.keys())

            current_species = getattr(self, "previous_selected_species", None)
            try:
                sel_idx = ordered.index(current_species) if current_species in ordered else 0
            except Exception:
                sel_idx = 0

            labels = []
            for sp in ordered:
                name = self.source_data.get_species_info(sp, "speciesName") or sp
                labels.append(f"{name} ({sp})")
            choice, ok = QInputDialog.getItem(self, "Select Species to Rename", "Species:", labels, sel_idx, False)
            if not ok:
                return
            try:
                chosen_species = ordered[labels.index(choice)]
            except Exception:
                chosen_species = ordered[sel_idx]

        # ── Rename dialog ──────────────────────────────────────────────────
        old_const = chosen_species
        display_name = self.source_data.get_species_info(chosen_species, "speciesName")
        if not display_name:
            base = old_const[len("SPECIES_"):] if old_const.startswith("SPECIES_") else old_const
            display_name = base.replace("_", " ").title()

        dialog = RenameDialog(self, prefix="SPECIES_", entity_type="Species", show_display=True)
        dialog.set_old_constant(old_const)
        staged = self._staged_rename_for(dialog, "species", old_const)
        # The name the editor's data holds. A staged rename carries the name
        # it WILL give the species; the data does not have that until Save.
        current_name = display_name
        if staged:
            staged_op = self.source_data.refactor_service.staged_op(
                "species", old_const) or {}
            display_name = staged_op.get("display") or display_name
        dialog.set_display_name(display_name)

        # Live preview function
        def _update_preview():
            try:
                new_const = dialog.new_edit.text().strip() or old_const
                disp = dialog.display_edit.text().strip() or display_name
                previews = self.source_data.refactor_service.preview_patch_plan(old_const, new_const, disp)
                dialog.set_preview(previews)
            except Exception:
                pass
        try:
            dialog.new_edit.textChanged.connect(_update_preview)
            dialog.display_edit.textChanged.connect(_update_preview)
        except Exception:
            pass
        _update_preview()

        result = dialog.exec()
        if result == RenameDialog.CANCEL_STAGED:
            self._cancel_staged_rename("species", old_const, staged)
            # The staged rename's name was on show; put the real one back.
            self._show_species_name(old_const, current_name)
            return
        if result != QDialog.DialogCode.Accepted:
            return
        old, new, display = dialog.get_values()
        if not old or not new or not display:
            return
        if staged and new == old:
            # The original constant was typed back: that cancels it.
            self._cancel_staged_rename("species", old, staged)
            self._show_species_name(old, current_name)
            staged = None
            display_name = current_name
        # What Save will do with the constant if nothing is changed now.
        standing = staged or old
        # Nothing was changed: OK must behave like Cancel. Without this exit
        # an untouched dialog queued a rename of the species to ITSELF, and
        # on Save that wrote a history entry, re-ordered the cache files,
        # reloaded the project and could rewrite the species' graphics
        # symbols to match the casing of its name. A name-only or a
        # constant-only edit is a real change and still goes through.
        if new == standing and display == (display_name or "").strip():
            return
        # Only the NAME changed, and only cosmetically — capitalisation,
        # spacing or punctuation, so it still derives the same constant.
        # That is ordinary species data, not a rename, so it takes the light
        # path: set the name, stage it for Save, stop. It used to run the
        # whole rename against the species itself: a "renamed X to X" history
        # entry, the species moved to the end of two cache files, a full
        # project reload, and — for a species whose graphics symbol is not
        # the CamelCase of its name — that symbol rewritten across the source.
        if (new == standing and _display_to_suffix(display)
                == _display_to_suffix(display_name or "")):
            self._apply_species_name_only(old, display)
            return

        preview = self.source_data.refactor_service.preview_patch_plan(
            old, new, display
        )

        if not preview:
            QMessageBox.information(self, "Rename Entity", "No occurrences found")
            return

        msg = "\n".join(f"{p[0]}:{p[1]}  {p[2]!r} → {p[3]!r}" for p in preview[:10])
        more = f"\n…and {len(preview) - 10} more" if len(preview) > 10 else ""
        try:
            kept = self.source_data.refactor_service.preview_kept_text(
                old, new, display)
        except Exception:
            logging.getLogger(__name__).exception(
                "rename: kept-text preview failed")
            kept = []
        proceed = maybe_exec(
            key="rename_apply_confirm",
            parent=self,
            title="Apply Rename?",
            text=(
                f"Found {len(preview)} changes in name/Pokédex/cache files.\n"
                f"Token sweeps across src/ and include/ will also apply on Save.\n\n"
                + msg + more + _kept_text_note(kept)
            ),
            icon=QMessageBox.Icon.Question,
            buttons=QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            default_button=QMessageBox.StandardButton.Yes,
        )
        if proceed != QMessageBox.StandardButton.Yes:
            return

        # Queue rename (staged in memory) with the last plan. Actual file changes happen on Save.
        try:
            plan = self.source_data.refactor_service._build_patch_plan(old, new, display)  # type: ignore
        except Exception:
            plan = None
        self.source_data.refactor_service.queue_species_rename(old, new, display, plan)
        # Do not change selection constant until after Save; keep UI on old constant.
        # Show the new name on THIS species only — its own row, and the Name
        # box only when it is the species on screen — and only now that the
        # rename is confirmed. This used to write into the selected row and
        # the Name box before the confirmation, whichever species they
        # belonged to: renaming another species from Tools > Rename renamed
        # the one on screen as well (Save reads the Name box back), and
        # answering No still changed the name.
        self._show_species_name(old, display)
        maybe_exec(
            key="rename_complete",
            parent=self,
            title="Rename Complete",
            text=("Rename queued. Changes will be applied on File > Save.\n\n"
                  "To cancel it before saving, open Rename on this Pokémon "
                  "again."),
        )
        # Mark window dirty so user knows to Save
        self.setWindowModified(True)

    # ── Save progress dialog ─────────────────────────────────────────────────

    def _make_save_dialog(self) -> "QDialog":
        """Build and return a modal, uncloseable save-progress dialog.

        Each call to dlg.step(text) marks the *previous* step done (green check)
        and adds the new step as the active row (yellow arrow).  dlg.finish()
        marks the final step done and auto-closes after a short delay.
        dlg.log_line(text) appends a sub-line under the current step.
        """
        from PyQt6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QSizePolicy
        from PyQt6.QtGui import QColor

        # Parent to the top-level window so the dialog is visible when
        # PorySuite is embedded inside the UnifiedMainWindow.
        top = self
        while top.parentWidget():
            top = top.parentWidget()
        dlg = QDialog(top)
        dlg.setWindowTitle("Saving…")
        dlg.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.CustomizeWindowHint |
            Qt.WindowType.WindowTitleHint
        )
        dlg.setModal(True)
        dlg.setMinimumWidth(420)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        title_lbl = QLabel("Saving project…")
        title_lbl.setStyleSheet("font-size: 13px; font-weight: bold; color: #cdd6f4;")
        layout.addWidget(title_lbl)

        lst = QListWidget()
        lst.setFont(QFont("Consolas", 9))
        lst.setStyleSheet(
            "QListWidget { background:#1e1e1e; border:1px solid #3a3a3a;"
            " border-radius:4px; color:#d4d4d4; }"
            "QListWidget::item { padding: 3px 6px; }"
        )
        lst.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lst.setMinimumHeight(200)
        layout.addWidget(lst, 1)

        # Tracks the index of the currently-active step item
        _state = {"active_idx": -1}

        def _pump():
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

        def _mark_done(idx: int) -> None:
            """Rewrite item at idx to show a done checkmark."""
            item = lst.item(idx)
            if item is None:
                return
            raw = item.data(Qt.ItemDataRole.UserRole) or item.text()
            item.setText(f"[done] {raw}")
            item.setForeground(QColor("#a6e3a1"))

        def _step(text: str) -> None:
            # Mark previous step done
            if _state["active_idx"] >= 0:
                _mark_done(_state["active_idx"])
            # Add new active step
            item = QListWidgetItem(f"  >>  {text}…")
            item.setData(Qt.ItemDataRole.UserRole, text)
            item.setForeground(QColor("#f9e2af"))
            lst.addItem(item)
            lst.scrollToBottom()
            _state["active_idx"] = lst.count() - 1
            title_lbl.setText(f"Saving… ({text})")
            _pump()

        def _log_line(text: str) -> None:
            item = QListWidgetItem(f"       {text}")
            item.setForeground(QColor("#6c7086"))
            lst.addItem(item)
            lst.scrollToBottom()
            _pump()

        def _finish(failed: bool = False) -> None:
            if _state["active_idx"] >= 0:
                _mark_done(_state["active_idx"])
            colour = "#f38ba8" if failed else "#a6e3a1"
            title_lbl.setText("Some changes were NOT saved" if failed
                              else "Saved successfully")
            title_lbl.setStyleSheet(
                f"font-size: 13px; font-weight: bold; color: {colour};")
            done_item = QListWidgetItem("Finished, with problems." if failed
                                        else "All changes written.")
            done_item.setForeground(QColor(colour))
            lst.addItem(done_item)
            lst.scrollToBottom()
            _pump()
            if QTimer:
                QTimer.singleShot(800, dlg.accept)
            else:
                dlg.accept()

        dlg.step     = _step
        dlg.log_line = _log_line
        dlg.finish   = _finish
        return dlg

    def _flush_items_for_save(self) -> bool:
        """Flush the Items editor and REPORT what happened. Returns True on
        a clean save.

        WHY THIS EXISTS (2026-10-29). Both save paths used to do this inline
        inside a blanket swallow::

            update_main_tabs()  try: ... save_items_table() ... except AttributeError: pass
            update_save()       try: save_items_table()
                                     items_editor.save_icon_changes()
                                except Exception: pass

        so a failing item save silently discarded the user's pending edits,
        and `save_icon_changes()`'s bool result — its only way of reporting a
        failed `item_icon_table.h` write — was thrown away at both call sites.
        `update_save()` is what Save All records as "PorySuite data", so the
        loss was still reported as a successful save.

        Failures are appended to ``self._item_save_errors``, which Save All
        reads. Nothing here clears the editor's pending edits, so a failure
        stays retryable. Both halves are attempted even if the first fails —
        skipping the icons because the data write raised would hide a second,
        independent problem.
        """
        self._item_save_errors = []
        ie = getattr(self, "items_editor", None)
        if ie is None:
            return True                      # tab not built yet: nothing to do

        # 1. item data
        try:
            self.save_items_table()
        except Exception as e:
            msg = f"item data could not be saved: {e}"
            self._item_save_errors.append(msg)
            self.logSignal.emit(f"Error saving items: {e}")
            import logging as _lg
            _lg.getLogger(__name__).exception("save_items_table failed")

        # 1b. the item TABLE — would the write about to happen be refused?
        # The data layer refuses on its own to write an item table that shrank
        # or whose existing slots changed order, but it can only log that. Ask
        # it here so the refusal reaches the user as "NOT saved".
        try:
            problem = self.source_data.data["pokemon_items"].pending_write_problem()
        except Exception:
            problem = None
            import logging as _lg
            _lg.getLogger(__name__).exception("item table pre-check failed")
        if problem:
            msg = (f"the item table was NOT written: {problem}. This is a "
                   f"PorySuite fault, not something you did — your edits are "
                   f"still in the editor")
            self._item_save_errors.append(msg)
            self.logSignal.emit(f"Error saving items: {msg}")

        # 2. icons — attempted regardless, and its RESULT is checked
        try:
            if ie.save_icon_changes() is False:
                msg = ("item icons could not be written to "
                       "item_icon_table.h")
                self._item_save_errors.append(msg)
                self.logSignal.emit(f"Error saving item icons: {msg}")
        except Exception as e:
            msg = f"item icons could not be saved: {e}"
            self._item_save_errors.append(msg)
            self.logSignal.emit(f"Error saving item icons: {e}")
            import logging as _lg
            _lg.getLogger(__name__).exception("save_icon_changes failed")

        # 3. Fling powers (only projects that have a table for them)
        try:
            ie.save_fling_changes()
        except Exception as e:
            msg = f"Fling powers could not be saved: {e}"
            self._item_save_errors.append(msg)
            self.logSignal.emit(f"Error saving items: {msg}")
            import logging as _lg
            _lg.getLogger(__name__).exception("save_fling_changes failed")

        return not self._item_save_errors

    def update_save(self, defer_renames: bool = False):
        """
        Updates the save data for the previously selected species, saves general data,
        parses data to C code, and removes "*" from the names of modified Pokémon.

        With *defer_renames* the staged renames stay staged: the caller runs
        ``apply_deferred_renames`` once every other editor has written its
        files under the old names.
        """
        # Guard against re-entrant saves (e.g. from processEvents during the dialog)
        if getattr(self, "_save_in_progress", False):
            return
        self._save_in_progress = True

        # Group A repair: failures recorded by `_note_write` land here. Reset
        # per save so one run's failures cannot suppress the next run's clean
        # finish. See the contract above `_note_write`.
        self._write_failures: list[str] = []

        # Capture the current species edits IMMEDIATELY, before any dialog or
        # processEvents call.  processEvents pumps queued QTimer callbacks
        # (e.g. _reapply_slider from update_data) that overwrite the inline
        # widgets with fallback values, clobbering the user's edits.
        if self.previous_selected_species is not None:
            self.save_species_data(self.previous_selected_species,
                                   self.previous_selected_form)
        # Flag: species data was already captured above. update_main_tabs must
        # NOT call save_species_data again — by then processEvents will have
        # clobbered the widgets back to stale/fallback values.
        self._species_already_captured = True

        # Form-change rules (Forms sub-tab) are written by their own path. Save
        # must include them: they used to survive only a click on the tab's own
        # Save button. A refusal lands on `_write_failures` (reset above).
        self._flush_form_rules_for_save()

        # Open the progress dialog — this is the only visible thing during save.
        # The central widget's updates are suppressed so tree/list repopulation
        # during load_data() does not produce flicker.
        dlg = self._make_save_dialog()
        # show() then immediately processEvents so the dialog renders before we
        # start the heavy work. We do NOT call exec() here — the dialog is driven
        # by step() / finish() which each call processEvents internally.
        dlg.show()
        dlg.raise_()
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

        central = self.centralWidget()
        if central:
            central.setUpdatesEnabled(False)

        try:
            dlg.step("Collecting edits")

            # Flush ALL editors unconditionally. update_main_tabs() relies
            # on previous_main_tab which is broken in the unified window
            # (tabs are reparented into a stack, mainTabs index never changes).
            # Species data was already captured at line ~6995 above.
            try:
                self._flush_pokedex_panel()
            except Exception:
                pass
            # Items report their own outcome rather than vanishing into a
            # blanket swallow; Save All reads self._item_save_errors.
            self._flush_items_for_save()
            try:
                self.save_moves_defs_table()
            except Exception:
                pass
            try:
                self._save_trainers_editor()
            except Exception:
                pass
            try:
                self._save_trainer_classes()
            except Exception:
                pass
            try:
                self._save_trainer_graphics()
            except Exception:
                pass
            try:
                self._save_overworld_graphics()
            except Exception:
                pass
            try:
                self._save_battle_anims()
            except Exception:
                pass
            try:
                self.save_abilities_editor()
            except Exception:
                pass
            # Learnset table (only if on that sub-tab)
            try:
                if self._is_learnset_tab(
                        self.ui.tab_pokemon_data.currentIndex()):
                    self.save_species_learnset_table()
            except Exception:
                pass

            # Save general data
            if hasattr(self, "source_data") and self.source_data is not None:
                # Header regeneration below is UNCONDITIONAL.  A former
                # "Apply C Header Changes?" confirmation dialog used to gate
                # the whole header-writing block — but save_data() above had
                # ALREADY written every src/data/*.json, so clicking "No"
                # silently desynced the .h files from the JSON: a renamed
                # trainer kept its old name in-game while the editor (which
                # reads the JSON) showed the new one.  A save must always
                # write both halves, so that veto has been removed.

                # If there are staged renames, apply them first and reload, then avoid
                # reassigning dex numbers this save to preserve ordering.
                rename_pending = 0
                try:
                    # Real renames only: a staged name-only change is ordinary
                    # data and must not hold back the Pokedex order below.
                    rename_pending = (
                        self.source_data.refactor_service.staged_rename_count())
                except Exception:
                    pass

                # Pokedex panel was already flushed above in the "Collecting edits" block.

                if rename_pending == 0:
                    # Update Pokédex ordering from the UI
                    previous_nat = self.source_data.get_national_dex() or []
                    dex_list = []
                    current_entries = {
                        d["dex_constant"]: d for d in previous_nat
                    }
                    for i in range(self.ui.list_pokedex_national.count()):
                        item = self.ui.list_pokedex_national.item(i)
                        const = item.data(Qt.ItemDataRole.UserRole)
                        entry = current_entries.get(const, {"dex_constant": const})
                        entry["dex_num"] = i + 1
                        dex_list.append(entry)
                    # The list IS the dex order, so nothing else can notice if
                    # it has gone wrong. Check before writing, and before any
                    # of it reaches the species table below.
                    if self._dex_order_is_sane(
                            "National", dex_list, previous_nat):
                        for i, entry in enumerate(dex_list):
                            species = entry.get("species")
                            if not species:
                                continue
                            sdata = self.source_data.get_pokemon_data().get(species)
                            if sdata is not None:
                                sdata["dex_num"] = i + 1
                                sdata["dex_constant"] = entry.get("dex_constant")
                        self.source_data.data["pokedex"].data["national_dex"] = dex_list

                    # The regional list keeps its model up to date as the user
                    # drags, so there is nothing to rebuild here. This is a
                    # last check that what is on screen still matches what is
                    # about to be written.
                    #
                    # The old code here rebuilt the regional list by reading
                    # every row's UserRole. That cannot be done any more: the
                    # list now carries section headers and a boundary divider,
                    # which are not Pokemon, and it was also rebuilding the
                    # DERIVED view rather than the ordering and boundary that
                    # actually get serialized.
                    try:
                        read = self._read_regional_list()
                        if read is not None:
                            self._set_hoenn_model(*read)
                    except Exception:
                        logging.getLogger(__name__).exception(
                            "regional dex readback failed")

                # Consolidate global Moves table edits before save
                dlg.step("Writing moves")
                try:
                    self.save_moves_defs_table()
                except Exception:
                    pass

                # Flush trainer editor edits and write any modified party C code
                dlg.step("Writing trainers")
                try:
                    self._save_trainers_editor()
                except Exception:
                    pass
                try:
                    self._save_trainer_classes()
                except Exception:
                    pass
                try:
                    self._save_trainer_graphics()
                except Exception:
                    pass
                try:
                    self._save_overworld_graphics()
                except Exception:
                    pass
                try:
                    self._save_battle_anims()
                except Exception:
                    pass

                # Flush abilities editor and write abilities.h files
                dlg.step("Writing abilities")
                try:
                    self.save_abilities_editor()
                except Exception:
                    pass

                # Save Config tab (config.mk + include/config.h) if dirty
                dlg.step("Writing config")
                try:
                    if hasattr(self, "config_tab") and self.config_tab.has_changes():
                        self.config_tab.save()
                        dlg.log_line("config.mk / include/config.h updated")
                except Exception:
                    pass

                # Save Text Editor tab (all game text) if dirty
                dlg.step("Writing game text")
                try:
                    if hasattr(self, "ui_tab") and self.ui_tab.has_changes():
                        self.ui_tab.save()
                        dlg.log_line("Game text entries updated")
                except Exception:
                    pass

                # Push the Text Editor's item/dex text edits INTO the shared model
                # HERE — after the Items/Pokédex editors' own flushes earlier in
                # this method (save_items_table replaces pi.data; _flush_pokedex_
                # panel writes national_dex), and BEFORE save_data() serialises the
                # JSON below. So the Text Editor's values win and are not clobbered.
                # These entries are model-backed (never file-written by the Text
                # Editor's own save), which is why this push is required.
                try:
                    n_pushed = self._push_text_editor_model_edits()
                    if n_pushed:
                        dlg.log_line(f"Item/Pokédex text: {n_pushed} field(s) from Text Editor")
                except Exception:
                    logging.exception("push_text_editor_model_edits failed")

                # Save JSON + write C headers BEFORE renames, so that fields
                # like categoryName/description are written into species_info.h
                # first.  Rename operations modify those headers in place, and the
                # subsequent reload re-extracts from them — so the new fields
                # survive the round-trip.
                dlg.step("Writing JSON data")
                self.save_data(parse_headers=False)
                dlg.log_line("Project JSON saved")

                dlg.step("Writing C headers")
                # Header writes are UNCONDITIONAL — save() above already wrote
                # every src/data/*.json, so the matching .h files must always
                # be regenerated in the same save or the build compiles stale
                # headers (the json/header-split bug).
                # Write species stats directly to species_info.h — this
                # bypasses the broken plugin parse_to_c_code pipeline and
                # mirrors the approach used by the evolution editor.
                n_patched = self._write_species_info_header()
                self._note_write(
                    "species_info.h", n_patched, dlg,
                    ok_msg="species_info.h updated ({n} species patched)",
                    noop_msg="species_info.h: already up to date")

                # Innate abilities table — only on projects with the innate system
                # (the engine's GetBattlerInnate reads it); vanilla projects skip it.
                n_innate = self._write_innate_abilities_header()
                # -2 means "this project has no innate system", which is a
                # legitimate skip, not a failure.
                self._note_write(
                    "innate_abilities.h", n_innate, dlg, skipped=(-2,),
                    ok_msg="innate_abilities.h updated ({n} species with innates)",
                    skipped_msg="innate_abilities.h: no innate system in this project")

                # Write pokedex entries (category) and description text.
                # These two had NO failure branch at all before this repair —
                # `if n and n > 0` is False for -1, so a failed write produced
                # no message of any kind (finding NEW2).
                n_dex = self._write_pokedex_entries_header()
                self._note_write(
                    "pokedex_entries.h", n_dex, dlg,
                    ok_msg="pokedex_entries.h updated ({n} categories)")
                n_desc = self._write_pokedex_text_header()
                self._note_write(
                    "pokedex_text_fr.h", n_desc, dlg,
                    ok_msg="pokedex_text_fr.h updated ({n} descriptions)")

                # Write moves/learnsets directly to C headers
                n_moves = self._write_moves_headers()
                self._note_write(
                    "Learnset headers", n_moves, dlg,
                    ok_msg="Learnset headers updated ({n} species patched)",
                    noop_msg="Learnset headers: already up to date")

                # items.h is regenerated from items.json by the build (jsonproc).
                n_items = self._write_items_header()
                self._note_write(
                    "items.h", n_items, dlg, skipped=(-2,),
                    ok_msg="items.h regenerated ({n} items)",
                    skipped_msg="items.h: build-generated from items.json — "
                                "left for the build to regenerate")

                # Write new move entries to header files if any were added
                try:
                    new_moves_set = self.ui.moves_widget.get_new_moves() if hasattr(self.ui, "moves_widget") else set()
                    if new_moves_set:
                        all_moves = self.source_data.get_pokemon_moves() or {}
                        all_descs = {}
                        try:
                            pm = self.source_data.data.get("pokemon_moves")
                            if pm and pm.data:
                                all_descs = pm.data.get("move_descriptions", {})
                        except Exception:
                            pass
                        new_moves_data = {k: all_moves[k] for k in new_moves_set if k in all_moves}
                        dlg.step("Writing new move headers")
                        # NEW4, reporting half. Each of these four writes a
                        # DIFFERENT engine file, and each used to be
                        # `if n > 0: log(...)` with no else — so a failure was
                        # silent while the remaining writers carried on,
                        # leaving the engine source referring to a constant
                        # that was never defined (a reproduced build break).
                        # Reporting is fixed here; the partial-commit and
                        # retry behaviour is Group B, and NEW4 is NOT repaired
                        # until that lands.
                        ok = self._write_new_moves_guarded(
                            new_moves_data, all_descs, dlg)
                        # Only forget that these moves are new once every file
                        # that describes them actually took the write. The set
                        # is the ONLY record that they still need writing, so
                        # clearing it after a failure made the loss permanent.
                        if ok:
                            self.ui.moves_widget.clear_new_moves()
                            # From here on these are existing moves.
                            self._move_anims_at_load.update({
                                c: d.get("animation") or "Move_POUND"
                                for c, d in new_moves_data.items()})
                except Exception:
                    logging.exception("New-move header writing failed")
                    self._write_failures.append(
                        "New move headers: an unexpected error stopped the "
                        "write. The new move(s) are still pending.")

                # An existing move given another animation in the Moves tab.
                self._note_write(
                    "battle_anim_scripts.s (animation picked in the Moves tab)",
                    self._write_changed_move_animations(), dlg,
                    ok_msg="battle_anim_scripts.s: {n} moves use another animation")
                if hasattr(self, "battle_anim_tab"):
                    self.battle_anim_tab.reload_move_table()

                # Regenerate the plugin-pipeline headers (trainers.h,
                # battle_anim_scripts.s, evolutions / constants / starters /
                # pokedex …).  Like the direct writers above this MUST run on
                # every save — save_data() already wrote every src/data/*.json,
                # so skipping the matching .h regeneration leaves the build
                # compiling stale headers (a renamed trainer keeps its OLD
                # name in-game while the editor, which reads the JSON, shows
                # the new one).  species / items / moves are flagged so this
                # pass does not double-write the headers the direct writers
                # above already produced, nor run the legacy species pipeline.
                for key in ("species_data", "pokemon_items", "pokemon_moves"):
                    plugin = self.source_data.data.get(key)
                    if plugin:
                        plugin._skip_parse_to_c = True
                try:
                    self.source_data.parse_to_c_code()
                finally:
                    for key in ("species_data", "pokemon_items", "pokemon_moves"):
                        plugin = self.source_data.data.get(key)
                        if plugin:
                            plugin._skip_parse_to_c = False
                dlg.log_line("trainers.h, battle_moves.h updated")

                # Re-touch JSON caches so their mtime is newer than headers,
                # preventing unnecessary re-extraction on next startup.
                try:
                    for dk in ("species_data", "pokedex"):
                        dobj = self.source_data.data.get(dk)
                        if dobj and getattr(dobj, "DATA_FILE", None):
                            jpath = os.path.join(
                                self.project_info["dir"], "src", "data", dobj.DATA_FILE
                            )
                            if os.path.isfile(jpath):
                                os.utime(jpath)
                except Exception:
                    pass

                # Apply any queued refactor/rename operations now that headers are up to date
                if not defer_renames:
                    self._rename_and_reload(dlg)

            dlg.finish(failed=bool(self._save_failures()))

        except Exception as _exc:
            # Re-enable updates even if something went wrong
            if central:
                central.setUpdatesEnabled(True)
            self.update()
            self._save_in_progress = False
            # Close the modal progress dialog on the way out — leaving it open
            # is what locks the whole app behind a frozen "Saving…" window.
            try:
                dlg.close()
            except Exception:
                pass
            raise

        finally:
            # Re-enable painting and do one clean repaint
            if central:
                central.setUpdatesEnabled(True)
            self.update()
            self._save_in_progress = False
            self._species_already_captured = False

        # Group A repair. Neither of the two steps below may run after a
        # FAILED write, because together they tell the application that the
        # in-memory data is now safely on disk:
        #
        #   * `_clear_all_dirty_markers()` removes the amber row markers and
        #     the toolbar dots, so the user is told everything saved;
        #   * `_capture_plugin_signatures()` snapshots the in-memory data as
        #     the new "already persisted" baseline — INCLUDING the edit that
        #     was never written. `_plugin_data_unchanged` then returns True
        #     and the writers skip it, so pressing Save again does nothing.
        #     That is what made the loss permanent rather than recoverable.
        #
        # The dirty markers here are whole-tree, with no per-writer ownership
        # to split them by. Faced with that, keep the BROADER dirty state
        # rather than invent a false-clean one: an extra amber marker is a
        # nuisance, a missing one is a silent loss. Re-running the writers on
        # the next save is safe — they all go through `write_text_if_changed`,
        # which is a no-op when the file already matches.
        self._finish_save_bookkeeping()

    def _rename_and_reload(self, dlg) -> list:
        """Write the staged renames, then reload the project if any were
        applied. Returns those."""
        dlg.step("Applying renames")
        _rename_svc = self.source_data.refactor_service
        applied_ops = self._apply_staged_renames(dlg)

        # Only reload from disk when rename operations actually changed source files.
        # Skipping this for a plain save avoids re-running all extractors unnecessarily.
        if applied_ops:
            dlg.step("Reloading project")
            # The SAVE itself is already complete on disk at this point —
            # this reload is a best-effort refresh of the in-memory UI.
            # It MUST NOT be able to strand the modal progress dialog: if
            # any part of it throws, catch it, tell the user, and let
            # dlg.finish() close the dialog so the app never locks up on
            # "Reloading project…".
            try:
                self.load_data(self.project_info)
                # The reload made a new rename service. A rename that
                # could not be applied is still waiting for Save.
                if _rename_svc.pending:
                    self.source_data.refactor_service.pending = list(
                        _rename_svc.pending)
                self._restore_species_edits()
                try:
                    self._load_trainers_editor()
                except Exception:
                    pass
                try:
                    self.load_moves_defs_table()
                except Exception:
                    pass
                # Reselect renamed species if applicable
                try:
                    for op in applied_ops:
                        if op.get("op") == "rename_species":
                            new_const = op.get("new")
                            for i in range(self.ui.tree_pokemon.topLevelItemCount()):
                                item = self.ui.tree_pokemon.topLevelItem(i)
                                if item.text(1) == new_const:
                                    self.ui.tree_pokemon.setCurrentItem(item)
                                    break
                            break
                except Exception:
                    pass
            except Exception:
                logging.exception("Post-rename project reload failed")
                try:
                    dlg.log_line(
                        "Reload after rename hit a problem — your changes "
                        "were saved to disk. Close and reopen the project "
                        "to refresh the editor.")
                except Exception:
                    pass
        return applied_ops

    def apply_deferred_renames(self) -> list:
        """The rename step of a save that ran with ``defer_renames``.

        Returns the renames that were applied. Any that were not are on
        ``_write_failures`` and stay staged.
        """
        self._write_failures = []
        dlg = self._make_save_dialog()
        dlg.show()
        dlg.raise_()
        central = self.centralWidget()
        if central:
            central.setUpdatesEnabled(False)
        self._save_in_progress = True
        try:
            applied = self._rename_and_reload(dlg)
            dlg.finish(failed=bool(self._save_failures()))
        except Exception:
            # An open progress window would lock the whole app.
            dlg.close()
            raise
        finally:
            if central:
                central.setUpdatesEnabled(True)
            self.update()
            self._save_in_progress = False
        # Save All reports the failures; a clean run closes the save out.
        if not self._write_failures:
            self._finish_save_bookkeeping()
        return applied

    def _apply_staged_renames(self, dlg) -> list:
        """Save's rename step. Returns the renames that were applied; every
        one that was not goes on ``_write_failures``, so Save reports it."""
        svc = self.source_data.refactor_service
        try:
            applied = svc.apply_pending(logger=self.log) or []
            for op in applied:
                dlg.log_line(f"Renamed: {op.get('old')} -> {op.get('new')}")
        except Exception as exc:
            logging.exception("Applying the staged renames failed")
            self._write_failures.append(
                f"Renames: the rename step stopped with an error ({exc}).")
            applied = []
        self._write_failures.extend(getattr(svc, "rename_problems", []))
        return applied

    def _save_failures(self) -> list[str]:
        """Everything this save could not write: the Items flush's
        ``_item_save_errors`` plus the header writers' ``_write_failures``.
        They stay two lists because Save All reads and joins both."""
        return (list(getattr(self, "_item_save_errors", None) or [])
                + list(getattr(self, "_write_failures", None) or []))

    def _finish_save_bookkeeping(self) -> bool:
        """Close out a save: either declare it clean, or report the failures.

        Split out of `update_save` so the decision can be exercised directly
        rather than inferred from reading the source. Returns True when the
        save finished clean.
        """
        failures = self._save_failures()
        if failures:
            self._report_write_failures(failures)
            return False
        self._clear_all_dirty_markers()
        try:
            self._capture_plugin_signatures()
        except Exception:
            pass
        return True
        # Clear per-tab dirty trackers so the next Save All correctly
        # detects "no edits" and skips their writebacks.
        try:
            mw = getattr(self.ui, "moves_widget", None)
            if mw is not None and hasattr(mw, "clear_unsaved_changes"):
                mw.clear_unsaved_changes()
        except Exception:
            pass

        # Brief status bar confirmation
        self.statusBar().showMessage("Saved ✓", 3000)

    def reset_to_vanilla(self, data_file: str):
        """Download and replace a data JSON with its vanilla version."""
        qm = QMessageBox
        msg = f"Overwrite src/data/{data_file}.json with vanilla data?"
        ret = qm.question(
            self,
            "Reset to Vanilla",
            msg,
            qm.StandardButton.Yes | qm.StandardButton.No,
        )
        if ret != qm.StandardButton.Yes:
            return

        url = (
            "https://raw.githubusercontent.com/pret/pokefirered/master/src/data/"
            f"{data_file}.json"
        )
        try:
            with urllib.request.urlopen(url) as resp:
                text = resp.read().decode("utf-8")
        except Exception as e:
            qm.critical(self, "Download Failed", str(e))
            return

        try:
            path = os.path.join(
                self.project_info["dir"], "src", "data", f"{data_file}.json"
            )
            write_text_if_changed(path, text)
        except Exception as e:
            qm.critical(self, "Write Failed", str(e))
            return

        self.load_data(self.project_info)

    # ── Direct species_info.h writer ─────────────────────────────────
    # Bypasses the plugin parse_to_c_code pipeline entirely.
    # Reads the header, patches each species block with in-memory data,
    # writes it back.  Same approach the evolution writer uses.

    def _write_species_info_header(self) -> int:
        """Patch species_info.h with the species fields the user CHANGED.

        Only fields whose in-memory value differs from the load/last-save
        baseline are written, and only the value itself is replaced — the
        rest of the line (comments, other fields), every untouched field,
        every untouched species and the file's line endings stay
        byte-identical. Rewriting every species from the editor's reading of
        it changed values the editor cannot represent exactly (2026-12-04:
        every PERCENT_FEMALE(25/50/75) became a different number, a third
        ability slot was dropped). Returns the number of species blocks
        updated, or -1 on error.
        """
        # Skip the unconditional write entirely if no edit happened in
        # species_data since the project loaded. Prevents phantom git
        # diffs when Save All runs but no Pokemon stats were touched.
        if self._plugin_data_unchanged("species_data"):
            return 0
        self._log_save_diag(
            "_write_species_info_header FIRED — species_data drifted")

        root = self.project_info.get("dir", "")
        path = os.path.join(root, "src", "data", "pokemon", "species_info.h")
        if not os.path.isfile(path):
            return -1

        try:
            sp_data = self.source_data.data["species_data"]
        except Exception:
            return -1

        # Read — newline="" keeps each line's own ending, so the write below
        # reproduces CRLF files byte for byte.
        try:
            with open(path, "r", encoding="utf-8", newline="") as f:
                lines = f.readlines()
        except Exception:
            return -1

        if not lines:
            return -1

        refused = []

        def _set_field(block, field, value_str, sp_const):
            """Replace the VALUE of .field in a block, or insert the field."""
            pat = re.compile(r"\." + re.escape(field) + r"\s*=\s*")
            for i, ln in enumerate(block):
                m = pat.search(ln)
                if not m:
                    continue
                end = _c_value_end(ln, m.end())
                if end is None:
                    refused.append(f"{sp_const}.{field}")
                    return block
                block[i] = ln[:m.end()] + value_str + ln[end:]
                return block
            # Not found — insert before closing brace
            for j in range(len(block) - 1, -1, -1):
                if block[j].strip().startswith('}'):
                    indent = "        "
                    eol = "\r\n" if block[j].endswith("\r\n") else "\n"
                    for t in range(j - 1, max(j - 10, -1), -1):
                        stripped = block[t].lstrip()
                        if stripped and stripped[0] == '.':
                            indent = block[t][: block[t].find('.')]
                            break
                    block.insert(j, f"{indent}.{field} = {value_str},{eol}")
                    break
            return block

        def _set_list_field(block, field, items, sp_const):
            """Brace-list field: replace the first len(items) entries and keep
            any further entries the editor does not show (a third ability)."""
            pat = re.compile(r"\." + re.escape(field) + r"\s*=\s*")
            for ln in block:
                m = pat.search(ln)
                if not m:
                    continue
                end = _c_value_end(ln, m.end())
                old = ln[m.end():end] if end is not None else ""
                if old.startswith("{") and old.endswith("}"):
                    inner = old[1:-1]
                    olds = [x.strip() for x in inner.split(",")]
                    if olds and olds[-1] == "":
                        olds.pop()
                    merged = list(items) + olds[len(items):]
                    pad = " " if inner.startswith(" ") else ""
                    return _set_field(
                        block, field,
                        "{" + pad + ", ".join(merged) + pad + "}", sp_const)
                break
            return _set_field(block, field, "{ " + ", ".join(items) + " }",
                              sp_const)

        # Flatten base species + their alternate forms into one
        # const→species_info map. A form's stats live nested under
        # data[base]["forms"][form_const], but its block in species_info.h is a
        # top-level [SPECIES_X_FORM] = entry — so without this, form stat edits
        # would never be written back.
        def _flatten(data):
            out = {}
            for _base, _rec in (data or {}).items():
                if not isinstance(_rec, dict):
                    continue
                out[_base] = _rec.get("species_info", {}) or {}
                for _fc, _frec in (_rec.get("forms", {}) or {}).items():
                    out[_fc] = (_frec or {}).get("species_info", {}) or {}
            return out

        info_by_const = _flatten(sp_data.data)
        baseline = _plugin_baseline(self.source_data, "species_data")
        base_by_const = _flatten(baseline) if isinstance(baseline, dict) else None

        def _changed(const, key):
            """True when the user changed this field since load / last save.
            A species with no baseline (or no snapshot at all) counts as
            changed, so its data is still written."""
            if base_by_const is None or const not in base_by_const:
                return True
            return (_json_norm(info_by_const[const].get(key))
                    != _json_norm(base_by_const[const].get(key)))

        _WRITTEN_FIELDS = (
            "baseHP", "baseAttack", "baseDefense", "baseSpeed", "baseSpAttack",
            "baseSpDefense", "catchRate", "expYield", "evYield_HP",
            "evYield_Attack", "evYield_Defense", "evYield_Speed",
            "evYield_SpAttack", "evYield_SpDefense", "eggCycles", "friendship",
            "safariZoneFleeRate", "genderRatio", "growthRate", "bodyColor",
            "itemCommon", "itemRare", "noFlip", "types", "eggGroups",
            "abilities")

        # Walk through lines, find [SPECIES_XXX] = blocks, patch them
        out = []
        i = 0
        total = 0
        while i < len(lines):
            ln = lines[i]
            out.append(ln)

            if '[SPECIES_' in ln and '] =' in ln:
                try:
                    species_const = ln[ln.index('[') + 1 : ln.index(']')].strip()
                except ValueError:
                    species_const = None

                # Skip single-line entries like [SPECIES_NONE] = {0},
                if '{' in ln and '}' in ln:
                    i += 1
                    continue

                # An entry whose value is a macro or other expression on the
                # same line — `[SPECIES_X] = SOME_SPECIES_INFO,` — has no block
                # of its own. Collecting one would swallow the NEXT species'
                # block and patch it with this species' data.
                after = ln.split('] =', 1)[1].strip()
                if after and not after.startswith('{'):
                    if (species_const in info_by_const
                            and any(_changed(species_const, k)
                                    for k in _WRITTEN_FIELDS)):
                        refused.append(f"{species_const} (its entry is the "
                                       f"macro {after.rstrip(',').strip()})")
                    i += 1
                    continue

                # Accumulate the block until closing },
                block = []
                j = i + 1
                depth = 0
                while j < len(lines):
                    block.append(lines[j])
                    depth += lines[j].count('{') - lines[j].count('}')
                    if depth <= 0 and '}' in lines[j]:
                        break
                    j += 1

                # Patch if we have data for this species (base OR form)
                if species_const and species_const in info_by_const:
                    info = info_by_const[species_const]
                    before = list(block)

                    def _want(key):
                        return _changed(species_const, key)

                    # Integer fields (may be stored as int or str)
                    for key in ("baseHP", "baseAttack", "baseDefense",
                                "baseSpeed", "baseSpAttack", "baseSpDefense",
                                "catchRate", "expYield",
                                "evYield_HP", "evYield_Attack", "evYield_Defense",
                                "evYield_Speed", "evYield_SpAttack", "evYield_SpDefense",
                                "eggCycles", "friendship",
                                "safariZoneFleeRate"):
                        if not _want(key):
                            continue
                        v = info.get(key)
                        if isinstance(v, int):
                            block = _set_field(block, key, str(v), species_const)
                        elif isinstance(v, str) and v.isdigit():
                            block = _set_field(block, key, v, species_const)

                    # genderRatio needs special handling — convert int back
                    # to C macro (PERCENT_FEMALE / MON_GENDERLESS / etc.)
                    gr = info.get("genderRatio")
                    if _want("genderRatio"):
                        if isinstance(gr, int):
                            block = _set_field(block, "genderRatio",
                                               gender_to_c(gr),
                                               species_const)
                        elif isinstance(gr, str) and gr.isdigit():
                            block = _set_field(block, "genderRatio",
                                               gender_to_c(int(gr)),
                                               species_const)

                    # String-constant fields
                    for key in ("growthRate", "bodyColor", "itemCommon", "itemRare"):
                        v = info.get(key)
                        if _want(key) and isinstance(v, str) and v:
                            block = _set_field(block, key, v, species_const)

                    # noFlip
                    nf = info.get("noFlip")
                    if _want("noFlip") and nf in ("TRUE", "FALSE"):
                        block = _set_field(block, "noFlip", nf, species_const)

                    # Paired fields: types, eggGroups, abilities
                    types = info.get("types")
                    if (_want("types") and isinstance(types, list)
                            and len(types) >= 2):
                        block = _set_list_field(block, "types",
                                                [str(t) for t in types[:2]],
                                                species_const)

                    eg = info.get("eggGroups")
                    if _want("eggGroups") and isinstance(eg, list) and len(eg) >= 1:
                        eg0 = eg[0] or "EGG_GROUP_NONE"
                        eg1 = eg[1] if len(eg) >= 2 else eg0
                        eg1 = eg1 or eg0
                        block = _set_list_field(block, "eggGroups",
                                                [eg0, eg1], species_const)

                    ab = info.get("abilities")
                    if _want("abilities") and isinstance(ab, list) and len(ab) >= 2:
                        # save_species_data stores abilities as numeric ID
                        # strings (e.g. "65"); convert back to C constants
                        def _ability_const(val):
                            if not val:
                                return "ABILITY_NONE"
                            try:
                                aid = int(val)
                                c = self.source_data.get_ability_by_id(aid)
                                return c if c else "ABILITY_NONE"
                            except (ValueError, TypeError):
                                # Already a constant string
                                return val
                        block = _set_list_field(
                            block, "abilities",
                            [_ability_const(a) for a in ab], species_const)

                    if block != before:
                        total += 1

                out[-1:] = [lines[i]]  # keep header line
                out.extend(block)
                i = j
            i += 1

        if refused:
            logging.getLogger(__name__).warning(
                "species_info.h: edited values not rewritten: %s",
                ", ".join(refused))
            failures = getattr(self, "_write_failures", None)
            if failures is None:
                failures = self._write_failures = []
            failures.append(
                "species_info.h: these edited values were NOT written, because "
                "the file spells them in a way the editor cannot rewrite safely "
                "(a value over several lines, or a whole entry given by a "
                "macro). They were left exactly as they are - edit them in the "
                "file by hand: " + ", ".join(refused))

        # Write
        try:
            write_text_if_changed(path, "".join(out))
        except Exception:
            return -1

        return total

    def _innate_combos(self):
        """The three innate ability QComboBoxes, in slot order. Uses getattr so an
        older ui stub without them degrades to an empty list instead of crashing."""
        return [b for b in (getattr(self.ui, "innate1", None),
                            getattr(self.ui, "innate2", None),
                            getattr(self.ui, "innate3", None)) if b is not None]

    def _project_supports_innates(self) -> bool:
        """True if the loaded project has the engine innate system (so the innate UI
        should show + save). Cached as (project_dir, supported) so the value can never
        leak across projects — a different dir forces a re-read."""
        root = self.project_info.get("dir", "")
        cache = getattr(self, "_innates_supported_cache", None)
        if cache is not None and cache[0] == root:
            return cache[1]
        supported = False
        try:
            from core import innate_patch
            supported = bool(root) and innate_patch.supports_innates(root)
        except Exception:
            supported = False
        self._innates_supported_cache = (root, supported)
        return supported

    def _apply_innate_ui_visibility(self):
        """Show the Innate Abilities group only on a project whose engine supports
        innates; hide it entirely otherwise (a vanilla project gets no innate UI).
        Call after a project loads. Forces a fresh support re-read for this project."""
        self._innates_supported_cache = None
        grp = getattr(self.ui, "groupBox_innates", None)
        if grp is not None:
            grp.setVisible(self._project_supports_innates())

    def _write_innate_abilities_header(self) -> int:
        """Regenerate src/data/innate_abilities.h (the gSpeciesInnates table) from the
        in-memory per-species innate lists.

        Only runs on a project that supports innates (the engine has the
        NUM_INNATE_SLOTS / GetBattlerInnate infrastructure); a vanilla project is
        skipped and the file is never created. Returns the number of species WITH
        innates written, -1 on error, or -2 when the project has no innate system.

        Innates ride on each species' species_info["innates"] (a list of ABILITY_*
        consts). Alternate forms get no row (the engine uses their base's), and
        neither does a species numbered past the end of the project's table; one of
        those that has innates set is reported as not saved."""
        if self._plugin_data_unchanged("species_data"):
            return 0
        from core import innate_patch
        root = self.project_info.get("dir", "")
        if not root or not innate_patch.supports_innates(root):
            return -2
        try:
            sp_data = self.source_data.data["species_data"]
        except Exception:
            return -1
        no_row = innate_patch.species_without_innate_row(root)
        dropped = []
        rows = {}
        for species_const, sdata in sp_data.data.items():
            if not species_const.startswith("SPECIES_"):
                continue
            if species_const == "SPECIES_EGG":
                continue
            info = sdata.get("species_info", {})
            innates = info.get("innates") or []
            clean = [a for a in innates if a and a != "ABILITY_NONE"]
            if species_const in no_row:
                if clean:
                    dropped.append(species_const)
                continue
            if clean:
                rows[species_const] = clean
        if dropped:
            if getattr(self, "_write_failures", None) is None:
                self._write_failures = []
            self._write_failures.append(
                "innate_abilities.h: innates NOT saved for "
                + ", ".join(sorted(dropped))
                + ". The game's innate table has no row for them.")
        slots = innate_patch.get_num_innate_slots(root)
        text = innate_patch.render_innate_table(
            rows, slots, innate_patch.table_dimension(root))
        path = os.path.join(root, innate_patch.INNATE_TABLE_REL)
        try:
            write_text_if_changed(path, text)
        except Exception:
            return -1
        return len(rows)

    # ── Direct pokedex header writers ────────────────────────────────
    # Category lives in pokedex_entries.h, description in pokedex_text_fr.h.
    # Both bypass the broken plugin pipeline.

    def _push_text_editor_model_edits(self) -> int:
        """Apply the Text Editor's dirty item/dex text edits into source_data so
        the following source_data.save() persists them to items.json / pokedex.json
        (and the header writers pick up category/description). Field-granular — only
        a field the user actually edited in the Text Editor is written, so it can't
        clobber a sibling field or an untouched entry. Returns the count pushed.

        Item name -> get_item(const)["english"]; item desc -> ["description_english"].
        Dex desc -> national_dex entry["descriptionText"] (reaches the ROM via
        _write_pokedex_text_header). Dex category -> entry["categoryName"] AND
        set_species_info(species,"categoryName",...) — the latter is what
        _write_pokedex_entries_header / _write_species_info_header actually read, so
        the category reaches the ROM (the national_dex field alone only hits JSON)."""
        tab = getattr(self, "ui_tab", None)
        sd = getattr(self, "source_data", None)
        if tab is None or sd is None or not hasattr(tab, "iter_model_entries"):
            return 0
        try:
            tab.flush_editor()
        except Exception:
            pass
        natdex = None
        n = 0
        for e in list(tab.iter_model_entries()):
            try:
                fmt, key, val = e.format, e.model_key, e.content
                if fmt == "item_name":
                    it = sd.get_item(key)
                    if isinstance(it, dict):
                        it["english"] = val; n += 1
                elif fmt == "item_desc":
                    it = sd.get_item(key)
                    if isinstance(it, dict):
                        it["description_english"] = val; n += 1
                elif fmt in ("dex_desc", "dex_category"):
                    if natdex is None:
                        natdex = sd.get_national_dex() or []
                    entry = next(
                        (x for x in natdex if x.get("dex_constant") == key), None)
                    if entry is not None:
                        if fmt == "dex_desc":
                            entry["descriptionText"] = val; n += 1
                        else:
                            entry["categoryName"] = val
                            sp = entry.get("species")
                            if sp:
                                sd.set_species_info(sp, "categoryName", val)
                            n += 1
                e.mark_clean()
            except Exception:
                logging.exception(
                    "push model edit failed for %s", getattr(e, "label", "?"))
        return n

    def _write_pokedex_entries_header(self) -> int:
        """Patch .categoryName in pokedex_entries.h from in-memory species data.

        Reads category from species_info (the authoritative source that
        save_species_data writes to) rather than natdex, which can fall
        out of sync.

        Returns number of entries updated, or -1 on error.
        """
        # Always reconcile pokedex_entries.h against the in-memory model on save.
        # Do NOT gate on _plugin_data_unchanged: categoryName comes from
        # species_data, but the six numeric fields come from the pokedex plugin's
        # national_dex, and a pokedex-only edit (a scale/weight change) must still
        # write. The .h can also be stale relative to pokedex.json from a PRIOR
        # session — gating would skip that forever. write_text_if_changed below
        # makes this a true no-op when the file already matches, so always running
        # is cheap and correct.
        import re
        root = self.project_info.get("dir", "")
        path = os.path.join(root, "src", "data", "pokemon", "pokedex_entries.h")
        if not os.path.isfile(path):
            return -1

        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except Exception:
            return -1

        total = 0

        # 1) .categoryName — from species_info (the authoritative source the UI
        #    writes category edits to).
        try:
            sp_data = self.source_data.data["species_data"]
            for species_const, sdata in sp_data.data.items():
                if not species_const.startswith("SPECIES_"):
                    continue
                cat = (sdata.get("species_info", {}) or {}).get("categoryName")
                if not cat:
                    continue
                dc = "NATIONAL_DEX_" + species_const[len("SPECIES_"):]
                block_pat = re.compile(
                    rf"(\[{re.escape(dc)}\]\s*=\s*\{{[^}}]*?\.categoryName\s*=\s*_\(\")([^\"]*)(\")",
                    re.S,
                )
                new_text = block_pat.sub(lambda m: m.group(1) + cat + m.group(3), text)
                if new_text != text:
                    text = new_text
                    total += 1
        except Exception:
            pass

        # 2) Numeric size/dex fields — from the pokedex national_dex data, where
        #    the Pokédex panel's scale/weight/offset edits are committed. Each is a
        #    plain `.field = <int>,` line inside the [NATIONAL_DEX_X] block. Without
        #    this, those edits reached pokedex.json but never pokedex_entries.h and
        #    the build saw no change.
        try:
            natdex = self.source_data.data["pokedex"].data.get("national_dex", [])
        except Exception:
            natdex = []
        _NUM_FIELDS = ("height", "weight", "pokemonScale", "pokemonOffset",
                       "trainerScale", "trainerOffset")
        for entry in natdex:
            dc = entry.get("dex_constant")
            if not dc:
                continue
            for field in _NUM_FIELDS:
                val = entry.get(field)
                if not isinstance(val, int):
                    continue
                npat = re.compile(
                    rf"(\[{re.escape(dc)}\]\s*=\s*\{{[^}}]*?\.{field}\s*=\s*)(-?\d+)",
                    re.S,
                )
                new_text = npat.sub(
                    lambda m, v=val: m.group(1) + str(v), text, count=1)
                if new_text != text:
                    text = new_text
                    total += 1

        try:
            write_text_if_changed(path, text)
        except Exception:
            return -1

        return total

    def _report_description_conflicts(self, conflicts: list) -> None:
        """Tell the user which descriptions could not be saved, and why."""
        if not conflicts:
            return
        logging.warning("Pokedex descriptions not written: %s", conflicts)
        if getattr(self, "_loading_depth", 0) > 0 \
                or getattr(self, "_refresh_discarding", False):
            return
        body = "\n\n".join(f"• {c}" for c in conflicts[:6])
        if len(conflicts) > 6:
            body += f"\n\n…and {len(conflicts) - 6} more (see the log)."
        try:
            QMessageBox.warning(
                self, "Some Pokédex descriptions were not saved",
                "Everything else saved normally.\n\n" + body +
                "\n\nYour text is still in the editor. These entries share "
                "one block of description text in the game's source, so they "
                "cannot yet be given separate descriptions.")
        except Exception:
            logging.exception("Could not show the description-conflict dialog")

    def _write_pokedex_text_header(self) -> int:
        """Persist Pokedex descriptions, allocating symbols where needed.

        A description is a POINTER into a separate text file, and many
        creatures share the engine's one placeholder block. Writing a user's
        words into that shared block changes every creature pointing at it, so
        a creature given text of its own gets a symbol of its own here --
        allocated lazily, only when there is actually something to store.

        The planning, the all-or-nothing write and the rollback all live in
        core/pokedex_descriptions.py, so the end-to-end harness exercises the
        same code this does rather than a parallel copy of it.

        Returns the number of creatures whose description changed, or -1 on
        error.
        """
        # Description text lives on the species_data plugin (it's stored
        # under each species' species_info.description). Skip if neither
        # species_data nor pokedex was edited since load.
        if (self._plugin_data_unchanged("species_data")
                and self._plugin_data_unchanged("pokedex")):
            return 0

        from core import pokedex_descriptions as pdesc

        root = self.project_info.get("dir", "")
        base = os.path.join(root, "src", "data", "pokemon")
        entries_path = os.path.join(base, "pokedex_entries.h")
        fr_path = os.path.join(base, "pokedex_text_fr.h")
        lg_path = os.path.join(base, "pokedex_text_lg.h")
        if not os.path.isfile(entries_path) or not os.path.isfile(fr_path):
            return -1

        try:
            natdex = self.source_data.data["pokedex"].data.get("national_dex", [])
        except Exception:
            return -1

        result = pdesc.write_descriptions(
            natdex, entries_path, fr_path, [lg_path])

        if result.conflicts:
            self._report_description_conflicts(result.conflicts)
        if result.failure:
            logging.error("Pokedex descriptions: %s", result.failure)
            self._write_failures.append(result.failure)
            return -1
        return result.touched

    # ── Animation extractor ──────────────────────────────────────────

    def _extract_move_animations(self) -> tuple[list[str], dict[str, str]]:
        """Parse battle_anim_scripts.s to extract animation labels and per-move mapping.

        Returns (sorted_label_list, {MOVE_CONSTANT: "Move_Label"}).
        """
        anim_labels: list[str] = []
        move_anims: dict[str, str] = {}  # MOVE_XXX -> Move_Label
        try:
            root = self.project_info.get("dir", "")
            anim_path = os.path.join(root, "data", "battle_anim_scripts.s")
            if not os.path.isfile(anim_path):
                return anim_labels, move_anims
            with open(anim_path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()

            # Pass 1: Collect all Move_XXX labels defined in the file
            label_set: set[str] = set()
            for ln in lines:
                m = re.match(r"^(Move_[A-Za-z0-9_]+)\s*:", ln)
                if m:
                    label_set.add(m.group(1))
            anim_labels = sorted(label_set)

            # Pass 2: Parse the gBattleAnims_Moves pointer table
            # Each .4byte entry corresponds to a move ID in order
            in_table = False
            move_index = 0
            moves_data = (self.source_data.get_pokemon_moves() or {}) if self.source_data else {}
            # Build reverse map: move_id -> MOVE_CONSTANT
            # The JSON stores 1-based IDs but the animation table is 0-indexed,
            # so subtract 1 to align them.
            id_to_const: dict[int, str] = {}
            for const, info in moves_data.items():
                mid = int(info.get("id", 0) or 0) - 1
                if mid >= 0:
                    id_to_const[mid] = const

            for ln in lines:
                stripped = ln.strip()
                if "gBattleAnims_Moves" in stripped and "::" in stripped:
                    in_table = True
                    move_index = 0
                    continue
                if in_table:
                    if stripped.startswith(".4byte"):
                        label = stripped.split(".4byte")[-1].strip().split()[0].strip()
                        # Remove any trailing comment
                        if "@" in label:
                            label = label.split("@")[0].strip()
                        # Skip the Move_COUNT sentinel — it's a placeholder,
                        # not an actual move, so don't count it as an index.
                        if label == "Move_COUNT":
                            continue
                        const = id_to_const.get(move_index, "")
                        if const:
                            move_anims[const] = label
                        move_index += 1
                    elif stripped and not stripped.startswith("@") and not stripped.startswith("."):
                        # Hit a non-.4byte non-comment line — end of table
                        if move_index > 0:
                            in_table = False
        except Exception:
            pass
        return anim_labels, move_anims

    # ── New-move header writers ──────────────────────────────────────
    # These write entries into files that the old pipeline never touched,
    # needed when the user adds a brand-new move via the Moves tab.

    def _write_new_move_constants(self, new_moves: dict[str, dict]) -> int:
        """Patch include/constants/moves.h — add new #define lines and bump MOVES_COUNT.

        Returns number of constants added, or -1 on error.
        """
        if not new_moves:
            return 0
        try:
            root = self.project_info.get("dir", "")
            path = os.path.join(root, "include", "constants", "moves.h")
            if not os.path.isfile(path):
                return -1
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()

            # Find current MOVES_COUNT
            m = re.search(r"#define\s+MOVES_COUNT\s+(\d+)", text)
            if not m:
                return -1
            old_count = int(m.group(1))

            # Build new #define lines sorted by ID.
            # JSON IDs are 1-based but C #defines are 0-based, so subtract 1.
            new_lines = []
            max_c_id = old_count - 1  # highest existing 0-based ID
            for const, info in sorted(new_moves.items(), key=lambda x: x[1].get("id", 0)):
                mid = int(info.get("id", 0) or 0)
                c_id = mid - 1  # convert 1-based JSON ID to 0-based C ID
                new_lines.append(f"#define {const} {c_id}")
                if c_id > max_c_id:
                    max_c_id = c_id

            # Insert before the MOVES_COUNT line
            insert_block = "\n".join(new_lines) + "\n"
            text = text.replace(m.group(0), insert_block + "\n" + m.group(0))

            # MOVES_COUNT must be highest C ID + 1
            new_count = max_c_id + 1
            text = text.replace(f"#define MOVES_COUNT {old_count}", f"#define MOVES_COUNT {new_count}")

            write_text_if_changed(path, text)
            return len(new_moves)
        except Exception:
            return -1

    def _write_new_move_names(self, new_moves: dict[str, dict]) -> int:
        """Append new move name entries to src/data/text/move_names.h.

        Returns number of names added, or -1 on error.
        """
        if not new_moves:
            return 0
        try:
            root = self.project_info.get("dir", "")
            path = os.path.join(root, "src", "data", "text", "move_names.h")
            if not os.path.isfile(path):
                return -1
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()

            # Find the closing brace of the array
            # The file ends with };\n
            close_idx = text.rfind("};")
            if close_idx < 0:
                return -1

            # Ensure the last existing entry has a trailing comma
            before = text[:close_idx].rstrip()
            if before and before[-1] == ')':
                before += ','
            before += '\n'

            # Build new entries
            from core.move_enums import read_move_enums
            name_length = read_move_enums(root).name_length
            new_entries = []
            for const, info in sorted(new_moves.items(), key=lambda x: x[1].get("id", 0)):
                name = (info.get("name") or const.replace("MOVE_", "").replace("_", " "))[:name_length]
                new_entries.append(f'    [{const}] = _("{name}"),')

            insert = "\n".join(new_entries) + "\n"
            text = before + insert + text[close_idx:]

            write_text_if_changed(path, text)
            return len(new_moves)
        except Exception:
            return -1

    def _write_new_move_descriptions(self, new_moves: dict[str, dict], descriptions: dict[str, str]) -> int:
        """Add new move description consts and pointer entries to src/move_descriptions.c.

        Returns number of descriptions added, or -1 on error.
        """
        if not new_moves:
            return 0
        from core.gba_quotes import game_quotes
        try:
            root = self.project_info.get("dir", "")
            path = os.path.join(root, "src", "move_descriptions.c")
            if not os.path.isfile(path):
                return -1
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()

            # Part 1: Add const u8 gMoveDescription_X[] lines
            # Insert them before the pointer table
            ptr_match = re.search(r"const\s+u8\s+\*\s*(?:const\s+)?gMoveDescription\w*\s*\[", text)
            if not ptr_match:
                return -1
            insert_pos = ptr_match.start()

            desc_consts = []
            ptr_entries = []
            for const, info in sorted(new_moves.items(), key=lambda x: x[1].get("id", 0)):
                # Derive the C variable name: MOVE_SHADOW_RUSH -> ShadowRush
                suffix = const.replace("MOVE_", "")
                # Convert to PascalCase: SHADOW_RUSH -> ShadowRush
                var_name = "".join(part.capitalize() for part in suffix.split("_"))
                c_var = f"gMoveDescription_{var_name}"

                desc_text = descriptions.get(const, "")
                # Convert real newlines to C \n escapes
                c_desc = (game_quotes(desc_text or "", path)
                          .replace("\n", "\\n").replace('"', '\\"'))
                desc_consts.append(f'const u8 {c_var}[] = _("{c_desc}");')
                ptr_entries.append(f"    [{const} - 1] = {c_var},")

            # Insert description const lines before the pointer table
            const_block = "\n".join(desc_consts) + "\n\n"
            text = text[:insert_pos] + const_block + text[insert_pos:]

            # Part 2: Add pointer entries inside the pointer array
            # Find it again (position shifted after insertion above)
            ptr_match2 = re.search(r"const\s+u8\s+\*\s*(?:const\s+)?gMoveDescription\w*\s*\[", text)
            if not ptr_match2:
                return -1
            # Find the }; that closes this array
            close_idx = text.find("};", ptr_match2.end())
            if close_idx < 0:
                return -1

            # Ensure the last existing entry has a trailing comma
            before = text[:close_idx].rstrip()
            if before and before[-1] != ',':
                before += ','
            before += '\n'

            ptr_block = "\n".join(ptr_entries) + "\n"
            text = before + ptr_block + text[close_idx:]

            write_text_if_changed(path, text)
            return len(new_moves)
        except Exception:
            return -1

    def _write_new_move_animations(self, new_moves: dict[str, dict]) -> int:
        """Append .4byte entries to gBattleAnims_Moves in battle_anim_scripts.s.

        Returns number of entries added, or -1 on error.
        """
        if not new_moves:
            return 0
        try:
            root = self.project_info.get("dir", "")
            path = os.path.join(root, "data", "battle_anim_scripts.s")
            if not os.path.isfile(path):
                return -1
            from core.battle_anim_script import insert_move_anim_rows
            with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
                text = f.read()
            text = insert_move_anim_rows(text, [
                info.get("animation") or "Move_POUND"
                for _c, info in sorted(new_moves.items(),
                                       key=lambda x: x[1].get("id", 0))])
            if text is None:
                return -1
            with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                f.write(text)
            return len(new_moves)
        except Exception:
            logging.exception("new move animations")
            return -1

    def _write_changed_move_animations(self) -> int:
        """Point existing moves at the animation picked for them in the Moves
        tab. Returns the number of moves changed, or -1 when any could not be
        (the rest are still written)."""
        mw = getattr(self.ui, "moves_widget", None)
        at_load = getattr(self, "_move_anims_at_load", None) or {}
        if mw is None or not at_load:
            return 0
        moves = mw.get_moves_data()
        # The stored ids count from 1, the table from 0.
        changes = {
            int(moves[const]["id"]) - 1: (label, moves[const]["animation"])
            for const, label in at_load.items()
            if moves.get(const, {}).get("animation") not in (None, "", label)}
        if not changes:
            return 0
        from core.battle_anim_script import change_move_anim_rows
        path = os.path.join(self.project_info.get("dir", ""),
                            "data", "battle_anim_scripts.s")
        try:
            with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
                text = f.read()
            new_text, refused = change_move_anim_rows(text, changes)
            if new_text != text:
                with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.write(new_text)
        except (OSError, ValueError):
            logging.exception("changed move animations")
            return -1
        for const in list(at_load):
            number = int(moves.get(const, {}).get("id", 0) or 0) - 1
            if number in changes and number not in refused:
                at_load[const] = changes[number][1]
        return -1 if refused else len(changes)

    # ── Direct moves header writer ───────────────────────────────────
    # Bypasses the broken ReadSourceFile/WriteSourceFile pipeline.
    # Reads each learnset header directly, patches species blocks from
    # the in-memory moves data, writes back.

    def _write_moves_headers(self) -> int:
        """Patch the learnset C headers for the species whose learnsets CHANGED.

        Each of the four headers is touched only for species whose entries of
        that kind (level-up, TM/HM, tutor, egg) differ from the load/last-save
        baseline. Every other species' text — `#if FIRERED/#elif LEAFGREEN`
        blocks, custom macros, comments, ordering — stays byte-identical.
        An edited species whose entry the editor cannot rewrite safely (it
        sits inside a preprocessor conditional, or holds terms other than the
        ones the editor writes) is REFUSED: left as it is and reported.

        Returns total number of species updated across all files, or -1 on
        error (a refusal or a failed file write).
        """
        # Skip if pokemon_moves data wasn't edited since project load.
        if self._plugin_data_unchanged("pokemon_moves"):
            return 0
        self._log_save_diag(
            "_write_moves_headers FIRED — pokemon_moves data drifted")
        import re

        root = self.project_info.get("dir", "")
        if not root:
            return -1

        try:
            pm = self.source_data.data["pokemon_moves"]
            species_moves = pm.data.get("species_moves") or {}
        except Exception:
            return -1

        if not species_moves:
            return 0

        baseline = _plugin_baseline(self.source_data, "pokemon_moves")
        base_sm = (baseline.get("species_moves")
                   if isinstance(baseline, dict) else None)
        if not isinstance(base_sm, dict):
            base_sm = None

        def _method(entry):
            return str(entry.get("method") or "").upper()

        def _section(entries, methods):
            rows = [(_method(e), str(e.get("move") or ""), str(e.get("value") or ""))
                    for e in (entries or [])
                    if isinstance(e, dict) and _method(e) in methods]
            if methods == {"LEVEL"}:
                # Written in level order with ties kept as listed, and that
                # tie order is the order the game teaches them in: a moved
                # row is a change.
                return sorted(rows, key=lambda r: int(r[2])
                              if r[2].lstrip("-").isdigit() else 0)
            return sorted(rows)

        def _changed_species(methods):
            """Species whose entries of these methods changed since the
            baseline. Without a baseline, every species counts as changed."""
            out = []
            for sp, entries in species_moves.items():
                if (base_sm is None
                        or _section(entries, methods)
                        != _section(base_sm.get(sp), methods)):
                    out.append(sp)
            return out

        from core.family_learnsets import point_learnset_at

        def _camel(base):
            parts = base.lower().split("_")
            return "".join(p.capitalize() for p in parts if p)

        def _species_base(spec):
            return spec[len("SPECIES_"):] if spec.startswith("SPECIES_") else spec

        def _read(path):
            # newline="" keeps CRLF files CRLF through the rewrite.
            with open(path, "r", encoding="utf-8", newline="") as f:
                text = f.read()
            return text, ("\r\n" if "\r\n" in text else "\n")

        total = 0
        refused: list[str] = []
        failed: list[str] = []

        # ── Level-up learnsets ──────────────────────────────────────
        lvl_path = os.path.join(root, "src", "data", "pokemon", "level_up_learnsets.h")
        ptr_path = os.path.join(root, "src", "data", "pokemon", "level_up_learnset_pointers.h")
        if os.path.isfile(lvl_path) and os.path.isfile(ptr_path):
            try:
                lvl_text, eol = _read(lvl_path)
                ptr_text, _ptr_eol = _read(ptr_path)

                # Map species -> symbol from pointers
                ptr_pat = re.compile(r"\[(SPECIES_[A-Z0-9_]+)\]\s*=\s*(s\w+LevelUpLearnset)")
                sp_to_sym = {m.group(1): m.group(2) for m in ptr_pat.finditer(ptr_text)}

                def _own_symbol(sp):
                    """A list name nothing in either file uses yet."""
                    base = f"s{_camel(_species_base(sp))}"
                    sym, n = f"{base}LevelUpLearnset", 2
                    while re.search(rf"\b{sym}\b", lvl_text + ptr_text):
                        sym, n = f"{base}{n}LevelUpLearnset", n + 1
                    return sym

                def _shared(sp, sym):
                    """Another species uses the same list, so writing it
                    would change that one too. A form of THIS species that
                    points at its list follows it on purpose, so it does not
                    count; nor does the unused SPECIES_NONE row (vanilla
                    fills it with a real list)."""
                    species = self.source_data.data.get("species_data")
                    rec = (getattr(species, "data", None) or {}).get(sp) or {}
                    own_forms = {f for f, r in (rec.get("forms") or {}).items()
                                 if not (isinstance(r, dict)
                                         and r.get("linked"))}
                    return any(s == sym and o not in own_forms
                               and o not in (sp, "SPECIES_NONE")
                               for o, s in sp_to_sym.items())

                from core.move_enums import read_move_enums
                move_max = read_move_enums(root).learnset_move_max
                known_moves = pm.data.get("moves") or {}

                for sp in _changed_species({"LEVEL"}):
                    lvl_entries = [e for e in species_moves[sp] if _method(e) == "LEVEL"]
                    if not lvl_entries and not (base_sm and _section(
                            base_sm.get(sp), {"LEVEL"})):
                        continue        # never had any: nothing was cleared
                    sym = sp_to_sym.get(sp)
                    if not lvl_entries and not sym:
                        continue        # no list of its own in the file
                    # A packed list entry has no room for a higher move
                    # number: it would spill into the level.
                    if move_max is not None:
                        too_high = sorted({
                            str(e.get("move")) for e in lvl_entries
                            if int((known_moves.get(e.get("move")) or {})
                                   .get("id") or 0) - 1 > move_max})
                        if too_high:
                            refused.append(
                                f"{sp} (level-up moves: this project's lists hold "
                                f"move numbers up to {move_max}, which "
                                f"{', '.join(too_high)} is above)")
                            continue
                    # Build new array body
                    body_lines = []
                    for ent in sorted(lvl_entries, key=lambda d: int(d.get("value") or 0)):
                        lv = int(ent.get("value") or 0)
                        mv = ent.get("move") or "MOVE_NONE"
                        body_lines.append(f"    LEVEL_UP_MOVE({lv}, {mv}),")
                    body_lines.append("    LEVEL_UP_END")
                    if not lvl_entries:
                        # The engine's level-up check steps past the first
                        # entry before it looks for the end, so a lone end
                        # marker would send it into the next species' moves.
                        body_lines.insert(0, "    LEVEL_UP_END,")
                    arr_pat = re.compile(
                        rf"static\s+const\s+(?:struct\s+LevelUpMove|u16)\s+{re.escape(sym)}\[\]\s*=\s*\{{.*?\}};",
                        re.S,
                    ) if sym else None
                    found = list(arr_pat.finditer(lvl_text)) if sym else []
                    # Two definitions (one per game version) or a conditional
                    # inside the array: rewriting would collapse the versions.
                    if len(found) > 1 or (found and re.search(
                            r"^\s*#", found[0].group(0), re.M)):
                        refused.append(f"{sp} (level-up moves)")
                        continue
                    if not sym or _shared(sp, sym):
                        # No list of its own: give it one.
                        sym = _own_symbol(sp)
                        new_ptr = point_learnset_at(ptr_text, sp, sym, _ptr_eol)
                        if new_ptr is None:
                            refused.append(f"{sp} (level-up moves)")
                            continue
                        ptr_text = new_ptr
                        sp_to_sym[sp] = sym
                        found = []
                    new_block = (
                        f"static const u16 {sym}[] = {{{eol}"
                        + eol.join(body_lines) + f"{eol}}};"
                    )
                    if found:
                        m0 = found[0]
                        lvl_text = lvl_text[:m0.start()] + new_block + lvl_text[m0.end():]
                    else:
                        lvl_text = lvl_text.rstrip() + eol + eol + new_block + eol
                    total += 1

                write_text_if_changed(lvl_path, lvl_text)
                write_text_if_changed(ptr_path, ptr_text)
            except Exception:
                logging.getLogger(__name__).exception(
                    "level_up_learnsets.h write failed")
                failed.append("level_up_learnsets.h")

        # ── TM/HM and tutor learnsets ───────────────────────────────
        # However the project stores them (core/teaching.py). Only the
        # edited species' rows are rewritten.
        from core.teaching import load_teaching, write_source
        teach = load_teaching(root)
        for methods, table, rewrite, what in (
                ({"TM", "HM"}, teach.machine_table, teach.rewrite_machines,
                 "TM/HM"),
                ({"TUTOR"}, teach.tutor_table, teach.rewrite_tutors,
                 "tutor moves")):
            edited = _changed_species(methods)
            if not edited:
                continue
            if not table:
                if table.path:
                    # Stored in a form this cannot write: say so.
                    refused += [f"{sp} ({what})" for sp in edited]
                continue
            try:
                text, done, left = rewrite(
                    {sp: species_moves[sp] or [] for sp in edited})
                write_source(table.path, text)
                total += len(done)
                refused += [f"{sp} ({what})" for sp in left]
            except Exception:
                logging.getLogger(__name__).exception(
                    "%s write failed", table.path)
                failed.append(os.path.basename(table.path))

        # ── Egg moves ───────────────────────────────────────────────
        egg_path = os.path.join(root, "src", "data", "pokemon", "egg_moves.h")
        egg_changed = _changed_species({"EGG"})
        if os.path.isfile(egg_path) and egg_changed:
            try:
                egg_text, eol = _read(egg_path)

                for sp in egg_changed:
                    base = _species_base(sp)
                    mv_list = sorted({e.get("move") for e in species_moves[sp]
                                      if _method(e) == "EGG" and e.get("move")})
                    pat = re.compile(rf"egg_moves\(\s*{re.escape(base)}\s*,[\s\S]*?\)")
                    found = list(pat.finditer(egg_text))
                    if len(found) > 1:
                        refused.append(f"{sp} (egg moves)")
                        continue
                    if not mv_list:
                        if found:
                            # Every egg move removed: drop the species' entry.
                            gone = re.compile(
                                rf"[ \t]*egg_moves\(\s*{re.escape(base)}\s*,[^)]*\),"
                                rf"[ \t]*\r?\n(?:[ \t]*\r?\n)?")
                            egg_text, n = gone.subn("", egg_text, count=1)
                            if n:
                                total += 1
                            else:
                                refused.append(f"{sp} (egg moves)")
                        continue
                    lines = [f"egg_moves({base},"]
                    for mv in mv_list:
                        lines.append(f"              {mv},")
                    lines[-1] = lines[-1].rstrip(",")
                    lines.append(")")
                    new_block = eol.join(lines)
                    if found:
                        m0 = found[0]
                        egg_text = egg_text[:m0.start()] + new_block + egg_text[m0.end():]
                    else:
                        idx = egg_text.rfind("EGG_MOVES_TERMINATOR")
                        if idx == -1:
                            idx = egg_text.rfind("};")
                        if idx != -1:
                            egg_text = (egg_text[:idx] + new_block + f",{eol}{eol}    "
                                        + egg_text[idx:])
                        else:
                            egg_text = egg_text.rstrip() + eol + new_block + "," + eol
                    total += 1

                write_text_if_changed(egg_path, egg_text)
            except Exception:
                logging.getLogger(__name__).exception(
                    "egg_moves.h write failed")
                failed.append("egg_moves.h")

        if refused or failed:
            failures = getattr(self, "_write_failures", None)
            if failures is None:
                failures = self._write_failures = []
            if refused:
                failures.append(
                    "Learnsets: these edited entries were NOT written, because "
                    "in the file they sit inside a game-version #if block or use "
                    "terms the editor does not write. They were left exactly as "
                    "they are — edit them in the file by hand: "
                    + ", ".join(refused))
            if failed:
                failures.append(
                    "Learnsets: writing " + ", ".join(failed)
                    + " failed (see the log). Your edits are still in the "
                    "editor; save again once the problem is fixed.")
            return -1

        return total

    def _write_items_header(self) -> int:
        """Regenerate src/data/items.h from items.json, bypassing the plugin pipeline.

        Returns the number of items written, or -1 on error.
        """
        # Skip if no item edits since load.
        if self._plugin_data_unchanged("pokemon_items"):
            return 0
        import json as _json

        proj_dir = self.source_data.project_info.get("dir", "")
        json_path = os.path.join(proj_dir, "src", "data", "items.json")
        header_path = os.path.join(proj_dir, "src", "data", "items.h")

        if not os.path.isfile(json_path):
            return -1

        # items.h is a jsonproc BUILD ARTIFACT in modern pokefirered: the
        # Makefile regenerates it from items.json (+ the Inja template
        # items.json.txt) via AUTO_GEN_TARGETS. Re-deriving it here duplicates
        # jsonproc imperfectly (it dropped custom-pocket items) AND, by writing
        # items.h at the same moment as items.json, gave them equal mtimes so
        # `make` saw items.h as up-to-date and SKIPPED the regen — compiling the
        # stale/wrong header. So DON'T write it. Delete any stale copy (it's a
        # non-tracked build artifact — same treatment as the post-pull cleanup
        # above) so the build cleanly regenerates a correct items.h from the
        # source of truth, items.json. (Only falls through to the hand-writer
        # for an old fork that genuinely has no jsonproc rule for items.h.)
        from core.make_targets import is_autogenerated_header
        if is_autogenerated_header(proj_dir, "items.h"):
            try:
                if os.path.isfile(header_path):
                    os.remove(header_path)
            except OSError:
                pass
            return -2

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                raw = _json.load(f)
        except Exception:
            return -1

        items = raw if isinstance(raw, list) else raw.get("items", [])
        if not items:
            return -1

        # ── Gap-slot padding ────────────────────────────────────────────
        # The engine indexes gItems[] by the ITEM_* constant value. Vanilla
        # pokefirered has 376 constants (0..375) but only ~309 are real
        # items — the rest are unused gap slots (ITEM_034, ITEM_035, …,
        # ITEM_058, etc.) that in vanilla are filled with ITEM_NONE
        # placeholder entries so the array stays dense.
        #
        # items.json only stores the REAL items, so we must pad the gaps
        # ourselves when writing gItems[]. Without this, gItems[349]
        # (ITEM_OAKS_PARCEL) reads past the end of the array, gets a
        # garbage fieldUseFunc pointer, and the game jumps to 0xCCF0CCF0
        # when Oak's Parcel is used — crash.
        #
        # Read include/constants/items.h to build {ITEM_*: index}, then
        # emit entries in index order, inserting ITEM_NONE placeholders
        # wherever items.json lacks an entry for a given index.
        const_path = os.path.join(proj_dir, "include", "constants", "items.h")
        index_by_const: dict[str, int] = {}
        max_index = -1
        try:
            with open(const_path, "r", encoding="utf-8") as f:
                for line in f:
                    m = re.match(r'\s*#define\s+(ITEM_\w+)\s+(\d+)', line)
                    if m:
                        idx = int(m.group(2))
                        index_by_const[m.group(1)] = idx
                        if idx > max_index:
                            max_index = idx
        except Exception:
            # If we can't read constants, fall back to no padding — this
            # preserves the old (buggy) behaviour rather than breaking
            # projects that for some reason lack the header.
            index_by_const = {}
            max_index = -1

        items_by_const = {it.get("itemId"): it for it in items if it.get("itemId")}

        # Build description lines and gItems[] body following the Inja template
        desc_parts: list[str] = []
        body_parts: list[str] = []

        for item in items:
            item_id = item.get("itemId", "ITEM_NONE")
            pocket = item.get("pocket", "")
            move_id = item.get("moveId", "")

            # --- description string declarations ---
            if pocket == "POCKET_TM_CASE" and move_id:
                desc_parts.append(f"extern const u8 gMoveDescription_{move_id}[];")
            if item_id != "ITEM_NONE":
                desc_raw = item.get("description_english", "?????")
                # The JSON stores \n as literal backslash-n; keep as-is for _()
                desc_parts.append(
                    f'const u8 gItemDescription_{item_id}[] = _("{desc_raw}");'
                )

        # ITEM_NONE sentinel description at the end
        desc_parts.append('const u8 gItemDescription_ITEM_NONE[] = _("?????");')

        def _placeholder_block() -> str:
            """Vanilla-style ITEM_NONE placeholder for an unused slot."""
            return (
                "    {\n"
                '        .name = _("????????"),\n'
                "        .itemId = ITEM_NONE,\n"
                "        .price = 0,\n"
                "        .holdEffect = HOLD_EFFECT_NONE,\n"
                "        .holdEffectParam = 0,\n"
                "        .description = gItemDescription_ITEM_NONE,\n"
                "        .importance = 0,\n"
                "        .registrability = 0,\n"
                "        .pocket = POCKET_ITEMS,\n"
                "        .type = ITEM_TYPE_BAG_MENU,\n"
                "        .fieldUseFunc = NULL,\n"
                "        .battleUsage = 0,\n"
                "        .battleUseFunc = NULL,\n"
                "        .secondaryId = 0\n"
                "    }"
            )

        def _real_block(item: dict) -> str:
            item_id = item.get("itemId", "ITEM_NONE")
            pocket = item.get("pocket", "")
            move_id = item.get("moveId", "")
            if pocket == "POCKET_TM_CASE" and move_id:
                desc_ref = f"gMoveDescription_{move_id}"
            else:
                desc_ref = f"gItemDescription_{item_id}"
            return (
                f"    {{\n"
                f'        .name = _("{item.get("english", "????????")}"),\n'
                f"        .itemId = {item_id},\n"
                f"        .price = {item.get('price', 0)},\n"
                f"        .holdEffect = {item.get('holdEffect', 'HOLD_EFFECT_NONE')},\n"
                f"        .holdEffectParam = {item.get('holdEffectParam', 0)},\n"
                f"        .description = {desc_ref},\n"
                f"        .importance = {item.get('importance', 0)},\n"
                f"        .registrability = {item.get('registrability', 0)},\n"
                f"        .pocket = {pocket or 'POCKET_ITEMS'},\n"
                f"        .type = {item.get('type', 'ITEM_TYPE_BAG_MENU')},\n"
                f"        .fieldUseFunc = {item.get('fieldUseFunc', 'NULL')},\n"
                f"        .battleUsage = {item.get('battleUsage', 0)},\n"
                f"        .battleUseFunc = {item.get('battleUseFunc', 'NULL')},\n"
                f"        .secondaryId = {item.get('secondaryId', 0)}\n"
                f"    }}"
            )

        if max_index >= 0:
            # Emit one entry per index 0..max_index.  A placeholder fills
            # any slot where items.json has no matching itemId.
            const_by_index: dict[int, str] = {}
            for k, v in index_by_const.items():
                # If two constants share an index, prefer the non-NONE one;
                # otherwise keep the first we see.
                if v not in const_by_index or const_by_index[v] == "ITEM_NONE":
                    const_by_index[v] = k
            for idx in range(max_index + 1):
                const = const_by_index.get(idx)
                item = items_by_const.get(const) if const else None
                if item and const and const != "ITEM_NONE":
                    body_parts.append(_real_block(item))
                else:
                    body_parts.append(_placeholder_block())
        else:
            # Fallback: old behaviour (one entry per items.json row)
            for item in items:
                body_parts.append(_real_block(item))

        header_comment = (
            "//\n"
            "// DO NOT MODIFY THIS FILE! It is auto-generated from "
            "src/data/items.json and Inja template src/data/items.json.txt\n"
            "//\n\n"
        )

        desc_line = "".join(desc_parts)
        items_body = ", ".join(body_parts)

        out = (
            header_comment
            + desc_line + "\n\n"
            + "const struct Item gItems[] = {\n"
            + items_body + ", };\n"
        )

        try:
            write_text_if_changed(header_path, out)
        except Exception:
            return -1

        return len(items)

    def rebuild_caches(self):
        """Re-extract all data files and reload the project.

        Also clears sprite/icon caches and force-reloads the Trainers and Moves
        tabs so all editors reflect the rebuilt data immediately.
        """
        if not self.source_data:
            return
        self.log("Rebuilding caches...")

        # Clear in-memory sprite/icon caches
        if hasattr(self, "_species_icon_cache"):
            self._species_icon_cache.clear()
        try:
            self.items_editor._icon_cache.clear()
        except Exception:
            pass

        original_clear = getattr(self.source_data, "clear_caches", None)
        self._clear_plugin_cache_files()
        try:
            self.source_data.clear_caches = lambda: self._clear_plugin_cache_files()
        except Exception:
            original_clear = None
        try:
            self.source_data.rebuild_caches(self.log)
        finally:
            if original_clear is not None:
                try:
                    self.source_data.clear_caches = original_clear
                except Exception:
                    pass
            else:
                try:
                    delattr(self.source_data, "clear_caches")
                except Exception:
                    pass
        self.load_data(self.project_info)

        # Restore any stashed species edits that the extractor could not
        # recover from the header files alone (safety net).
        self._restore_species_edits()

        # Force-reload lazy tabs (normally only load on tab-switch)
        try:
            self._load_trainers_editor()
        except Exception:
            pass
        try:
            self.load_moves_defs_table()
        except Exception:
            pass

        self.statusBar().showMessage("Caches rebuilt", 5000)


    def _clear_plugin_cache_files(self, skip: set[str] | None = None) -> None:
        """Remove cache JSON files managed by the plugin, skipping protected entries.

        The entire species_info dict for every species is stashed before
        deletion.  After ``load_data`` re-extracts from headers,
        ``_restore_species_edits`` compares stashed values against the fresh
        extraction and restores any user edits that differ from vanilla.
        """
        if not self.source_data:
            return
        try:
            root = LocalUtil(self.project_info).repo_root()
        except Exception:
            root = self.project_info.get("dir")
        if not root:
            return

        # ── Stash the full species_info dict for every species ──
        self._stashed_species_edits = {}
        try:
            import json as _json, copy as _copy
            sp_path = os.path.join(root, "src", "data", "species.json")
            if os.path.isfile(sp_path):
                with open(sp_path, encoding="utf-8") as _f:
                    _sp = _json.load(_f)
                if isinstance(_sp, dict):
                    for sp, sp_data in _sp.items():
                        si = sp_data.get("species_info", {}) if isinstance(sp_data, dict) else {}
                        if si:
                            self._stashed_species_edits[sp] = _copy.deepcopy(si)
        except Exception:
            pass

        data_map = getattr(self.source_data, "data", {}) or {}
        protected = {"items.json"}
        if skip:
            protected.update(skip)
        targets: set[str] = set()
        for data_obj in data_map.values():
            data_file = getattr(data_obj, "DATA_FILE", None)
            if not data_file or data_file in protected:
                continue
            targets.add(os.path.join(root, "src", "data", data_file))
        for path in targets:
            try:
                os.remove(path)
            except OSError:
                pass

    def _restore_species_edits(self) -> None:
        """Re-apply stashed species edits after a full data reload.

        The stash is populated by ``_clear_plugin_cache_files`` before it
        deletes species.json.  After ``load_data`` re-runs (from either
        rebuild_caches or a rename reload), this method compares each stashed
        species_info dict against the freshly extracted one and restores any
        fields where the user's value differs from vanilla (meaning the user
        edited it).
        """
        # If the user explicitly asked for a Refresh (F5 / File → Refresh),
        # the point of the action is to throw away unsaved edits. Don't
        # restore anything from the stash in that case.
        if getattr(self, "_refresh_discarding", False):
            self._stashed_species_edits = {}
            return
        stash = getattr(self, "_stashed_species_edits", None)
        if not stash:
            return
        try:
            sp_data_obj = self.source_data.data.get("species_data")
            if sp_data_obj is None:
                return
            restored = 0
            for sp, stashed_si in stash.items():
                fresh_si = sp_data_obj.data.get(sp, {}).get("species_info")
                if fresh_si is None:
                    continue
                for key, stashed_val in stashed_si.items():
                    fresh_val = fresh_si.get(key)
                    # Restore if the stashed value differs from what the
                    # extractor pulled from headers — that means the user
                    # changed it.  Skip None/empty stashed values.
                    if stashed_val and stashed_val != fresh_val:
                        fresh_si[key] = stashed_val
                        restored += 1
            if restored:
                # Flush to disk so subsequent reloads don't lose the values.
                try:
                    sp_data_obj.save()
                except Exception:
                    pass
                print(f"Restored {restored} stashed species edits")
        except Exception:
            pass
        finally:
            self._stashed_species_edits = {}

    def eventFilter(self, watched, event):
        """
        Filters and handles events for the specified watched object.

        Parameters:
            watched: The object being watched for events.
            event: The event being filtered.

        Returns:
            bool: True if the event is handled, False otherwise.
        """
        # Handle events on species_description object to limit the number of lines and characters per line
        if watched == self.ui.species_description:
            # Check if the event is a Paste KeySequence
            if (
                event.type() == QEvent.Type.KeyPress
                or event.type() == QEvent.Type.ShortcutOverride
            ):
                if not isinstance(event, QKeyEvent):
                    return super().eventFilter(watched, event)
                key_event = event
                key_text = key_event.text()
                clipboard = QApplication.clipboard().text()
                clipboard_newline = "\n" in clipboard or "\r" in clipboard
                # Check if the key is Enter, Return, or Paste with newline characters in clipboard
                if (
                    key_event.key() == Qt.Key.Key_Enter
                    or key_event.key() == Qt.Key.Key_Return
                    or (
                        key_event.matches(QKeySequence.StandardKey.Paste)
                        and clipboard_newline
                    )
                ):
                    if self.ui.species_description.blockCount() == 4:
                        return True
                # Check if the key is a letter, number, space, or letter with an accent
                elif key_text.isprintable() or key_event.matches(
                    QKeySequence.StandardKey.Paste
                ):
                    # Get selection length
                    cursor = self.ui.species_description.textCursor()
                    selection_length = cursor.selectionEnd() - cursor.selectionStart()
                    # Check if there is no selection and the key is not Backspace or Delete
                    if (
                        selection_length == 0
                        and not key_event.key() == Qt.Key.Key_Backspace
                        and not key_event.key() == Qt.Key.Key_Delete
                    ):
                        # Get the current line from the text cursor
                        text = cursor.block().text()
                        # Check if the line is already at the maximum length
                        if len(text) >= getattr(self, 'description_max_chars_per_line', 48):
                            if key_event.matches(QKeySequence.StandardKey.Paste):
                                self.ui.statusbar.showMessage(
                                    "Contents of clipboard are too long to paste.", 5000
                                )
                            return True
                        # Check if pasting the clipboard content will exceed the maximum length
                        elif (
                            key_event.matches(QKeySequence.StandardKey.Paste)
                            and len(text) + len(clipboard) > getattr(self, 'description_max_chars_per_line', 48)
                        ):
                            self.ui.statusbar.showMessage(
                                "Contents of clipboard are too long to paste.", 5000
                            )
                            return True
        # Handle events on other watched objects
        elif (
            watched == self.ui.held_item_common
            or watched == self.ui.held_item_rare
            or watched == self.ui.evo_species
            or watched == self.ui.starter1_species
            or watched == self.ui.starter2_species
            or watched == self.ui.starter3_species
            or watched == self.ui.starter1_item
            or watched == self.ui.starter2_item
            or watched == self.ui.starter3_item
        ):
            if (
                event.type() == QEvent.Type.KeyPress
                or event.type() == QEvent.Type.ShortcutOverride
            ):
                if not isinstance(event, QKeyEvent):
                    return super().eventFilter(watched, event)
                key_event = event
                # Check if the key is Enter or Return
                if (
                    key_event.key() == Qt.Key.Key_Enter
                    or key_event.key() == Qt.Key.Key_Return
                ):
                    # Find closest match to the text in the combo box
                    text = watched.currentText()
                    if watched == self.ui.evo_species and (
                            not text.strip() or self._selected_evo_target()):
                        return True     # blank, or already an exact name
                    for i in range(watched.count()):
                        if text.lower() in watched.itemText(i).strip().lower():
                            watched.setCurrentIndex(i)
                            watched.setEditText(watched.itemText(i))
                            break
                    return True
        return super().eventFilter(watched, event)

    def log(self, message):
        """
        Appends the given message to the log output widget.

        Parameters:
            message (str): The message to be logged.
        """
        self.ui.logOutput.append(message)

    def _save_for_destructive_action(self, what: str) -> bool:
        """Save PorySuite data when the next step would destroy unsaved work.

        `what` is a plain base-form description of that step ("switch
        projects", "close"). Returns True only when it is safe to go ahead.
        On failure it tells the user and returns False, and the CALLER must
        abandon the step.

        WHY THIS EXISTS (2026-11-08). Three "save before you lose your work"
        prompts called `update_save()` bare — switching projects, New Project
        and exiting. `update_save()` raises on a write it cannot do, and from
        `closeEvent` that exception leaves the event handler altogether: the
        user asked for a save, got no save, got no message, and the
        destructive step went ahead regardless.

        KNOWN LIMIT, not papered over. `update_save()` has no success return
        value and swallows most per-editor problems in bare `except` blocks,
        so this cannot see a write that failed QUIETLY. It reads the signals
        that do exist — an escaping exception, the Items flush's
        `_item_save_errors`, and the header writers' `_write_failures`. Giving
        `update_save()` a real failure channel is a separate and much larger
        change; see BUGS.md, "How update_save() reports success: it does not".
        """
        self._item_save_errors = []
        try:
            self.update_save()
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception(
                "save failed, so PorySuite did not %s", what)
            self.logSignal.emit(f"Save failed, so PorySuite did not {what}: {e}")
            QMessageBox.warning(
                self, "Your changes were NOT saved",
                f"PorySuite could not save your changes, so it did not "
                f"{what}.\n\n{e}\n\nYour unsaved work is still here — fix "
                f"the problem and try again.")
            return False
        # A header write that failed or was refused is recorded by
        # `_note_write` and the writers; the save is not complete either.
        errs = self._save_failures()
        if errs:
            detail = "; ".join(errs)
            self.logSignal.emit(
                f"Save incomplete, so PorySuite did not {what}: {detail}")
            QMessageBox.warning(
                self, "Some changes were NOT saved",
                f"Some of your changes could not be saved, so PorySuite did "
                f"not {what}.\n\n{detail}\n\nYour unsaved work is still "
                f"here — fix the problem and try again.")
            return False
        return True

    def try_save_before_closing(self):
        """
        Saves the project before closing the application.

        This method opens a dialog asking to save first, and then closes the application if the user chooses to do so.
        """
        if self.isWindowModified():
            # Open dialog asking to save first
            ret = app_util.create_unsaved_changes_dialog(
                self,
                "You have unsaved changes. Would you like to save before exiting?",
            )
            if ret == QMessageBox.StandardButton.Save:
                # A failed save must not be followed by a close. Returning
                # False here makes closeEvent call event.ignore(), so the
                # window stays open with the work intact. No "Close Anyway"
                # is offered at this moment on purpose (2026-11-08).
                return self._save_for_destructive_action("close")
            return ret != QMessageBox.StandardButton.Cancel
        return True

    def closeEvent(self, event):
        """
        Closes the application.

        This method is called when the application is about to close.
        It calls the save_before_closing method to save the project before closing the application.
        """
        if self.try_save_before_closing():
            event.accept()
        else:
            event.ignore()
