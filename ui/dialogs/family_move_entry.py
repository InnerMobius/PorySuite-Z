"""ui/dialogs/family_move_entry.py — the small "level and move" dialog the
Evo Family pages use to add, change or replace one level-up move (the
Level-up Moves page and the generator's preview).

The move dropdown comes from the editor (``move_combo``), so it is the same
control as a learnset row's: every move of the project, typed names
committed or refused, move notes in the popup. Without it (tests, a tab
built on its own) a plain scroll-guarded dropdown of *moves* is used.
"""
from __future__ import annotations

from typing import Callable, Optional, Sequence

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox, QCompleter, QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox,
    QVBoxLayout,
)

from ui.custom_widgets.scroll_guard import install_scroll_guard


def picked_move(combo: QComboBox) -> str:
    """The move constant the dropdown stands for right now: what is typed
    when that names a move, else the picked entry; "" for neither."""
    if combo.isEditable():
        text = combo.currentText().strip()
        i = combo.findText(text, Qt.MatchFlag.MatchFixedString) if text \
            else -1
        if i >= 0:
            if combo.itemText(i) == combo.itemText(combo.currentIndex()):
                i = combo.currentIndex()       # two moves with one name
            return str(combo.itemData(i) or "")
        return ""
    return str(combo.currentData() or "")


def need_a_move(combo: QComboBox, ok,
                get: Optional[Callable[[], str]] = None,
                also: Optional[QComboBox] = None) -> None:
    """Keep *ok* greyed out until *combo* names a move, and start with an
    empty box (not the project's text for "no move") when none is picked.
    *get* reads the move (``picked_move`` when left out); *also*: a second
    dropdown the answer depends on."""
    if get is None:
        def get():
            return picked_move(combo)

    def ready(*_):
        ok.setEnabled(get() not in ("", "MOVE_NONE"))
        ok.setToolTip("" if ok.isEnabled() else "Type or pick a move first.")
    if (get() if also is None else picked_move(combo)) in ("", "MOVE_NONE"):
        combo.setCurrentIndex(-1)
    if combo.isEditable():
        combo.lineEdit().setPlaceholderText("Type or pick a move")
        # Typing lists every move with that text in its name. Filling in the
        # first match unseen ("Sand" → Sandstorm) picks the wrong move.
        found = QCompleter(combo.model(), combo)
        found.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        found.setFilterMode(Qt.MatchFlag.MatchContains)
        found.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(found)
        if combo.currentIndex() < 0:
            combo.setEditText("")
        QTimer.singleShot(0, combo.lineEdit().selectAll)
        combo.editTextChanged.connect(ready)
    for box in {combo, also} - {None}:
        box.currentIndexChanged.connect(ready)
    ready()


class MoveEntryDialog(QDialog):

    def __init__(self, parent, title: str, *, level: int = 1,
                 move: str = "MOVE_NONE", max_level: Optional[int] = None,
                 move_combo: Optional[Callable[[str], QComboBox]] = None,
                 moves: Sequence[str] = (),
                 label: Optional[Callable[[str], str]] = None,
                 note: str = "", ask_level: bool = True,
                 ask_move: bool = True):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        if note:
            text = QLabel(note)
            text.setWordWrap(True)
            lay.addWidget(text)
        form = QFormLayout()
        self.level = QSpinBox()
        self.level.setRange(0, max_level if max_level else 255)
        self.level.setValue(level)
        self.level.setToolTip(
            "The level the move is learned at. Level 0 or 1 moves are known "
            "from the start (a wild or gift Pokémon of any level gets the "
            "last four it could have learned).")
        install_scroll_guard(self.level)
        if ask_level:
            form.addRow("At level:", self.level)
            self.level.setFocus()
            self.level.selectAll()       # typing replaces the level
        if move_combo is not None:
            self.move = move_combo(move)
        else:
            self.move = QComboBox()
            for m in moves:
                self.move.addItem(label(m) if label else m, m)
            i = self.move.findData(move)
            self.move.setCurrentIndex(max(i, 0))
            install_scroll_guard(self.move)
        #: what the box says while the move is left alone (a move the list
        #: does not have must stay what it is)
        self._given = (self.move.currentText(), move)
        self._ask_move = ask_move
        if ask_move:
            form.insertRow(0, "Move:", self.move)
        lay.addLayout(form)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                               | QDialogButtonBox.StandardButton.Cancel)
        if ask_move:
            need_a_move(self.move, box.button(
                QDialogButtonBox.StandardButton.Ok),
                lambda: self.value()[1])
            if not ask_level or not self.value()[1]:
                self.move.setFocus()           # the first thing to choose
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def value(self):
        """``(level, move constant)`` as chosen."""
        text, given = self._given
        same = not self._ask_move or (given != "MOVE_NONE" and
                                      self.move.currentText() == text)
        return self.level.value(), given if same else picked_move(self.move)
