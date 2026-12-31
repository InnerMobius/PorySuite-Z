"""ui/dialogs/family_learnset_designer.py — design a whole evolutionary
family's level-up moves, from its first stage.

The window reads left to right:

1. **Who**: the family as a tree of tick boxes. The ticks are the one and only
   selection: the settings change the ticked Pokémon, and "Apply to ticked"
   applies them. Clicking a name ticks just that Pokémon (or that whole branch
   row, "17 evolutions of …"); the boxes, Ctrl and Shift build any other set.
2. **How**: the settings of the ticked Pokémon, always on show. Every change
   acts at once on all of them; a setting they do not share reads "different".
3. **Result**: one table, a row per move and a column per member, the learning
   level in each cell. The first column is the family's own start (its own
   learnset, fully editable); every later column is generated from its
   parent's proposed list (``core.family_designer``).

Every change is kept as a change: editing the first or a middle stage flows
down and never overwrites a deliberate override. Nothing reaches the editor
until one of the Apply buttons: they hand the moves to *on_apply* (the species
JSON import path, unsaved edits: File → Save writes them, F5 discards them)
and the window stays open for the next group. On closing, changed settings are
kept in the project's family settings, or thrown away.
"""
from __future__ import annotations

import copy
import textwrap
import logging
import time
from logging.handlers import RotatingFileHandler
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QFont, QIntValidator, QKeySequence
from PyQt6.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QCheckBox, QComboBox,
    QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout,
    QHeaderView, QLineEdit,
    QLabel, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
    QScrollArea, QSpinBox, QSplitter, QStyle, QStyledItemDelegate, QTableView,
    QTableWidget,
    QTableWidgetItem, QTextBrowser, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from core import family_designer as fd
from core.app_info import state_path
from ui.custom_widgets.scroll_guard import install_scroll_guard
from ui.dialogs.family_move_entry import (
    MoveEntryDialog, need_a_move, picked_move)

# What was opened, every setting changed, and what each column came out as:
# family_designer.log beside the other module logs (2 MB, one older copy).
_log = logging.getLogger("FamilyDesigner")
if not _log.handlers:
    try:
        _fh = RotatingFileHandler(state_path("family_designer.log"),
                                  maxBytes=2_000_000, backupCount=1,
                                  encoding="utf-8")
        _fh.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        _log.addHandler(_fh)
        _log.setLevel(logging.DEBUG)
        _log.propagate = False
    except OSError:
        pass

_ROLE = Qt.ItemDataRole.UserRole


class _Ink:
    """The window's text and cell colours for a light or a dark theme; set
    when a window opens (``use``)."""

    def use(self, dark: bool) -> None:
        pick = (lambda d, lt: QColor(d if dark else lt))
        self.green = pick("#81c784", "#2e7d32")
        self.amber = pick("#ffb74d", "#a65300")
        self.dim = pick("#90a4ae", "#546e7a")
        self.blue = pick("#64b5f6", "#1565c0")
        self.hint = f"color: {pick('#b0bec5', '#455a64').name()};"
        self.warn = f"color: {self.amber.name()};"
        self.diff_bg = pick("#2e3b2e", "#d7ecd9")
        self.slot_bg = pick("#3b2f4f", "#e4d7f5")
        self.slot_fg = pick("#eceff1", "#1b1b1b")


_INK = _Ink()
_INK.use(True)
_RED_BG = QColor("#7f1d1d")
_INFO_BG = QColor("#37474f")
_TICK_BG = QColor("#1565c0")       # the ticked columns
_ROW_BG = QColor(33, 150, 243, 70)    # … and their rows in the tree
_INFO_FG = QColor("#eceff1")

# Rows above the moves.
ROW_STYLE = 0
INFO_ROWS = 1

#: How each origin is shown in a cell: (hover text, colour, bold, italic).
SOURCE_STYLE = {
    fd.SRC_FOUNDATION: ("Its own move (the family starts here).", None, False, False),
    fd.SRC_INHERITED: ("Inherited at the same level.", None, False, False),
    fd.SRC_DELAYED: ("Same move as the stage before, learned later.",
                     "amber", False, True),
    fd.SRC_EARLIER: ("Same move as the stage before, learned earlier to end "
                     "by the latest level.", "blue", False, True),
    fd.SRC_RELEARN: ("A level-1 relearning entry: vanilla's evolved forms "
                     "list their previous stage's first moves at level 1.",
                     None, False, False),
    fd.SRC_START: ("One of its starting moves.", None,
                   False, False),
    fd.SRC_INDEPENDENT: ("Its own move.", None,
                         False, False),
    fd.SRC_KEPT: ("A move it learns now, kept.", None, True, False),
    fd.SRC_ADDED: ("Added by you.", "green", True, False),
    fd.SRC_REPLACED: ("Replaced by you.", "green", True, False),
    fd.SRC_RESCHEDULED: ("Level set by you.", "green", True, False),
}

#: Beginner explanations of each progression, with vanilla examples.
PATTERN_HELP = {
    fd.PATTERN_PROGRESSIVE:
        "The evolved form learns the same moves, but the moves after its "
        "evolution level come later. An evolution without a level (stone, trade, "
        "friendship) has its whole list come later. Vanilla's most common progression (114 "
        "of 184 evolutions) and every evolution's starting choice.\nExample: "
        "Bulbasaur evolves at 16. It learns "
        "Vine Whip at 10 — so do Ivysaur and Venusaur — but Razor Leaf at "
        "20, which Ivysaur learns at 22.\nThe delay: evolution level + "
        "(level − evolution level) × rate (it can start at "
        "another level), held by the last level "
        "you allow.",
    fd.PATTERN_IDENTICAL:
        "The evolved form learns the same moves at the same levels (26 of "
        "184 vanilla evolutions).\nExample: Graveler and Golem have the same "
        "level-up moves.",
    fd.PATTERN_PARALLEL:
        "For branches: every evolution of one Pokémon set to Eevee style shares "
        "ONE list built from that Pokémon, lined up level for level, with "
        "one set of settings (change them on any branch and all follow). "
        "Each branch then gets its own moves in most of the slots and a "
        "couple of extra late ones — on that branch only; the window "
        "lists the slots still to pick, and the parent's move stays in any "
        "you leave. By default the shared list keeps the parent's levels; "
        "a rate above 1 delays it (9 of 184 vanilla evolutions).\nExample: "
        "Eevee's evolutions keep Eevee's levels and each replaces a few "
        "moves (Growl at 16 becomes Water Gun, Thunder Shock or Ember).",
    fd.PATTERN_SPLIT:
        "The evolved form learns the previous stage's moves up to the "
        "evolution; after that the levels stay and every move is its own. "
        "You pick those; the previous stage's move stays in any you leave. "
        "Good for branches that start the same and grow apart.\nExample: "
        "Nincada, Ninjask and Shedinja all learn Mind Reader at 19. At 25 "
        "Nincada learns False Swipe, Ninjask Swords Dance and Shedinja "
        "Spite, and nothing after that is shared.",
    fd.PATTERN_OWN_LATE:
        "The evolved form starts with a few of the previous stage's moves "
        "and one of its own at level 1, then learns only a move or two of its "
        "own, late. Its own moves are missing until you pick them. Evolving "
        "early gives up the rest of the previous stage's "
        "list. 8 of vanilla's stone and trade evolutions do this.\nExample: "
        "Politoed starts with Water Gun, Hypnosis, DoubleSlap and Perish "
        "Song, then learns Perish Song at 35 and Swagger at 51 — levels "
        "Poliwhirl learns Body Slam and Hydro Pump at.",
    fd.PATTERN_KEEP_LAST:
        "The evolved form starts with a few of the previous stage's moves "
        "and one of its own at level 1, then learns only the previous "
        "stage's last move. Its own move is missing until you pick it.\n"
        "Example: Gloom learns Petal Dance last, at 44. "
        "So does Vileplume, which learns nothing else after level 1 "
        "(Bellossom adds Solar Beam at 55).",
    fd.PATTERN_RESTRICTED:
        "The evolved form starts with a few moves at level 1 and learns "
        "nothing afterwards (7 of vanilla's stone evolutions; it can also "
        "keep the previous stage's late moves). Pick it where you want an evolution to stop learning "
        "moves.\nExample: Raichu knows Thunder "
        "Shock, Growl, Tail Whip and Thunderbolt at level 1 and learns "
        "nothing later.",
    fd.PATTERN_METAMORPHIC:
        "The evolved form has its own, unrelated list (vanilla's metamorphic "
        "evolutions, 16 of 184).\nExample: Tyrogue only knows Tackle; "
        "Hitmonlee, Hitmonchan and Hitmontop each have a list of their own. "
        "Huntail and Gorebyss do too, but learn at the same levels as each "
        "other. It starts from its current learnset "
        "(or empty); its own evolutions build on it.",
}

#: What a style does to the list: where the moves come from, when they are
#: learned, and what is left for the user to pick. Shown under every style in
#: the open dropdown and, for the one chosen, below it.
PATTERN_LINE = {
    fd.PATTERN_PROGRESSIVE:
        "Gets every move of the stage before. Those after its evolution "
        "level come later, by the rate you set (all of them if it evolves "
        "without a level).",
    fd.PATTERN_IDENTICAL:
        "Gets every move of the stage before, at the same levels.",
    fd.PATTERN_PARALLEL:
        "For branches: all evolutions in this style learn moves at the same "
        "levels, but most of the moves are each one's own. You pick those; "
        "where you pick none, the move of the stage before stays.",
    fd.PATTERN_SPLIT:
        "Gets the moves of the stage before up to its evolution level. After "
        "that the levels stay, but the moves are its own. You pick those; "
        "where you pick none, the move of the stage before stays.",
    fd.PATTERN_OWN_LATE:
        "Starts with the last few moves the stage before knew when it "
        "evolved, then learns only two more, late. Those two and one "
        "starting move are its own; they are missing until you pick them.",
    fd.PATTERN_KEEP_LAST:
        "Starts with the last few moves the stage before knew when it "
        "evolved, then learns only the last move of the stage before. One "
        "starting move is its own; it is missing until you pick it.",
    fd.PATTERN_RESTRICTED:
        "Starts with the last few moves the stage before knew when it "
        "evolved, then learns nothing more, unless you also keep late "
        "moves.",
    fd.PATTERN_METAMORPHIC:
        "Takes nothing from the stage before. Its list starts as the moves "
        "it has now, or empty, and you change it as you like.",
}

HOW_IT_WORKS = (
    "<h3>How this window works</h3>"
    "<p><b>1. Tick who you want to set up.</b> Click a name to tick just that "
    "Pokémon. Click “17 evolutions of …” to tick that whole branch. Use the "
    "boxes (or Ctrl-click and Shift-click) for any other set, and “Tick all” "
    "and “Untick all” for everyone.</p>"
    "<p><b>2. Choose how they learn.</b> The settings in the middle always "
    "belong to the ticked Pokémon and change all of them at once, straight "
    "away. “different” means they do not share that setting; choosing a "
    "value gives it to all of them. Then tick the next group and give it "
    "other settings: the first group keeps its own. The style decides where "
    "the moves come from; open the list to read what each one does. Only the "
    "settings the chosen style uses are shown:</p>"
    "<ul>"
    "<li><b>Rate (higher = later)</b>: how much later the moves come. × 1.00 "
    "keeps the levels of the stage before.</li>"
    "<li><b>Only delay moves after level</b>: moves up to this level are not "
    "delayed. It starts at the evolution level, or at 1 without one.</li>"
    "<li><b>Last move no later than level</b>: a level you set keeps the rate "
    "and squeezes only the last moves in. The starting value lowers the "
    "suggested rate instead.</li>"
    "<li><b>Starting moves known by level</b>: which moves it starts with, "
    "namely the last ones the stage before knows by this level. In Nincada "
    "style this is <b>Its own moves start after level</b>.</li>"
    "<li><b>Moves it starts with</b>: how many. In Politoed and Vileplume "
    "style one of them is its own.</li>"
    "<li><b>Also keep moves from level</b>: Raichu style can keep the late "
    "moves of the stage before.</li>"
    "<li><b>Early moves also known at level 1</b>: the first moves of the "
    "stage before are listed at level 1 too.</li>"
    "<li><b>At least this far apart (after Lv 1)</b>: moves that are too "
    "close together go later, and earlier only when the end leaves no "
    "room.</li>"
    "<li><b>Also keep the moves it has now</b>: moves it learns now that are "
    "not in the new list stay.</li>"
    "<li><b>Start from the moves it has now</b>: for Hitmonlee style; off "
    "starts with an empty list.</li>"
    "<li><b>Built from the moves of</b>: normally the stage before. If that "
    "one's planned moves differ from the ones it has now, you choose: “as "
    "planned here” uses the plan, “as it is now” makes it keep the moves it "
    "has and builds on those. It can also be another family member.</li>"
    "</ul>"
    "<p><b>Undo</b> takes back the last change, of settings or moves. "
    "<b>Reset the settings</b> gives the ticked Pokémon their starting "
    "settings and keeps the moves you changed.</p>"
    "<p><b>3. Check the planned moves.</b> Each column is one Pokémon, each "
    "number the level it learns that move at. Click a cell and type to change "
    "it (an empty cell adds the move), press Delete to remove the move, "
    "right-click for more. The colours are explained under the table. "
    "<b>Compare with the moves it has now</b> shows old and new levels side "
    "by side.</p>"
    "<p>A first stage keeps its own moves; the others are built from another "
    "member's planned moves. While <b>A move you change here also changes for "
    "the evolutions after it</b> is ticked, your change reaches them too; "
    "unticked, it stays on that Pokémon. Changes you made by hand are kept "
    "whatever settings you choose.</p>"
    "<p><b>Add…</b>, <b>Change level…</b>, <b>Replace…</b> and <b>Remove…</b> "
    "change one move on everyone ticked. The list of your changes appears "
    "below them; <b>Take back this one</b> and <b>Take back all listed</b> "
    "undo them there. Where a style has moves of its own, the places still to "
    "fill are listed under “Optional: moves of their own”: double-click one "
    "to pick the move. No move is ever picked for you.</p>"
    "<p><b>4. Apply.</b> The first Apply button takes only the ticked "
    "Pokémon, <b>Apply to the whole family</b> everyone except those you "
    "marked as an intentional difference. Their moves go to PorySuite's main "
    "window and this one stays open. They are unsaved until <b>Save All…</b> "
    "here, or File → Save All there, writes them to your game; F5 in the main "
    "window throws them away. Closing with changes left asks whether to apply "
    "them, keep them for later or throw them away.</p>"
    "<p><b>Example.</b> Click the second stage's name and set its rate to "
    "1.53. Click “evolutions of …” below it and set 1.70, or another style. "
    "Click “Apply to the whole family”.</p>"
    "<p><b>Where the starting values come from.</b> Every evolution starts "
    "as Progressive, vanilla's most common style. Rates, last levels and "
    "level-1 counts are measured from the vanilla game. A move a rate would "
    "push past the game's highest level is placed in order at the end (…, 98, "
    "99, 100). Vanilla only gives numbers: no move is copied from the "
    "Pokémon that used a slot in vanilla.</p>"
    "<h4>Styles</h4>"
    + "".join(f"<p><b>{fd.PATTERN_LABELS[k]}.</b> "
              f"{PATTERN_HELP[k].replace(chr(10), '<br>')}</p>"
              for k in fd.PATTERNS))

_MIXED = "different"
#: in "Built from the moves of": the stage before, with its present moves
_AS_IT_IS = "*now*"
_ALL = frozenset(fd.PATTERNS)
#: which styles use each setting
USED_BY = {
    "factor": frozenset(fd.DELAYED_PATTERNS),
    "delay_after": frozenset(fd.DELAYED_PATTERNS),
    "top_level": frozenset(fd.DELAYED_PATTERNS),
    "known_by": frozenset(fd.SMALL_PATTERNS + (fd.PATTERN_SPLIT,)),
    "start_count": frozenset(fd.SMALL_PATTERNS),
    "late_from": frozenset({fd.PATTERN_RESTRICTED}),
    "relearn": _ALL - frozenset(fd.SMALL_PATTERNS)
    - {fd.PATTERN_METAMORPHIC},
    "from_current": frozenset({fd.PATTERN_METAMORPHIC}),
    "build_from": _ALL - {fd.PATTERN_METAMORPHIC},
    "min_gap": _ALL - {fd.PATTERN_METAMORPHIC},
    "keep_own": _ALL - {fd.PATTERN_METAMORPHIC},
}


#: styles called after a vanilla Pokémon ("Raichu" alone reads as a species)
_NAMED_AFTER = frozenset(fd.PATTERN_SHORT) - {fd.PATTERN_PROGRESSIVE,
                                              fd.PATTERN_IDENTICAL}


def _wrap(tip: str) -> str:
    """Hover text in lines a screen has room for (Qt breaks none itself)."""
    return "\n".join(textwrap.fill(line, 80) for line in tip.split("\n"))


class _FamilyTree(QTreeWidget):
    """The family with tick boxes. Clicking a name reports it (with the
    keyboard modifiers); clicking a box reports the box."""

    def __init__(self, owner):
        super().__init__()
        self._owner = owner
        self._press = None

    def _box_hit(self, it, pos) -> bool:
        """*pos* is on or left of the box (a generous target)."""
        if self.columnAt(pos.x()) != 0:
            return False
        r = self.visualItemRect(it)
        w = self.style().pixelMetric(
            QStyle.PixelMetric.PM_IndicatorWidth, None, self)
        return r.left() <= pos.x() <= r.left() + w + 6

    def mousePressEvent(self, ev):
        it = self.itemAt(ev.pos())
        if it is None or ev.button() != Qt.MouseButton.LeftButton \
                or ev.pos().x() < self.visualItemRect(it).left():
            super().mousePressEvent(ev)      # empty space, the fold arrows
            return
        self._press = (self._box_hit(it, ev.pos()), ev.modifiers())
        self.setCurrentItem(it)
        box, mods = self._press
        self._owner.row_clicked(
            it.data(0, _ROLE), toggle=box
            or bool(mods & Qt.KeyboardModifier.ControlModifier),
            extend=not box and bool(mods & Qt.KeyboardModifier.ShiftModifier))

    def mouseDoubleClickEvent(self, ev):
        self.mousePressEvent(ev)             # two quick clicks are two clicks

    def mouseReleaseEvent(self, ev):
        if self._press is None:
            super().mouseReleaseEvent(ev)
        self._press = None

    def mouseMoveEvent(self, ev):
        if self._press is None:
            super().mouseMoveEvent(ev)

    def keyPressEvent(self, ev):
        it = self.currentItem()
        if ev.key() == Qt.Key.Key_Space and it is not None:
            self._owner.row_clicked(it.data(0, _ROLE), toggle=True)
            return
        super().keyPressEvent(ev)


class _FrozenFirstColumn(QTableView):
    """The table's first column, laid over it so the move names stay put
    when the table scrolls sideways."""

    def __init__(self, table: QTableWidget):
        super().__init__(table)
        self._table = table
        self.setModel(table.model())
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFrameShape(QTableView.Shape.NoFrame)
        self.setWordWrap(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(
            table.verticalHeader().defaultSectionSize())
        self.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed)
        off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self.setHorizontalScrollBarPolicy(off)
        self.setVerticalScrollBarPolicy(off)
        for view in (self, table):
            view.setVerticalScrollMode(
                QAbstractItemView.ScrollMode.ScrollPerPixel)
        table.verticalScrollBar().valueChanged.connect(
            self.verticalScrollBar().setValue)
        self.verticalScrollBar().valueChanged.connect(
            table.verticalScrollBar().setValue)
        table.horizontalHeader().sectionResized.connect(
            lambda *_: self._place())
        table.installEventFilter(self)
        for c in range(1, table.columnCount()):
            self.setColumnHidden(c, True)
        self._place()

    def _place(self) -> None:
        t = self._table
        w, h = t.columnWidth(0), t.horizontalHeader().height()
        self.horizontalHeader().setFixedHeight(h)
        self.setColumnWidth(0, w)
        f = t.frameWidth()
        self.setGeometry(f, f, w, h + t.viewport().height())
        self.raise_()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Show,
                         QEvent.Type.LayoutRequest):
            QTimer.singleShot(0, self._place)
        return super().eventFilter(obj, ev)


class _StyleDelegate(QStyledItemDelegate):
    """The open style list: each name with what the style does under it, so
    styles can be compared before one is picked."""
    WIDTH, PAD = 480, 6

    def _parts(self, option, index):
        """(name, its height, what it does, the wrapped height of that)."""
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        line = PATTERN_LINE.get(index.data(Qt.ItemDataRole.UserRole), "")
        fm = option.fontMetrics
        room = QRect(0, 0, self.WIDTH - 4 * self.PAD, 1000)
        return name, fm.height(), line, fm.boundingRect(
            room, int(Qt.TextFlag.TextWordWrap), line).height()

    def sizeHint(self, option, index):
        _name, top, _line, below = self._parts(option, index)
        return QSize(self.WIDTH, top + below + 2 * self.PAD)

    def paint(self, painter, option, index):
        name, top, line, below = self._parts(option, index)
        on = bool(option.state & QStyle.StateFlag.State_Selected)
        pal = option.palette
        painter.save()
        painter.fillRect(option.rect, pal.highlight() if on else pal.base())
        ink = (pal.highlightedText() if on else pal.text()).color()
        x, y = option.rect.x() + self.PAD, option.rect.y() + self.PAD
        bold = QFont(option.font)
        bold.setBold(True)
        painter.setFont(bold)
        painter.setPen(ink)
        wide = self.WIDTH - 4 * self.PAD
        painter.drawText(QRect(x, y, wide, top),
                         int(Qt.AlignmentFlag.AlignVCenter), name)
        painter.setFont(option.font)
        ink.setAlphaF(0.8)
        painter.setPen(ink)
        painter.drawText(QRect(x, y + top, wide, below),
                         int(Qt.TextFlag.TextWordWrap), line)
        painter.restore()


class _LevelDelegate(QStyledItemDelegate):
    """Typing a number into a cell sets (or adds) that move's level."""

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner

    def createEditor(self, parent, _option, index):
        sp, mv = self._owner._at(index.row(), index.column())
        if sp is None or mv is None:
            return None
        box = QLineEdit(parent)
        box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.setValidator(QIntValidator(
            0, self._owner.design.limits.max_level or 255, box))
        return box

    def setEditorData(self, box, index):
        levels = self._owner._levels(
            *self._owner._at(index.row(), index.column()))
        box.setText(str(max(levels)) if levels else "")
        box.selectAll()

    def setModelData(self, box, _model, index):
        sp, mv = self._owner._at(index.row(), index.column())
        if sp is not None and mv is not None and box.text().isdigit():
            self._owner.typed_level(sp, mv, int(box.text()))


class _TickedMoveDialog(QDialog):
    """Change one move on every ticked Pokémon that learns it: pick the move
    from the ones they learn, then what to do with it."""

    def __init__(self, owner, title: str, verb: str,
                 known: Sequence[Tuple[str, int]], who: int, move: str,
                 kind: str, new_combo: Optional[QComboBox] = None):
        super().__init__(owner)
        self.setWindowTitle(title)
        self.kind = kind
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"On {owner.names_text(owner.ticked, 3)}:"))
        form = QFormLayout()
        lay.addLayout(form)
        self.old = QComboBox()
        for mv, n in known:
            self.old.addItem(owner.move_label(mv) + (
                f"  ({n} of {who})" if who > 1 else ""), mv)
        # Only a move the user pointed at is filled in, never a guess.
        self.old.setPlaceholderText("Pick a move")
        self.old.setCurrentIndex(self.old.findData(move) if move else -1)
        install_scroll_guard(self.old)
        form.addRow(verb, self.old)
        self.new, self.level = new_combo, None
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel)
        if new_combo is not None:
            form.addRow("With:", new_combo)
            new_combo.setFocus()
        elif kind == fd.OP_LEVEL:
            self.level = QSpinBox()
            self.level.setRange(0, owner.design.limits.max_level or 255)
            install_scroll_guard(self.level)
            form.addRow("New level:", self.level)

            def show_level(*_):
                if self.old.currentData():
                    self.level.setValue(owner.level_of(
                        str(self.old.currentData())))
                self.level.selectAll()
            self.old.currentIndexChanged.connect(show_level)
            show_level()
            self.level.setFocus()
        need_a_move(self.old if new_combo is None else new_combo,
                    box.button(QDialogButtonBox.StandardButton.Ok),
                    lambda: picked_move(self.old) and (
                        "x" if new_combo is None else picked_move(new_combo)),
                    also=self.old)
        if self.old.currentIndex() < 0:
            self.old.setFocus()
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def op(self) -> fd.Op:
        mv = str(self.old.currentData())
        if self.kind == fd.OP_REPLACE:
            return fd.Op(self.kind, mv, new_move=picked_move(self.new))
        if self.kind == fd.OP_LEVEL:
            return fd.Op(self.kind, mv, level=self.level.value())
        return fd.Op(self.kind, mv)


class FamilyLearnsetDesigner(QDialog):
    """See the module docstring."""

    def __init__(self, parent, design: fd.FamilyDesign, *,
                 names: Optional[Dict[str, str]] = None,
                 icon_for: Optional[Callable[[str], object]] = None,
                 move_label: Optional[Callable[[str], str]] = None,
                 move_types: Optional[Dict[str, str]] = None,
                 describe_move: Optional[Callable[[str], str]] = None,
                 move_combo: Optional[Callable[[str], QComboBox]] = None,
                 moves: Sequence[str] = (), config=None,
                 on_apply: Optional[Callable[[List], bool]] = None,
                 on_save: Optional[Callable[[str], bool]] = None,
                 start: str = ""):
        super().__init__(parent)
        _INK.use(self.palette().window().color().lightness() < 128)
        self.design = design
        self._names = names or {}
        self._icon_for = icon_for
        self._move_label = move_label
        self._move_types = move_types or {}
        self._describe = describe_move
        self._move_combo = move_combo
        self._moves = list(moves)
        self._config = config
        self._on_apply = on_apply
        self._on_save = on_save
        #: applied here, not yet written to the game's files
        self._unsaved: set = set()
        #: remember the changes made since the last Apply (the user's
        #: answer when the window closed)
        self.keep_design = False
        self.members: List[str] = list(design.members)
        design.display_names = {m: self.name(m) for m in self.members}
        #: the ticked Pokémon: the one selection of the window. Starts as
        #: the first evolution, so the settings are on show.
        #: *start*, or for a first stage the evolution after it.
        self.ticked: List[str] = [next(
            (m for m in [start, *self.members]
             if design.parent.get(m) is not None), self.members[0])]
        self._last = self.ticked[0]        # where a Shift-click starts
        self.proposals: Dict[str, fd.Proposal] = {}
        #: per species: slots its style leaves for a move of its own
        self.slots: Dict[str, List[fd.Slot]] = {}
        self.row_moves: List[Tuple[str, bool]] = []   # (move, current-only)
        self._loading = False
        self.table: Optional[QTableWidget] = None
        self._undo: List[Tuple[object, Dict, Dict, str]] = []
        #: a setting just changed: (its key, whose, the lists before it)
        self._watch: Optional[Tuple] = None
        #: the undo step it belongs to, and the lists before that step
        self._base: Tuple = (None, {})
        self._undo_time = 0.0
        self._stored = design.to_dict()
        #: what each column was when the window opened or was last applied
        self._opened: Dict[str, List] = {}
        self._again = design.was_stored
        #: the user has a plan here (a stored one, or changes made now);
        #: until then the lists are only suggestions
        self._own = design.was_stored
        self.setWindowTitle("Plan the family's level-up moves")
        # As big as the screen allows, its title bar and the taskbar counted:
        # the Apply buttons are at the bottom and must never be off it.
        room = self.screen().availableGeometry()
        self.resize(min(1700, room.width() - 24),
                    min(1000, room.height() - 60))
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)

        lay = QVBoxLayout(self)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.addWidget(self._build_who())
        split.addWidget(self._build_how())
        split.addWidget(self._build_result())
        for i, stretch in enumerate((0, 0, 1)):
            split.setStretchFactor(i, stretch)
        split.setSizes([440, 330, 630])
        lay.addWidget(split, 1)
        lay.addLayout(self._build_bottom())

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.refresh)
        _log.info("==== opened: %s", ", ".join(self.members))
        for (_p, c), link in design.links.items():
            _log.info("  %s: %s", c, link.to_dict())
        self.refresh()
        self._opened = {m: self.proposals[m].pairs for m in self.members}
        self.tree.setCurrentItem(self._rows_of[self.ticked[0]])
        self.tree.setFocus()

    # ── building ────────────────────────────────────────────────────────
    @staticmethod
    def _button(text: str, tip: str, fn) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(_wrap(tip))
        b.setAutoDefault(False)            # Enter in a box never presses it
        b.clicked.connect(lambda *_: fn())
        return b

    @staticmethod
    def _step(text: str) -> QLabel:
        lbl = QLabel(f"<b style='font-size: 11pt'>{text}</b>")
        lbl.setTextFormat(Qt.TextFormat.RichText)
        return lbl

    def _build_who(self) -> QWidget:
        w = QWidget()
        w.setMinimumWidth(300)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.addWidget(self._step("1. Tick who to set up"))
        hint = QLabel("Click a name to tick only that one. Use the boxes to "
                      "tick several.")
        hint.setWordWrap(True)
        hint.setStyleSheet(_INK.hint)
        lay.addWidget(hint)
        row = QHBoxLayout()
        self.all_btn = self._button(
            "Tick all", "Tick the whole family.",
            lambda: self.tick(self.members))
        self.none_btn = self._button("Untick all", "Clear every tick.",
                                     lambda: self.tick([]))
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        row.addStretch(1)
        lay.addLayout(row)
        t = self.tree = _FamilyTree(self)
        t.setColumnCount(3)
        t.setHeaderLabels(["Pokémon", "How it learns", "State"])
        for i, tip in enumerate((
                "Indented under the Pokémon it evolves from.",
                "Its style and rate, as set in the middle.",
                "“planned”: different from what it learns now, not applied. "
                "“applied”: in PorySuite's main window, waiting for File → "
                "Save All.\n"
                "⚠ something to check "
                "(hover it).")):
            t.headerItem().setToolTip(i, _wrap(tip))
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setIndentation(14)
        t.setIconSize(QSize(24, 24))
        hh = t.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for c in (0, 2):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        #: species -> its row; parent species -> its "N evolutions" row
        self._rows_of: Dict[str, QTreeWidgetItem] = {}
        self._branch_of: Dict[str, QTreeWidgetItem] = {}
        for r in self.design.roots:
            self._add_member(r, t.invisibleRootItem())
        t.expandAll()
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self._tree_menu)
        lay.addWidget(t, 1)
        return w

    def _add_member(self, sp: str, under: QTreeWidgetItem) -> None:
        it = QTreeWidgetItem(under, [self.name(sp)])
        it.setData(0, _ROLE, (sp,))
        icon = self.icon(sp)
        if icon is not None and not icon.isNull():
            it.setIcon(0, icon)
        it.setCheckState(0, Qt.CheckState.Unchecked)
        self._rows_of[sp] = it
        kids = self.design.children[sp]
        if len(kids) > 1:
            it = QTreeWidgetItem(
                it, [f"{len(kids)} evolutions of {self.name(sp)}"])
            it.setData(0, _ROLE, tuple(kids))
            it.setCheckState(0, Qt.CheckState.Unchecked)
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            it.setToolTip(0, _wrap(f"Ticks all {len(kids)} evolutions of "
                             f"{self.name(sp)} at once."))
            it.setFirstColumnSpanned(True)
            self._branch_of[sp] = it
        for k in kids:
            self._add_member(k, it)

    def _spin(self, key: str, spin, low, high) -> QWidget:
        """Register *spin* as the setting *key* (range *low*..*high*)."""
        spin.setRange(low, high)
        spin.setProperty("low", low)
        spin.setProperty("special", spin.specialValueText())
        install_scroll_guard(spin)
        spin.valueChanged.connect(lambda v: self._spun(key, spin, v))
        spin.installEventFilter(self)
        spin.lineEdit().installEventFilter(self)
        self.boxes[key] = spin
        return spin

    def eventFilter(self, obj, ev):
        """Clicking into a number selects all of it, so typing replaces it
        (typing 1.70 over 1.53 must never give 1.17)."""
        if self.table is not None and obj is self.table:
            if ev.type() == QEvent.Type.KeyPress and ev.key() in (
                    Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
                sp, mv = self._at(self.table.currentRow(),
                                  self.table.currentColumn())
                if sp is not None and mv is not None:
                    self.remove_move(sp, mv)
                return True
            return super().eventFilter(obj, ev)
        spin = obj if isinstance(obj, QAbstractSpinBox) else obj.parent()
        if ev.type() == QEvent.Type.FocusIn:
            QTimer.singleShot(0, spin.selectAll)
        elif ev.type() == QEvent.Type.MouseButtonDblClick and obj is not spin:
            spin.selectAll()
            return True
        return super().eventFilter(obj, ev)

    def _build_how(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.addWidget(self._step("2. Choose how they learn"))
        self.p_title = QLabel()
        self.p_title.setWordWrap(True)
        self.p_title.setTextFormat(Qt.TextFormat.RichText)
        self.p_title.setAlignment(Qt.AlignmentFlag.AlignTop)
        # Always room for its longest usual text, so the settings below do
        # not jump up and down with the ticks.
        self.p_title.setMinimumHeight(
            4 * self.p_title.fontMetrics().lineSpacing() + 4)
        lay.addWidget(self.p_title)
        cap = self.design.limits.max_level or 255
        self.boxes: Dict[str, QWidget] = {}
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.style_box = QComboBox()
        for k in fd.PATTERNS:
            self.style_box.addItem(fd.PATTERN_LABELS[k], k)
            self.style_box.setItemData(self.style_box.count() - 1,
                                       PATTERN_HELP[k],
                                       Qt.ItemDataRole.ToolTipRole)
        view = self.style_box.view()
        self.style_box.setItemDelegate(_StyleDelegate(self.style_box))
        view.setMinimumWidth(_StyleDelegate.WIDTH)
        self.style_box.setPlaceholderText(_MIXED)
        self.style_box.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        install_scroll_guard(self.style_box)
        self.style_box.currentIndexChanged.connect(self._style_picked)
        self.style_lbl = QLabel("Style:")
        self.form.addRow(self.style_lbl)
        self.form.addRow(self.style_box)
        self.style_line = QLabel()
        self.style_line.setWordWrap(True)
        self.style_line.setStyleSheet(_INK.hint)
        self.form.addRow(self.style_line)
        rate = QDoubleSpinBox()
        rate.setSingleStep(0.05)
        rate.setPrefix("× ")
        self.form.addRow("Rate (higher = later):",
                         self._spin("factor", rate, 0.5, 10.0))
        self.example = QLabel()
        self.example.setWordWrap(True)
        self.example.setStyleSheet(_INK.hint)
        self.example.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.example.setMinimumHeight(      # as p_title: nothing jumps
            3 * self.example.fontMetrics().lineSpacing() + 2)
        self.form.addRow(self.example)
        self.form.addRow("Only delay moves after level:",
                         self._spin("delay_after", QSpinBox(), 1, cap))
        top = QSpinBox()
        top.setSpecialValueText("No limit")
        self.form.addRow("Last move no later than level:",
                         self._spin("top_level", top, 0, cap))
        self.form.addRow("Starting moves known by level:",
                         self._spin("known_by", QSpinBox(), 1, cap))
        self.form.addRow("Moves it starts with:",
                         self._spin("start_count", QSpinBox(), 1, 10))
        late = QSpinBox()
        late.setSpecialValueText("None")
        self.form.addRow("Also keep moves from level:",
                         self._spin("late_from", late, 0, cap))
        self.form.addRow("Early moves also known at level 1:",
                         self._spin("relearn", QSpinBox(), 0, 10))
        own = self.boxes["from_current"] = QCheckBox(
            "Start from the moves it has now")
        own.setToolTip(_wrap("On: its own list starts as the moves it has "
                       "now. Off: it starts empty and you add its moves."))
        own.clicked.connect(lambda on: self._box_clicked("from_current", on))
        self.form.addRow(own)
        gap = QSpinBox()
        gap.setSpecialValueText("Off")
        self.form.addRow("At least this far apart (after Lv 1):",
                         self._spin("min_gap", gap, 0, 20))
        kept = self.boxes["keep_own"] = QCheckBox(
            "Also keep the moves it has now")
        kept.setToolTip(_wrap(
            "On: moves it learns now that are not in the new list stay, at "
            "their levels (bold in the table). Off: they go."))
        kept.clicked.connect(lambda on: self._box_clicked("keep_own", on))
        self.form.addRow(kept)
        src = self.boxes["build_from"] = QComboBox()
        src.setPlaceholderText(_MIXED)
        src.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        install_scroll_guard(src)
        src.currentIndexChanged.connect(self._source_picked)
        self.src_lbl = QLabel("Built from the moves of:")
        self.form.addRow(self.src_lbl)
        self.form.addRow(src)
        lay.addLayout(self.form)
        row = QHBoxLayout()
        self.undo_btn = self._button(
            "Undo", "Take back the last change made in this window "
            "(settings or moves).", self.undo)
        self.undo_btn.setShortcut(QKeySequence.StandardKey.Undo)
        self.defaults_btn = self._button(
            "Reset the settings",
            "Give the ticked Pokémon the settings every evolution starts "
            "with: Progressive, with vanilla's typical rate and levels. "
            "Moves you added, replaced or removed stay.", self._defaults)
        row.addWidget(self.undo_btn)
        row.addWidget(self.defaults_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.p_warn = QLabel()
        self.p_warn.setWordWrap(True)
        self.p_warn.setStyleSheet(_INK.warn)
        lay.addWidget(self.p_warn)
        self.p_note = QLabel()
        self.p_note.setWordWrap(True)
        self.p_note.setStyleSheet(_INK.warn)
        lay.addWidget(self.p_note)
        self.p_moves_lbl = QLabel()
        self.p_moves_lbl.setWordWrap(True)
        lay.addWidget(self.p_moves_lbl)
        grid = QGridLayout()
        self.p_add = self._button(
            "Add…", "Add one move, at a level you choose, to every ticked "
            "Pokémon.", lambda: self.add_move(self.ticked))
        self.p_level = self._button(
            "Change level…", "Set one move's level on every ticked Pokémon "
            "that learns it.", lambda: self.change_ticked(fd.OP_LEVEL))
        self.p_swap = self._button(
            "Replace…", "Swap one move for another on every ticked Pokémon "
            "that learns it.", lambda: self.change_ticked(fd.OP_REPLACE))
        self.p_take = self._button(
            "Remove…", "Take one move away from every ticked Pokémon that "
            "learns it.", lambda: self.change_ticked(fd.OP_REMOVE))
        for i, b in enumerate((self.p_add, self.p_level, self.p_swap,
                               self.p_take)):
            grid.addWidget(b, i // 2, i % 2)
        lay.addLayout(grid)
        self.p_ops_lbl = QLabel("Moves you changed by hand (pick one to take it back):")
        lay.addWidget(self.p_ops_lbl)
        self.p_ops = QListWidget()
        self.p_ops.setToolTip(_wrap(
            "Your changes to the ticked Pokémon, kept whatever settings you "
            "choose. Amber: it no longer finds its move and does nothing "
            "until it does."))
        self.p_ops.currentRowChanged.connect(
            lambda r: self.p_drop.setEnabled(r >= 0))
        lay.addWidget(self.p_ops)
        row = QHBoxLayout()
        self.p_drop = self._button(
            "Take back this one", "Drop the change picked in the list; the "
            "move goes back to what the settings make.", self._drop_op)
        self.p_drop.setEnabled(False)
        self.p_drop_all = self._button(
            "Take back all listed", "Drop every change in this list: the ticked "
            "Pokémon go back to exactly what the settings make.",
            self._drop_all)
        row.addWidget(self.p_drop)
        row.addWidget(self.p_drop_all)
        row.addStretch(1)
        lay.addLayout(row)
        self.p_slots_lbl = QLabel()
        self.p_slots_lbl.setWordWrap(True)
        lay.addWidget(self.p_slots_lbl)
        self.p_slots = QListWidget()
        self.p_slots.setToolTip(_wrap(
            "Where this style, going by the vanilla Pokémon it is named "
            "after, has a move of its own. Double-click one to pick the "
            "move. Leave any you like as they are."))
        self.p_slots.itemDoubleClicked.connect(
            lambda it: self.pick_slot(*it.data(_ROLE)))
        lay.addWidget(self.p_slots)
        lay.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setMinimumWidth(320)
        area.setWidget(w)
        return area

    def _build_result(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(self._step("3. Check the planned moves"))
        row.addStretch(1)
        self.compare = QCheckBox("Compare with the moves it has now")
        self.compare.setToolTip(_wrap(
            "Show the level now and the new one (“25 → 30”) wherever they "
            "differ, and list the moves it would lose (struck out)."))
        self.compare.toggled.connect(lambda *_: (self._fill_legend(),
                                                 self.regenerate()))
        row.addWidget(self.compare)
        how = self._button("How it works…", "A step-by-step explanation, and "
                           "every style with its vanilla example.", self._how)
        row.addWidget(how)
        lay.addLayout(row)
        hint = QLabel("The number is the level it learns the move at. "
                      "Click a cell and type to change it (an empty cell "
                      "adds the move, Delete removes it); right-click for "
                      "more.")
        hint.setWordWrap(True)
        hint.setStyleSheet(_INK.hint)
        lay.addWidget(hint)
        self.p_pass = QCheckBox(
            "A move you change here also changes for the evolutions after it")
        self.p_pass.setChecked(True)
        self.p_pass.setToolTip(_wrap(
            "On: a level you type, or a move you add, replace or remove, is "
            "passed on to the Pokémon built on that one, at the levels their "
            "own settings make. Off: it stays on that Pokémon only. Counts "
            "for the changes you make from now on."))
        self.p_pass.clicked.connect(lambda *_: self._fill_how())
        lay.addWidget(self.p_pass)
        lay.addWidget(self._build_table(), 1)
        self.legend = QLabel()
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet(_INK.hint)
        self._fill_legend()
        lay.addWidget(self.legend)
        return w

    _COMPARE_KEY = (" · green background: differs from now · “25 → 30” "
                    "learned at 25 now, at 30 in the plan, one number: no change · "
                    "“new → 30” not learned now · “✕” learned now, not in "
                    "the plan")

    def _fill_legend(self) -> None:
        than = "now" if self.compare.isChecked() else "the stage before"
        self.legend.setText(
            "Move names have their type's colour. Levels: "
            f"<i style='color:{_INK.amber.name()}'>amber</i> later than "
            f"{than} · "
            f"<i style='color:{_INK.blue.name()}'>blue</i> earlier · "
            f"<b style='color:{_INK.green.name()}'>green</b> changed by you · "
            f"<span style='background:{_INK.slot_bg.name()};"
            f"color:{_INK.slot_fg.name()}'>&nbsp;purple&nbsp;</span> pick a "
            "move of its own here · <span style='background:#7f1d1d;"
            "color:#eceff1'>&nbsp;red&nbsp;</span> above the highest level · "
            "“1, 5” known from the start and learned again at 5"
            f"<span>{self._COMPARE_KEY if self.compare.isChecked() else ''}"
            "</span>")

    def _build_table(self) -> QTableWidget:
        t = self.table = QTableWidget(0, 1 + len(self.members))
        t.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                          | QAbstractItemView.EditTrigger.AnyKeyPressed
                          | QAbstractItemView.EditTrigger.EditKeyPressed)
        t.setItemDelegate(_LevelDelegate(self))
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setIconSize(QSize(28, 28))
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(22)
        t.setWordWrap(False)
        t.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel)
        hh = t.horizontalHeader()
        hh.setHighlightSections(False)
        t.setColumnWidth(0, 150)
        head = QTableWidgetItem("Move")
        head.setToolTip(_wrap("Each row is one move; each cell, the level that "
                        "Pokémon learns it at."))
        t.setHorizontalHeaderItem(0, head)
        for i, m in enumerate(self.members, start=1):
            it = QTableWidgetItem()          # text: _fill_table
            icon = self.icon(m)
            if icon is not None and not icon.isNull():
                it.setIcon(icon)
            t.setHorizontalHeaderItem(i, it)
            t.setColumnWidth(i, 112)
        hh.setMinimumHeight(44)
        t.installEventFilter(self)
        hh.sectionClicked.connect(self._header_clicked)
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self._menu)
        self._frozen = _FrozenFirstColumn(t)
        return t

    def _header_tip(self, m: str) -> str:
        p = self.design.source(m)
        text = (f"{self.name(m)} starts the family: its own moves, with your "
                "changes. Every later stage is built from them."
                if p is None else
                f"{self.name(m)} has a list of its own: nothing comes from "
                f"{self.name(p)}. Its evolutions are built from it."
                if self._link(m).pattern == fd.PATTERN_METAMORPHIC else
                f"{self.name(m)} is built from {self.name(p)}'s moves in this "
                "table, not from the moves it has now.")
        return text + "\n\nClick to tick only this Pokémon."

    def _build_bottom(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.status = QLabel()
        self.status.setWordWrap(True)
        row.addWidget(self.status, 1)
        tip = (" in PorySuite's main window as unsaved changes. File → "
               "Save there writes them to your game, F5 throws them away. "
               "This window stays open.")
        self.apply_btn = self._button(
            "", "Put only the ticked Pokémon's moves" + tip,
            lambda: self.apply(self.ticked))
        self.apply_all_btn = self._button(
            "Apply to the whole family",
            "Put everyone's moves" + tip + " Pokémon whose level-up moves "
            "you marked as an intentional difference are left out.",
            lambda: self.apply([m for m in self.members
                                if not self.intentional(m)]))
        self.save_btn = self._button(
            "Save All…", "Write everything that is unsaved in PorySuite to "
            "your game's files (the same as File → Save All). Greyed out "
            "until something is applied here.", self.save)
        close = self._button("Close", "Close this window. If you changed "
                             "settings here, it asks whether to remember "
                             "them.", self.reject)
        for b in (self.apply_btn, self.apply_all_btn, self.save_btn, close):
            row.addWidget(b)
        return row

    # ── helpers ─────────────────────────────────────────────────────────
    def name(self, sp: str) -> str:
        n = self._names.get(sp) or self.design.view.name(sp)
        return n.title() if n.isupper() else n

    def icon(self, sp: str):
        try:
            return self._icon_for(sp) if self._icon_for else None
        except Exception:
            return None

    def move_label(self, mv: str) -> str:
        if self._move_label is not None:
            try:
                return self._move_label(mv)
            except Exception:
                pass
        return fd.fb.move_name(mv)

    def move_tip(self, mv: str) -> str:
        if self._describe is None:
            return ""
        try:
            return self._describe(mv) or ""
        except Exception:
            return ""

    def colours(self, mv: str):
        kind = self._move_types.get(mv)
        if not kind:
            return None, None
        from ui.delegates.move_label_delegate import type_colours
        return type_colours(str(kind))

    def intentional(self, sp: str) -> bool:
        from core import family_balance as fb
        return bool(self._config is not None
                    and self._config.is_intentional(sp, fb.F_LEVEL_UP))

    def can_write(self, sp: str) -> bool:
        """The game's table has, or has room for, a list for *sp*."""
        lim = self.design.limits.level_up_species
        return lim is None or sp in lim

    def ask_move(self, title: str, level: int, move: str, *,
                 note: str = "", ask_level: bool = True, ask_move: bool = True):
        dlg = MoveEntryDialog(self, title, level=level, move=move,
                              max_level=self.design.limits.max_level,
                              move_combo=self._move_combo, moves=self._moves,
                              label=self.move_label, note=note,
                              ask_level=ask_level,
                              ask_move=ask_move)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return dlg.value()

    def names_text(self, species: Sequence[str], most: int = 4) -> str:
        return ", ".join(self.name(m) for m in species[:most]) + (
            f" and {len(species) - most} more" if len(species) > most else "")

    # ── the ticks ───────────────────────────────────────────────────────
    def tick(self, species: Sequence[str]) -> None:
        """Tick exactly *species*."""
        want = set(species)
        self.ticked = [m for m in self.members if m in want]
        self._show_ticks()

    def row_clicked(self, species: Sequence[str], *, toggle: bool = False,
                    extend: bool = False) -> None:
        """A row's name (*species* only) or box (*toggle*: add or take away)
        was clicked; *extend*: everyone from the last one clicked to it."""
        now = set(self.ticked)
        if extend:
            i, j = (self.members.index(x) for x in (self._last, species[-1]))
            self.tick(self.members[min(i, j):max(i, j) + 1])
            return
        if toggle:
            self.tick(now - set(species) if set(species) <= now
                      else now | set(species))
        else:
            self.tick(species)
        self._last = species[0]
        if species[0] in self.ticked and not toggle:
            self.show_column(species[0])

    def show_column(self, sp: str) -> None:
        """Bring *sp*'s column into view."""
        t = self.table
        col = 1 + self.members.index(sp)
        left = t.columnViewportPosition(col) - t.columnWidth(0)
        over = t.columnViewportPosition(col) + t.columnWidth(col) \
            - t.viewport().width()
        bar = t.horizontalScrollBar()
        if left < 0 or over > 0:           # the names cover the left edge
            bar.setValue(bar.value() + (left if left < 0
                                        else min(over, left)))

    def _show_ticks(self) -> None:
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        now = set(self.ticked)
        for m, it in self._rows_of.items():
            it.setCheckState(0, on if m in now else off)
            for c in range(3):
                it.setBackground(c, QBrush(_ROW_BG) if m in now else QBrush())
        for p, it in self._branch_of.items():
            n = sum(k in now for k in self.design.children[p])
            it.setCheckState(0, off if not n else on
                             if n == len(self.design.children[p])
                             else Qt.CheckState.PartiallyChecked)
        for i, m in enumerate(self.members, start=1):
            it = self.table.horizontalHeaderItem(i)
            f = it.font()
            f.setBold(m in now)
            it.setFont(f)
            it = self.table.item(ROW_STYLE, i)
            if it is not None:
                it.setBackground(_TICK_BG if m in now else _INFO_BG)
        self._fill_how()
        self._fill_bottom()

    def targets(self) -> List[str]:
        """The ticked Pokémon that have settings (not a first stage)."""
        return [m for m in self.ticked if self.design.parent[m] is not None]

    def _link(self, sp: str) -> fd.LinkPlan:
        return self.design.links[(self.design.parent[sp], sp)]

    # ── refresh ─────────────────────────────────────────────────────────
    def regenerate(self) -> None:
        self._timer.start()

    def refresh(self) -> None:
        self._timer.stop()
        self.proposals = self.design.generate()
        self.slots = {m: self.design.open_slots(m, self.proposals)
                      for m in self.members}
        self._log_columns()
        self._fill_table()
        self._fill_tree()
        self._show_ticks()
        if self._watch is not None:
            (key, users, was), self._watch = self._watch, None
            what = self._SETTING_NAMES[key]
            self._say(f"{self.names_text(users, 2)}: {what} changed. "
                      + (self._side_effects(users, None, was)
                         or "No level changed."), _INK.green)

    def _log_columns(self) -> None:
        """What each column came out as, and how much of it is still at its
        parent's level."""
        for m in self.members:
            prop, p = self.proposals[m], self.design.source(m)
            own = {x for x in prop.pairs if x[0] > 1}
            same = len(own & set(self.proposals[p].pairs)) if p else 0
            _log.debug("  column %s%s: %s", m,
                       f" ({same} of {len(own)} same as {p})" if p else "",
                       " ".join(f"{lv}:{mv}" for lv, mv in prop.pairs))

    def _rows(self) -> List[Tuple[str, bool]]:
        """A row per move, ordered by the earliest level after 1 that any
        member learns it at (moves only ever known at level 1 come first),
        then by first appearance."""
        key: Dict[str, Tuple[int, int]] = {}
        order = 0
        for m in self.members:
            for e in self.proposals[m].entries:
                order += 1
                lvl = e.level if e.level > 1 else 10 ** 6
                old = key.get(e.move)
                if old is None:
                    key[e.move] = (lvl, order)
                elif lvl < old[0]:
                    key[e.move] = (lvl, old[1])
        rows = [(mv, False) for mv in sorted(
            key, key=lambda mv: ((0, key[mv][1]) if key[mv][0] == 10 ** 6
                                 else (key[mv][0], key[mv][1])))]
        if self.compare.isChecked():
            gone: List[str] = []
            for m in self.members:
                for _lv, mv in self.design.now(m):
                    if mv not in key and mv not in gone:
                        gone.append(mv)
            rows += [(mv, True) for mv in gone]
        return rows

    def style_text(self, sp: str) -> str:
        """``Progressive ×1.53``, or what is in force instead of the rate."""
        link = self._link(sp)
        text = fd.PATTERN_SHORT[link.pattern]
        if link.pattern in _NAMED_AFTER:
            text += " style"
        if link.pattern in fd.DELAYED_PATTERNS:
            used = self.proposals[sp].used_rate
            text += f" ×{used or link.delay():.2f}"
            if link.top_level and (link.top_exact or used is not None):
                text += f" to {link.top_level}"
        if link.min_gap and link.pattern in USED_BY["min_gap"]:
            text += f", {link.min_gap} apart"
        if link.build_from and link.pattern in USED_BY["build_from"]:
            text += f", from {self.name(self.design.source(sp))}"
        return text

    def _fill_tree(self) -> None:
        for m, it in self._rows_of.items():
            prop = self.proposals[m]
            root = self.design.parent[m] is None
            it.setText(1, "its own moves" if root else self.style_text(m))
            it.setToolTip(1, _wrap(prop.basis))
            if not self.can_write(m):
                text, tip = "no room", ("The game's level-up learnset table "
                                        "has no room for it, so its moves "
                                        "cannot be applied.")
            elif self.design.changes(m, prop):
                text = self._word()
                tip = ("Its moves here differ from the ones it learns now. "
                       "Not applied yet." if self._own else
                       "What PorySuite suggests, going by the vanilla game. "
                       "Nobody has planned this family yet.")
            elif m in self._unsaved:
                text, tip = "applied", ("In PorySuite's main window, but not "
                                        "in your game's files until you "
                                        "save.")
            else:
                text, tip = "up to date", ("Its moves here are the ones it "
                                           "learns now.")
            if self.slots[m]:
                tip += (f"\n{len(self.slots[m])} places where its style "
                        "would give it a move of its own (optional).")
            alarm = [w for w in prop.warnings if w not in prop.notes]
            it.setText(2, ("⚠ " if alarm else "") + text)
            it.setToolTip(2, _wrap("\n\n".join([tip] + prop.warnings)))
            it.setForeground(2, _INK.amber if alarm else _INK.dim)

    def _fill_table(self) -> None:
        t = self.table
        # The highlight stays on its move when the rows change places.
        _sp, held = self._at(t.currentRow(), t.currentColumn())
        col = t.currentColumn()
        self.row_moves = self._rows()
        t.setRowCount(INFO_ROWS + len(self.row_moves))
        it = self._info_item("How it learns", "")
        it.setTextAlignment(Qt.AlignmentFlag.AlignVCenter
                            | Qt.AlignmentFlag.AlignLeft)
        t.setItem(ROW_STYLE, 0, it)
        compare = self.compare.isChecked()
        for c, m in enumerate(self.members, start=1):
            root = self.design.parent[m] is None
            head = t.horizontalHeaderItem(c)
            head.setText(f"{self.name(m)}\n" + (
                "first stage" if root else "a list of its own"
                if self._link(m).pattern == fd.PATTERN_METAMORPHIC
                else f"from {self.name(self.design.source(m))}"))
            head.setToolTip(_wrap(self._header_tip(m)))
            t.setItem(ROW_STYLE, c, self._info_item(
                "its own moves" if root else
                self.style_text(m).split(", ")[0].split(" to ")[0],
                self.proposals[m].basis))
            by_move: Dict[str, List[fd.Entry]] = {}
            for e in self.proposals[m].entries:
                by_move.setdefault(e.move, []).append(e)
            cur: Dict[str, List] = {}
            for lv, mv in self.design.now(m):
                cur.setdefault(mv, []).append(lv)
            for r, (mv, gone) in enumerate(self.row_moves, start=INFO_ROWS):
                t.setItem(r, c, self._cell(m, mv, by_move.get(mv, []),
                                           cur.get(mv), compare, gone))
        for r, (mv, gone) in enumerate(self.row_moves, start=INFO_ROWS):
            it = QTableWidgetItem(self.move_label(mv))
            back, fore = self.colours(mv)
            if back and not gone:
                it.setBackground(QColor(back))
                it.setForeground(QColor(fore))
            if gone:
                f = it.font()
                f.setStrikeOut(True)
                it.setFont(f)
                it.setForeground(_INK.dim)
                it.setToolTip(_wrap("Learned now by a family member but by nobody "
                              "here.\n\n" + self.move_tip(mv)))
            else:
                it.setToolTip(_wrap(self.move_tip(mv)))
            it.setData(_ROLE, mv)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsSelectable)
            t.setItem(r, 0, it)
        if held is not None and (held, False) in self.row_moves:
            bars = (t.horizontalScrollBar(), t.verticalScrollBar())
            at = [b.value() for b in bars]
            t.setCurrentCell(INFO_ROWS + self.row_moves.index((held, False)),
                             col)
            for b, v in zip(bars, at):     # … without the table jumping
                b.setValue(v)

    @staticmethod
    def _info_item(text: str, tip: str) -> QTableWidgetItem:
        it = QTableWidgetItem(text)
        it.setToolTip(_wrap(tip))
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled)
        it.setBackground(_INFO_BG)
        it.setForeground(_INFO_FG)
        return it

    def _cell(self, m: str, mv: str, entries: List[fd.Entry],
              cur: Optional[List], compare: bool,
              gone: bool) -> QTableWidgetItem:
        it = QTableWidgetItem()
        it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        if not gone:
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
        if gone:
            if cur:
                it.setText(", ".join("?" if v is None else str(v)
                                     for v in cur))
                f = it.font()
                f.setStrikeOut(True)
                it.setFont(f)
                it.setForeground(_INK.dim)
                it.setToolTip(_wrap("Learned now; not in the proposal."))
            return it
        if not entries:
            if compare and cur:
                it.setText("✕")
                it.setForeground(_INK.dim)
                it.setBackground(_INK.diff_bg)
                it.setToolTip(_wrap("Not in the proposal; learned now at Lv "
                              + ", ".join(str(v) for v in cur) + "."))
            return it
        it.setText(", ".join(str(e.level) for e in entries))
        # Coloured by the user's own change, else by the latest level.
        main = next((e for e in entries if e.source in (
            fd.SRC_ADDED, fd.SRC_REPLACED, fd.SRC_RESCHEDULED)), entries[-1])
        _tip, ink, bold, italic = SOURCE_STYLE.get(
            main.source, ("", None, False, False))
        colour = getattr(_INK, ink) if ink else None
        if compare and ink in ("amber", "blue"):
            # Next to "25 → 30" a colour must mean later or earlier than NOW.
            now = [v for v in (cur or []) if v is not None]
            new = entries[-1].level
            colour = None if not now or max(now) == new else (
                _INK.amber if new > max(now) else _INK.blue)
        if colour is not None:
            it.setForeground(colour)
        f = it.font()
        f.setBold(bold)
        f.setItalic(italic)
        it.setFont(f)
        lines = [f"{self.name(m)}: {self.move_label(mv)}"]
        for e in entries:
            text = SOURCE_STYLE.get(e.source, ("",))[0].rstrip(".")
            lines.append(f"Lv {e.level} — " + "; ".join(
                x for x in (text, e.note) if x))
        if any(e in self.proposals[m].over_cap for e in entries):
            it.setBackground(_RED_BG)
            lines.append(f"Above the highest level "
                         f"({self.design.limits.max_level}): it could never "
                         "be learned.")
        elif compare:
            now = sorted(v for v in (cur or []) if v is not None)
            if now != sorted(e.level for e in entries):
                it.setBackground(_INK.diff_bg)
                it.setText((", ".join(str(v) for v in now) or "new")
                           + " → " + it.text())
                lines.append("Now: " + (", ".join(f"Lv {v}" for v in now)
                                        if now else "not learned"))
        if it.background() != QBrush(_RED_BG) and any(
                s.move == mv and s.level == e.level
                for s in self.slots.get(m, []) for e in entries):
            it.setBackground(_INK.slot_bg)
            it.setForeground(colour or _INK.slot_fg)
            lines.append("Its style puts a move of its own here: right-click "
                         "→ Replace.")
        lines.append("Type a number to change the level; right-click for "
                     "more.")
        it.setToolTip(_wrap("\n".join(lines)))
        return it

    # ── the settings ────────────────────────────────────────────────────
    def _using(self, key: str) -> List[str]:
        """The ticked Pokémon whose style uses the setting *key*."""
        out = []
        for m in self.targets():
            link = self._link(m)
            if link.pattern in USED_BY[key] and not (
                    key == "known_by" and link.evolution_level is not None):
                out.append(m)
        return out

    def _value(self, sp: str, key: str):
        link = self._link(sp)
        if key == "top_level" and not self._limit_works(sp):
            return 0
        if key == "factor":                   # the one really in use
            return round(self.proposals[sp].used_rate or link.delay(), 2)
        return getattr(link, key)

    def _limit_works(self, sp: str) -> bool:
        """The latest level does something: the user set it, or the list it
        builds on ends before it (else it is passed over)."""
        link = self._link(sp)
        last = max((e.level for e in self.proposals[
            self.design.source(sp)].shared), default=0)
        return link.top_exact or last < link.top_level

    def _fill_how(self) -> None:
        d, sel, targets = self.design, self.ticked, self.targets()
        roots = [m for m in sel if m not in targets]
        if not sel:
            title = "<b>Nobody is ticked.</b> Tick a Pokémon on the left."
        elif not targets:
            title = (f"<b>{self.names_text(sel)}</b> starts the family, so it "
                     "has no style: it keeps its own moves. Change them in "
                     "the table, or tick an evolution to set its style.")
        else:
            title = (f"Setting up <b>{self.name(targets[0])}</b>" if
                     len(targets) == 1 else
                     f"Setting up <b>{len(targets)} Pokémon</b>: "
                     + self.names_text(targets))
            if roots:
                title += (f". ({self.names_text(roots)} starts the family and "
                          "has no style.)")
        later = [m for m in self.members
                 if m not in sel and d.builds_on(m, sel)]
        if later:
            here = self.p_pass.isChecked()
            title += (f"<br><span style='{_INK.hint}'>"
                      f"{self.names_text(later, 2)} "
                      + ("builds" if len(later) == 1 else "build")
                      + " on these moves "
                      "with settings of their own"
                      + ("." if here else "; a move you change in the table "
                         "is not passed on.") + "</span>")
        self.p_title.setText(title)
        self._loading = True
        try:
            self._fill_settings(targets)
        finally:
            self._loading = False
        self.undo_btn.setEnabled(bool(self._undo))
        self.undo_btn.setToolTip(_wrap(
            f"Take back: {self._undo[-1][3]}. (Ctrl+Z)" if self._undo else
            "Takes back the last change made in this window. Greyed out "
            "until you change something."))
        self.defaults_btn.setEnabled(bool(targets))
        # The same warning on many Pokémon is said once.
        # A note is worth reading but nothing to fix: no ⚠.
        for label, notes in ((self.p_warn, False), (self.p_note, True)):
            said: Dict[str, List[str]] = {}
            for m in sel:
                prop = self.proposals[m]
                for w in prop.warnings:
                    if (w in prop.notes) == notes:
                        said.setdefault(w, []).append(m)
                if notes and self._limit_note(m):
                    said.setdefault(self._limit_note(m), []).append(m)
                also = d.other_parents(m) if notes else []
                if also and not self._link(m).build_from:
                    said.setdefault(
                        f"It also evolves from {self.names_text(also)}. "
                        "“Built from the moves of” picks whose moves it gets.",
                        []).append(m)
            label.setText("\n".join(
                ("" if notes else "⚠ ")
                + (f"{self.names_text(who, 2)}: " if len(sel) > 1 else "")
                + w for w, who in said.items()))
            label.setVisible(bool(said))
        lost = {m: d.lost(m, self.proposals[m]) for m in targets}
        losing = [m for m in targets if lost[m]]
        if losing:
            one = lost[losing[0]]
            text = (f"Not in the plan, though {self.name(losing[0])} learns "
                    + ("it" if len(one) == 1 else "them") + " now: "
                    + ", ".join(self.move_label(mv) for mv in one[:6])
                    + (f" and {len(one) - 6} more" if len(one) > 6 else "")
                    + "." if len(targets) == 1 else
                    f"{len(losing)} of the {len(targets)} ticked learn moves "
                    "now that are not in the plan.")
            self.p_note.setText("\n".join(
                x for x in (self.p_note.text(), text) if x))
            self.p_note.setVisible(True)
        # Slots and hand-made changes of everyone ticked.
        many = len(sel) > 1
        self.p_slots.clear()
        for m in sel:
            for s in self.slots[m]:
                it = QListWidgetItem(
                    (f"{self.name(m)}, " if many else "") + f"Lv {s.level}: "
                    + (f"replace {self.move_label(s.move)}…" if s.move
                       else "add a move…"))
                it.setData(_ROLE, (m, s))
                self.p_slots.addItem(it)
        n = self.p_slots.count()
        self.p_slots_lbl.setText("<b>Optional: moves of their own.</b> "
                                 "Double-click one to choose the move. "
                                 "Any you leave stay as they are.")
        self.p_slots_lbl.setVisible(n > 0)
        self.p_slots.setVisible(n > 0)
        self.p_ops.clear()
        for m in sel:
            for op in d.ops.get(m) or []:
                it = QListWidgetItem((f"{self.name(m)}: " if many else "")
                                     + op.describe(self.move_label))
                it.setData(_ROLE, (m, op))
                if any(op is u for u in self.proposals[m].unused):
                    it.setForeground(_INK.amber)
                    it.setToolTip(_wrap("This change finds nothing to change any "
                                  "more."))
                self.p_ops.addItem(it)
        self.p_ops.setCurrentRow(-1)
        # As tall as what they hold (six rows at most), so the buttons under
        # them stay in reach.
        for box in (self.p_ops, self.p_slots):
            row = max(box.sizeHintForRow(0), box.fontMetrics().height())
            box.setFixedHeight(row * min(max(box.count(), 1), 6)
                               + 2 * box.frameWidth() + 2)
        self.p_drop.setEnabled(False)
        has = self.p_ops.count() > 0
        for w in (self.p_ops_lbl, self.p_ops, self.p_drop, self.p_drop_all):
            w.setVisible(has)
        self.p_moves_lbl.setText(
            "<b>Moves of " + (f"all {len(sel)} ticked" if many else
                              self.name(sel[0]) if sel else "nobody")
            + "</b>")
        for b in (self.p_add, self.p_level, self.p_swap, self.p_take):
            b.setEnabled(bool(sel))

    def _fill_settings(self, targets: List[str]) -> None:
        """Show each setting's value: the shared one, or "different"."""
        d = self.design
        pats = {self._link(m).pattern for m in targets}
        self.style_box.setCurrentIndex(
            self.style_box.findData(next(iter(pats))) if len(pats) == 1
            else -1)
        self.style_box.setPlaceholderText(_MIXED if pats else "")
        self.style_box.setToolTip(_wrap(
            PATTERN_HELP[next(iter(pats))] if len(pats) == 1 else
            "Pick a style to give it to every ticked Pokémon."))
        self.style_line.setText(
            PATTERN_LINE[next(iter(pats))] if len(pats) == 1 else
            f"They use {len(pats)} different styles. Pick one to give it to "
            "all of them." if pats else "")
        for w in (self.style_lbl, self.style_box, self.style_line):
            self.form.setRowVisible(w, bool(targets))
        for key, box in self.boxes.items():
            users = self._using(key)
            self.form.setRowVisible(box, bool(users))
            values = {self._value(m, key) for m in users}
            if key == "build_from":
                self.form.setRowVisible(self.src_lbl,
                                        self.form.isRowVisible(box))
                box.setToolTip(_wrap(self._setting_tip(key, users)))
                self.src_lbl.setToolTip(box.toolTip())
                self._fill_sources(box, users)
                continue
            if isinstance(box, QCheckBox):
                box.setTristate(len(values) > 1)
                box.setCheckState(
                    Qt.CheckState.PartiallyChecked if len(values) > 1 else
                    Qt.CheckState.Checked if True in values else
                    Qt.CheckState.Unchecked)
                continue
            box.setToolTip(_wrap(self._setting_tip(key, users)))
            label = self.form.labelForField(box)
            label.setToolTip(box.toolTip())
            if key == "known_by":
                label.setText(
                    "Its own moves start after level:"
                    if pats == {fd.PATTERN_SPLIT} else
                    "Starting moves known by level:")
            if values:
                self._show_value(box, values)
        users = self._using("factor")
        self.form.setRowVisible(self.example, bool(users))
        self.example.setText(self._example(users))
        if len(pats) == 1 and any(self._link(m).build_from
                                    for m in targets):
            who = {self.name(d.source(m)) for m in targets}
            self.style_line.setText(PATTERN_LINE[next(iter(pats))].replace(
                "the stage before", next(iter(who)) if len(who) == 1
                else "the one it is built from"))

    def _fill_sources(self, box: QComboBox, users: List[str]) -> None:
        """Whose moves the ticked Pokémon can be built from: the stage
        before, or anyone who does not build on them."""
        d = self.design
        group = set(users)
        for u in users:
            group |= set(d.parallel_siblings(d.parent[u], u))
        box.clear()
        if not users:
            return
        parents = {d.parent[u] for u in users}
        p = next(iter(parents))
        if len(parents) > 1:
            box.addItem("the stage before", "")
        elif d.parent[p] is not None and d.changes(p, self.proposals[p]) \
                and d.now(p):
            # Its column is a plan, not what it learns: say so, and offer
            # the moves it really has.
            box.addItem(f"{self.name(p)} as planned here", "")
            box.addItem(f"{self.name(p)} as it is now", _AS_IT_IS)
        else:
            box.addItem(f"{self.name(p)} (the stage before)", "")
        for m in self.members:
            if parents != {m} and m not in group \
                    and not d.builds_on(m, group):
                box.addItem(self.name(m) + (
                    " (evolves into it too)" if all(
                        m in d.other_parents(u) for u in users) else ""), m)
        now = {self._link(u).build_from for u in users}
        box.setCurrentIndex(box.findData(next(iter(now)))
                            if len(now) == 1 else -1)

    @staticmethod
    def _show_value(box, values: set) -> None:
        """One value, or "different" as a value below the real range (it is
        never read back: see ``_spun``)."""
        low = box.property("low")
        if len(values) == 1:
            v = next(iter(values))
            if box.minimum() == low and box.value() == v:
                return                    # leaves a value being typed alone
            if box.hasFocus() and box.value() == v:
                return
            box.setMinimum(low)
            box.setSpecialValueText(box.property("special"))
            box.setValue(v)
        else:
            box.setMinimum(low - box.singleStep())
            box.setSpecialValueText(_MIXED)
            box.setValue(box.minimum())

    def _example(self, users: List[str]) -> str:
        """The rate at work on a real move of the first ticked Pokémon, plus
        who else shares it."""
        if len({(self._value(u, "factor"), self.design.source(u),
                 self._link(u).delay_after) for u in users}) != 1:
            return ""                      # no one example fits them all
        m = users[0]
        p = self.design.source(m)
        there = set(self.proposals[p].pairs)       # not one changed only there
        late = [e for e in self.proposals[m].entries
                if e.source in (fd.SRC_DELAYED, fd.SRC_EARLIER)
                and (e.was, e.move) in there]
        text = ""
        if late:
            start, rate = self._link(m).delay_after, (
                self.proposals[m].used_rate or self._link(m).delay())
            made = [e for e in late           # by the rate alone, if any is
                    if round(start + (e.was - start) * rate) == e.level]
            late = made or late
            e = late[len(late) // 2]
            text = (f"{self.name(p)} learns {self.move_label(e.move)} at "
                    f"{e.was}, {self.name(m)} at {e.level}")
            if made:
                text += f": {start} + {e.was - start} × {rate:.2f}"
            text += "."
            if start > 1:
                text += f" Levels up to {start} are not delayed"
                text += (" (it evolves at that level)."
                         if self._link(m).evolution_level == start else ".")
        elif self._link(m).delay() == 1:
            text = "× 1.00 keeps the levels of the stage before."
        shared = {k for u in users for k in self.design.parallel_siblings(
            self.design.parent[u], u)} - set(self.ticked)
        if shared:
            text += (f" Eevee style shares these settings: {len(shared)} "
                     "unticked evolution(s) in that style change with them.")
        return text

    def _limit_note(self, m: str) -> str:
        """What a latest level does to *m*'s list; "" when nothing."""
        p, prop = self.design.parent[m], self.proposals[m]
        if p is None:
            return ""
        top = self._link(m).top_level
        if prop.squeezed is not None:
            upto, n = prop.squeezed
            early = sum(e.source == fd.SRC_EARLIER for e in prop.entries)
            gap = self._link(m).min_gap
            return ((f"The rate is used up to Lv {upto}; the last {n} "
                     f"move(s) are" if upto > 1 and not gap
                     else "The moves are")
                    + f" squeezed in to end by Lv {top}"
                    + (f" and at least {gap} levels apart." if gap else ".")
                    + (f" {early} of them come(s) earlier than "
                       f"{self.name(self.design.source(m))}'s; an earlier "
                       "last level there, or a later one here, changes that."
                       if early
                       else ""))
        if prop.used_rate is not None:
            return (f"The suggested rate is × {self._link(m).delay():.2f}, "
                    f"lowered to × {prop.used_rate:.2f} to end by Lv {top}. "
                    "One you type is used as it is.")
        return ""

    def _setting_tip(self, key: str, who: Sequence[str]) -> str:
        if not who:
            return ""
        d, sp = self.design, who[0]
        p = d.parent[sp]
        pname = self.name(d.source(sp))
        if key == "factor":
            delay = getattr(d.profiles, "delay_factor", None)
            return (
                "How much later the moves come. New level = start + (level − "
                "start) × rate, where start is the level set below. × 1.00 "
                "keeps the levels as they are."
                + (f"\n\nVanilla's evolutions: ×{delay.median:.2f} in the "
                   f"middle, half of them between ×{delay.p25:.2f} and "
                   f"×{delay.p75:.2f}." if delay else ""))
        if key == "delay_after":
            return d.delay_after_reason(p, sp)
        if key == "top_level":
            return ("No move is learned after this level. The rate is used as "
                    "it is for as long as it can; the moves that would come "
                    "too late are squeezed in at the end.\n\n"
                    + d.top_reason(sp))
        if key == "known_by":
            return d.known_by_reason(p, sp)
        if key == "start_count":
            return ("How many moves it knows from the start: the last ones "
                    f"{pname} knows by the level above (in Politoed and "
                    "Vileplume style one of them is its own, for you to "
                    "pick). Vanilla mostly has 4.")
        if key == "min_gap":
            return ("Moves closer together than this are pushed later, past "
                    "any level you typed yourself; earlier only when the "
                    "last level leaves no room. "
                    "Example: with 3, moves at 20, 21 and 22 become 20, 23 "
                    "and 26. Level-1 moves are left alone.")
        if key == "build_from":
            return ("Normally the stage it evolves from. “As planned here” "
                    "uses that one's column in the table; “as it is now” "
                    "makes it keep the moves it has and builds on those. "
                    "Pick another member to start from that one's moves "
                    "instead.")
        if key == "late_from":
            return (f"Also learn {pname}'s moves from this level on, at the "
                    "same levels. “None”: it learns nothing more.")
        return (f"{pname}'s first moves, also listed at level 1 so a move "
                "tutor can teach them again. Vanilla's evolutions mostly "
                "have 3 or 4; 0 lists none.")

    def _remember(self, what: str, key: object = None) -> None:
        """Note the design for Undo. Quick repeated changes of the same
        setting on the same Pokémon (typing a number) are one step."""
        self._own = True
        now = time.monotonic()
        going_on = now - self._undo_time < 2
        self._undo_time = now
        if key is not None and going_on and self._undo \
                and self._undo[-1][0] == key:
            return
        self._undo.append((key, copy.deepcopy(self.design.links),
                           copy.deepcopy(self.design.ops), what))
        del self._undo[:-100]

    def undo(self) -> None:
        if self._undo:
            _key, self.design.links, self.design.ops, what = self._undo.pop()
            _log.info("undo: %s", what)
            self.refresh()
            self._say(f"Taken back: {what}.", _INK.green)

    def _style_picked(self) -> None:
        pattern = self.style_box.currentData()
        targets = self.targets()
        if self._loading or pattern is None or not targets:
            return
        _log.info("style %s for %s", pattern, ", ".join(targets))
        self._remember(f"{fd.PATTERN_SHORT[pattern]} style for "
                       + self.names_text(targets, 2))
        before = {m: len(self.proposals[m].entries) for m in self.members}
        for sp in targets:
            self.design.set_pattern(self.design.parent[sp], sp, pattern)
        self.refresh()
        fewer = [m for m in self.members if m not in self.ticked
                 and len(self.proposals[m].entries) < before[m]]
        if fewer:
            m = fewer[0]
            self._say(f"{self.names_text(fewer, 2)} build on these moves and "
                      f"now learn fewer too ({self.name(m)}: {before[m]} → "
                      f"{len(self.proposals[m].entries)}). Undo takes it "
                      "back.", _INK.amber)

    def _spun(self, key: str, box, value) -> None:
        if not self._loading and value >= box.property("low"):
            self.set_setting(key, round(value, 2) if key == "factor"
                             else value)

    def _box_clicked(self, key: str, on: bool) -> None:
        self.boxes[key].setTristate(False)
        self.set_setting(key, on)

    def _source_picked(self) -> None:
        got = self.boxes["build_from"].currentData()
        if self._loading or got is None:
            return
        if got == _AS_IT_IS:
            self._build_on_now()
        else:
            self.set_setting("build_from", got)

    def _build_on_now(self) -> None:
        """The stage before the ticked Pokémon keeps the moves it has now,
        and they build on those."""
        d, users = self.design, self._using("build_from")
        p = d.parent[users[0]]
        _log.info("%s keeps its present moves, for %s", p, ", ".join(users))
        self._remember(f"{self.name(p)} keeping the moves it has now")
        d.keep_now(p)
        for sp in users:
            d.set_link_settings(p, sp, {"build_from": ""})
        self.refresh()
        later = [m for m in self.members if d.builds_on(m, [p])]
        self._say(f"{self.name(p)} keeps the moves it has now. Built on "
                  f"them: {self.names_text(later, 2)}.", _INK.green)

    _SETTING_NAMES = {
        "factor": "the rate", "delay_after": "the start of the delay",
        "top_level": "the latest level", "known_by": "the evolving level",
        "start_count": "the starting moves", "late_from": "the late moves",
        "relearn": "the repeated early moves", "from_current":
        "its own list", "build_from": "the source", "min_gap":
        "the levels between moves", "keep_own": "the kept moves"}

    def set_setting(self, key: str, value) -> None:
        """Give *value* to every ticked Pokémon whose style uses *key*; no
        other setting and nobody else changes."""
        users = self._using(key)
        if not users:
            return
        _log.info("%s = %s for %s", key, value, ", ".join(users))
        self._remember(f"{self._SETTING_NAMES[key]} of "
                       + self.names_text(users, 2), (key, tuple(users)))
        for sp in users:
            vals = {key: value}
            if key == "factor":
                # A rate set by hand is used as it is: a STARTING latest
                # level would lower it, so that goes to "No limit". One the
                # user set only squeezes the end, and stays.
                vals = {"branch_factor" if self._link(sp).pattern ==
                        fd.PATTERN_PARALLEL else "factor": value}
                if not self._link(sp).top_exact:
                    vals["top_level"] = 0
            elif key == "top_level":
                vals["top_exact"] = value > 0
            self.design.set_link_settings(self.design.parent[sp], sp, vals)
        # Typing "1.4" passes "1": told against the lists before all of it.
        if self._undo[-1] is not self._base[0]:
            self._base = (self._undo[-1], self.proposals)
        self._watch = (key, users, self._base[1])
        self.regenerate()

    def _defaults(self) -> None:
        targets = self.targets()
        _log.info("starting settings for %s", ", ".join(targets))
        self._remember("starting settings for "
                       + self.names_text(targets, 2))
        for sp in targets:
            self.design.reset_link(self.design.parent[sp], sp)
        self.regenerate()

    # ── the moves ───────────────────────────────────────────────────────
    def _header_clicked(self, col: int) -> None:
        if col > 0:
            mods = QApplication.keyboardModifiers()
            self.row_clicked(
                (self.members[col - 1],),
                toggle=bool(mods & Qt.KeyboardModifier.ControlModifier),
                extend=bool(mods & Qt.KeyboardModifier.ShiftModifier))

    def cell(self, sp: str, mv: str) -> Optional[QTableWidgetItem]:
        """The table cell of *sp*'s column on *mv*'s row (None when the move
        has no row)."""
        for r, (m, gone) in enumerate(self.row_moves, start=INFO_ROWS):
            if m == mv and not gone:
                return self.table.item(r, 1 + self.members.index(sp))
        return None

    def _at(self, row: int, col: int) -> Tuple[Optional[str], Optional[str]]:
        sp = self.members[col - 1] if 1 <= col <= len(self.members) else None
        mv = None
        if INFO_ROWS <= row < INFO_ROWS + len(self.row_moves):
            mv, gone = self.row_moves[row - INFO_ROWS]
            if gone:
                mv = None
        return sp, mv

    def level_of(self, mv: str) -> int:
        """The level the first ticked Pokémon that learns *mv* has it at."""
        return next((max(lv) for lv in (self._levels(m, mv)
                                        for m in self.ticked) if lv), 1)

    def _levels(self, sp: str, mv: str) -> List[int]:
        return [e.level for e in self.proposals[sp].entries if e.move == mv]

    def typed_level(self, sp: str, mv: str, level: int) -> None:
        """A number typed into the table: the move's new level, or the move
        added at it."""
        levels = self._levels(sp, mv)
        if not levels:
            self._op([sp], fd.Op(fd.OP_ADD, mv, level=level))
        elif level != max(levels):
            self._op([sp], fd.Op(fd.OP_LEVEL, mv, level=level))

    def _op(self, species: Sequence[str], op: fd.Op) -> None:
        """Make one change on each of *species* that it changes anything on
        (one that already got it from an earlier stage is skipped)."""
        self._remember(f"{op.describe(self.move_label)}, "
                       + self.names_text(species, 2))
        done, not_in = 0, []
        before, was = self._alarms(), self.proposals
        for sp in [m for m in self.members if m in species]:
            pairs = self.design.generate()[sp].pairs
            levels = [lv for lv, mv in pairs if mv == op.move]
            if op.level in levels if op.kind == fd.OP_ADD else (
                    not levels or op.kind == fd.OP_LEVEL
                    and max(levels) == op.level):
                if not levels:
                    not_in.append(sp)
                continue
            one = copy.copy(op)
            one.propagate = self.p_pass.isChecked() or not self.design.children[sp]
            _log.info("change on %s: %s", sp, one.describe())
            self.design.add_op(sp, one)
            done += 1
        if not done:
            self._undo.pop()
        self.refresh()
        said = self._alarms()
        who = self.names_text(species, 2)
        upset = [m for m in self.members
                 if m not in species and said[m] - before[m]]
        later = [m for m in self.members if m not in species
                 and self.p_pass.isChecked()
                 and self.design.builds_on(m, species)]
        if not done and op.kind == fd.OP_ADD:
            self._say(f"Nothing added: {who} already learn(s) "
                      f"{self.move_label(op.move)} at Lv {op.level}.",
                      _INK.amber)
        elif done and later:
            self._say(f"{who}: {op.describe(self.move_label)}: done. Passed on to "
                      f"{self.names_text(later, 2)}, at the levels their own "
                      "settings make.", _INK.green)
        elif done or not_in:
            self._say(f"{who}: {op.describe(self.move_label)}: done"
                      + (f", except on {self.names_text(not_in)}, who "
                         f"{'does' if len(not_in) == 1 else 'do'} not learn "
                         f"{self.move_label(op.move)}." if not_in else "."),
                      _INK.amber if not_in else _INK.green)
        also = self._side_effects(species, op, was) if done else ""
        if also:
            self.status.setText(f"{self.status.text()} <b style='color:"
                                f"{_INK.amber.name()}'>{also}</b>")
        if upset:
            self._say(f"{who}: {op.describe(self.move_label)}: done, but look at "
                      f"{self.names_text(upset)}: "
                      + sorted(said[upset[0]] - before[upset[0]])[0],
                      _INK.amber)

    def _side_effects(self, species: Sequence[str], op: Optional[fd.Op],
                      was: Dict[str, fd.Proposal]) -> str:
        """What else a change did (*op* None: what a setting did): other
        moves of *species* that moved, on whom of the later ones, and moves
        that somebody no longer learns."""
        asked = {op.move, op.new_move} if op is not None else set()
        moved: List[str] = []
        after: Dict[str, int] = {}
        lost: Dict[str, List[str]] = {}
        for m in self.members:
            old: Dict[str, List[int]] = {}
            new: Dict[str, List[int]] = {}
            for pairs, at in ((was[m].pairs, old),
                              (self.proposals[m].pairs, new)):
                for lv, mv in pairs:
                    at.setdefault(mv, []).append(lv)
            for mv, lv in old.items():
                if mv in asked:
                    continue
                if mv not in new:
                    lost.setdefault(mv, []).append(m)
                elif m in species and max(new[mv]) != max(lv):
                    moved.append((f"{self.name(m)}'s " if len(species) > 1
                                  else "") + f"{self.move_label(mv)} "
                                 f"{max(lv)} → {max(new[mv])}")
                elif max(new[mv]) != max(lv):
                    after[m] = after.get(m, 0) + 1
        out = []
        if moved:
            out.append(("Also moved: " if op is not None else "Moved: ") + ", ".join(moved[:3]) + (
                f" and {len(moved) - 3} more" if len(moved) > 3 else "") + ".")
        if after:
            out.append(f"{'Other levels' if op is not None else 'Levels'} "
                       f"changed on {self.names_text(list(after), 2)} too.")
        for mv, who in list(lost.items())[:2]:
            out.append(f"No longer learned by {self.names_text(who, 3)}: "
                       f"{self.move_label(mv)}.")
        return " ".join(out)

    def _alarms(self) -> Dict[str, set]:
        """Per Pokémon: the warnings that need a look (not the notes)."""
        return {m: {w for w in p.warnings if w not in p.notes}
                for m, p in self.proposals.items()}

    def change_ticked(self, kind: str, move: str = "") -> None:
        """Replace, remove or re-level one move on every ticked Pokémon."""
        sel = self.ticked
        count: Dict[str, int] = {}
        for m in sel:
            for mv in {e.move for e in self.proposals[m].entries}:
                count[mv] = count.get(mv, 0) + 1
        known = [(mv, count[mv]) for mv, gone in self.row_moves
                 if not gone and mv in count]
        if not known:
            return
        if not move:                      # the cell picked in the table
            sp, mv = self._at(self.table.currentRow(),
                              self.table.currentColumn())
            move = mv if sp in sel and mv in count else ""
        what = {fd.OP_REPLACE: ("Replace a move", "Replace:"),
                fd.OP_LEVEL: ("Change a move's level", "Move:"),
                fd.OP_REMOVE: ("Remove a move", "Remove:")}[kind]
        combo = None
        if kind == fd.OP_REPLACE:
            combo = self._new_move_combo()
        dlg = _TickedMoveDialog(
            self, what[0], what[1], known,
            len(sel), move, kind, combo)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._op(sel, dlg.op())

    def _new_move_combo(self) -> QComboBox:
        if self._move_combo is not None:
            return self._move_combo("MOVE_NONE")
        combo = QComboBox()
        combo.addItem("", "MOVE_NONE")
        for m in self._moves:
            combo.addItem(self.move_label(m), m)
        install_scroll_guard(combo)
        return combo

    def add_move(self, species: Sequence[str], move: str = "MOVE_NONE",
                 level: int = 1) -> None:
        got = self.ask_move("Add a move", level, move,
                            note=f"To {self.names_text(species, 3)}:")
        if got and got[1] not in ("", "MOVE_NONE"):
            self._op(species, fd.Op(fd.OP_ADD, got[1], level=got[0]))

    def change_level(self, sp: str, mv: str) -> None:
        levels = self._levels(sp, mv)
        if not levels:
            return
        cur = max(levels)
        got = self.ask_move(f"{self.move_label(mv)}: level for "
                            f"{self.name(sp)}", cur, mv, ask_move=False)
        if got and got[0] != cur:
            self._op([sp], fd.Op(fd.OP_LEVEL, mv, level=got[0]))

    def replace_move(self, sp: str, mv: str) -> None:
        got = self.ask_move("Replace a move", 1, mv, ask_level=False,
                            note=f"{self.name(sp)}: "
                                 f"{self.move_label(mv)} becomes")
        if got and got[1] not in ("", "MOVE_NONE", mv):
            self._op([sp], fd.Op(fd.OP_REPLACE, mv, new_move=got[1]))

    def remove_move(self, sp: str, mv: str) -> None:
        if self._levels(sp, mv):
            self._op([sp], fd.Op(fd.OP_REMOVE, mv))

    def pick_slot(self, sp: str, slot: fd.Slot) -> None:
        if slot.move:
            self.replace_move(sp, slot.move)
        else:
            self.add_move([sp], level=slot.level)

    def _drop_op(self) -> None:
        it = self.p_ops.currentItem()
        if it is None:
            return
        sp, op = it.data(_ROLE)
        _log.info("drop change on %s: %s", sp, op.describe())
        self._remember(f"dropping “{op.describe(self.move_label)}”")
        self.design.remove_op(sp, next(
            i for i, o in enumerate(self.design.ops[sp]) if o is op))
        self.refresh()
        self._say(f"{self.name(sp)}: “{op.describe(self.move_label)}” taken "
                  "back.", _INK.green)

    def _drop_all(self) -> None:
        _log.info("drop all changes on %s", ", ".join(self.ticked))
        self._remember("dropping the changes of "
                       + self.names_text(self.ticked, 2))
        for sp in self.ticked:
            self.design.ops[sp] = []
        self.refresh()
        self._say(f"{self.names_text(self.ticked, 2)}: every move change "
                  "taken back. The settings stay.", _INK.green)

    def _tree_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None:
            return
        species = it.data(0, _ROLE)
        menu = QMenu(self)
        only = menu.addAction(f"Tick only {it.text(0)}")
        kids = self.design.children[species[0]] if len(species) == 1 else []
        below = menu.addAction(f"Tick what evolves from {it.text(0)}") \
            if kids else None
        got = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if got is not None:
            self.tick(species if got is only else kids if got is below
                      else self.ticked)

    def _menu(self, pos) -> None:
        idx = self.table.indexAt(pos)
        sp, mv = self._at(idx.row(), idx.column())
        if sp is None:
            return
        menu = QMenu(self)
        acts = {}
        who = self.name(sp)
        if mv is not None and self._levels(sp, mv):
            label = self.move_label(mv)
            acts[menu.addAction(f"Change {who}'s level for {label}…")] = \
                lambda: self.change_level(sp, mv)
            acts[menu.addAction(f"Replace {label} on {who}…")] = \
                lambda: self.replace_move(sp, mv)
            acts[menu.addAction(f"Remove {label} from {who}")] = \
                lambda: self.remove_move(sp, mv)
            menu.addSeparator()
        elif mv is not None:
            acts[menu.addAction(f"Add {self.move_label(mv)} to {who}…")] = \
                lambda: self.add_move([sp], mv)
        n = len(self.ticked)
        if mv is not None and sp in self.ticked and n > 1:
            label = self.move_label(mv)
            for text, kind in ((f"Change {label}'s level", fd.OP_LEVEL),
                               (f"Replace {label}", fd.OP_REPLACE),
                               (f"Remove {label}", fd.OP_REMOVE)):
                acts[menu.addAction(f"{text} on all {n} ticked…")] = \
                    lambda kind=kind: self.change_ticked(kind, mv)
            menu.addSeparator()
        acts[menu.addAction(f"Add another move to {who}…")] = \
            lambda: self.add_move([sp])
        got = menu.exec(self.table.viewport().mapToGlobal(pos))
        if got in acts:
            acts[got]()

    def _how(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("How this window works")
        dlg.setSizeGripEnabled(True)
        lay = QVBoxLayout(dlg)
        text = QTextBrowser()
        text.setHtml(HOW_IT_WORKS)
        text.setOpenExternalLinks(False)
        lay.addWidget(text, 1)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(dlg.reject)
        lay.addWidget(box)
        dlg.resize(760, 640)
        self._how_dialog = dlg
        dlg.exec()

    # ── applying and closing ────────────────────────────────────────────
    def pending(self, species: Sequence[str]) -> List[str]:
        """Those of *species* whose moves here are not in the editor."""
        return [m for m in species if self.can_write(m)
                and self.design.changes(m, self.proposals[m])]

    def _word(self) -> str:
        return "planned" if self._own else "suggested"

    def _fill_bottom(self) -> None:
        n = len(self.ticked)
        self.apply_btn.setText(
            f"Apply to the {n} ticked" if n != 1
            else f"Apply to {self.name(self.ticked[0])} only")
        self.apply_btn.setEnabled(n > 0)
        left = len(self.pending(self.members))
        text = (("Your plan for this family is loaded. " if self._again
                 else "") + f"{left} of {len(self.members)} Pokémon have "
                f"{self._word()} moves that are not applied yet." if left else
                "Everything planned here is applied.")
        if self._unsaved:
            text += (f" {len(self._unsaved)} applied, not saved to your game "
                     "yet.")
        self.status.setText(text)
        self.save_btn.setVisible(self._on_save is not None)
        self.save_btn.setEnabled(bool(self._unsaved))

    def save(self) -> None:
        """The main window's Save All, from here."""
        done = [m for m in self.members if m in self._unsaved]
        rest = len(self.pending(self.members))
        if self._on_save is not None and self._on_save(
                f"From this family: the new moves of {self.names_text(done)}."
                + (f" The {rest} not applied stay plans and are not written "
                   "as moves." if rest else "")):
            self._unsaved = set()
            self.refresh()
            self._say(f"✓ {self.names_text(done)}: saved to your game.",
                      _INK.green)

    def apply(self, species: Sequence[str]) -> None:
        """Hand the moves of *species* to the editor and say what happened.
        The window stays open."""
        self.refresh()                       # pending edits first
        change = self.pending(species)
        _log.info("apply to %s; changing %s", ", ".join(species) or "none",
                  ", ".join(change) or "none")
        over = [m for m in change if self.proposals[m].over_cap]
        if over:
            QMessageBox.warning(
                self, "Moves above the highest level",
                self.names_text(over, 8) + ": some moves are above Lv "
                f"{self.design.limits.max_level} and could never be learned "
                "(shown in red). Double-click them to change their levels, "
                "or untick these Pokémon. Nothing was applied.")
            return
        noroom = [m for m in species if not self.can_write(m)]
        note = (f" {self.names_text(noroom)}: the game's learnset table has "
                "no room, so nothing was applied there." if noroom else "")
        if not change:
            self._say("Nothing to apply: these moves are already in the "
                      "main window." + note, _INK.amber)
            return
        if self._on_apply is None or not self._on_apply(
                [self.design.suggestion(m, self.proposals[m])
                 for m in change]):
            self._say("Nothing was applied.", _INK.amber)
            return
        for m in change:
            self.design.applied[m] = self.proposals[m].pairs
            self._opened[m] = self.proposals[m].pairs
        self._stored = self.design.to_dict()
        self._again = False
        self._unsaved |= set(change)
        self.refresh()
        base = [m for m in self.pending(self.members)
                if any(self.design.builds_on(c, [m]) for c in change)]
        if base:
            note += (f" {self.names_text(base)}, which they build on, is "
                     "still only planned.")
        rest = self.pending(self.members)
        self._say(f"✓ {self.names_text(change)}: applied. "
                  + (f"Save All… writes {'it' if len(change) == 1 else 'them'}"
                     " to your game's files, with anything else unsaved in "
                     "PorySuite."
                     if self._on_save is not None else "File → Save All in "
                     "the main window writes that to your game's files.")
                  + (f" The other {len(rest)} stay planned and are "
                     "remembered." if rest else "") + note, _INK.green)

    def _say(self, text: str, colour: QColor) -> None:
        self.status.setText(f"<b style='color:{colour.name()}'>{text}</b>")

    def touched(self) -> List[str]:
        """Who got different moves here since the window opened (or was last
        applied) and is not applied yet."""
        return [m for m in self.pending(self.members)
                if self.proposals[m].pairs != self._opened.get(m)]

    def reject(self) -> None:
        """Close (the button, Escape, the window's ×). Changes not applied
        yet are applied, kept for next time or thrown away, as the user
        says."""
        self.refresh()
        if self.design.to_dict() != self._stored:
            box = QMessageBox(self)
            left = self.touched()
            box.setWindowTitle("Close without applying?" if left else
                               "Keep these settings?")
            box.setText(
                f"{self.names_text(left)}: changed here, not applied yet."
                if left else "You changed settings here. No moves are "
                "waiting to be applied.")
            box.setInformativeText(
                "“Keep for later” remembers the plan for the next time you "
                "open this window and changes no moves. (The plan is stored "
                "with your project at the next Save All; PorySuite asks "
                "about that before it quits.)")
            role = QMessageBox.ButtonRole
            use = box.addButton(f"Apply to {self._count(left)} and close",
                                role.AcceptRole) if left else None
            keep = box.addButton("Keep for later", role.YesRole)
            drop = box.addButton("Throw away", role.DestructiveRole)
            stay = box.addButton("Go back", role.RejectRole)
            box.setDefaultButton(keep)
            box.setEscapeButton(stay)
            box.exec()
            got = box.clickedButton()
            if use is not None and got is use:
                self.apply(left)
                if self.touched():
                    return                # refused; the window says why
            elif got is keep:
                self.keep_design = True
            elif got is not drop:
                return
        super().reject()

    def _count(self, species: Sequence[str]) -> str:
        return self.name(species[0]) if len(species) == 1 else \
            f"these {len(species)}"
