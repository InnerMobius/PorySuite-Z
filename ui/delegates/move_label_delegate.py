"""Draws the move notes of core/move_labels.py. Display only.

The notes are PAINTED. Nothing is written into a dropdown's entries, so the
move each entry stands for, typing to find a move, and what Save reads are
exactly what they are without notes.

Nothing here pops up over the list (owner's decision, 2026-12-26: hover boxes
on every move got in the way of editing). Everything longer than a note is in
MoveNotesPanel, which stays in one place and is folded away until asked for.
"""
from __future__ import annotations

from html import escape

from PyQt6.QtCore import QEvent, QRect, QSettings, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QScrollArea,
    QSizePolicy, QStackedWidget, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from core.app_info import get_settings_path
from ui.constants import TYPE_COLORS, TYPE_COLOR_FALLBACK

#: kind -> text colour on a (dark, light) background. Amber is left out on
#: purpose: it means "unsaved" everywhere else in the app.
COLOURS = {
    "pp":       ("#d0d0d0", "#404040"),
    # learning level
    "start":    ("#b4c0cc", "#4c5a66"),
    "basic":    ("#8fc7ea", "#1d5f88"),
    "mid":      ("#93b6ff", "#1f4fa0"),
    "advanced": ("#cfa8f5", "#6a2fa0"),
    "evolve":   ("#f0a0dc", "#8a2f78"),
    # strength
    "status":   ("#d0d0d0", "#404040"),
    "varies":   ("#d0d0d0", "#404040"),
    "weak":     ("#b8b8b8", "#5a5a5a"),
    "medium":   ("#e6b8a2", "#7a4028"),
    "strong":   ("#ff9d9d", "#a32020"),
    # rarity
    "common":   ("#8fd39a", "#25662f"),
    "uncommon": ("#74cfd2", "#0f6268"),
    "rare":     ("#ff9ccf", "#a01a68"),
    # source
    "source":   ("#babdff", "#3b3b9c"),
    "also":     ("#b8b8b8", "#5a5a5a"),
    "none":     ("#b8b8b8", "#5a5a5a"),
}


def note_colour(kind: str, palette: QPalette) -> str:
    dark = palette.color(QPalette.ColorRole.Base).lightness() < 128
    return COLOURS[kind][0 if dark else 1]


def type_colours(kind: str) -> tuple:
    """(background, text) of a TYPE_ constant: the colour it has everywhere
    in the app, with whichever text reads better on it."""
    back = TYPE_COLORS.get(kind, TYPE_COLOR_FALLBACK)
    c = QColor(back)
    # Relative luminance; above 0.18 black text has the higher contrast.
    r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
               for v in (c.redF(), c.greenF(), c.blueF()))
    return back, "#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 else "#ffffff"


_PAD = 6        # inside the type's box, left and right
_GAP = 14       # between notes
_NAME_GAP = 24  # between the move name and the first note
#: Notes that line up under each other, so a list can be read by column:
#: the kinds a column holds, and the longest words it has to fit.
_COLUMNS = (
    (("type",), ("Fighting", "Electric")),
    (("pp",), ("PP 88",)),
    (("start", "basic", "mid", "advanced", "evolve"),
     ("Advanced Lv 88\u201388", "Evolving Lv 88\u201388")),
    (("status", "varies", "weak", "medium", "strong"), ("Medium", "Strong", "Status")),
    (("common", "uncommon", "rare"), ("Uncommon",)),
)


def _is_type(tag) -> bool:
    return tag.kind.startswith("TYPE_")


def _in_column(tag, kinds) -> bool:
    return ("type" if _is_type(tag) else tag.kind) in kinds


def _note_font(font: QFont) -> QFont:
    out = QFont(font)
    if out.pointSizeF() > 0:
        out.setPointSizeF(max(7.0, out.pointSizeF() * 0.9))
    return out


def layout_notes(tags, fm: QFontMetrics) -> list:
    """[(tag, x, width)], one fixed column per fact and the rest after them.

    A missing fact leaves its column empty, unless nothing after it needs
    the alignment (a move with no facts at all starts at the left)."""
    out, x, rest = [], 0, list(tags)
    known = any(_in_column(tag, kinds) for tag in rest for kinds, _words in _COLUMNS)
    for kinds, words in _COLUMNS if known else ():
        pad = 2 * _PAD if kinds == ("type",) else 0
        slot = max(fm.horizontalAdvance(w) for w in words) + pad
        if rest and _in_column(rest[0], kinds):
            slot = max(slot, fm.horizontalAdvance(rest[0].text) + pad)
            out.append((rest.pop(0), x, slot))
        elif kinds is _COLUMNS[-1][0]:
            break               # no rarity: the source takes its place
        x += slot + _GAP
    for tag in rest:
        width = fm.horizontalAdvance(tag.text)
        out.append((tag, x, width))
        x += width + _GAP
    return out


def notes_width(tags, fm: QFontMetrics) -> int:
    placed = layout_notes(tags, fm)
    return placed[-1][1] + placed[-1][2] if placed else 0


def draw_notes(painter: QPainter, rect: QRect, tags, font: QFont,
               palette: QPalette) -> None:
    """The type in its box; every other note as plain coloured words."""
    painter.save()
    painter.setClipRect(rect)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = _note_font(font)
    painter.setFont(font)
    fm = QFontMetrics(font)
    height = min(rect.height() - 2, fm.height() + 2)
    top = rect.top() + (rect.height() - height) // 2
    for tag, x, width in layout_notes(tags, fm):
        box = QRect(rect.left() + x, top, width, height)
        if _is_type(tag):
            back, fore = type_colours(tag.kind)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(back))
            painter.drawRoundedRect(box, 3, 3)
            painter.setPen(QColor(fore))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, tag.text)
        else:
            painter.setPen(QColor(note_colour(tag.kind, palette)))
            painter.drawText(box, Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter, tag.text)
    painter.restore()


class MoveLabelDelegate(QStyledItemDelegate):
    """One instance serves every move dropdown and Notes column of a table.

    ``column_only``: the Notes column, where the notes are the whole cell.
    Otherwise the entry of a dropdown: its normal look, plus the notes.

    ``labels`` is a core.move_labels.MoveLabels. ``stats`` gives a move's
    type and PP notes; it is asked each time a move is drawn, so it always
    speaks about the project as it is now. ``enabled`` off draws no notes.
    """

    def __init__(self, parent, labels, stats, column_only: bool = False):
        super().__init__(parent)
        self.enabled = True
        self._labels = labels
        self._stats = stats
        self._column_only = column_only
        self._names: list = []
        self._name_width: dict = {}
        self._popup_width: dict = {}

    def set_moves(self, moves) -> None:
        """The (name, constant) pairs a dropdown lists."""
        moves = list(moves)
        if moves != self._names:
            self._names = moves
            self._name_width.clear()
            self._popup_width.clear()

    def tags_for(self, move) -> tuple:
        """Every note of a move constant; none for an empty row."""
        label = self._labels.label(move)
        return tuple(self._stats(move)) + label.tags if label else ()

    def _tags_at(self, index) -> tuple:
        return self.tags_for(index.data(Qt.ItemDataRole.UserRole)) if self.enabled else ()

    def _names_width(self, font: QFont) -> int:
        key = font.key()
        if key not in self._name_width:
            fm = QFontMetrics(font)
            self._name_width[key] = max(
                (fm.horizontalAdvance(name) for name, _move in self._names), default=0)
        return self._name_width[key]

    def popup_width(self, font: QFont) -> int:
        """How wide an open dropdown must be to show its notes whole."""
        if not self.enabled:
            return 0
        key = font.key()
        if key not in self._popup_width:
            fm = QFontMetrics(_note_font(font))
            self._popup_width[key] = self._names_width(font) + _NAME_GAP + max(
                (notes_width(self.tags_for(m), fm) for _name, m in self._names),
                default=0) + 48         # margins and the scroll bar
        return self._popup_width[key]

    def _notes_left(self, option, index) -> int:
        """Where the notes start, measured from the entry's left edge."""
        if self._column_only:
            return 8
        own = QFontMetrics(option.font).horizontalAdvance(
            str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
        return max(self._names_width(option.font), own) + _NAME_GAP

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self._column_only:
            option.text = ""        # the words are drawn in colour instead

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        tags = self._tags_at(index)
        if tags:
            draw_notes(painter,
                       option.rect.adjusted(self._notes_left(option, index), 0, -2, 0),
                       tags, option.font, option.palette)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        tags = self._tags_at(index)
        if not tags:
            return size
        fm = QFontMetrics(_note_font(option.font))
        width = self._notes_left(option, index) + notes_width(tags, fm) + _PAD
        return QSize(max(size.width(), width), max(size.height(), fm.height() + 6))


class MoveNotesPanel(QWidget):
    """The bar above a move list: notes on / off, and one fold-out area that
    shows either the details of one move or what the notes mean.

    Folded away by default. What is open is remembered, and shared by every
    list that has this bar. The details have a fixed height, so moving
    through the list never makes the page jump; the key is as high as its text.

    ``describe`` gives (name, move text, level text, source text) of a move.
    The move shown is that of the row last clicked, or while its dropdown is
    open, the entry pointed at. ``shown`` fires when the list comes back into
    view, ``notes_toggled`` when the notes are switched on or off.
    """

    shown = pyqtSignal()
    notes_toggled = pyqtSignal(bool)

    _KEY_NOTES = "move_notes/show"
    _KEY_OPEN = "move_notes/open"
    _LINES = 8      # the longest details any move has
    _HINT = "Click a move in the list to see its details here."

    def __init__(self, table, intro, legend, describe, parent=None):
        super().__init__(parent)
        self._table, self._legend, self._describe = table, legend, describe
        self._combo = None              # the dropdown of the row shown
        self._pointed_at = None         # the entry pointed at in it
        self._row = -1                  # the row shown, in a tick list
        self._opened = ""               # "details", "key", or nothing

        self._show_notes = QCheckBox("Show notes")
        self._details_btn = self._fold_button("Move details")
        self._key_btn = self._fold_button("What the notes mean")
        bar = QHBoxLayout()
        bar.setSpacing(16)
        for w in (self._show_notes, self._details_btn, self._key_btn):
            bar.addWidget(w)
        bar.addStretch()

        self._details = [self._text() for _ in range(3)]
        self._key = [self._text() for _ in legend]
        self._pages = QStackedWidget()
        self._pages.addWidget(self._page("", self._details, (4, 3, 5)))
        self._pages.addWidget(self._page(intro, self._key, (5, 5, 4, 6)))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(bar)
        lay.addWidget(self._pages)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

        self._read_settings()
        self._show_notes.toggled.connect(self._notes_switched)
        self._details_btn.clicked.connect(lambda: self._fold("details"))
        self._key_btn.clicked.connect(lambda: self._fold("key"))
        table.itemSelectionChanged.connect(self._row_selected)
        table.currentCellChanged.connect(self._cell_entered)
        table.cellClicked.connect(self._cell_entered)
        QApplication.instance().focusChanged.connect(self._focus_moved)

    @staticmethod
    def _fold_button(text: str) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setAutoRaise(True)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        return b

    @staticmethod
    def _text() -> QLabel:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        return label

    @staticmethod
    def _page(intro: str, labels, stretch) -> QScrollArea:
        inner = QWidget()
        column = QVBoxLayout(inner)
        if intro:
            text = QLabel(intro)
            text.setWordWrap(True)
            column.addWidget(text)
        row = QHBoxLayout()
        row.setSpacing(20)
        column.addLayout(row, 1)
        for label, share in zip(labels, stretch):
            row.addWidget(label, share)
        page = QScrollArea()
        page.setFrameShape(QFrame.Shape.StyledPanel)
        page.setWidgetResizable(True)
        page.setWidget(inner)
        return page

    # ── what is open ─────────────────────────────────────────────────────

    def notes_on(self) -> bool:
        return self._show_notes.isChecked()

    def _read_settings(self) -> None:
        s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
        self._show_notes.setChecked(s.value(self._KEY_NOTES, True, type=bool))
        self._show_open(s.value(self._KEY_OPEN, "", type=str))

    def _write_setting(self, key: str, value) -> None:
        QSettings(get_settings_path(), QSettings.Format.IniFormat).setValue(key, value)

    def _notes_switched(self, on: bool) -> None:
        self._write_setting(self._KEY_NOTES, on)
        self.notes_toggled.emit(on)

    def _fold(self, what: str) -> None:
        """Open *what*, or fold it away if it is the one open."""
        what = "" if self._opened == what else what
        self._write_setting(self._KEY_OPEN, what)
        self._show_open(what)

    def _show_open(self, what: str) -> None:
        self._opened = what
        for button, name in ((self._details_btn, "details"), (self._key_btn, "key")):
            button.setArrowType(Qt.ArrowType.DownArrow if what == name
                                else Qt.ArrowType.RightArrow)
        self._pages.setCurrentIndex(1 if what == "key" else 0)
        self._pages.setVisible(what in ("details", "key"))
        self.refresh()
        self._fit()

    def _fit(self) -> None:
        """Give the open page its height."""
        height = self.fontMetrics().lineSpacing() * self._LINES + 24
        if self._opened == "key":
            inner = self._pages.currentWidget().widget()
            height = inner.layout().totalHeightForWidth(max(200, self.width() - 4)) + 4
        self._pages.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    # ── which move is shown ──────────────────────────────────────────────

    def move_in_row(self, row: int):
        """The move a row holds: in its dropdown, or in the Move cell of the
        tick lists (TM / HM and Tutor)."""
        col = self._table.columnCount() - 2
        cell = self._table.cellWidget(row, col)
        if cell is not None:
            return cell.currentData()
        item = self._table.item(row, col)
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def _cell_entered(self, row: int, *_rest) -> None:
        if row >= 0:        # a click on a tick box only reports the click
            self._show_row(row)

    def _show_row(self, row: int) -> None:
        self._combo = self._table.cellWidget(row, self._table.columnCount() - 2)
        self._row = row
        self._pointed_at = None
        self.refresh()

    def _row_selected(self) -> None:
        rows = {i.row() for i in self._table.selectedIndexes()}
        if len(rows) == 1:
            self._show_row(rows.pop())

    def _focus_moved(self, _old, new) -> None:
        if new is None or not self._table.isAncestorOf(new):
            return
        for row in range(self._table.rowCount()):
            for col in range(self._table.columnCount() - 1):
                cell = self._table.cellWidget(row, col)
                if cell is not None and (cell is new or cell.isAncestorOf(new)):
                    self._show_row(row)
                    return

    def watch(self, combo) -> None:
        """Follow the entry pointed at while *combo*'s dropdown is open."""
        combo.highlighted.connect(lambda i: self._point_at(combo, i))
        combo.view().installEventFilter(self)

    def _point_at(self, combo, index: int) -> None:
        if not combo.view().isVisible():
            return                      # Qt also reports a pick made while closed
        self._combo, self._pointed_at = combo, combo.itemData(index)
        self.refresh()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Hide and self._pointed_at is not None:
            self._pointed_at = None     # closed: back to the row's own move
            self.refresh()
        return super().eventFilter(watched, event)

    def _current_move(self):
        if self._pointed_at is not None:
            return self._pointed_at
        col = self._table.columnCount() - 2
        rows = range(self._table.rowCount())
        row = next((r for r in rows if self._combo is not None
                    and self._table.cellWidget(r, col) is self._combo), -1)
        if row < 0 and rows and self._table.cellWidget(0, col) is None:
            row = self._row             # a tick list: the same for every species
        if row not in rows or self._table.isRowHidden(row):
            row = next((r for r in rows if not self._table.isRowHidden(r)), -1)
        return self.move_in_row(row) if row >= 0 else None

    def refresh(self) -> None:
        """Rewrite the open page. A folded one costs nothing."""
        if self._opened == "details":
            move = self._current_move()
            texts = self._describe(move) if move and move != "MOVE_NONE" else None
            if texts is None:
                texts = ("", self._HINT, "", "")
            name, here, levels, sources = texts
            for label, title, body in zip(
                    self._details,
                    (name, "Learned at, in vanilla" if name else "",
                     "Who gets it, in vanilla" if sources else ""),
                    (here, levels, sources)):
                label.setText(self._html(title, body))
        elif self._opened == "key":
            for label, (title, notes) in zip(self._key, self._legend):
                label.setText(self._html(title, "") + "<br>".join(
                    f"<span style='color:{note_colour(kind, self.palette())}'>"
                    f"{escape(', '.join(words))}</span>: {escape(meaning)}"
                    for kind, words, meaning in notes))

    @staticmethod
    def _html(title: str, body: str) -> str:
        body = escape(body).replace("    ", "&nbsp;" * 4).replace("\n", "<br>")
        return (f"<b>{escape(title)}</b><br>" if title else "") + body

    def showEvent(self, event):
        super().showEvent(event)
        self._read_settings()           # may have been changed on another list
        self.shown.emit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange:
            self.refresh()              # the colours fit the theme
