"""Move distribution: how every move of the project reaches its monsters.

Draws what ``core/move_distribution.py`` counted; nothing here changes the
project. It reads the editor's current data, unsaved edits included.
"""
from __future__ import annotations

import logging
from typing import Callable, List

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter,
    QTableWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from core import move_distribution as md
from ui.custom_widgets.scroll_guard import install_scroll_guard
from ui.teachable_filter import SortItem, apply_sort, make_sortable

_log = logging.getLogger(__name__)
_ROW = int(Qt.ItemDataRole.UserRole)

#: (label, test on a row)
FILTERS = (
    ("All moves", lambda r: True),
    ("No species learns it", lambda r: md.NO_SPECIES in r.status),
    ("No machine or tutor teaches it", lambda r: md.NO_TEACHER in r.status),
    ("Unused: no species, no machine, no tutor",
     lambda r: {md.NO_SPECIES, md.NO_TEACHER} <= r.status),
    ("Has a TM/HM", lambda r: bool(r.machines)),
    ("TM/HM nobody can use",
     lambda r: bool(r.machines) and not r.machine_species),
    ("TM/HM not found in the game", lambda r: md.MACHINE_NOWHERE in r.status),
    ("Tutor move", lambda r: r.is_tutor_move),
    ("Tutor move nobody can use",
     lambda r: r.is_tutor_move and not r.tutor_species),
    ("Tutor move with no tutor found",
     lambda r: md.TUTOR_NOWHERE in r.status),
    ("Learned by level-up only", lambda r: bool(r.level_up) and not (
        r.machine_species or r.tutor_species or r.egg_species)),
)


class MoveDistributionDialog(QDialog):
    def __init__(self, parent, load: Callable[[], List[md.MoveRow]],
                 species_name: Callable[[str], str],
                 open_species: Callable[[str], None]):
        super().__init__(parent)
        self.setWindowTitle("Move Distribution")
        self.resize(1180, 720)
        self._load, self._name, self._open = load, species_name, open_species
        self._rows: List[md.MoveRow] = []
        lay = QVBoxLayout(self)
        intro = QLabel(
            "How every move reaches this project's monsters. A move that no "
            "species learns, or that nothing teaches, is not necessarily a "
            "mistake. Each species is counted once in “All species”.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search move, ID, TM number or species…")
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        self.type, self.category, self.show_only = (
            QComboBox(), QComboBox(), QComboBox())
        for i, (label, _f) in enumerate(FILTERS):
            self.show_only.addItem(label, i)
        for combo in (self.type, self.category, self.show_only):
            install_scroll_guard(combo)
            row.addWidget(combo)
        lay.addLayout(row)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.table = QTableWidget(0, len(md.COLUMNS))
        self.table.setHorizontalHeaderLabels([t for t, _f in md.COLUMNS])
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setToolTip(
            "Click a title to sort by it; click again to reverse.")
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        make_sortable(self.table)
        split.addWidget(self.table)
        self.who = QTreeWidget()
        self.who.setHeaderLabels(["Who learns it", ""])
        self.who.setToolTip("Double-click a species to open it.")
        split.addWidget(self.who)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([860, 300])
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        self.count = QLabel()
        row.addWidget(self.count, 1)
        for text, fn in (("Refresh", self.reload),
                         ("Export CSV…", lambda: self._export("csv")),
                         ("Export JSON…", lambda: self._export("json")),
                         ("Close", self.close)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            row.addWidget(b)
        lay.addLayout(row)
        self.search.textChanged.connect(lambda *_: self._filter())
        for combo in (self.type, self.category, self.show_only):
            combo.currentIndexChanged.connect(lambda *_: self._filter())
        self.table.currentCellChanged.connect(lambda *_: self._show_who())
        self.who.itemDoubleClicked.connect(self._open_item)
        self.reload()

    def reload(self) -> None:
        """Count again from what the editor holds now."""
        self._rows = self._load()
        for combo, first, values in (
                (self.type, "All types", {r.type for r in self._rows}),
                (self.category, "All categories",
                 {r.category for r in self._rows})):
            had = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(first)
            combo.addItems(sorted(v for v in values if v))
            combo.setCurrentIndex(max(0, combo.findText(had)))
            combo.blockSignals(False)
        t = self.table
        t.setUpdatesEnabled(False)
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(self._rows))
        for i, row in enumerate(self._rows):
            for c, (_title, value) in enumerate(md.COLUMNS):
                v = value(row)
                number = isinstance(v, (int, float))
                cell = SortItem(str(v), v if number else None)
                if number:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                cell.setData(_ROW, i)
                if not number:
                    cell.setToolTip(cell.text())
                t.setItem(i, c, cell)
        apply_sort(t)
        t.blockSignals(False)
        t.setUpdatesEnabled(True)
        t.resizeColumnsToContents()
        self._filter()

    def _row_at(self, r: int):
        cell = self.table.item(r, 0)
        return self._rows[cell.data(_ROW)] if cell is not None else None

    def shown(self) -> List[md.MoveRow]:
        """The rows shown, in the order shown."""
        return [self._row_at(r) for r in range(self.table.rowCount())
                if not self.table.isRowHidden(r)]

    def _filter(self) -> None:
        q = self.search.text().strip().lower()
        want = FILTERS[self.show_only.currentData() or 0][1]
        kind = self.type.currentText() if self.type.currentIndex() > 0 else ""
        category = (self.category.currentText()
                    if self.category.currentIndex() > 0 else "")
        n = 0
        for r in range(self.table.rowCount()):
            row = self._row_at(r)
            ok = (want(row) and kind in ("", row.type)
                  and category in ("", row.category))
            if ok and q:
                ok = (q in f"{row.number} {row.name} {row.move} "
                      f"{row.machine_text}".lower()
                      or any(q in self._name(sp).lower()
                             for sp in row.species))
            self.table.setRowHidden(r, not ok)
            n += ok
        self.count.setText(f"{n} of {len(self._rows)} moves shown")
        self._show_who()

    def _show_who(self) -> None:
        """The actual species behind the selected move's numbers."""
        self.who.clear()
        row = self._row_at(self.table.currentRow())
        if row is None:
            return
        self.who.headerItem().setText(0, row.name)

        def group(title, rows):
            head = QTreeWidgetItem([title, str(len(rows))])
            self.who.addTopLevelItem(head)
            for text, extra, sp in rows:
                child = QTreeWidgetItem([text, extra])
                child.setData(0, _ROW, sp)
                head.addChild(child)
            head.setExpanded(True)

        def names(species):
            return sorted((self._name(sp), "", sp) for sp in species)

        group("Level-up", sorted(
            ((self._name(sp), "Lv " + ", ".join(map(str, lv)), sp)
             for sp, lv in row.level_up.items())))
        group(f"TM/HM {row.machine_text}".strip(), names(row.machine_species))
        group("Tutor", names(row.tutor_species))
        group("Egg move", names(row.egg_species))
        if row.machines:
            group("Machine found in", [(p, "", None)
                                       for p in row.machine_places])
        if row.is_tutor_move:
            group("Taught in", [(p, "", None) for p in row.tutor_places])
        self.who.resizeColumnToContents(0)

    def _open_item(self, item, _col) -> None:
        sp = item.data(0, _ROW)
        if sp:
            self._open(sp)

    def _export(self, kind: str) -> None:
        """Write the rows shown, in the order shown."""
        path, _f = QFileDialog.getSaveFileName(
            self, "Export Move Distribution", f"move_distribution.{kind}",
            f"{kind.upper()} (*.{kind})")
        if not path:
            return
        rows = self.shown()
        try:
            # A byte order mark, so Excel reads accents in a CSV correctly.
            with open(path, "w", newline="", encoding="utf-8-sig"
                      if kind == "csv" else "utf-8") as f:
                f.write(md.to_csv(rows, self._name) if kind == "csv"
                        else md.to_json(rows))
        except OSError as exc:
            QMessageBox.warning(self, "Export Move Distribution",
                                f"The file could not be written:\n\n{exc}")
            return
        QMessageBox.information(self, "Export Move Distribution",
                                f"{len(rows)} moves written to\n{path}")
