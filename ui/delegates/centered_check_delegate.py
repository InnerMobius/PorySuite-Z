"""ui/delegates/centered_check_delegate.py — draws a cell's check box in the
middle of the cell instead of at its left edge, for grids where each column
is one thing (a Pokémon) and the box should sit under its heading.

It only changes where the box is drawn and where a click toggles it: the
check state stays in the item's ``CheckStateRole``, so ``itemChanged`` and
every existing handler keep working. Cells without a check state, or that are
not user-checkable, draw as usual.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QRect, Qt
from PyQt6.QtWidgets import (
    QApplication, QStyle, QStyledItemDelegate, QStyleOptionButton,
    QStyleOptionViewItem,
)


def _state(value) -> Qt.CheckState:
    if isinstance(value, Qt.CheckState):
        return value
    try:
        return Qt.CheckState(int(value))
    except (TypeError, ValueError):
        return Qt.CheckState.Unchecked


class CenteredCheckDelegate(QStyledItemDelegate):

    def _style(self, option):
        w = option.widget
        return w.style() if w is not None else QApplication.style()

    def check_rect(self, option) -> QRect:
        """Where the box is drawn (and clicks toggle it): centred in the
        cell."""
        opt = QStyleOptionButton()
        r = self._style(option).subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, opt, option.widget)
        r.moveCenter(option.rect.center())
        return r

    def paint(self, painter, option, index):
        value = index.data(Qt.ItemDataRole.CheckStateRole)
        if value is None:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        opt.text = ""
        style = self._style(option)
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter,
                          option.widget)
        box = QStyleOptionButton()
        box.rect = self.check_rect(option)
        state = _state(value)
        box.state = (QStyle.StateFlag.State_On
                     if state == Qt.CheckState.Checked else
                     QStyle.StateFlag.State_NoChange
                     if state == Qt.CheckState.PartiallyChecked else
                     QStyle.StateFlag.State_Off)
        if index.flags() & Qt.ItemFlag.ItemIsEnabled:
            box.state |= QStyle.StateFlag.State_Enabled
        style.drawPrimitive(QStyle.PrimitiveElement.PE_IndicatorCheckBox, box,
                            painter, option.widget)

    def editorEvent(self, event, model, option, index):
        flags = index.flags()
        if not (flags & Qt.ItemFlag.ItemIsUserCheckable) \
                or not (flags & Qt.ItemFlag.ItemIsEnabled) \
                or index.data(Qt.ItemDataRole.CheckStateRole) is None:
            return False
        t = event.type()
        if t in (QEvent.Type.MouseButtonRelease,
                 QEvent.Type.MouseButtonDblClick):
            if event.button() != Qt.MouseButton.LeftButton or \
                    not self.check_rect(option).contains(
                        event.position().toPoint()):
                return False
            if t == QEvent.Type.MouseButtonDblClick:
                return True               # the release already toggled it
        elif t == QEvent.Type.KeyPress:
            if event.key() not in (Qt.Key.Key_Space, Qt.Key.Key_Select):
                return False
        else:
            return False
        now = _state(index.data(Qt.ItemDataRole.CheckStateRole))
        new = (Qt.CheckState.Unchecked if now == Qt.CheckState.Checked
               else Qt.CheckState.Checked)
        return model.setData(index, new.value, Qt.ItemDataRole.CheckStateRole)
