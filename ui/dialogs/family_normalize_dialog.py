"""ui/dialogs/family_normalize_dialog.py — Family Balance Assistant phase 3:
choose a foundation species, the fields and the methods, and preview every
suggested value with its reason before anything is applied.

The dialog only shows suggestions (``core.family_balance.suggest``) and lets
the user tick the ones to keep; it changes nothing. The caller applies
``selected()`` through the species JSON import path.
"""
from __future__ import annotations

from typing import Dict

from PyQt6.QtCore import QSize, QTimer
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
)

from core import family_balance as fb
from ui.custom_widgets.scroll_guard import install_scroll_guard
from ui.dialogs.family_suggestion_table import SuggestionDialog


def member_combo(view: fb.FamilyView, entries: Dict[str, object],
                 current: str) -> QComboBox:
    """A scroll-guarded combo of the family's members (icon, label, stage)."""
    combo = QComboBox()
    combo.setIconSize(QSize(24, 24))
    for m in view.members:
        e = entries.get(m)
        label = (e.label if e is not None else view.name(m)) + \
            f"  ({fb.stage_text(view.stages[m])})"
        if e is not None and e.icon is not None and not e.icon.isNull():
            combo.addItem(e.icon, label, m)
        else:
            combo.addItem(label, m)
    combo.setCurrentIndex(max(0, combo.findData(current)))
    install_scroll_guard(combo)
    return combo


class FamilyNormalizeDialog(SuggestionDialog):
    """See the module docstring. *entries* maps species constants to the
    editor's species entries (label, icon, tooltip)."""

    def __init__(self, parent, view: fb.FamilyView, profiles, config,
                 entries: Dict[str, object], foundation: str):
        super().__init__(
            parent, "Normalize family",
            "Pick the member the others should be balanced against, and what "
            "to normalize. Every suggestion is listed with its reason; untick "
            "any you do not want. The foundation is never changed, fields "
            "marked as intentional differences are left alone, and applying "
            "makes ordinary unsaved edits (Save keeps them, F5 discards "
            "them).", entries)
        self._view = view
        self._profiles = profiles
        self._config = config

        top = QHBoxLayout()
        form_box = QGroupBox("Foundation and method")
        form = QFormLayout(form_box)
        self.foundation = member_combo(view, entries, foundation)
        form.addRow("Foundation:", self.foundation)
        self.bst = QComboBox()
        for k, label in fb.BST_SOURCES.items():
            self.bst.addItem(label, k)
        self.bst.setCurrentIndex(self.bst.findData(fb.BST_STAGE_RATIOS))
        form.addRow("Stat total:", self.bst)
        self.shape = QComboBox()
        for k, label in fb.SHAPE_SOURCES.items():
            self.shape.addItem(label, k)
        form.addRow("Stat shape:", self.shape)
        self.vfam = QComboBox()
        self.vfam.addItem("(choose a vanilla family)", "")
        for const, label in fb.vanilla_family_choices(profiles):
            self.vfam.addItem(label, const)
        self.vfam.setToolTip("Used by “A vanilla family's progression” and "
                             "“The vanilla family's shapes”. Only ratios "
                             "and proportions are copied, never the "
                             "vanilla values themselves.")
        form.addRow("Vanilla family:", self.vfam)
        for combo in (self.bst, self.shape, self.vfam):
            install_scroll_guard(combo)
        top.addWidget(form_box, 3)

        fields_box = QGroupBox("Normalize")
        grid = QGridLayout(fields_box)
        self.field_checks: Dict[str, QCheckBox] = {}
        defaults = {fb.F_STATS, fb.F_CATCH, fb.F_EXP, fb.F_EV}
        for i, f in enumerate(fb.available_fields(view)):
            cb = QCheckBox(fb.FIELD_LABELS[f])
            cb.setChecked(f in defaults)
            if f in fb.COPY_FIELDS:
                cb.setToolTip("Copied from the foundation.")
            self.field_checks[f] = cb
            grid.addWidget(cb, i // 2, i % 2)
        top.addWidget(fields_box, 2)
        self.controls.addLayout(top)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        for combo in (self.foundation, self.bst, self.shape, self.vfam):
            combo.currentIndexChanged.connect(lambda *_: self._timer.start())
        for cb in self.field_checks.values():
            cb.toggled.connect(lambda *_: self._timer.start())
        self.refresh()

    def options(self) -> fb.Options:
        return fb.Options(
            foundation=self.foundation.currentData(),
            fields=tuple(f for f, cb in self.field_checks.items()
                         if cb.isChecked()),
            bst_source=self.bst.currentData(),
            shape_source=self.shape.currentData(),
            vanilla_family=self.vfam.currentData() or "")

    def refresh(self) -> None:
        self.vfam.setEnabled(
            self.bst.currentData() == fb.BST_VANILLA_FAMILY
            or self.shape.currentData() == fb.SHAPE_VANILLA_FAMILY)
        self.set_results(*fb.suggest(self._view, self._profiles,
                                     self.options(), self._config))
