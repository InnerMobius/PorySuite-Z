"""Boxes for the move fields a project added to ``struct BattleMove``.

FireRed's own fields have their own controls in the Moves tab. Whatever else the
project's struct declares is offered here: a plain value as one box, a list of
structs as one row per struct. Names, hints and choices all come from the
project's headers (see core.move_enums.MoveField).

Nothing is re-spelled on display. ``values()`` gives back a field's stored text
until its boxes are really changed.
"""
from __future__ import annotations

import re

from PyQt6.QtCore import QRegularExpression, Qt, pyqtSignal
from PyQt6.QtGui import QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget)

from core.move_enums import MoveField, parse_initializer, render_initializer

__all__ = ["MoveExtraFields", "field_label"]

# One C expression: no commas, braces, quotes or semicolons that would end it.
_EXPRESSION = QRegularExpression(r"[A-Za-z0-9_ |&~+\-*()<>]*")


def field_label(name: str) -> str:
    """criticalHitStage -> Critical hit stage."""
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").strip()
    return text[:1].upper() + text[1:].lower()


class _ValueBox(QWidget):
    """One value: typed, or picked from the project's constants."""

    changed = pyqtSignal()

    def __init__(self, spec: MoveField, parent=None):
        super().__init__(parent)
        self._spec = spec
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self._combo: QComboBox | None = None
        if spec.choices and not spec.bits:
            self._combo = QComboBox()
            self._combo.setEditable(True)
            self._combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            self._combo.setMaxVisibleItems(20)
            self._combo.addItem("")
            self._combo.addItems(spec.choices)
            for name, note in spec.choice_notes.items():
                self._combo.setItemData(self._combo.findText(name), note,
                                        Qt.ItemDataRole.ToolTipRole)
            self._edit = self._combo.lineEdit()
            row.addWidget(self._combo, 1)
        else:
            self._edit = QLineEdit()
            row.addWidget(self._edit, 1)
            if spec.bits:
                pick = QToolButton()
                pick.setText("Pick…")
                pick.setToolTip("Pick from the project's own values")
                pick.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                self._menu = QMenu(pick)
                self._menu.setToolTipsVisible(True)
                self._menu.aboutToShow.connect(self._fill_menu)
                pick.setMenu(self._menu)
                row.addWidget(pick)
        self._edit.setValidator(QRegularExpressionValidator(_EXPRESSION, self._edit))
        self._edit.setPlaceholderText("0")
        self._edit.textChanged.connect(self.changed)
        if spec.note:
            self.setToolTip(spec.note)

    def _parts(self) -> list[str]:
        return [p.strip() for p in self.text().split("|") if p.strip() not in ("", "0")]

    def _fill_menu(self) -> None:
        self._menu.clear()
        have = self._parts()
        for name in self._spec.choices:
            act = self._menu.addAction(name)
            act.setToolTip(self._spec.choice_notes.get(name, name))
            act.setCheckable(True)
            act.setChecked(name in have)
            act.toggled.connect(lambda on, n=name: self._toggle(n, on))

    def _toggle(self, name: str, on: bool) -> None:
        """Bits are combined; any other value stands alone."""
        bits = self._spec.bits
        parts = [p for p in self._parts()
                 if p != name and (not on or (name in bits and p in bits))]
        self.set_text(" | ".join(parts + [name] if on else parts))

    def text(self) -> str:
        return self._edit.text().strip()

    def set_text(self, text: str) -> None:
        self._edit.setText(text)
        self._edit.setCursorPosition(0)


_LABEL_SS = "color: #888888; font-size: 11px;"  # as on the tab's other cards


def _name_label(spec: MoveField) -> QLabel:
    label = QLabel(field_label(spec.name))
    label.setToolTip(spec.note)
    label.setStyleSheet(_LABEL_SS)
    return label


class _StructList(QWidget):
    """One row of boxes per struct of a list field."""

    changed = pyqtSignal()

    def __init__(self, spec: MoveField, parent=None):
        super().__init__(parent)
        self._names = [f.name for f in spec.fields]
        self._raw = ""
        self._readable = True
        self._shown: list[dict[str, str]] = []
        self._loading = False
        self._rows: list[dict[str, _ValueBox]] = []
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self._as_is = QLabel()
        self._as_is.setWordWrap(True)
        self._as_is.setStyleSheet(_LABEL_SS)
        self._as_is.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._as_is.hide()
        box.addWidget(self._as_is)
        self._table = QWidget()
        box.addWidget(self._table)
        outer = QVBoxLayout(self._table)
        outer.setContentsMargins(0, 0, 0, 0)
        for number in range(1, spec.count + 1):
            frame = QGroupBox(str(number))
            grid = QGridLayout(frame)
            grid.setContentsMargins(8, 14, 8, 6)
            grid.setVerticalSpacing(4)
            boxes = {}
            for line, sub in enumerate(spec.fields):
                label = _name_label(sub)
                value = _ValueBox(sub)
                value.changed.connect(self._emit)
                grid.addWidget(label, line, 0)
                grid.addWidget(value, line, 1)
                boxes[sub.name] = value
            grid.setColumnStretch(1, 1)
            self._rows.append(boxes)
            outer.addWidget(frame)

    def _emit(self) -> None:
        if not self._loading:
            self.changed.emit()

    def _read(self) -> list[dict[str, str]]:
        return [{n: b.text() for n, b in row.items()} for row in self._rows]

    def set_text(self, text: str) -> None:
        self._raw = text
        rows = parse_initializer(text, self._names)
        self._readable = rows is not None and len(rows) <= len(self._rows)
        self._as_is.setVisible(not self._readable)
        self._as_is.setText(
            "Written in a way these boxes cannot show, so it is kept as it is:\n" + text)
        self._table.setVisible(self._readable)
        self._loading = True
        try:
            rows = rows if self._readable else []
            for i, boxes in enumerate(self._rows):
                for name, value in boxes.items():
                    value.set_text(rows[i].get(name, "") if i < len(rows) else "")
        finally:
            self._loading = False
        self._shown = self._read()

    def text(self) -> str:
        now = self._read()
        if not self._readable or now == self._shown:
            return self._raw
        return render_initializer(now, self._names)


class MoveExtraFields(QWidget):
    """Every extra field of one move. Hidden by its owner when there are none."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._form = QFormLayout(self)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setLabelAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._boxes: dict[str, _ValueBox | _StructList] = {}
        self._loading = False

    def set_fields(self, fields: list[MoveField]) -> None:
        """Rebuild the boxes for the open project's fields."""
        while self._form.rowCount():
            self._form.removeRow(0)
        self._boxes.clear()
        for spec in fields:
            box = _StructList(spec) if spec.count else _ValueBox(spec)
            box.changed.connect(self._emit)
            self._boxes[spec.name] = box
            label = _name_label(spec)
            if spec.count:
                self._form.addRow(label)
                self._form.addRow(box)
            else:
                self._form.addRow(label, box)
            if spec.note:
                hint = QLabel(spec.note[:1].upper() + spec.note[1:])
                hint.setWordWrap(True)
                hint.setStyleSheet("color: #606060; font-size: 9px;")
                if spec.count:
                    self._form.addRow(hint)
                else:
                    self._form.addRow(QLabel(), hint)

    def _emit(self) -> None:
        if not self._loading:
            self.changed.emit()

    def load(self, data: dict) -> None:
        self._loading = True
        try:
            for name, box in self._boxes.items():
                box.set_text(str(data.get(name, "")))
        finally:
            self._loading = False

    def values(self) -> dict[str, str]:
        return {name: box.text() for name, box in self._boxes.items()}
