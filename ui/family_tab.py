"""ui/family_tab.py — the Pokémon editor's "Evo Family" tab (Family Balance
Assistant: family configuration, comparison and normalization).

The main window puts its existing Evolutions editor in front of the family
pages with ``add_leading_page``; that page stays the main window's widget and
is never disabled, redrawn or marked here. Leaving it calls *before_read* so
unsaved evolution rows reach the data before a family page is drawn. Pages
are found by widget, never by position.

"Members & Links" shows the balancing family of the selected species: its
members with their evolution stages, every evolution link that touches them
(devolution and circular links included), and notes about branches, merges
and loops. The user can:

* set a member's stage by hand (or return it to automatic),
* exclude a link from balancing (it stays in the move-inheritance network),
* define a balancing group by hand, or remove one.

"Compare" lays the members side by side and highlights values that break
vanilla family patterns (advice only, with the basis in each tooltip). A
cell's field can be marked as an intentional difference. "Normalize…" opens
the preview of suggested values.

"Level-up moves" lays the members' level-up moves side by side, coloured by
move type, with each move's relation to the previous stage; "Design family
learnsets…" opens the family designer (``ui/dialogs/family_learnset_designer``). "Compatibility" (TM / tutor / egg
moves) is a tick table per kind with inherit and fill tools; its ticks are a scratch
copy until "Review and apply…".

"Analysis" lists advice for the family (``core/family_analysis.py``):
STAB timing, attack fit, early power, learnset shape, family consistency,
ability synergy, moves kept by transforming and breeding, each measured
against vanilla FireRed. "Balance Report…" runs it over the whole Pokédex.

Every suggestion is applied through the species JSON import path as ordinary
unsaved species edits.

Stages, excluded links, groups and intentional marks are FAMILY SETTINGS,
never evolution data. They are held in memory, mark the window modified like
any edit, are written by Save to the project's ``src/data/family_balance.json``
and are dropped by F5. Logic lives in ``core/family_config.py`` and
``core/family_balance.py``; this file only draws.
"""
from __future__ import annotations

import logging
from typing import Callable, Dict, List, Optional

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFrame, QHBoxLayout,
    QComboBox, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QStyledItemDelegate,
    QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
    QWidget,
)

from core import family_balance as fb
from core import family_learnsets as fl
from core.family_config import (
    KIND_DEVOLUTION, KIND_LABELS, FamilyConfig, FamilyConfigStore,
    FamilyNetwork, network_from_manager,
)
from ui.custom_widgets.scroll_guard import install_scroll_guard

_log = logging.getLogger("FamilyBalance")

_DIRTY_SS = ("QFrame#familyHead { border: 1px solid #ffb74d; "
             "border-radius: 4px; }")
_DIRTY_TAB = QColor("#ffb74d")
_AUTO = -1
_LEVEL_COLOURS = {
    fb.LEVEL_NOTE: QColor("#ffb74d"),
    fb.LEVEL_FLAG: QColor("#e57373"),
    fb.LEVEL_INTENTIONAL: QColor("#90a4ae"),
}
_CELL_ROLE = Qt.ItemDataRole.UserRole + 1     # (species, field)
_MOVE_ROLE = Qt.ItemDataRole.UserRole + 2     # (species, move)
_NUM_ROLE = Qt.ItemDataRole.UserRole + 3      # (species, row key, value, lo, hi)
_LVL_ROLE = Qt.ItemDataRole.UserRole + 4      # (species, level, move, nth)
_STAGED_BG = QColor("#3d2e00")                # the app's "unsaved" amber
_MATRIX_KINDS = ((fl.KIND_TMHM, "TM/HM"), (fl.KIND_TUTOR, "Tutor"),
                 (fl.KIND_EGG, "Egg moves"))



#: the narrowest a family member's column gets before the table scrolls
MEMBER_COLUMN_MIN = 110


def _member_columns(table: QTableWidget) -> None:
    """One column per family member: fill the width when they fit, but never
    squeeze below a readable width — a large family scrolls sideways."""
    hh = table.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    hh.setMinimumSectionSize(MEMBER_COLUMN_MIN)
    table.setHorizontalScrollMode(
        QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded)

class _FitTable(QTableWidget):
    """A table exactly as tall as its rows, so a small family shows whole
    with the spare room left below it; when room is short it shrinks to
    *min_rows* rows and scrolls. The height is measured from the live header
    and rows each time the layout asks, never cached."""

    def __init__(self, rows: int, cols: int, min_rows: int = 3):
        super().__init__(rows, cols)
        self._min_rows = min_rows
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Maximum)

    def _height(self, rows: int) -> int:
        head = (self.horizontalHeader().sizeHint().height()
                if not self.horizontalHeader().isHidden() else 0)
        body = (sum(self.rowHeight(r) for r in range(rows)) if rows
                else self.verticalHeader().defaultSectionSize())
        bar = self.horizontalScrollBar()
        extra = bar.sizeHint().height() if bar.isVisible() else 0
        return head + body + 2 * self.frameWidth() + extra

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self._height(self.rowCount()))

    def minimumSizeHint(self) -> QSize:
        return QSize(super().minimumSizeHint().width(),
                     self._height(min(self._min_rows, self.rowCount())))


class _StageSpin(QSpinBox):
    """A stage picker that counts the way people do: stored stages start at
    0, shown ones at 1; the lowest value is "Auto"."""

    def textFromValue(self, value: int) -> str:
        return str(value + 1)

    def valueFromText(self, text: str) -> int:
        try:
            return int(text) - 1
        except ValueError:
            return self.minimum()


def _method_text(methods) -> str:
    parts = []
    for method, param in methods:
        m = str(method or "").replace("EVO_", "").replace("_", " ").title()
        p = str(param if param is not None else "")
        if p.startswith("ITEM_"):
            p = p[len("ITEM_"):].replace("_", " ").title()
        if m == "Item" and p and p != "0":
            parts.append(p)            # "Leaf Stone" reads better than
            continue                   # "Item Leaf Stone"
        parts.append(f"{m} {p}".strip() if p and p != "0" else m)
    return " / ".join(parts)


class GroupDialog(QDialog):
    """Name a balancing group and pick its members."""

    def __init__(self, parent, entries, checked, name=""):
        super().__init__(parent)
        from ui.dialogs.species_json_dialog import SpeciesPicker
        self.setWindowTitle("Balancing group")
        self.resize(460, 560)
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Pick the Pokémon to compare and balance together. They leave "
            "their automatic families; evolution data is not changed.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        row.addWidget(QLabel("Name:"))
        self.name = QLineEdit(name)
        self.name.setPlaceholderText("Optional, e.g. “Starter line”")
        row.addWidget(self.name, 1)
        lay.addLayout(row)
        self.picker = SpeciesPicker(entries, checked)
        lay.addWidget(self.picker, 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        self._ok = box.button(QDialogButtonBox.StandardButton.Ok)
        lay.addWidget(box)
        self.picker.changed.connect(self._update)
        self._update()

    def _update(self):
        self._ok.setEnabled(bool(self.picker.selected()))

    def members(self) -> List[str]:
        return list(self.picker.selected())


class _NumberCellDelegate(QStyledItemDelegate):
    """Edits a Compare cell that holds a plain number with a spin box. The
    value is not written into the table: it goes through the tab's apply
    path (checked like an import, an unsaved edit), which redraws the page."""

    def __init__(self, table, commit: Callable[[str, str, int], None]):
        super().__init__(table)
        self._commit = commit

    def createEditor(self, parent, option, index):
        key = index.data(_NUM_ROLE)
        if not key:
            return None
        spin = QSpinBox(parent)
        spin.setRange(key[3], key[4])
        spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        install_scroll_guard(spin)
        return spin

    def setEditorData(self, editor, index):
        key = index.data(_NUM_ROLE)
        if key:
            editor.setValue(key[2])

    def setModelData(self, editor, model, index):
        key = index.data(_NUM_ROLE)
        if key and editor.value() != key[2]:
            sp, row, value = key[0], key[1], editor.value()
            # After the editor closes: applying redraws the whole table.
            QTimer.singleShot(0, lambda: self._commit(sp, row, value))


class FamilyTab(QWidget):
    """See the module docstring."""

    modified = pyqtSignal()
    #: An Egg Species setting was changed from here (the egg warning's
    #: Update button); the main window redraws its dropdown.
    eggSpeciesChanged = pyqtSignal()

    def __init__(self, entries_provider: Callable[[], list],
                 manager_provider: Callable[[], object], parent=None, *,
                 before_read: Optional[Callable[[], None]] = None,
                 apply_suggestions: Optional[Callable] = None,
                 open_species: Optional[Callable[[str], None]] = None,
                 describe_move: Optional[Callable[[str], str]] = None,
                 move_combo: Optional[Callable[[str], QComboBox]] = None):
        """*before_read* puts the species page's unsaved widget values into
        the data; *apply_suggestions(document, species, groups, title=,
        quiet=)* checks and applies a species JSON document (returns True
        when applied); *open_species(species)* selects a species in the
        editor; *describe_move(move)* gives a move's details as hover text;
        *move_combo(move)* builds the editor's move dropdown."""
        super().__init__(parent)
        self._entries_provider = entries_provider
        self._manager_provider = manager_provider
        self._before_read = before_read
        self._apply_suggestions = apply_suggestions
        self._open_species = open_species
        self._describe_move = describe_move
        self._move_combo = move_combo
        self._move_tips: Dict[str, str] = {}
        self._facts = None
        self._rules = None            # engine rules, read once per load
        self._report = None           # the open Balance Report window
        self._view: Optional[fb.FamilyView] = None
        # Ticks in the compatibility table not yet applied, per family and
        # kind: {(family key, kind): {member: set of moves}}.
        self._staged: Dict[tuple, Dict[str, set]] = {}
        self._store: Optional[FamilyConfigStore] = None
        self._root = ""
        self._config = FamilyConfig()
        self._dirty = False
        self._species = ""
        self._net: Optional[FamilyNetwork] = None
        self._entries: Dict[str, object] = {}
        self._building = False

        # Pages other tabs put in front of the family pages (the Evolutions
        # editor); they are not family pages and are never disabled, redrawn
        # or marked by this tab.
        self._leading: List[QWidget] = []
        self._last_page: Optional[QWidget] = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # The family header: one thin frame (amber while the family settings
        # have unsaved changes), shown above the family pages only.
        self._head = QFrame()
        self._head.setObjectName("familyHead")
        hl = QVBoxLayout(self._head)
        hl.setContentsMargins(6, 3, 6, 3)
        hl.setSpacing(2)
        self._title = QLabel()
        self._title.setStyleSheet("font-size: 14px; font-weight: bold;")
        hl.addWidget(self._title)
        self._problem = QLabel()
        self._problem.setWordWrap(True)
        self._problem.setStyleSheet("color: #e57373;")
        self._problem.setVisible(False)
        hl.addWidget(self._problem)
        lay.addWidget(self._head)

        self._pages = QTabWidget()
        self._pages.setDocumentMode(True)     # no second frame inside the tab
        page = QWidget()
        self._links_page = page
        box_lay = QVBoxLayout(page)
        box_lay.setContentsMargins(6, 6, 6, 6)
        box_lay.setSpacing(4)
        self._pages.addTab(page, "Members && Links")
        self._members = _FitTable(0, 3)
        self._members.setHorizontalHeaderLabels(
            ["Pokémon", "Stage", "Automatic stage"])
        self._members.setIconSize(QSize(32, 32))
        self._members.verticalHeader().setVisible(False)
        self._members.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection)
        self._members.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self._members.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._members.setToolTip(
            "Stage 1 is the first stage (the Pokémon nothing evolves into), "
            "stage 2 what it evolves into, and so on. Set a stage by hand "
            "when the automatic one is wrong for balancing — for example in "
            "a loop of transformations, or where two lines merge.")
        box_lay.addWidget(self._members)

        box_lay.addWidget(QLabel("Links"))
        self._links = _FitTable(0, 5)
        self._links.setHorizontalHeaderLabels(
            ["From", "To", "Kind", "How", "Use for balancing"])
        self._links.setIconSize(QSize(24, 24))
        self._links.verticalHeader().setVisible(False)
        self._links.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection)
        self._links.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        lh = self._links.horizontalHeader()
        for c in range(5):
            lh.setSectionResizeMode(
                c, QHeaderView.ResizeMode.Stretch if c in (0, 1, 3)
                else QHeaderView.ResizeMode.ResizeToContents)
        self._links.setToolTip(
            "Untick a link to leave it out of balancing — for example a "
            "transformation that joins two separate families. Every link "
            "still counts for move inheritance, and the evolution data is "
            "not changed.")
        self._links.itemChanged.connect(self._on_link_toggled)
        box_lay.addWidget(self._links)

        self._notes = QLabel()
        self._notes.setWordWrap(True)
        self._notes.setStyleSheet("color: #b0bec5;")
        box_lay.addWidget(self._notes)

        btns = QHBoxLayout()
        self._group_btn = QPushButton("Make a balancing group…")
        self._group_btn.setToolTip(
            "Choose exactly which Pokémon are compared and balanced "
            "together.")
        self._group_btn.clicked.connect(self._on_make_group)
        self._ungroup_btn = QPushButton("Remove this group")
        self._ungroup_btn.setToolTip(
            "Return these Pokémon to their automatic families.")
        self._ungroup_btn.clicked.connect(self._on_remove_group)
        btns.addWidget(self._group_btn)
        btns.addWidget(self._ungroup_btn)
        btns.addStretch(1)
        box_lay.addLayout(btns)
        # The tables are only as tall as their rows (see _FitTable), so a
        # small family shows whole with the spare room left below it.
        box_lay.addStretch(1)

        cmp_page = QWidget()
        self._cmp_page = cmp_page
        cl = QVBoxLayout(cmp_page)
        cl.setContentsMargins(6, 6, 6, 6)
        self._pages.addTab(cmp_page, "Compare")
        legend = QLabel(
            "<span style='color:#ffb74d'>Amber</span>: worth a look · "
            "<span style='color:#e57373'><b>Red</b></span>: outside vanilla "
            "· <span style='color:#90a4ae'><i>Grey</i></span>: intentional "
            "· double-click a number to change it")
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setStyleSheet("color: #b0bec5;")
        legend.setToolTip(
            "Each column is a member of the family, compared with the stage "
            "before it and with vanilla FireRed's Pokémon of the same "
            "stage.\n\nAmber: something vanilla rarely does — worth a look, "
            "not wrong.\nRed: outside everything vanilla does.\nGrey "
            "italic: you marked it as an intentional difference, so it is "
            "not judged.\n\nHover a cell for the reason. Right-click a cell "
            "to mark or clear an intentional difference. Double-click a "
            "base stat, catch rate, EXP yield, friendship or egg cycle "
            "value to change it: the change is checked like any edit and "
            "stays unsaved until File > Save (F5 discards it). Stat "
            "specialisation and differences between stages are design "
            "choices; these marks are suggestions, never rules.")
        cl.addWidget(legend)
        self._grid = QTableWidget(0, 0)
        self._grid.setIconSize(QSize(32, 32))
        self._grid.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed)
        self._grid.setItemDelegate(
            _NumberCellDelegate(self._grid, self._commit_number))
        self._grid.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self._grid.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self._grid.customContextMenuRequested.connect(self._on_grid_menu)
        _member_columns(self._grid)
        cl.addWidget(self._grid, 1)
        nrow = QHBoxLayout()
        self._normalize_btn = QPushButton("Normalize…")
        self._normalize_btn.setToolTip(
            "Suggest values for the family from a foundation member and "
            "preview them before anything changes.")
        self._normalize_btn.clicked.connect(self._on_normalize)
        nrow.addStretch(1)
        nrow.addWidget(self._normalize_btn)
        cl.addLayout(nrow)
        self._build_levelup_page()
        self._build_matrix_page()
        self._build_analysis_page()
        self._family_pages = (self._links_page, self._cmp_page,
                              self._lvl_page, self._mx_page,
                              self._analysis_page)
        for page, tip in (
                (self._links_page, "Who is in the family, each member's "
                 "stage, and the links between them."),
                (self._cmp_page, "Stats and other values side by side, "
                 "compared with vanilla; double-click a number to edit."),
                (self._lvl_page, "Every member's level-up moves side by "
                 "side; edit them here or generate them from one member."),
                (self._mx_page, "Which members can learn which TM/HM, tutor "
                 "or egg moves; tick to change, then Review and apply."),
                (self._analysis_page, "Advice about this family measured "
                 "against vanilla, with links to the data.")):
            self._pages.setTabToolTip(
                self._pages.indexOf(page),
                tip + " Greyed out while no Pokémon with family data is "
                "selected.")
        self._last_page = self._pages.currentWidget()
        self._pages.currentChanged.connect(self._on_page_changed)
        lay.addWidget(self._pages, 1)
        self._show_nothing()

    # ── called by the main window ──────────────────────────────────────────
    def load(self, root: str, keep_edits: bool = False) -> None:
        """Read the project's family settings again and forget unsaved
        changes, unless *keep_edits* (a reload after a save that could not
        write them, in the same project)."""
        same = root == self._root
        self._root = root or ""
        keep = keep_edits and same and self._dirty
        self._store = FamilyConfigStore(root) if root else None
        self._facts = None            # the project's limits may differ
        self._rules = None
        self._staged = {}
        self._move_tips.clear()
        if not keep:
            self._config = (self._store.load() if self._store
                            else FamilyConfig())
            self._dirty = False
        elif self._store:
            self._store.load()       # refresh the on-disk baseline
        self._show_dirty(self._dirty)
        self.refresh()

    def load_species(self, species: str) -> None:
        self._species = species or ""
        if self.isVisible():
            self.refresh()

    def add_leading_page(self, page: QWidget, label: str) -> None:
        """Put another tab's page (the Evolutions editor) in front of the
        family pages. It stays that tab's widget: this tab only shows it."""
        at = len(self._leading)
        self._leading.append(page)
        self._pages.blockSignals(True)
        try:
            self._pages.insertTab(at, page, label)
            self._pages.setCurrentIndex(0)
        finally:
            self._pages.blockSignals(False)
        self._last_page = self._pages.currentWidget()
        self._show_dirty(self._dirty)

    def _on_leading_page(self) -> bool:
        return self._pages.currentWidget() in self._leading

    def _on_page_changed(self, _index: int) -> None:
        left = self._last_page
        self._last_page = self._pages.currentWidget()
        if left in self._leading and self._before_read is not None:
            # Leaving the Evolutions editor: put its unsaved rows into the
            # data first, as switching sub-tabs did when it was its own tab.
            self._before_read()
        self.refresh()

    def _show_dirty(self, dirty: bool) -> None:
        """Pattern C: the header frame and the family pages' tab captions
        turn amber while the family settings have unsaved changes."""
        self._head.setStyleSheet(_DIRTY_SS if dirty else "")
        bar = self._pages.tabBar()
        for page in self._family_pages:
            i = self._pages.indexOf(page)
            if i >= 0:
                bar.setTabTextColor(i, _DIRTY_TAB if dirty else QColor())

    def _enable_family_pages(self, on: bool) -> None:
        for page in self._family_pages:
            page.setEnabled(on)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        # After the tab switch has finished: switching sub-tabs first puts
        # the species page's edits into the data, and evolution edits may
        # have changed the network.
        QTimer.singleShot(0, self.refresh)

    def has_unsaved_changes(self) -> bool:
        return self._dirty

    def flush_to_disk(self):
        """Write the family settings. Returns ``(files written, problems)``;
        a failed write keeps the changes."""
        if not self._dirty or self._store is None:
            return 0, []
        written, problem = self._store.save(self._config)
        if problem:
            return 0, [problem]
        self._dirty = False
        self._show_dirty(False)
        return (1 if written else 0), []

    # ── drawing ────────────────────────────────────────────────────────────
    def refresh(self) -> None:
        if self._on_leading_page():
            # Only the header of this tab is visible: keep its title on the
            # selected Pokémon (from the last family data read) and draw
            # the rest when a family page shows. The header stays put, so
            # the sub-tabs do not move when switching pages.
            manager = self._manager_provider()
            if self._net is None and manager is not None and self._root:
                try:
                    self._net = network_from_manager(manager, self._config)
                except Exception:
                    _log.exception("Family network could not be built")
            fam = (self._net.family_of(self._species)
                   if self._net is not None else None)
            if fam is not None:
                self._title.setText(self._family_title(fam))
            return
        self._move_tips.clear()       # moves may have been edited meanwhile
        manager = self._manager_provider()
        if manager is None or not self._root:
            self._show_nothing()
            return
        try:
            self._net = network_from_manager(manager, self._config)
        except Exception:
            _log.exception("Family network could not be built")
            self._show_nothing("The family data could not be read.")
            return
        try:
            self._entries = {e.const: e for e in self._entries_provider()}
        except Exception:
            _log.exception("species list for the Family tab failed")
            self._entries = {}
        problems = []
        if self._store is not None and self._store.error:
            problems.append(f"Family settings could not be read: "
                            f"{self._store.error}. They will not be saved "
                            f"until the file is fixed.")
        if self._net.stale_references:
            names = ", ".join(self._net.stale_references[:6])
            more = len(self._net.stale_references) - 6
            problems.append(
                f"The family settings mention Pokémon this project no "
                f"longer has ({names}{f' and {more} more' if more > 0 else ''})."
                f" Those entries are kept but ignored.")
        self._problem.setText("\n".join(problems))
        self._problem.setVisible(bool(problems))
        fam = self._net.family_of(self._species)
        if fam is None:
            self._show_nothing("Select a Pokémon to see its family."
                               if not self._species else
                               "Forms and Pokémon outside the species list "
                               "have no family settings.")
            return
        self._show_family(fam)

    def _show_nothing(self, text: str = "Select a Pokémon to see its "
                                         "family.") -> None:
        self._title.setText(text)
        self._building = True
        try:
            self._members.setRowCount(0)
            self._links.setRowCount(0)
            for t in (self._grid, self._lvl_grid, self._matrix):
                t.clear()
                t.setRowCount(0)
                t.setColumnCount(0)
        finally:
            self._building = False
        self._findings.set_findings([])
        self._view = None
        self._notes.setText("")
        self._enable_family_pages(False)
        self._ungroup_btn.setVisible(False)

    def _label(self, const: str) -> str:
        e = self._entries.get(const)
        return e.label if e is not None else self._net.display(const)

    def _item(self, const: str) -> QTableWidgetItem:
        it = QTableWidgetItem(self._label(const))
        e = self._entries.get(const)
        if e is not None:
            it.setToolTip(e.tooltip)
            if e.icon is not None and not e.icon.isNull():
                it.setIcon(e.icon)
        else:
            it.setToolTip(const)
        return it

    def _family_title(self, fam) -> str:
        if fam.manual:
            return f"Balancing group: {fam.name or self._label(fam.members[0])}"
        if len(fam.members) == 1:
            return f"{self._label(fam.members[0])} — no evolution relatives"
        return f"Family of {self._label(fam.members[0])}"

    def _show_family(self, fam) -> None:
        self._enable_family_pages(True)
        self._title.setText(self._family_title(fam))
        self._ungroup_btn.setVisible(fam.manual)
        self._building = True
        try:
            self._members.setRowCount(len(fam.members))
            for r, m in enumerate(fam.members):
                it = self._item(m)
                if m == self._species:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self._members.setItem(r, 0, it)
                spin = _StageSpin()
                spin.setRange(_AUTO, 9)
                spin.setSpecialValueText("Auto")
                manual = m in self._config.stages()
                spin.setValue(fam.stages[m] if manual else _AUTO)
                spin.setToolTip(
                    "Auto uses the stage worked out from the evolution "
                    "links (shown in the next column). Pick a number to "
                    "set it by hand; 1 is the first stage.")
                install_scroll_guard(spin)
                # One change per finished entry, not per typed digit: a
                # stage change can ask about Egg Species settings.
                spin.setKeyboardTracking(False)
                spin.valueChanged.connect(
                    lambda v, sp=m: self._on_stage_changed(sp, v))
                self._members.setCellWidget(r, 1, spin)
                auto = QTableWidgetItem(str(fam.auto_stages[m] + 1))
                auto.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._members.setItem(r, 2, auto)
            self._members.resizeRowsToContents()
            self._members.updateGeometry()

            links = self._net.links_touching(fam.members)
            self._links.setRowCount(len(links))
            for r, ln in enumerate(links):
                self._links.setItem(r, 0, self._item(ln.parent))
                self._links.setItem(r, 1, self._item(ln.child))
                kind = QTableWidgetItem(KIND_LABELS.get(ln.kind, ln.kind))
                if ln.kind == KIND_DEVOLUTION:
                    kind.setForeground(QColor("#90a4ae"))
                self._links.setItem(r, 2, kind)
                self._links.setItem(r, 3, QTableWidgetItem(
                    _method_text(ln.methods)))
                use = QTableWidgetItem()
                if ln.kind == KIND_DEVOLUTION:
                    use.setText("—")
                    use.setToolTip("Devolution never joins a family; it is "
                                   "always used for move inheritance.")
                    use.setFlags(Qt.ItemFlag.ItemIsEnabled)
                else:
                    use.setFlags(Qt.ItemFlag.ItemIsEnabled
                                 | Qt.ItemFlag.ItemIsUserCheckable)
                    use.setCheckState(Qt.CheckState.Unchecked if ln.excluded
                                      else Qt.CheckState.Checked)
                use.setData(Qt.ItemDataRole.UserRole, (ln.parent, ln.child))
                self._links.setItem(r, 4, use)
            self._links.resizeRowsToContents()
            self._links.updateGeometry()
        finally:
            self._building = False
        self._notes.setText("\n".join(f"• {n}" for n in fam.notes))
        page = self._pages.currentWidget()
        if page is self._cmp_page:
            self._show_comparison(fam)
        elif page is self._lvl_page:
            self._show_levelup(fam)
        elif page is self._mx_page:
            self._show_matrix(fam)
        elif page is self._analysis_page:
            self._show_analysis(fam)
        several = len(fam.members) > 1
        self._normalize_btn.setEnabled(several)
        self._gen_btn.setEnabled(several)

    # ── comparison ─────────────────────────────────────────────────────────
    def _family_view(self, fam) -> Optional[fb.FamilyView]:
        from core import species_json as sj
        manager = self._manager_provider()
        if manager is None:
            return None
        groups = sj.current_groups(manager, self._root, fam.members,
                                   facts=self._ensure_facts())
        names = {m: self._label(m) for m in fam.members}
        return fb.family_view(fam, self._net, groups, names)

    def _show_comparison(self, fam) -> None:
        from core.family_profiles import vanilla_profiles
        try:
            view = self._family_view(fam)
            rows = fb.compare_family(view, vanilla_profiles(), self._config)
        except Exception:
            _log.exception("Family comparison failed")
            self._grid.setRowCount(0)
            self._grid.setColumnCount(0)
            return
        self._view = view
        self._grid.clear()
        self._grid.setColumnCount(len(view.members))
        self._grid.setRowCount(len(rows))
        for c, m in enumerate(view.members):
            head = QTableWidgetItem(f"{self._label(m)}\n"
                                    f"{fb.stage_text(view.stages[m]).capitalize()}")
            e = self._entries.get(m)
            if e is not None and e.icon is not None and not e.icon.isNull():
                head.setIcon(e.icon)
            head.setToolTip(fb.stage_label(view.keys[m], False)
                            .capitalize() + " (vanilla comparison group)")
            self._grid.setHorizontalHeaderItem(c, head)
        for r, row in enumerate(rows):
            self._grid.setVerticalHeaderItem(r, QTableWidgetItem(row.label))
            for c, m in enumerate(view.members):
                cell = row.cells[m]
                it = QTableWidgetItem(cell.text)
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it.setData(_CELL_ROLE, (m, row.field))
                rng = fb.number_range(view, m, row.key)
                if rng is not None:
                    it.setData(_NUM_ROLE, (m, row.key, *rng))
                else:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                colour = _LEVEL_COLOURS.get(cell.level)
                if colour is not None:
                    it.setForeground(colour)
                    f = it.font()
                    f.setBold(cell.level == fb.LEVEL_FLAG)
                    f.setItalic(cell.level == fb.LEVEL_INTENTIONAL)
                    it.setFont(f)
                tip = cell.reason or "Fits the family pattern."
                if self._config.is_intentional(m, row.field) \
                        and not cell.level:
                    tip = "Marked as an intentional difference.\n" + tip
                if rng is not None:
                    tip += (f"\nDouble-click to change it "
                            f"({rng[1]}–{rng[2]}).")
                it.setToolTip(f"{fb.FIELD_LABELS[row.field]}\n{tip}")
                self._grid.setItem(r, c, it)
        self._grid.resizeRowsToContents()

    def _commit_number(self, species: str, row_key: str, value: int) -> None:
        """Apply one Compare cell edit through the import path, quietly."""
        if self._before_read is not None:
            self._before_read()
        fam = self._net.family_of(self._species) if self._net else None
        view = self._family_view(fam) if fam is not None else None
        if view is None or species not in view.members:
            return
        try:
            sug = fb.number_edit(view, species, row_key, value)
        except ValueError as exc:
            QMessageBox.warning(self, "Change value",
                                f"Nothing was changed: {exc}.")
            self.refresh()
            return
        if sug is not None:
            self._apply_selected(view, [sug], "Change value", quiet=True)

    def _on_grid_menu(self, pos) -> None:
        it = self._grid.itemAt(pos)
        key = it.data(_CELL_ROLE) if it is not None else None
        if not key:
            return
        sp, fld = key
        on = self._config.is_intentional(sp, fld)
        menu = QMenu(self)
        act = menu.addAction(
            f"{'Clear' if on else 'Mark'} “{fb.FIELD_LABELS[fld]}” of "
            f"{self._label(sp)} as an intentional difference")
        if menu.exec(self._grid.viewport().mapToGlobal(pos)) is act:
            self._set_intentional(sp, fld, not on)

    def _set_intentional(self, sp: str, fld: str, on: bool) -> None:
        if not self._config.set_intentional(sp, fld, on):
            QMessageBox.warning(
                self, "Family settings",
                "The intentional-difference entries in the family settings "
                "file are in a form this version does not understand, so "
                "they were left as they are.")
            return
        self._edited()
        self.refresh()

    def _on_normalize(self) -> None:
        from core.family_profiles import vanilla_profiles
        from ui.dialogs.family_normalize_dialog import FamilyNormalizeDialog
        if self._before_read is not None:
            self._before_read()
        self.refresh()
        fam = self._net.family_of(self._species) if self._net else None
        manager = self._manager_provider()
        if fam is None or manager is None or len(fam.members) < 2:
            return
        view = self._family_view(fam)
        foundation = (self._species if self._species in view.members
                      else view.members[0])
        dlg = FamilyNormalizeDialog(self, view, vanilla_profiles(),
                                    self._config, self._entries, foundation)
        if dlg.exec() != QDialog.DialogCode.Accepted or not dlg.selected():
            return
        self._apply_selected(view, dlg.selected(), "Normalize family")

    def _apply_selected(self, view, selected, title: str,
                        quiet: bool = False) -> bool:
        """Hand ticked suggestions to the editor through the species JSON
        import path. Returns True when they were applied. *quiet*: no
        "applied" message (a single edit made in a table)."""
        from core import species_json as sj
        manager = self._manager_provider()
        if self._apply_suggestions is None or manager is None or not selected:
            return False
        try:
            doc = sj.export_species(manager, self._root, view.members,
                                    facts=self._facts, check_source=False)
            doc, species, groups = fb.build_document(doc, selected)
        except Exception as exc:
            _log.exception("%s: building the changes failed", title)
            QMessageBox.critical(self, title,
                                 f"Nothing was changed:\n\n{exc}")
            return False
        done = bool(self._apply_suggestions(doc, species, groups,
                                            title=title, quiet=quiet))
        self.refresh()
        return done

    # ── shared helpers for the learnset pages ──────────────────────────────
    def _ensure_facts(self):
        from core import species_json as sj
        if self._facts is None:
            self._facts = sj.ProjectFacts(self._root)
        return self._facts

    def _limits(self) -> fl.Limits:
        return fl.limits_from_facts(self._ensure_facts())

    def _move_info(self) -> Dict[str, dict]:
        manager = self._manager_provider()
        try:
            moves = manager.get_pokemon_moves() or {}
        except Exception:
            moves = {}
        return moves if isinstance(moves, dict) else {}

    @staticmethod
    def _move_label(move: str, info: Dict[str, dict]) -> str:
        name = (info.get(move) or {}).get("name") \
            if isinstance(info.get(move), dict) else None
        return str(name).replace("_", " ").title() if name \
            else fb.move_name(move)

    def _member_header(self, view, m: str, extra: str = ""
                       ) -> QTableWidgetItem:
        head = QTableWidgetItem(f"{self._label(m)}\n"
                                f"{fb.stage_text(view.stages[m]).capitalize()}")
        e = self._entries.get(m)
        if e is not None and e.icon is not None and not e.icon.isNull():
            head.setIcon(e.icon)
        if extra:
            head.setToolTip(extra)
        return head

    # ── level-up page ──────────────────────────────────────────────────────
    def _build_levelup_page(self) -> None:
        page = QWidget()
        self._lvl_page = page
        lay = QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        self._pages.addTab(page, "Level-up Moves")
        legend = QLabel(
            "<b>Bold</b>: new in this stage · <i>Italic</i>: later than the "
            "previous stage · double-click to change, right-click for more")
        legend.setTextFormat(Qt.TextFormat.RichText)
        legend.setStyleSheet("color: #b0bec5;")
        legend.setToolTip(
            "One column per family member, one row per learning slot; each "
            "cell is coloured by the move's type.\nBold: no earlier stage "
            "learns it by level-up.\nItalic: learned later than the stage "
            "before it does.\n\nHover a move for its details, and a column "
            "heading for the moves that member no longer learns. "
            "Double-click a move to change its level or replace it; "
            "double-click an empty cell to add a move to that member; "
            "right-click for Add, Replace and Remove. Every change is "
            "checked like any edit and stays unsaved until File > Save (F5 "
            "discards it). Plan the family's level-up moves… builds the whole "
            "family's moves from its first stage.")
        lay.addWidget(legend)
        self._lvl_grid = QTableWidget(0, 0)
        self._lvl_grid.setIconSize(QSize(32, 32))
        self._lvl_grid.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self._lvl_grid.cellDoubleClicked.connect(self._on_lvl_double)
        self._lvl_grid.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self._lvl_grid.customContextMenuRequested.connect(self._on_lvl_menu)
        _member_columns(self._lvl_grid)
        lay.addWidget(self._lvl_grid, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self._gen_btn = QPushButton("Plan the family's level-up moves…")
        self._gen_btn.setToolTip(
            "The whole family side by side: set how each stage learns the "
            "moves of the one before it, change moves for one or many at "
            "once, and see the result before anything changes. Greyed out for a Pokémon without evolution relatives.")
        self._gen_btn.clicked.connect(self._on_generate_levelup)
        row.addWidget(self._gen_btn)
        lay.addLayout(row)

    def _show_levelup(self, fam) -> None:
        from ui.delegates.move_label_delegate import type_colours
        try:
            view = self._family_view(fam)
            grid = fl.level_up_grid(view)
        except Exception:
            _log.exception("Family level-up comparison failed")
            return
        self._view = view
        info = self._move_info()
        t = self._lvl_grid
        t.clear()
        t.setColumnCount(len(view.members))
        t.setRowCount(len(grid.rows))
        for c, m in enumerate(view.members):
            lost = grid.lost.get(m) or []
            tip = ("No longer learns by level-up: " + ", ".join(
                self._move_label(x, info) for x in lost)) if lost else \
                "Learns every level-up move of the previous stage."
            t.setHorizontalHeaderItem(c, self._member_header(view, m, tip))
        seen: Dict[tuple, int] = {}
        for r, (label, cells) in enumerate(grid.rows):
            t.setVerticalHeaderItem(r, QTableWidgetItem(f"Lv {label}"))
            for c, m in enumerate(view.members):
                cell = cells.get(m)
                if cell is None:
                    continue
                k = (m, cell.level, cell.move)
                nth = seen.get(k, 0)
                seen[k] = nth + 1
                it = QTableWidgetItem(self._move_label(cell.move, info))
                it.setData(_LVL_ROLE, (m, cell.level, cell.move, nth))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                mtype = (info.get(cell.move) or {}).get("type") \
                    if isinstance(info.get(cell.move), dict) else None
                if mtype:
                    back, fore = type_colours(str(mtype))
                    it.setBackground(QColor(back))
                    it.setForeground(QColor(fore))
                f = it.font()
                f.setBold(cell.relation == fl.REL_NEW)
                f.setItalic(cell.relation == fl.REL_LATER)
                it.setFont(f)
                it.setToolTip("\n\n".join(x for x in (
                    cell.note or "First stage.", self._move_tip(cell.move))
                    if x))
                t.setItem(r, c, it)
        self._lvl_levels = [label for label, _c in grid.rows]

    # level-up page edits
    def _lvl_target(self, row: int, col: int):
        """(member, entry or None, level of the row) for a cell."""
        view = self._view
        if view is None or not 0 <= col < len(view.members):
            return None
        it = self._lvl_grid.item(row, col)
        key = it.data(_LVL_ROLE) if it is not None else None
        levels = getattr(self, "_lvl_levels", [])
        try:
            row_level = int(levels[row]) if 0 <= row < len(levels) else 1
        except ValueError:
            row_level = 1
        return view.members[col], key, row_level

    def _on_lvl_double(self, row: int, col: int) -> None:
        target = self._lvl_target(row, col)
        if target is None:
            return
        member, key, level = target
        if key is None:
            self._lvl_add(member, level)
        else:
            self._lvl_change(key)

    def _on_lvl_menu(self, pos) -> None:
        idx = self._lvl_grid.indexAt(pos)
        if not idx.isValid():
            return
        target = self._lvl_target(idx.row(), idx.column())
        if target is None:
            return
        member, key, level = target
        menu = QMenu(self)
        add = menu.addAction(f"Add a move to {self._label(member)}…")
        change = remove = None
        if key is not None:
            name = self._move_label(key[2], self._move_info())
            change = menu.addAction(f"Change {name} (level or move)…")
            remove = menu.addAction(f"Remove {name} from "
                                    f"{self._label(member)}")
        act = menu.exec(self._lvl_grid.viewport().mapToGlobal(pos))
        if act is add:
            self._lvl_add(member, level)
        elif change is not None and act is change:
            self._lvl_change(key)
        elif remove is not None and act is remove:
            self._lvl_apply(key[0], lambda e: fl.edit_entries(
                e, self._lvl_index(e, key), remove=True),
                f"removed {key[2]} (level {key[1]})")

    def _lvl_dialog(self, title: str, level: int, move: str):
        from ui.dialogs.family_move_entry import MoveEntryDialog
        info = self._move_info()
        dlg = MoveEntryDialog(
            self, title, level=level if level is not None else 1, move=move,
            max_level=self._limits().max_level, move_combo=self._move_combo,
            moves=sorted(m for m in info if m != "MOVE_NONE"),
            label=lambda m: self._move_label(m, info))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.value()

    @staticmethod
    def _lvl_index(entries, key) -> int:
        i = fl.entry_index(entries, key[1], key[2], key[3])
        if i < 0:
            raise ValueError("that move is no longer in the list")
        return i

    def _lvl_add(self, member: str, level: int) -> None:
        got = self._lvl_dialog(f"Add a level-up move to "
                               f"{self._label(member)}", level, "MOVE_NONE")
        if got is None or got[1] in ("", "MOVE_NONE"):
            return
        self._lvl_apply(member, lambda e: fl.add_entry(e, got[0], got[1]),
                        f"added {got[1]} at level {got[0]}")

    def _lvl_change(self, key) -> None:
        member, level, move, _nth = key
        got = self._lvl_dialog(f"Change a level-up move of "
                               f"{self._label(member)}", level, move)
        if got is None or got == (level, move) or got[1] in ("",
                                                             "MOVE_NONE"):
            return
        self._lvl_apply(member, lambda e: fl.edit_entries(
            e, self._lvl_index(e, key), level=got[0], move=got[1]),
            f"{move} at {level} → {got[1]} at {got[0]}")

    def _lvl_apply(self, member: str, change, what: str) -> None:
        """Apply one level-up edit to *member*: read the current list, change
        only the targeted entry, and send it through the apply path."""
        if self._before_read is not None:
            self._before_read()
        fam = self._net.family_of(self._species) if self._net else None
        view = self._family_view(fam) if fam is not None else None
        if view is None or member not in view.members:
            return
        before = list((view.groups.get(member) or {})
                      .get("level_up_moves") or [])
        try:
            after = change(before)
        except (ValueError, IndexError) as exc:
            QMessageBox.warning(self, "Change level-up moves",
                                f"Nothing was changed: {exc}.")
            self.refresh()
            return
        sug = fb.Suggestion(member, fb.F_LEVEL_UP, before, after,
                            f"Edited on the Level-up Moves page: {what}.")
        self._apply_selected(view, [sug], "Change level-up moves",
                             quiet=True)

    def _move_tip(self, move: str) -> str:
        """The editor's details for *move* (type, category, power, accuracy,
        PP, effect, vanilla learning levels and rarity), cached until the
        next load."""
        if self._describe_move is None or not move:
            return ""
        if move not in self._move_tips:
            try:
                self._move_tips[move] = self._describe_move(move) or ""
            except Exception:
                _log.exception("move details failed")
                self._move_tips[move] = ""
        return self._move_tips[move]

    def _on_generate_levelup(self) -> None:
        """Open the family designer: the whole family side by side, built
        from its first stage (``core.family_designer``)."""
        from core import family_designer as fd
        from core.family_profiles import vanilla_profiles
        from ui.dialogs.family_learnset_designer import FamilyLearnsetDesigner
        if self._before_read is not None:
            self._before_read()
        self.refresh()
        fam = self._net.family_of(self._species) if self._net else None
        if fam is None or len(fam.members) < 2:
            return
        view = self._family_view(fam)
        info = self._move_info()
        design = fd.FamilyDesign(view, self._net, vanilla_profiles(),
                                 self._limits(), known_moves=info)
        stored = fd.stored_design(self._config, design.key())
        problems = design.load_dict(stored) if stored is not None else []
        if problems:
            QMessageBox.information(self, "Family designer",
                                    "\n".join(problems))
        dlg = FamilyLearnsetDesigner(
            self, design,
            names={m: self._net.display(m) for m in view.members},
            icon_for=lambda sp: getattr(self._entries.get(sp), "icon", None),
            move_label=lambda mv: self._move_label(mv, info),
            move_types={mv: str(v.get("type")) for mv, v in info.items()
                        if isinstance(v, dict) and v.get("type")},
            describe_move=self._move_tip, move_combo=self._move_combo,
            moves=sorted(m for m in info if m != "MOVE_NONE"),
            config=self._config,
            on_apply=lambda sugs: self._apply_design(fam, design, sugs),
            on_save=getattr(self.window(), "_on_save_all", None),
            start=self._species)
        dlg.exec()
        if dlg.keep_design:
            self._store_design(design)

    def plan_level_up(self) -> None:
        """Open the family planner from elsewhere (the Moves tab)."""
        self._pages.setCurrentWidget(self._lvl_page)
        if self._gen_btn.isEnabled() and self._lvl_page.isEnabled():
            self._on_generate_levelup()

    def _apply_design(self, fam, design, suggestions) -> bool:
        """The designer's Apply: hand its moves to the editor (the window
        stays open) and remember the design they came from."""
        if not self._apply_selected(design.view, suggestions,
                                    "Design level-up moves", quiet=True):
            return False
        # The next Apply compares with, and keeps, what the editor has now.
        view = self._family_view(fam)
        if view is not None:
            design.view.groups.update(view.groups)
        self._store_design(design)
        return True

    def _store_design(self, design) -> None:
        from core import family_designer as fd
        if fd.stored_design(self._config, design.key()) == design.to_dict():
            return
        if fd.store_design(self._config, design):
            self._edited()
        else:
            QMessageBox.warning(
                self, "Family designer",
                "The stored designs in the family settings file are in a "
                "form this version does not understand, so this design was "
                "not remembered (nothing else was changed).")

    # ── TM / tutor / egg page ──────────────────────────────────────────────
    def _build_matrix_page(self) -> None:
        page = QWidget()
        self._mx_page = page
        lay = QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        self._pages.addTab(page, "Compatibility")
        top = QHBoxLayout()
        self._kind = QComboBox()
        for k, label in _MATRIX_KINDS:
            self._kind.addItem(label, k)
        install_scroll_guard(self._kind)
        self._kind.currentIndexChanged.connect(lambda *_: self.refresh())
        top.addWidget(QLabel("Show:"))
        top.addWidget(self._kind)
        self._basis = QLabel()
        self._basis.setWordWrap(True)
        self._basis.setStyleSheet("color: #b0bec5;")
        top.addWidget(self._basis, 1)
        lay.addLayout(top)
        from ui.teachable_filter import TeachableFilterBar
        find = QHBoxLayout()
        self._mx_filter = TeachableFilterBar(
            "Search move or TM/HM…",
            compat=("A member can learn it", "No member can learn it"))
        self._mx_filter.changed.connect(self._mx_apply_filter)
        find.addWidget(self._mx_filter, 1)
        self._mx_sort = QComboBox()
        for label, key in (("In game order", ""), ("By name", "name"),
                           ("By type", "type"), ("By category", "category"),
                           ("Most members first", "members")):
            self._mx_sort.addItem(label, key)
        install_scroll_guard(self._mx_sort)
        self._mx_sort.currentIndexChanged.connect(lambda *_: self.refresh())
        find.addWidget(QLabel("Sort:"))
        find.addWidget(self._mx_sort)
        lay.addLayout(find)
        self._matrix = QTableWidget(0, 0)
        self._matrix.setToolTip(
            "Tick a box to let that Pokémon learn the move; untick to take it "
            "away. Amber cells are changes not applied yet — nothing changes "
            "until Review and apply…. A greyed column has no entry in the "
            "game's table for these moves (for example a Pokémon past the "
            "end of the tutor table), so it cannot be ticked. Hover a move "
            "for its details.")
        self._matrix.setIconSize(QSize(32, 32))
        self._matrix.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        _member_columns(self._matrix)
        from ui.delegates.centered_check_delegate import (
            CenteredCheckDelegate)
        self._matrix.setItemDelegate(CenteredCheckDelegate(self._matrix))
        self._matrix.itemChanged.connect(self._on_matrix_tick)
        lay.addWidget(self._matrix, 1)
        row1, shown_row = QHBoxLayout(), QHBoxLayout()
        for text, tip, fn in (
                ("Inherit from previous stage",
                 "Give the selected column's Pokémon every move its "
                 "previous stage has.", self._mx_inherit),
                ("Inherit down the family",
                 "Every member gets every move of the stages before it.",
                 self._mx_inherit_down),
                ("Tick row", "Every member gets the selected move.",
                 lambda: self._mx_fill(row=True, on=True)),
                ("Clear row", "No member keeps the selected move.",
                 lambda: self._mx_fill(row=True, on=False)),
                ("Tick column", "The selected Pokémon gets every move "
                 "shown.", lambda: self._mx_fill(row=False, on=True)),
                ("Clear column", "The selected Pokémon keeps none of the "
                 "moves shown.", lambda: self._mx_fill(row=False, on=False)),
                ("Tick all shown", "Every member gets every move shown: "
                 "search or filter first to choose them.",
                 lambda: self._mx_fill_shown(True)),
                ("Clear all shown", "No member keeps any of the moves shown: "
                 "search or filter first to choose them.",
                 lambda: self._mx_fill_shown(False)),
                ("Copy column to all", "Every member gets exactly the "
                 "selected Pokémon's moves, among the moves shown.",
                 self._mx_copy_column)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            (shown_row if "shown" in tip else row1).addWidget(b)
        for row in (row1, shown_row):
            row.addStretch(1)
            lay.addLayout(row)
        row2 = QHBoxLayout()
        self._egg_add = QComboBox()
        install_scroll_guard(self._egg_add)
        self._egg_add_btn = QPushButton("Add egg move row")
        self._egg_add_btn.clicked.connect(self._mx_add_egg_row)
        row2.addWidget(self._egg_add)
        row2.addWidget(self._egg_add_btn)
        row2.addStretch(1)
        undo = QPushButton("Undo table changes")
        undo.clicked.connect(self._mx_reset)
        review = QPushButton("Review and apply…")
        review.clicked.connect(self._mx_review)
        row2.addWidget(undo)
        row2.addWidget(review)
        lay.addLayout(row2)
        self._extra_rows: Dict[tuple, List[str]] = {}

    def _mx_state(self, fam, view, kind):
        key = (fam.key, kind)
        if key not in self._staged:
            self._staged[key] = fl.current_sets(view, kind)
        return self._staged[key]

    def _show_matrix(self, fam) -> None:
        from core.family_profiles import vanilla_profiles
        kind = self._kind.currentData()
        try:
            view = self._family_view(fam)
            limits = self._limits()
        except Exception:
            _log.exception("Family compatibility table failed")
            return
        self._view = view
        info = self._move_info()
        staged = self._mx_state(fam, view, kind)
        current = fl.current_sets(view, kind)
        rows = fl.matrix_rows(kind, limits, {**current, **staged})
        rows += [r for r in self._extra_rows.get((fam.key, kind), [])
                 if r not in rows]
        from ui.moves_tab_widget import move_facts
        facts = {mv: move_facts(info.get(mv) or {}) for mv in rows}
        self._mx_facts = facts
        self._mx_filter.set_choices(
            sorted({(f[1], f[0]) for f in facts.values() if f[0]}),
            sorted({f[2] for f in facts.values() if f[2]}))
        order = self._mx_sort.currentData()
        if order == "members":
            rows.sort(key=lambda mv: -sum(mv in s for s in staged.values()))
        elif order:
            rows.sort(key=lambda mv: (
                {"type": facts[mv][1], "category": facts[mv][2]}.get(order, ""),
                self._move_label(mv, info).casefold()))
        self._basis.setText(fl.describe_vanilla(vanilla_profiles(), kind))
        egg = kind == fl.KIND_EGG
        self._egg_add.setVisible(egg)
        self._egg_add_btn.setVisible(egg)
        if egg and self._egg_add.count() == 0:
            for mv in sorted(m for m in info if m != "MOVE_NONE"):
                self._egg_add.addItem(self._move_label(mv, info), mv)
        t = self._matrix
        self._building = True
        try:
            t.clear()
            t.setColumnCount(len(view.members))
            t.setRowCount(len(rows))
            for c, m in enumerate(view.members):
                ok = fl.available(kind, m, limits)
                t.setHorizontalHeaderItem(c, self._member_header(
                    view, m, "" if ok else
                    "No entry in the game's table for these moves."))
            for r, mv in enumerate(rows):
                label = self._move_label(mv, info)
                if kind == fl.KIND_TMHM:
                    mach = fl.machine_of(mv, limits)
                    label = f"{mach} {label}" if mach else label
                head = QTableWidgetItem(label)
                tip = self._move_tip(mv)
                head.setToolTip(tip)
                t.setVerticalHeaderItem(r, head)
                for c, m in enumerate(view.members):
                    it = QTableWidgetItem()
                    it.setToolTip(f"{self._label(m)} — {label}"
                                  + (f"\n\n{tip}" if tip else ""))
                    it.setData(_MOVE_ROLE, (m, mv))
                    if fl.available(kind, m, limits):
                        it.setFlags(Qt.ItemFlag.ItemIsEnabled
                                    | Qt.ItemFlag.ItemIsSelectable
                                    | Qt.ItemFlag.ItemIsUserCheckable)
                    else:
                        it.setFlags(Qt.ItemFlag.NoItemFlags)
                    on = mv in staged.get(m, set())
                    it.setCheckState(Qt.CheckState.Checked if on
                                     else Qt.CheckState.Unchecked)
                    if on != (mv in current.get(m, set())):
                        it.setBackground(_STAGED_BG)
                        it.setToolTip("Changed here, not applied yet.\n"
                                      + it.toolTip())
                    elif not fl.available(kind, m, limits):
                        it.setToolTip(
                            f"{self._label(m)} has no entry in the game's "
                            f"table for these moves, so it cannot learn "
                            f"them this way.")
                    t.setItem(r, c, it)
        finally:
            self._building = False
        self._mx_apply_filter()

    def open_compatibility(self, kind: str) -> None:
        """Show this family's table for *kind* (from the Moves tab)."""
        self._kind.setCurrentIndex(max(0, self._kind.findData(kind)))
        self._pages.setCurrentWidget(self._mx_page)
        self.refresh()

    def _mx_apply_filter(self) -> None:
        """Show the rows the search and filters accept."""
        _fam, _kind, staged = self._mx_context()
        t = self._matrix
        for r in range(t.rowCount()):
            head, cell = t.verticalHeaderItem(r), t.item(r, 0)
            if head is None or cell is None:
                continue
            mv = cell.data(_MOVE_ROLE)[1]
            type_const, type_name, category = self._mx_facts.get(
                mv, ("", "", ""))
            t.setRowHidden(r, not self._mx_filter.accepts(
                (head.text(), type_name, category), type_const, category,
                any(mv in s for s in (staged or {}).values())))

    def _mx_shown(self) -> List[str]:
        """The moves of the rows shown."""
        t = self._matrix
        return [t.item(r, 0).data(_MOVE_ROLE)[1] for r in range(t.rowCount())
                if not t.isRowHidden(r) and t.item(r, 0) is not None]

    def _mx_fill_shown(self, on: bool) -> None:
        _fam, kind, staged = self._mx_context()
        if staged is None:
            return
        shown, limits = set(self._mx_shown()), self._limits()
        for m in self._view.members:
            if fl.available(kind, m, limits):
                have = staged.get(m, set())
                staged[m] = have | shown if on else have - shown
        self.refresh()

    def _mx_copy_column(self) -> None:
        _fam, kind, staged = self._mx_context()
        key = self._selected_cell()
        if staged is None or not key:
            return
        shown, limits = set(self._mx_shown()), self._limits()
        source = staged.get(key[0], set()) & shown
        for m in self._view.members:
            if fl.available(kind, m, limits):
                staged[m] = (staged.get(m, set()) - shown) | source
        self.refresh()

    def _mx_context(self):
        fam = self._net.family_of(self._species) if self._net else None
        if fam is None or self._view is None:
            return None, None, None
        kind = self._kind.currentData()
        return fam, kind, self._mx_state(fam, self._view, kind)

    def _on_matrix_tick(self, item: QTableWidgetItem) -> None:
        if self._building:
            return
        key = item.data(_MOVE_ROLE)
        fam, _kind, staged = self._mx_context()
        if not key or staged is None:
            return
        m, mv = key
        target = staged.setdefault(m, set())
        if item.checkState() == Qt.CheckState.Checked:
            target.add(mv)
        else:
            target.discard(mv)
        QTimer.singleShot(0, self.refresh)

    def _selected_cell(self):
        it = self._matrix.currentItem()
        return it.data(_MOVE_ROLE) if it is not None else None

    def _mx_inherit(self) -> None:
        fam, _kind, staged = self._mx_context()
        key = self._selected_cell()
        if staged is None or not key:
            return
        staged[key[0]] = fl.inherit(staged, self._view, key[0])
        self.refresh()

    def _mx_inherit_down(self) -> None:
        fam, kind, staged = self._mx_context()
        if staged is None:
            return
        self._staged[(fam.key, kind)] = fl.inherit_down(staged, self._view)
        self.refresh()

    def _mx_fill(self, row: bool, on: bool) -> None:
        fam, kind, staged = self._mx_context()
        key = self._selected_cell()
        if staged is None or not key:
            return
        m, mv = key
        limits = self._limits()
        if row:
            for member in self._view.members:
                if fl.available(kind, member, limits):
                    (staged.setdefault(member, set()).add if on
                     else staged.setdefault(member, set()).discard)(mv)
        else:
            shown, have = set(self._mx_shown()), staged.get(m, set())
            staged[m] = have | shown if on else have - shown
        self.refresh()

    def _mx_add_egg_row(self) -> None:
        fam, kind, _staged = self._mx_context()
        mv = self._egg_add.currentData()
        if fam is None or not mv:
            return
        rows = self._extra_rows.setdefault((fam.key, kind), [])
        if mv not in rows:
            rows.append(mv)
        self.refresh()

    def _mx_reset(self) -> None:
        fam, kind, _staged = self._mx_context()
        if fam is None:
            return
        self._staged.pop((fam.key, kind), None)
        self._extra_rows.pop((fam.key, kind), None)
        self.refresh()

    def _mx_review(self) -> None:
        from ui.dialogs.family_suggestion_table import SuggestionDialog
        if self._before_read is not None:
            self._before_read()
        fam, kind, staged = self._mx_context()
        if staged is None:
            return
        view = self._family_view(fam)
        sug, skipped = fl.matrix_suggestions(
            view, kind, staged, self._limits(),
            "the changes made in the table", self._config)
        label = dict(_MATRIX_KINDS)[kind]
        dlg = SuggestionDialog(
            self, f"Review {label} changes",
            "These are the changes made in the table. Untick any you do not "
            "want. Applying makes ordinary unsaved edits (Save keeps them, "
            "F5 discards them).", self._entries)
        dlg.set_results(sug, skipped)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected():
            if self._apply_selected(view, dlg.selected(),
                                    f"Apply {label} changes"):
                self._staged.pop((fam.key, kind), None)
                self.refresh()

    # ── edits ──────────────────────────────────────────────────────────────
    # ── analysis page ──────────────────────────────────────────────────────
    def _build_analysis_page(self) -> None:
        from ui.dialogs.family_findings import FindingsView
        page = QWidget()
        self._analysis_page = page
        lay = QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        self._pages.addTab(page, "Analysis")
        self._findings = FindingsView()
        self._findings.setToolTip(
            "Advice measured against vanilla FireRed, using the rules read "
            "from this project's own code. Data marked as an intentional "
            "difference is not reported.")
        self._findings.set_can_mark_intentional(True)
        self._findings.set_move_describer(self._move_tip)
        self._findings.open_requested.connect(self._open_finding)
        self._findings.intentional_requested.connect(
            lambda sp, fld: self._set_intentional(sp, fld, True))
        lay.addWidget(self._findings, 1)
        row = QHBoxLayout()
        self._rules_lbl = QLabel()
        self._rules_lbl.setWordWrap(True)
        self._rules_lbl.setStyleSheet("color: #b0bec5;")
        row.addWidget(self._rules_lbl, 1)
        self._report_btn = QPushButton("Balance Report…")
        self._report_btn.setToolTip(
            "Run the analysis over the whole Pokédex, with dex-wide numbers "
            "beside vanilla's, and export it as JSON or Markdown.")
        self._report_btn.clicked.connect(self._on_balance_report)
        row.addWidget(self._report_btn)
        lay.addLayout(row)

    def _engine_rules(self):
        from core import egg_species as es
        from core import family_analysis as fa
        if self._rules is None:
            self._rules = fa.read_engine_rules(
                self._root, self._ensure_facts(), self._move_info())
        if self._rules.egg_table is not None:
            # The Egg Species dropdown's unsaved choices count too.
            live = es.attached(self._manager_provider(), self._root)
            if live.editable:
                self._rules.egg_table = live.mapping()
        return self._rules

    def _analyzer(self):
        from core import family_analysis as fa
        from core import species_json as sj
        manager = self._manager_provider()
        facts = self._ensure_facts()
        cache = fa.GroupCache(lambda sps: sj.current_groups(
            manager, self._root, sps, facts=facts))
        return fa.Analyzer(self._net, cache, self._move_info(),
                           self._engine_rules(), self._config,
                           self._limits())

    def _show_analysis(self, fam) -> None:
        from core import family_analysis as fa
        try:
            an = self._analyzer()
            found = an.analyse_family(fam)
        except Exception:
            _log.exception("Family analysis failed")
            self._findings.set_findings([])
            self._rules_lbl.setText("The analysis could not be run; see the "
                                    "log for details.")
            return
        names = {m: self._label(m) for m in {f.species for f in found}}
        icons = {m: e.icon for m, e in self._entries.items()
                 if m in names}
        self._findings.set_findings(found, names, icons)
        checked, unchecked = an.ability_coverage(fam.members)
        cover = (f"Ability synergy: {len(checked)} of this family's "
                 f"abilities checked"
                 + (f"; not checkable ({len(unchecked)}): "
                    + ", ".join(fa.short_name(a) for a in unchecked)
                    if unchecked else "") + ".")
        self._rules_lbl.setText(cover)
        self._rules_lbl.setToolTip(
            "An ability is checked when its mechanic was recognised in this "
            "project's battle code (for example a type boost, a move-flag "
            "boost or a weather condition). A not-checkable ability gets no "
            "synergy advice either way: no finding about it does NOT mean "
            "it works well with the moves.\n\n" + "\n".join(an.rules.notes))

    #: Which family page edits a finding's field.
    def _page_for_field(self, field: str):
        if field == fb.F_LEVEL_UP:
            return self._lvl_page
        if field in (fb.F_TMHM, fb.F_TUTOR, fb.F_EGG):
            return self._mx_page
        if field == fb.F_BREEDING and self._leading:
            return self._leading[0]          # the evolution rows decide eggs
        return self._cmp_page

    def _open_finding(self, species: str, field: str) -> None:
        """Show the data a finding is about: the page that edits its field,
        with the finding's Pokémon selected."""
        page = self._page_for_field(field)
        if page is not None and self._pages.indexOf(page) >= 0:
            self._pages.setCurrentWidget(page)
        if self._open_species is not None and species != self._species:
            self._open_species(species)

    def _on_balance_report(self) -> None:
        from PyQt6.QtWidgets import QApplication
        from core import family_analysis as fa
        from ui.dialogs.family_findings import BalanceReportDialog
        if self._before_read is not None:
            self._before_read()
        self.refresh()
        if self._net is None:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            an = self._analyzer()
            an.groups.preload(self._net.species)
            found = an.analyse_all()
            summary = fa.dex_summary(an, found)
        except Exception as exc:
            _log.exception("Balance Report failed")
            QMessageBox.critical(self, "Balance Report",
                                 f"The report could not be made:\n\n{exc}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        names = {s: self._label(s) for s in self._net.species}
        icons = {s: e.icon for s, e in self._entries.items()}
        if self._report is not None:
            self._report.close()
        self._report = BalanceReportDialog(
            self, an, found, summary, names, icons, self._root,
            self._open_finding)
        self._report.show()

    def mark_settings_edited(self) -> None:
        """Another part of the editor changed the family settings (the egg
        warning's "Keep as they are" on the Pokémon page)."""
        self._edited()

    def _edited(self) -> None:
        self._dirty = True
        self._show_dirty(True)
        self.modified.emit()

    # ── Egg Species warning (only when the project has an Egg Species table)
    def _egg_model(self):
        """The editor's live Egg Species table, or None when this project's
        engine does not read one (vanilla breeding: no warnings)."""
        from core import egg_species as es
        manager = self._manager_provider()
        if manager is None or not self._root:
            return None
        model = es.attached(manager, self._root)
        return model if model.editable else None

    def _guarded_edit(self, change_text: str, edit: Callable[[], None]
                      ) -> bool:
        """Make a family-settings *edit*. When it leaves some Pokémon's Egg
        Species setting out of step with its family, ask the user (update
        the settings, keep them, or cancel). Returns False when cancelled:
        the edit is undone and nothing else changed."""
        import copy
        from core import egg_species as es
        before_doc = copy.deepcopy(self._config.doc)
        edit()
        model = self._egg_model() if self._net is not None else None
        if model is None:
            return True
        try:
            from ui.dialogs.egg_species_review_dialog import CANCEL, UPDATE
            from ui.dialogs.egg_species_review_dialog import review
            mapping, kept = model.mapping(), self._config.egg_kept()
            before = es.egg_issues(self._net, mapping, kept)
            after_net = es.network_with(self._net, config=self._config)
            after = es.egg_issues(after_net, mapping, kept)
            names = {s: self._label(s) for s in self._net.species}
            choice = review(self, before, after, change_text, model,
                            self._config, names, self._egg_icon,
                            self._net.species)
        except Exception:
            _log.exception("Egg Species check failed")
            return True
        if choice == CANCEL:
            self._config.doc = before_doc
            return False
        if choice == UPDATE:
            self._rules = None
            self.eggSpeciesChanged.emit()
        return True

    def _egg_icon(self, species: str):
        e = self._entries.get(species)
        return getattr(e, "icon", None)

    def _on_stage_changed(self, species: str, value: int) -> None:
        if self._building:
            return
        name = self._label(species)
        if not self._guarded_edit(
                f"You changed {name}'s stage to "
                + ("Auto (worked out from its evolutions)." if value == _AUTO
                   else f"{value}.") + " That can change which Pokémon its "
                "family starts with.",
                lambda: self._config.set_stage(
                    species, None if value == _AUTO else value)):
            QTimer.singleShot(0, self.refresh)
            return
        self._edited()
        # Redraw after this signal returns: the redraw replaces the spin box
        # that is sending it.
        QTimer.singleShot(0, self.refresh)

    def _on_link_toggled(self, item: QTableWidgetItem) -> None:
        if self._building or item.column() != 4:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key or not (item.flags() & Qt.ItemFlag.ItemIsUserCheckable):
            return
        excluded = item.checkState() != Qt.CheckState.Checked
        a, b = self._label(key[0]), self._label(key[1])
        text = (f"You stopped counting the link {a} → {b} as part of a "
                "family, so the two may now be in separate families."
                if excluded else
                f"You started counting the link {a} → {b} as part of a "
                "family, so the two may now be in the same family.")
        if not self._guarded_edit(text, lambda: self._config.set_link_excluded(
                key[0], key[1], excluded)):
            QTimer.singleShot(0, self.refresh)
            return
        self._edited()
        QTimer.singleShot(0, self.refresh)

    def _on_make_group(self) -> None:
        fam = self._net.family_of(self._species) if self._net else None
        current = fam.members if fam else [self._species]
        dlg = GroupDialog(self, list(self._entries.values()), current,
                          fam.name if fam and fam.manual else "")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        members = dlg.members()
        name = dlg.name.text().strip()

        def edit():
            if fam is not None and fam.manual:
                self._config.remove_group_of(fam.members[0])
            self._config.add_group(name, members)
        if not self._guarded_edit(
                f"You made the balancing group \"{name}\" with "
                f"{len(members)} Pokémon. Pokémon in it now count as one "
                "family; others may have left their old family.", edit):
            return
        self._edited()
        self.refresh()

    def _on_remove_group(self) -> None:
        fam = self._net.family_of(self._species) if self._net else None
        if fam is None or not fam.manual:
            return
        if not self._guarded_edit(
                f"You removed the balancing group \"{fam.name}\". Its "
                "Pokémon go back to the families their evolutions make.",
                lambda: self._config.remove_group_of(fam.members[0])):
            return
        self._edited()
        self.refresh()
