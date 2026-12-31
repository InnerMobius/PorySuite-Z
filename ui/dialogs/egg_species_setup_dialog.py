"""Set up an Egg Species table: review the starting mappings, then install.

The starting mappings come from the Evo Family families
(``core.egg_species.starting_mappings``): a family with one first stage has
every member's eggs hatch as it; a family with more than one is listed for
the user to choose. Every row can be changed before anything is written.
Installing is done by the caller (``core.egg_species.install``).
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QHBoxLayout, QHeaderView, QLabel, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

_ROLE = Qt.ItemDataRole.UserRole
_CHOICES_ROLE = Qt.ItemDataRole.UserRole + 1
_AMBER = QColor("#ffb74d")
_DIM = QColor("#90a4ae")


class _SpeciesDelegate(QStyledItemDelegate):
    """Edits the "Eggs hatch as" cell with a species dropdown: the row's
    family first, then every species."""

    def __init__(self, parent, names: Dict[str, str], order: Sequence[str]):
        super().__init__(parent)
        self._names = names
        self._order = list(order)

    def createEditor(self, parent, option, index):  # noqa: N802
        combo = QComboBox(parent)
        family = index.data(_CHOICES_ROLE) or []
        for sp in family:
            combo.addItem(self._names.get(sp, sp), sp)
        combo.insertSeparator(combo.count())
        for sp in self._order:
            if sp not in family:
                combo.addItem(self._names.get(sp, sp), sp)
        try:
            from ui.custom_widgets.scroll_guard import install_scroll_guard
            install_scroll_guard(combo)
        except Exception:
            pass
        return combo

    def setEditorData(self, editor, index):  # noqa: N802
        i = editor.findData(index.data(_ROLE))
        editor.setCurrentIndex(max(i, 0))

    def setModelData(self, editor, model, index):  # noqa: N802
        sp = editor.currentData()
        if sp:
            model.setData(index, sp, _ROLE)
            model.setData(index, self._names.get(sp, sp),
                          Qt.ItemDataRole.DisplayRole)


class EggSpeciesSetupDialog(QDialog):
    def __init__(self, parent, network, starting, names: Dict[str, str]):
        super().__init__(parent)
        self.setWindowTitle("Set up an Egg Species table")
        self.resize(760, 620)
        self._names = names
        self._net = network
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Choose what each Pokémon's eggs hatch as. Installing changes "
            "GetEggSpecies in src/daycare.c to read this table and adds "
            "src/data/pokemon/egg_species.h. It is written as soon as you "
            "click Install, not at Save. Back up or commit your game first.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        n_amb = len(starting.ambiguous)
        self._summary = QLabel(
            f"{len(starting.mapping)} Pokémon start on their family's first "
            f"stage. {n_amb} famil{'y is' if n_amb == 1 else 'ies are'} "
            "flagged for you to choose: more than one first stage, or a "
            "circular transformation whose stages are only a guess. Until "
            "you choose, those Pokémon hatch as themselves.")
        self._summary.setWordWrap(True)
        self._summary.setToolTip(
            "The families, their stages, your balancing groups and the links "
            "you excluded from balancing all come from the Evo Family tab. "
            "Devolution links never join a family, and an excluded "
            "cross-family transformation keeps the two families apart.\n\n"
            "A species with no entry in the table hatches as itself.")
        lay.addWidget(self._summary)

        row = QHBoxLayout()
        self._only = QCheckBox("Only show families that need a choice")
        self._only.setToolTip("Hide the families whose first stage is "
                              "clear.")
        self._only.toggled.connect(self._filter)
        row.addWidget(self._only)
        row.addStretch(1)
        lay.addLayout(row)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            ["Pokémon", "Eggs hatch as", "Note"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setItemDelegateForColumn(
            1, _SpeciesDelegate(self.table, names, network.species))
        self.table.setToolTip(
            "Double-click an \"Eggs hatch as\" cell to change it. Its "
            "family is listed first in the dropdown.")
        lay.addWidget(self.table, 1)
        self._fill(starting)

        buttons = QDialogButtonBox()
        self.install_btn = buttons.addButton(
            "Install", QDialogButtonBox.ButtonRole.AcceptRole)
        self.install_btn.setToolTip(
            "Write the table and switch GetEggSpecies to it now. Rebuild the "
            "game afterwards. Every entry can be changed later from the "
            "Egg Species dropdown on the species page.")
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _name(self, sp: str) -> str:
        return self._names.get(sp, sp)

    def _fill(self, starting) -> None:
        amb = {m: why for fam, _firsts, why in starting.ambiguous
               for m in fam.members}
        rows: List[Tuple[str, str, str, bool, List[str]]] = []
        order = {s: i for i, s in enumerate(self._net.species)}
        for fam in sorted(self._net.families,
                          key=lambda f: min(order.get(m, 0)
                                            for m in f.members)):
            if len(fam.members) < 2:
                continue
            for m in fam.members:
                if m in amb:
                    target, flag = m, True
                    note = "Needs a choice: " + amb[m]
                else:
                    target = starting.mapping.get(m, m)
                    flag = False
                    note = ("First stage" if target == m
                            else "Family's first stage")
                rows.append((m, target, note, flag, list(fam.members)))
        self.table.setRowCount(len(rows))
        for r, (m, target, note, flag, family) in enumerate(rows):
            a = QTableWidgetItem(self._name(m))
            a.setData(_ROLE, m)
            a.setFlags(a.flags() & ~Qt.ItemFlag.ItemIsEditable)
            b = QTableWidgetItem(self._name(target))
            b.setData(_ROLE, target)
            b.setData(_CHOICES_ROLE, family)
            c = QTableWidgetItem(note)
            c.setFlags(c.flags() & ~Qt.ItemFlag.ItemIsEditable)
            c.setForeground(_AMBER if flag else _DIM)
            c.setData(_ROLE, flag)
            for col, it in enumerate((a, b, c)):
                self.table.setItem(r, col, it)

    def _filter(self, only: bool) -> None:
        for r in range(self.table.rowCount()):
            flag = bool(self.table.item(r, 2).data(_ROLE))
            self.table.setRowHidden(r, only and not flag)

    def mapping(self) -> Dict[str, str]:
        """``{species: egg species}`` for every row that hatches as another
        species."""
        out: Dict[str, str] = {}
        for r in range(self.table.rowCount()):
            sp = self.table.item(r, 0).data(_ROLE)
            target = self.table.item(r, 1).data(_ROLE)
            if target and target != sp:
                out[sp] = target
        return out

    def set_choice(self, species: str, target: str) -> bool:
        """Set one row (used by tests and callers that pre-fill choices)."""
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(_ROLE) == species:
                it = self.table.item(r, 1)
                it.setData(_ROLE, target)
                it.setText(self._name(target))
                return True
        return False


def ask(parent, network, starting, names) -> Optional[Dict[str, str]]:
    dlg = EggSpeciesSetupDialog(parent, network, starting, names)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.mapping()
