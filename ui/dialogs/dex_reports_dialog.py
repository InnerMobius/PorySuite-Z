"""Dex Overview and Reports: the whole roster at a glance, what changed
between two species data exports, and which trainers a learnset edit alters.

Draws what ``core/dex_overview.py``, ``core/species_compare.py`` and
``core/trainer_impact.py`` worked out. Nothing here changes the project.
"""
from __future__ import annotations

import os
from typing import Callable, List, Mapping, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from core import dex_overview as dx
from core import species_compare as sc
from core import trainer_impact as ti
from core.species_json import ImportFileError, load_document
from ui import project_file_dialogs
from ui.custom_widgets.scroll_guard import install_scroll_guard
from ui.teachable_filter import SortItem, apply_sort, make_sortable

_ROW = int(Qt.ItemDataRole.UserRole)
_FILE = "file"
_OPEN = "open"
_SAVED = "saved"


def _combo() -> QComboBox:
    c = QComboBox()
    install_scroll_guard(c)
    c.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(14)
    return c


def _button(text: str, fn: Callable) -> QPushButton:
    b = QPushButton(text)
    b.setAutoDefault(False)
    b.clicked.connect(lambda *_: fn())
    return b


def _search(placeholder: str) -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setClearButtonEnabled(True)
    return e


def _label(text: str) -> QLabel:
    w = QLabel(text)
    w.setWordWrap(True)
    return w


def _table(titles) -> QTableWidget:
    t = QTableWidget(0, len(titles))
    t.setHorizontalHeaderLabels(list(titles))
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.verticalHeader().setVisible(False)
    t.horizontalHeader().setToolTip(
        "Click a title to sort by it; click again to reverse.")
    t.horizontalHeader().setSectionResizeMode(
        QHeaderView.ResizeMode.Interactive)
    t.horizontalHeader().setStretchLastSection(True)
    make_sortable(t)
    return t


def _fill(table: QTableWidget, rows: List[list]) -> None:
    """Draw *rows* of plain values; numbers sort as numbers, and an empty
    cell sorts before every number."""
    table.setUpdatesEnabled(False)
    table.blockSignals(True)
    table.setRowCount(0)
    table.setRowCount(len(rows))
    numeric = {c for row in rows for c, v in enumerate(row)
               if isinstance(v, int)}
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            if c in numeric:
                cell = SortItem(str(v), v if isinstance(v, int) else -1)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            else:
                cell = SortItem(str(v))
                cell.setToolTip(cell.text())
            cell.setData(_ROW, r)
            table.setItem(r, c, cell)
    apply_sort(table)
    table.blockSignals(False)
    table.setUpdatesEnabled(True)
    table.resizeColumnsToContents()
    for c in range(table.columnCount() - 1):
        if table.columnWidth(c) > 200:
            table.setColumnWidth(c, 200)


def _row_of(table: QTableWidget, r: int) -> Optional[int]:
    cell = table.item(r, 0)
    return None if cell is None else cell.data(_ROW)


def _shown(table: QTableWidget) -> List[int]:
    """Numbers of the rows shown, in the order shown."""
    return [_row_of(table, r) for r in range(table.rowCount())
            if not table.isRowHidden(r)]


def _choices(combo: QComboBox, first: str, values) -> None:
    """Offer *values* after *first*, keeping what is chosen."""
    had = combo.currentText()
    combo.blockSignals(True)
    combo.clear()
    combo.addItem(first)
    combo.addItems(sorted(values, key=str.casefold))
    combo.setCurrentIndex(max(0, combo.findText(had)))
    combo.blockSignals(False)


def _chosen(combo: QComboBox) -> str:
    return combo.currentText() if combo.currentIndex() > 0 else ""


class _Source(QWidget):
    """One side of a comparison: the open project or an exported file."""

    def __init__(self, title: str, options, changed: Callable):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(title))
        self.combo = _combo()
        self.combo.setMinimumContentsLength(26)
        for text, key in options:
            self.combo.addItem(text, key)
        row.addWidget(self.combo, 1)
        self.path = ""
        self.doc: Optional[dict] = None
        self._changed = changed
        self._last = self.combo.currentIndex()
        # "activated": the user picked it, also when it is the same one again.
        self.combo.activated.connect(self._picked)

    @property
    def key(self) -> str:
        return self.combo.currentData()

    @property
    def title(self) -> str:
        return (os.path.basename(self.path) if self.key == _FILE
                else self.combo.currentText())

    def _picked(self, index: int) -> None:
        if self.key == _FILE and not self._choose():
            self.combo.setCurrentIndex(self._last)
            return
        self._last = self.combo.currentIndex()
        self._changed()

    def _choose(self) -> bool:
        path = project_file_dialogs.get_open_file_name(
            self, "Choose a Species Data Export", "species_json",
            "Species data (*.json)")
        return bool(path) and self.load_file(path)

    def load_file(self, path: str) -> bool:
        """Use the export at *path*; False (with a message) if it is none."""
        try:
            doc = load_document(path)
            problem = sc.check_documents(doc)
        except ImportFileError as exc:
            problem = str(exc)
        if problem:
            QMessageBox.warning(self, "Species Data Export",
                                f"{path}\n\n{problem}")
            return False
        self.path, self.doc = path, doc
        i = self.combo.findData(_FILE)
        self.combo.setItemText(i, f"File: {os.path.basename(path)}")
        self.combo.setItemData(i, path, Qt.ItemDataRole.ToolTipRole)
        self.combo.setCurrentIndex(i)
        self._last = i
        return True


class _OverviewPage(QWidget):
    def __init__(self, dialog: "DexReportsDialog"):
        super().__init__()
        self._dlg = dialog
        self._rows: List[dx.DexRow] = []
        lay = QVBoxLayout(self)
        lay.addWidget(_label(
            "Every species and form with its stats, types, abilities and how "
            "many moves it can learn. “To check” names what is missing, or "
            "the same as in an unrelated species; neither is necessarily a "
            "mistake. Double-click a species to open it."))
        row = QHBoxLayout()
        self.search = _search("Search name, number, type, ability…")
        row.addWidget(self.search, 1)
        self.type, self.ability, self.show_only = _combo(), _combo(), _combo()
        for combo in (self.type, self.ability, self.show_only):
            row.addWidget(combo)
        lay.addLayout(row)
        self.table = _table([c[0] for c in dx.COLUMNS])
        for i, (_t, _f, tip) in enumerate(dx.COLUMNS):
            if tip:
                self.table.horizontalHeaderItem(i).setToolTip(tip)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.count = QLabel()
        row.addWidget(self.count, 1)
        row.addWidget(_button("Refresh", dialog.reload))
        row.addWidget(_button("Export CSV…", lambda: self._export("csv")))
        row.addWidget(_button("Export JSON…", lambda: self._export("json")))
        lay.addLayout(row)
        self.search.textChanged.connect(lambda *_: self.filter())
        for combo in (self.type, self.ability, self.show_only):
            combo.currentIndexChanged.connect(lambda *_: self.filter())
        self.table.cellDoubleClicked.connect(self._open)

    def show_document(self, doc: Mapping) -> None:
        self._rows = dx.build_rows(doc)
        _choices(self.type, "All types", {t for r in self._rows
                                          for t in r.types})
        _choices(self.ability, "All abilities", {
            a for r in self._rows for a in (*r.abilities, *(r.innates or []))})
        self._fill_marks()
        _fill(self.table, [[c[1](r) for c in dx.COLUMNS] for r in self._rows])
        innates = [c[0] for c in dx.COLUMNS].index("Innates")
        self.table.setColumnHidden(
            innates, all(r.innates is None for r in self._rows))
        self.filter()

    def _fill_marks(self) -> None:
        """Only what this project has, each with its count."""
        counts = dx.summary(self._rows)
        had = self.show_only.currentData()
        self.show_only.blockSignals(True)
        self.show_only.clear()
        self.show_only.addItem("All species", "")
        unfinished = sum(r.placeholder for r in self._rows)
        if unfinished:
            self.show_only.addItem(f"Looks unfinished ({unfinished})",
                                   "placeholder")
        for key, label in dx.MARK_LABELS.items():
            if counts[key]:
                self.show_only.addItem(f"{label} ({counts[key]})", key)
        self.show_only.setCurrentIndex(max(0, self.show_only.findData(had)))
        self.show_only.blockSignals(False)

    def filter(self) -> None:
        q = self.search.text().strip().casefold()
        kind, ability = _chosen(self.type), _chosen(self.ability)
        want = self.show_only.currentData() or ""
        n = 0
        for r in range(self.table.rowCount()):
            row = self._rows[_row_of(self.table, r)]
            ok = ((not kind or kind in row.types)
                  and (not ability or ability in row.abilities
                       or ability in (row.innates or []))
                  and (not want or want in row.marks
                       or (want == "placeholder" and row.placeholder)))
            if ok and q:
                ok = q in " ".join(map(str, (
                    row.number, row.name, row.species, *row.types,
                    *row.abilities, *(row.innates or [])))).casefold()
            self.table.setRowHidden(r, not ok)
            n += ok
        self.count.setText(f"{n} of {len(self._rows)} species shown")

    def shown(self) -> List[dx.DexRow]:
        return [self._rows[i] for i in _shown(self.table)]

    def _open(self, r: int, _c: int) -> None:
        row = self._rows[_row_of(self.table, r)]
        self._dlg.open_species(row.form_of or row.species)

    def _export(self, kind: str) -> None:
        rows = self.shown()
        self._dlg.write(f"dex_overview.{kind}", dx.to_csv(rows)
                        if kind == "csv" else dx.to_json(rows),
                        f"{len(rows)} species")


class _ChangesPage(QWidget):
    def __init__(self, dialog: "DexReportsDialog"):
        super().__init__()
        self._dlg = dialog
        self.result: Optional[sc.Comparison] = None
        lay = QVBoxLayout(self)
        lay.addWidget(_label(
            "What changed between two species data exports (Tools → Export "
            "Species Data), or between an export and the open project, "
            "unsaved edits included."))
        row = QHBoxLayout()
        self.before = _Source("Before:", [
            ("Choose an exported file…", _FILE)], self.compare)
        self.after = _Source("After:", [
            ("The open project, as it is now", _OPEN),
            ("Choose an exported file…", _FILE)], self.compare)
        row.addWidget(self.before, 1)
        row.addWidget(self.after, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.search = _search("Search species or change…")
        row.addWidget(self.search, 1)
        self.group = _combo()
        row.addWidget(self.group)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Species or list", "Before", "After"])
        self.tree.setToolTip("Double-click a species to open it.")
        self.tree.setAlternatingRowColors(True)
        lay.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.count = QLabel("Choose the older export to compare with.")
        row.addWidget(self.count, 1)
        self.buttons = [
            _button("Export CSV…", lambda: self._export("csv")),
            _button("Export Report…", lambda: self._export("md")),
            _button("Export JSON…", lambda: self._export("json"))]
        for b in self.buttons:
            b.setEnabled(False)
            row.addWidget(b)
        lay.addLayout(row)
        self.search.textChanged.connect(lambda *_: self.filter())
        self.group.currentIndexChanged.connect(lambda *_: self.filter())
        self.tree.itemDoubleClicked.connect(self._open)
        _choices(self.group, "All changes", ())

    def compare(self) -> None:
        if self.before.doc is None:
            return
        after = (self._dlg.document if self.after.key == _OPEN
                 else self.after.doc)
        self.result = sc.compare(self.before.doc, after)
        for b in self.buttons:
            b.setEnabled(True)
        _choices(self.group, "All changes", {
            g for c in (*self.result.species, *self.result.tables)
            for g in c.groups()})
        self._draw()

    def _draw(self) -> None:
        self.tree.setUpdatesEnabled(False)
        self.tree.clear()
        for changes, is_species in ((self.result.species, True),
                                    (self.result.tables, False)):
            for c in changes:
                note = "" if c.kind == sc.CHANGED else f" ({c.kind})"
                top = QTreeWidgetItem([
                    c.name + note,
                    f"{c.was} → {c.species}" if c.was else "",
                    ", ".join(c.groups()) if is_species else ""])
                top.setData(0, _ROW, c.species if is_species
                            and c.kind != sc.REMOVED else None)
                for d in c.differences:
                    child = QTreeWidgetItem([
                        " · ".join(x for x in (d.label, d.what) if x),
                        d.before, d.after])
                    child.setData(0, _ROW, top.data(0, _ROW))
                    child.setData(1, _ROW, d.label)
                    for col in (1, 2):
                        child.setToolTip(col, child.text(col))
                    top.addChild(child)
                self.tree.addTopLevelItem(top)
                if not is_species:
                    top.setToolTip(0, "Changed in the project's own list, "
                                      "not in one species.")
        self.tree.setUpdatesEnabled(True)
        self.tree.setColumnWidth(0, 340)
        self.tree.setColumnWidth(1, 330)
        self.filter()

    def filter(self) -> None:
        if self.result is None:
            return
        q = self.search.text().strip().casefold()
        want = _chosen(self.group)
        shown = 0
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            own = q in top.text(0).casefold()
            hits = 0
            for k in range(top.childCount()):
                child = top.child(k)
                ok = ((not want or child.data(1, _ROW) == want)
                      and (not q or own or any(
                          q in child.text(c).casefold() for c in range(3))))
                child.setHidden(not ok)
                hits += ok
            visible = bool(hits) or (not want and own)
            top.setHidden(not visible)
            top.setExpanded(bool(q or want) and visible)
            shown += visible
        n = self.result.counts()
        self.count.setText(
            f"{n[sc.CHANGED]} species changed, {n[sc.ADDED]} added, "
            f"{n[sc.REMOVED]} removed, {n[sc.RENAMED]} with a new constant; "
            f"{len(self.result.tables)} changes to moves, abilities and other "
            f"lists. {shown} shown.")

    def _open(self, item, _col) -> None:
        if item.data(0, _ROW):
            self._dlg.open_species(item.data(0, _ROW))

    def _export(self, kind: str) -> None:
        r = self.result
        text = (sc.to_csv(r) if kind == "csv" else sc.to_json(r)
                if kind == "json" else sc.to_markdown(
                    r, self.before.title, self.after.title))
        self._dlg.write(f"species_changes.{kind}", text,
                        f"All {len(r.species) + len(r.tables)} changes")


class _TrainersPage(QWidget):
    TITLES = ("Trainer", "Slot", "Species", "Level", "Moves before",
              "Moves after", "Lost", "Gained", "Note")

    def __init__(self, dialog: "DexReportsDialog"):
        super().__init__()
        self._dlg = dialog
        self.report = ti.Report()
        lay = QVBoxLayout(self)
        lay.addWidget(_label(
            "A trainer party without its own move list gets each monster's "
            "last level-up moves, so a learnset edit can change trainers. "
            "This lists those movesets before and after. Parties with their "
            "own moves are never affected."))
        row = QHBoxLayout()
        self.before = _Source("Before:", [
            ("The project as last loaded or saved", _SAVED),
            ("Choose an exported file…", _FILE)], self.compare)
        self.after = _Source("After:", [
            ("The open project, as it is now", _OPEN),
            ("Choose an exported file…", _FILE)], self.compare)
        row.addWidget(self.before, 1)
        row.addWidget(self.after, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.search = _search("Search trainer, species or move…")
        row.addWidget(self.search, 1)
        self.show_only = _combo()
        for text, key in (("Changed movesets", "changed"),
                          ("Changed, more than the order", "moves"),
                          ("All automatic movesets", "all"),
                          ("Could not be worked out", "problem")):
            self.show_only.addItem(text, key)
        row.addWidget(self.show_only)
        lay.addLayout(row)
        self.table = _table(self.TITLES)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.count = QLabel()
        self.count.setWordWrap(True)
        row.addWidget(self.count, 1)
        row.addWidget(_button("Export CSV…", lambda: self._export("csv")))
        row.addWidget(_button("Export JSON…", lambda: self._export("json")))
        lay.addLayout(row)
        self.search.textChanged.connect(lambda *_: self.filter())
        self.show_only.currentIndexChanged.connect(lambda *_: self.filter())

    def _learnsets(self, source: _Source) -> ti.Learnsets:
        if source.key == _SAVED:
            return self._dlg.saved_learnsets
        doc = self._dlg.document if source.key == _OPEN else source.doc
        return ti.learnsets_from_document(doc)

    def compare(self) -> None:
        d = self._dlg
        self.report = ti.analyse(
            self._learnsets(self.before), self._learnsets(self.after),
            d.trainers, d.parties, d.trainer_name, d.slots)

        def moves(values):
            return ", ".join(map(d.move_name, values or []))
        _fill(self.table, [[
            f"{m.trainer_name} ({m.trainer})", m.slot,
            d.species_name(m.species), "" if m.level is None else m.level,
            moves(m.before), moves(m.after), moves(m.lost), moves(m.gained),
            m.problem or ("New order only" if m.same_moves else "")]
            for m in self.report.members])
        self.filter()

    def filter(self) -> None:
        q = self.search.text().strip().casefold()
        want = self.show_only.currentData()
        n = 0
        for r in range(self.table.rowCount()):
            m = self.report.members[_row_of(self.table, r)]
            ok = {"changed": m.changed, "problem": bool(m.problem),
                  "moves": m.changed and not m.same_moves}.get(want, True)
            if ok and q:
                ok = any(q in self.table.item(r, c).text().casefold()
                         for c in range(self.table.columnCount()))
            self.table.setRowHidden(r, not ok)
            n += ok
        rep = self.report
        text = (f"{len(rep.changed)} movesets of "
                f"{len(rep.changed_trainers)} trainers change, out of "
                f"{rep.automatic} trainers with automatic movesets. "
                f"{n} shown.")
        if rep.problems:
            text += f" {len(rep.problems)} could not be worked out."
        if rep.missing_parties:
            text += (f" The parties of {len(rep.missing_parties)} trainers "
                     "could not be read.")
        self.count.setText(text)

    def _export(self, kind: str) -> None:
        members = [self.report.members[i] for i in _shown(self.table)]
        self._dlg.write(
            f"trainer_movesets.{kind}",
            ti.to_csv(members, self._dlg.species_name, self._dlg.move_name)
            if kind == "csv" else ti.to_json(self.report, members),
            f"{len(members)} movesets")


class DexReportsDialog(QDialog):
    """*load* returns what the pages draw: ``document`` (a species data
    export of the open project), ``saved_learnsets``, ``trainers``,
    ``parties``, ``trainer_name`` and ``slots``."""

    def __init__(self, parent, load: Callable[[], Mapping],
                 open_species: Callable[[str], None]):
        super().__init__(parent)
        self.setWindowTitle("Dex Overview and Reports")
        self.resize(1240, 740)
        self._load, self.open_species = load, open_species
        lay = QVBoxLayout(self)
        self.pages = QTabWidget()
        self.overview = _OverviewPage(self)
        self.changes = _ChangesPage(self)
        self.trainer_page = _TrainersPage(self)
        self.pages.addTab(self.overview, "Overview")
        self.pages.addTab(self.changes, "Compare Exports")
        self.pages.addTab(self.trainer_page, "Trainer Movesets")
        lay.addWidget(self.pages, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_button("Close", self.close))
        lay.addLayout(row)
        self.reload()

    def reload(self) -> None:
        """Read the open project again, unsaved edits included."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            data = self._load()
            self.document = data["document"]
            self.saved_learnsets = data["saved_learnsets"]
            self.trainers, self.parties = data["trainers"], data["parties"]
            self.trainer_name = data["trainer_name"]
            self.slots = data["slots"]
            self.overview.show_document(self.document)
            self.changes.compare()
            self.trainer_page.compare()
        finally:
            QApplication.restoreOverrideCursor()

    def species_name(self, const: str) -> str:
        rec = self.document["species"].get(const) or {}
        return (rec.get("identity") or {}).get("name") \
            or dx.nice_name(const, "SPECIES_")

    def move_name(self, const: str) -> str:
        return dx.display_name(self.document["reference"]["moves"], const,
                               "MOVE_")

    def write(self, name: str, text: str, what: str) -> None:
        """Write a report to a file the user picks."""
        kind = name.rsplit(".", 1)[1]
        path = project_file_dialogs.get_save_file_name(
            self, "Export Report", "dex_reports", name,
            f"{kind.upper()} (*.{kind})")
        if not path:
            return
        try:
            # A byte order mark, so Excel reads accents in a CSV correctly.
            with open(path, "w", newline="", encoding="utf-8-sig"
                      if kind == "csv" else "utf-8") as f:
                f.write(text)
        except OSError as exc:
            QMessageBox.warning(self, "Export Report",
                                f"The file could not be written:\n\n{exc}")
            return
        QMessageBox.information(self, "Export Report",
                                f"{what} written to\n{path}")
