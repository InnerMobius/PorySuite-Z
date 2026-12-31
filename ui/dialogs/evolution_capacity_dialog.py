"""ui/dialogs/evolution_capacity_dialog.py — Engine Patches → "Evolutions
per species": change the project's ``EVOS_PER_MON`` after an audit of every
engine function that reads the evolution table (``core.evolution_capacity``).

Opening the window changes nothing. "Change" writes only the number in the
``#define`` line, and is refused when a species would lose an evolution or
the audit finds engine code that would not follow the new value.
"""
from __future__ import annotations

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel, QMessageBox,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core import evolution_capacity as ec
from ui.custom_widgets.scroll_guard import install_scroll_guard


class EvolutionCapacityDialog(QDialog):

    def __init__(self, parent, root: str):
        super().__init__(parent)
        self._root = root
        self.changed = False
        self.setWindowTitle("Evolutions per species")
        self.resize(720, 480)
        lay = QVBoxLayout(self)
        self.cap = ec.read_capacity(root)
        top, who = ec.most_used(root)
        intro = QLabel(
            "Each species' evolutions live in one table with a fixed number "
            f"of slots per species ({ec.CONSTANT}). Stock FireRed has room "
            f"for {ec.VANILLA_CAPACITY}. More room costs a little ROM (an "
            "empty slot for every species) and nothing in RAM or save files, "
            "because the table is ROM data. Back up or commit your game "
            "project first; rebuild it afterwards.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.now = QLabel(str(self.cap) if self.cap is not None
                          else f"(no {ec.CONSTANT} in this project)")
        form.addRow("Room now:", self.now)
        used = QLabel(f"{top}" + (f" ({', '.join(who[:4])}"
                                  + ("…" if len(who) > 4 else "") + ")"
                                  if who else ""))
        used.setToolTip("No value below this is allowed: it would drop "
                        "evolutions.")
        form.addRow("Most used by a species:", used)
        self.spin = QSpinBox()
        self.spin.setRange(max(1, top), ec.MAX_CAPACITY)
        self.spin.setValue(self.cap or ec.VANILLA_CAPACITY)
        self.spin.setToolTip(
            "Room for this many evolutions per species. It cannot go below "
            "the most any species already has, so no evolution is lost; "
            "every existing evolution keeps its place and order.")
        install_scroll_guard(self.spin)
        self.spin.valueChanged.connect(self._sync)
        form.addRow("New room:", self.spin)
        self.cost = QLabel()
        form.addRow("ROM cost:", self.cost)
        lay.addLayout(form)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Where", "Code", "Finding"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 240)
        self.table.setToolTip(
            "Every place in the engine source that reads the evolution table "
            "or the constant. Red: code that would not follow the new value "
            "(the change is refused until it is fixed).")
        lay.addWidget(self.table, 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.change_btn = box.addButton(
            "Change", QDialogButtonBox.ButtonRole.AcceptRole)
        self.change_btn.setToolTip(
            f"Write the new number into {ec.HEADER} (that one number only).")
        self.change_btn.clicked.connect(self._change)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        if self.cap is None:
            self.spin.setEnabled(False)
        self._sync()

    def _sync(self) -> None:
        new = self.spin.value()
        cost = ec.rom_cost(self._root, new) if self.cap is not None else None
        self.cost.setText("unknown" if cost is None else
                          f"{cost:+,} bytes" + (" (ROM only)" if cost else ""))
        found = ec.audit(self._root, new)
        self.table.setRowCount(len(found.findings))
        for r, f in enumerate(found.findings):
            cells = (f"{f.path}:{f.line}", f.text, f.note)
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setToolTip(text)
                if f.severity == ec.SEV_BLOCK:
                    it.setForeground(QColor("#e57373"))
                self.table.setItem(r, c, it)
        block = found.blocking
        if self.cap is None:
            self.summary.setText("This project has no evolution capacity "
                                 "constant to change.")
        elif block:
            self.summary.setText(
                f"{len(block)} place(s) in the engine would not follow a new "
                "value (red below). Fix them in the engine first.")
        else:
            self.summary.setText(
                f"All {len(found.findings)} places that read the evolution "
                "table use the constant or a fixed early position, so they "
                "follow a new value.")
        self.change_btn.setEnabled(self.cap is not None and not block
                                   and new != self.cap)

    def _change(self) -> None:
        try:
            msg = ec.set_capacity(self._root, self.spin.value())
        except ec.CapacityError as exc:
            QMessageBox.warning(self, "Evolutions per species", str(exc))
            return
        self.changed = True
        QMessageBox.information(self, "Evolutions per species", msg)
        self.accept()
