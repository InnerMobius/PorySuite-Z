"""A row of widgets that wraps onto more lines when it runs out of width."""
from __future__ import annotations

from PyQt6.QtCore import QMargins, QPoint, QRect, QSize, Qt
from PyQt6.QtWidgets import QLayout


class FlowLayout(QLayout):
    """*spread* shares spare width out between the items, in columns that
    line up when there is more than one line. Otherwise the items of a line
    share its bottom edge."""

    def __init__(self, spacing: int = 8, spread: bool = False) -> None:
        super().__init__()
        self._items: list = []
        self._gap = spacing
        self._spread = spread
        self.setContentsMargins(QMargins())

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._arrange(QRect(0, 0, width, 0), False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._arrange(rect, True)

    def sizeHint(self) -> QSize:  # noqa: N802
        sizes = [i.sizeHint() for i in self._shown()]
        return QSize(
            sum(s.width() for s in sizes) + self._gap * max(0, len(sizes) - 1),
            max((s.height() for s in sizes), default=0))

    def minimumSize(self) -> QSize:  # noqa: N802
        sizes = [i.sizeHint() for i in self._shown()]
        return QSize(max((s.width() for s in sizes), default=0),
                     max((s.height() for s in sizes), default=0))

    def _shown(self) -> list:
        return [i for i in self._items if not i.isEmpty()]

    def _lines(self, width: int) -> list[list]:
        """[(item, x)] for each line."""
        items = self._shown()
        if self._spread and items:
            widths = [i.sizeHint().width() for i in items]
            # Full lines only, so nothing is left over on its own.
            for n in (n for n in range(len(items), 0, -1)
                      if len(items) % n == 0):
                cols = [max(widths[c::n]) for c in range(n)]
                spare = width - sum(cols) - self._gap * (n - 1)
                if spare >= 0 or n == 1:
                    break
            xs, x = [], 0
            for c in cols:
                xs.append(x)
                x += c + self._gap + max(0, spare) // n
            return [list(zip(items[i:i + n], xs))
                    for i in range(0, len(items), n)]
        lines, x = [], width + 1
        for item in items:
            w = item.sizeHint().width()
            if x + w > width:
                lines.append([])
                x = 0
            lines[-1].append((item, x))
            x += w + self._gap
        return lines

    def _arrange(self, rect: QRect, place: bool) -> int:
        y = rect.y()
        for n, line in enumerate(self._lines(rect.width())):
            y += self._gap if n else 0
            height = max(i.sizeHint().height() for i, _ in line)
            if place:
                for item, x in line:
                    size = item.sizeHint()
                    down = height - size.height()
                    item.setGeometry(QRect(QPoint(
                        rect.x() + x,
                        y + (down // 2 if self._spread else down)), size))
            y += height
        return y - rect.y()
