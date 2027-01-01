"""Search, filter and sort for lists of machines and tutor moves.

Shared by the TM / HM and Tutor tabs of a species and by the evolution
family's compatibility table. Display only: nothing here changes data.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QHBoxLayout, QLineEdit, QTableWidget,
                             QTableWidgetItem, QWidget)

from ui.custom_widgets.scroll_guard import install_scroll_guard

__all__ = ["TeachableFilterBar", "SortItem", "make_sortable", "apply_sort",
           "SORT_ROLE"]

SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 41


class SortItem(QTableWidgetItem):
    """A cell that sorts by its own key (or its tick), not by its text."""

    def __init__(self, text: str = "", key=None):
        super().__init__(text)
        self._key = key

    def _rank(self):
        if self._key is not None:
            return self._key
        if self.data(Qt.ItemDataRole.CheckStateRole) is not None:
            return 0 if self.checkState() == Qt.CheckState.Checked else 1
        return self.text().casefold()

    def __lt__(self, other):
        a, b = self._rank(), other._rank()
        return (a < b if type(a) is type(b) else str(a) < str(b))


def make_sortable(table: QTableWidget) -> None:
    """Sort by a click on a column title. Rows move only then, never while a
    box is being ticked."""
    head = table.horizontalHeader()
    head.setSectionsClickable(True)
    table._teach_sort = None

    def clicked(col: int) -> None:
        now = table._teach_sort
        down = now is not None and now == (col, Qt.SortOrder.AscendingOrder)
        table._teach_sort = (col, Qt.SortOrder.DescendingOrder if down
                             else Qt.SortOrder.AscendingOrder)
        apply_sort(table)

    head.sectionClicked.connect(clicked)


def apply_sort(table: QTableWidget) -> None:
    """Put freshly filled rows back in the order last chosen."""
    chosen = getattr(table, "_teach_sort", None)
    if chosen is None:
        return
    table.horizontalHeader().setSortIndicatorShown(True)
    table.horizontalHeader().setSortIndicator(*chosen)
    table.sortItems(*chosen)


class TeachableFilterBar(QWidget):
    """Search box plus type, category and "can it learn it" filters."""

    changed = pyqtSignal()
    ANY, YES, NO = "", "yes", "no"

    def __init__(self, placeholder: str, compat=("Can learn", "Cannot learn"),
                 parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(placeholder)
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        self.type = QComboBox()
        self.category = QComboBox()
        self.compat = QComboBox()
        self.compat.addItem("Compatible or not", self.ANY)
        self.compat.addItem(compat[0], self.YES)
        self.compat.addItem(compat[1], self.NO)
        for combo in (self.type, self.category, self.compat):
            install_scroll_guard(combo)
            # May be squeezed in a narrow window instead of widening it.
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
            row.addWidget(combo)
            combo.currentIndexChanged.connect(lambda *_: self.changed.emit())
        self.search.textChanged.connect(lambda *_: self.changed.emit())
        self.set_choices((), ())

    def set_choices(self, types, categories) -> None:
        """Offer these types ((name, constant) pairs) and category names,
        keeping what is chosen."""
        for combo, first, rows in (
                (self.type, "All types", list(types)),
                (self.category, "All categories",
                 [(c, c) for c in categories])):
            had = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(first, "")
            for text, data in rows:
                combo.addItem(text, data)
            combo.setCurrentIndex(max(0, combo.findData(had)))
            combo.blockSignals(False)

    def accepts(self, texts, type_const: str, category: str, can) -> bool:
        """Whether a row is shown. *can*: whether it can learn the move."""
        q = self.search.text().strip().lower()
        if q and not any(q in str(t).lower() for t in texts):
            return False
        if self.type.currentData() not in ("", None, type_const):
            return False
        if self.category.currentData() not in ("", None, category):
            return False
        want = self.compat.currentData()
        return not want or bool(can) == (want == self.YES)
