"""TM/HM assignments: which move each machine teaches.

Changes are made in the project's files at once (``core/machine_editor.py``
plans them, a checked backup is made first); the caller then reloads the
project. What cannot be done in this project is said, with the reason.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QHeaderView, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget,
    QVBoxLayout,
)

from core import machine_editor as me
from core.teaching import load_teaching, machine_sort_key
from ui.teachable_filter import (SortItem, TeachableFilterBar, apply_sort,
                                 make_sortable)

_log = logging.getLogger(__name__)
_CODE = int(Qt.ItemDataRole.UserRole)


class _MoveChoice(QDialog):
    """Pick the move a machine will teach and who can learn it."""

    def __init__(self, parent, title: str, combo: QComboBox, holders: int,
                 old: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.combo = combo
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("The move it will teach:"))
        lay.addWidget(combo)
        self.keep = QRadioButton(
            f"The {holders} species that can learn {old} from it can learn "
            "the new move")
        self.clear = QRadioButton("No species can learn it until I choose "
                                  "them")
        self.keep.setChecked(True)
        if holders:
            lay.addWidget(QLabel("Who can learn it:"))
            lay.addWidget(self.keep)
            lay.addWidget(self.clear)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)


class MachineAssignmentsDialog(QDialog):
    def __init__(self, parent, root: str, move_name: Callable[[str], str],
                 facts_of: Callable[[str], tuple],
                 move_combo: Callable[[str], QComboBox],
                 reload_project: Callable[[], None], backup_root: str):
        super().__init__(parent)
        self.setWindowTitle("TM/HM Assignments")
        self.resize(760, 640)
        self._root, self._name, self._facts = root, move_name, facts_of
        self._move_combo, self._reload = move_combo, reload_project
        self._backup_root = backup_root
        lay = QVBoxLayout(self)
        self.about = QLabel()
        self.about.setWordWrap(True)
        lay.addWidget(self.about)
        self.bar = TeachableFilterBar(
            "Search machine or move…",
            compat=("Some species can use it", "No species can use it"))
        self.bar.changed.connect(self._filter)
        lay.addWidget(self.bar)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Machine", "Move", "Type", "Category", "Species", "Item"])
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        make_sortable(self.table)
        self.table.itemSelectionChanged.connect(self._buttons)
        self.table.cellDoubleClicked.connect(lambda *_: self._change())
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.change_btn = QPushButton("Change move…")
        self.add_btn = QPushButton("Add machine…")
        self.remove_btn = QPushButton("Remove…")
        close = QPushButton("Close")
        for b, fn in ((self.change_btn, self._change),
                      (self.add_btn, self._add),
                      (self.remove_btn, self._remove), (close, self.accept)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, fn=fn: fn())
            if b is close:
                row.addStretch(1)
            row.addWidget(b)
        lay.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        data = self._data = load_teaching(self._root)
        holders = {m.code: 0 for m in data.machines}
        for sp in data.machine_table.rows:
            for e in data.machine_entries(sp):
                if e["value"] in holders:
                    holders[e["value"]] += 1
        self._holders = holders
        types, categories = set(), set()
        t = self.table
        t.setRowCount(0)
        t.setRowCount(len(data.machines))
        for r, m in enumerate(data.machines):
            kind, kind_name, category = self._facts(m.move)
            if kind:
                types.add((kind_name, kind))
            if category:
                categories.add(category)
            cells = [SortItem(m.code, machine_sort_key(m.code)),
                     SortItem(self._name(m.move)), SortItem(kind_name),
                     SortItem(category),
                     SortItem(str(holders[m.code]), holders[m.code]),
                     SortItem(m.item)]
            cells[0].setData(_CODE, (m.code, kind, category))
            for c, cell in enumerate(cells):
                t.setItem(r, c, cell)
        apply_sort(t)
        self.bar.set_choices(sorted(types), sorted(categories))
        words = [f"This project has {len(data.machines)} machines."]
        if data.machine_table.capacity:
            words.append("Its compatibility table has room for "
                         f"{data.machine_table.capacity}.")
        if data.bag_capacity is not None:
            words.append(f"The bag has room for {data.bag_capacity}.")
        why = me.can_add(data) if data.machines else \
            "No TM/HM list was found in this project."
        if why:
            words.append(why)
        self.about.setText(" ".join(words))
        self.add_btn.setEnabled(not why)
        self.add_btn.setToolTip(why)
        self._filter()
        self._buttons()

    def _filter(self) -> None:
        for r in range(self.table.rowCount()):
            code, kind, category = self.table.item(r, 0).data(_CODE)
            texts = [self.table.item(r, c).text() for c in range(4)]
            self.table.setRowHidden(r, not self.bar.accepts(
                texts, kind, category, self._holders[code]))

    def _selected(self):
        cell = self.table.item(self.table.currentRow(), 0)
        return self._data.machine(cell.data(_CODE)[0]) if cell else None

    def _buttons(self) -> None:
        m = self._selected()
        self.change_btn.setEnabled(m is not None)
        why = me.can_remove(self._data, m.code) if m else ""
        self.remove_btn.setEnabled(m is not None and not why)
        self.remove_btn.setToolTip(why)

    def _type_of(self, move: str) -> str:
        return self._facts(move)[0]

    def _run(self, make_plan) -> None:
        """Plan, show what will change, back up, write, reload."""
        try:
            plan = make_plan()
        except me.MachineEditError as exc:
            QMessageBox.information(self, "TM/HM Assignments", str(exc))
            return
        files = "\n".join("• " + os.path.relpath(p, self._root)
                          for p in plan.files)
        ask = QMessageBox.question(
            self, "TM/HM Assignments", plan.title + "\n\n"
            + "\n".join(plan.notes) + f"\n\nThese files change now (a backup "
            f"is made first):\n{files}\n\nGo ahead?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ask != QMessageBox.StandardButton.Yes:
            return
        folder = os.path.join(self._backup_root,
                              time.strftime("%Y%m%d-%H%M%S"))
        try:
            me.apply_plan(plan, folder)
        except Exception as exc:
            _log.exception("machine edit failed")
            QMessageBox.critical(
                self, "TM/HM Assignments", "Nothing was changed: the files "
                f"could not be written.\n\n{exc}")
            return
        self._reload()
        self._fill()

    def _change(self) -> None:
        m = self._selected()
        if m is None:
            return
        dlg = _MoveChoice(self, f"{m.code}: {self._name(m.move)}",
                          self._move_combo(m.move), self._holders[m.code],
                          self._name(m.move))
        if dlg.exec() == QDialog.DialogCode.Accepted:
            move, keep = str(dlg.combo.currentData() or ""), \
                dlg.keep.isChecked()
            self._run(lambda: me.plan_change(self._root, m.code, move, keep,
                                             self._type_of))

    def _add(self) -> None:
        dlg = _MoveChoice(self, "Add a machine", self._move_combo("MOVE_NONE"),
                          0, "")
        if dlg.exec() == QDialog.DialogCode.Accepted:
            move = str(dlg.combo.currentData() or "")
            self._run(lambda: me.plan_add(self._root, move, self._type_of))

    def _remove(self) -> None:
        m = self._selected()
        if m is not None:
            self._run(lambda: me.plan_remove(self._root, m.code))
