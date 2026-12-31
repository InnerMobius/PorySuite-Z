"""ui/dialogs/family_suggestion_table.py — the preview table every Family
Balance Assistant suggestion goes through: one row per suggestion with an
Apply tick, the Pokémon, the data, what changes and why. Unticks survive a
rebuild (keyed by species and field). ``SuggestionDialog`` wraps it in a
preview window. Shows only; changes nothing.
"""
from __future__ import annotations

from typing import Dict, List, Set, Tuple

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView,
    QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core import family_balance as fb

KEY_ROLE = Qt.ItemDataRole.UserRole


class SuggestionTable(QTableWidget):
    """See the module docstring. ``ticks_changed`` fires on a user tick."""

    ticks_changed = pyqtSignal()

    def __init__(self, entries: Dict[str, object], parent=None):
        super().__init__(0, 5, parent)
        self._entries = entries
        self._suggestions: List[fb.Suggestion] = []
        self._unticked: Set[Tuple[str, str]] = set()
        self._building = False
        self.setHorizontalHeaderLabels(
            ["Apply", "Pokémon", "Data", "Change", "Why"])
        self.setIconSize(QSize(24, 24))
        self.verticalHeader().setVisible(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)
        hh = self.horizontalHeader()
        for c in range(3):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        # Wrapped text needs its row heights worked out again whenever a
        # column width changes (the first layout is far too narrow).
        hh.sectionResized.connect(lambda *_: self.resizeRowsToContents())
        self.itemChanged.connect(self._on_tick)

    def label(self, sp: str) -> str:
        e = self._entries.get(sp)
        return e.label if e is not None else sp.replace("SPECIES_", "").title()

    def set_suggestions(self, suggestions: List[fb.Suggestion]) -> None:
        self._suggestions = list(suggestions)
        self._building = True
        try:
            self.setRowCount(len(self._suggestions))
            for r, s in enumerate(self._suggestions):
                tick = QTableWidgetItem()
                tick.setFlags(Qt.ItemFlag.ItemIsEnabled
                              | Qt.ItemFlag.ItemIsUserCheckable)
                tick.setCheckState(Qt.CheckState.Unchecked
                                   if s.key in self._unticked
                                   else Qt.CheckState.Checked)
                tick.setData(KEY_ROLE, s.key)
                self.setItem(r, 0, tick)
                who = QTableWidgetItem(self.label(s.species))
                e = self._entries.get(s.species)
                if e is not None and e.icon is not None \
                        and not e.icon.isNull():
                    who.setIcon(e.icon)
                self.setItem(r, 1, who)
                self.setItem(r, 2, QTableWidgetItem(fb.FIELD_LABELS[s.field]))
                change = fb.change_text(s)
                ci = QTableWidgetItem(change)
                ci.setToolTip(change)
                self.setItem(r, 3, ci)
                why = QTableWidgetItem(s.reason)
                why.setToolTip(s.reason)
                self.setItem(r, 4, why)
            self.resizeRowsToContents()
        finally:
            self._building = False

    def suggestions(self) -> List[fb.Suggestion]:
        return list(self._suggestions)

    def selected(self) -> List[fb.Suggestion]:
        return [s for s in self._suggestions if s.key not in self._unticked]

    def tick_all(self, on: bool) -> None:
        if on:
            self._unticked.clear()
        else:
            self._unticked = {s.key for s in self._suggestions}
        self.set_suggestions(self._suggestions)
        self.ticks_changed.emit()

    def _on_tick(self, item: QTableWidgetItem) -> None:
        if self._building or item.column() != 0:
            return
        key = item.data(KEY_ROLE)
        if item.checkState() == Qt.CheckState.Checked:
            self._unticked.discard(key)
        else:
            self._unticked.add(key)
        self.ticks_changed.emit()


def skipped_text(skipped, label, nothing: bool) -> str:
    """The "not suggested" list under a preview table."""
    lines = [f"{label(k.species)} — {fb.FIELD_LABELS[k.field].lower()}: "
             f"{k.reason}" for k in skipped]
    if nothing:
        lines.insert(0, "Nothing to change with these choices.")
    return ("\n".join(f"• {x}" for x in lines[:12])
            + (f"\n… and {len(lines) - 12} more" if len(lines) > 12 else ""))


class SuggestionDialog(QDialog):
    """A preview window: optional controls on top (``self.controls``, a
    layout subclasses fill), the suggestion table, the skipped list and
    Apply / Cancel. ``set_results`` fills it; ``selected()`` is what the
    caller applies."""

    def __init__(self, parent, title: str, intro: str,
                 entries: Dict[str, object]):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1100, 700)
        lay = QVBoxLayout(self)
        text = QLabel(intro)
        text.setWordWrap(True)
        lay.addWidget(text)
        self.controls = QVBoxLayout()
        lay.addLayout(self.controls)
        self.table = SuggestionTable(entries)
        self.table.ticks_changed.connect(self._update_button)
        lay.addWidget(self.table, 1)
        self.skipped = QLabel()
        self.skipped.setWordWrap(True)
        self.skipped.setStyleSheet("color: #b0bec5;")
        lay.addWidget(self.skipped)
        row = QHBoxLayout()
        b_all = QPushButton("Tick all")
        b_none = QPushButton("Untick all")
        b_all.clicked.connect(lambda: self.table.tick_all(True))
        b_none.clicked.connect(lambda: self.table.tick_all(False))
        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = bb.addButton("Apply ticked to editor",
                                      QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)

    def set_results(self, suggestions, skipped) -> None:
        self.table.set_suggestions(suggestions)
        self.skipped.setText(skipped_text(skipped, self.table.label,
                                          not suggestions))
        self._update_button()

    def selected(self) -> List[fb.Suggestion]:
        return self.table.selected()

    def _update_button(self) -> None:
        n = len(self.selected())
        self.apply_btn.setEnabled(n > 0)
        self.apply_btn.setText(f"Apply {n} ticked to editor" if n
                               else "Apply ticked to editor")
