"""Warn when an edit leaves Egg Species settings out of step with families.

Shown only in a project whose ``GetEggSpecies`` reads an Egg Species table
(``core.egg_species``). An evolution edit, a regrouping, a stage change or a
species deletion can move a Pokémon to another family, or change what its
family starts with, while its Egg Species setting stays where it was. This
dialog lists exactly those Pokémon — written for someone who has never
looked at the engine — and offers three answers:

* **Update Egg Species** — set each listed Pokémon to the "Change to"
  column (the edit is kept);
* **Keep as they are** — keep the edit and the settings; the choice is
  remembered in the family settings so it does not warn again for the same
  situation;
* **Cancel my edit** — undo the edit; nothing changes.

Nothing is changed unless the user picks one of the first two. The caller
makes (or undoes) the edit; :func:`review` applies the user's answer to the
Egg Species model and the family settings.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from core import egg_species as es

UPDATE = "update"
KEEP = "keep"
CANCEL = "cancel"

_AMBER = QColor("#ffb74d")
_RED = QColor("#ef5350")

INTRO = (
    "<b>How eggs work in this project.</b> When two Pokémon make an Egg at "
    "the Day Care, the game looks at one parent — the mother, or the parent "
    "that is not the Ditto-like species — and reads that Pokémon's "
    "<i>Egg Species</i> setting to decide what hatches. A Pokémon with no "
    "setting hatches as itself.<br><br>"
    "Egg Species settings never change on their own when evolutions or "
    "families change, so the Pokémon below would keep hatching as they do "
    "now. Choose what should happen.")


def _plain(name: str) -> str:
    return name.title() if name.isupper() else name


def explain(issue: es.EggIssue, name: Callable[[str], str]) -> str:
    """One beginner-friendly paragraph: what the game does now, why that no
    longer matches, and what updating would do."""
    n, c = name(issue.species), name(issue.current)
    s = name(issue.suggested) if issue.suggested else ""
    firsts = ", ".join(name(f) for f in issue.firsts)
    if issue.suggested == issue.species:
        fix = (f" Updating removes its setting, so its eggs hatch as {n} "
               "itself.")
    elif s:
        fix = f" Updating makes its eggs hatch as {s}."
    else:
        fix = (" There is no single answer to suggest: pick one in the "
               "\"Change to\" column, or keep it if that is on purpose.")
    k = issue.kind
    if k == es.ISSUE_OTHER_FAMILY:
        where = (f" Its family now starts with {s}." if s and s != n else
                 "" if s else " Its family now has more than one starting "
                 f"Pokémon ({firsts}).")
        return ("You changed this Pokémon's evolutionary family. Its eggs "
                f"will still hatch as {c}, which is no longer in its family, "
                "unless you update its Egg Species setting." + where + fix)
    if k == es.ISSUE_NOT_FIRST:
        if s:
            return (f"Its eggs hatch as {c}, but its family now starts with "
                    f"{s}." + fix)
        return (f"Its eggs hatch as {c}, which is not one of its family's "
                f"starting Pokémon ({firsts})." + fix)
    if k == es.ISSUE_NO_ENTRY:
        return (f"It has no Egg Species setting, so its eggs hatch as {n} "
                f"itself. Its family now starts with {s}." + fix)
    if k == es.ISSUE_NEEDS_CHOICE:
        return (f"It has no Egg Species setting, so its eggs hatch as {n} "
                "itself, but it is not the start of its family. Its family "
                f"has more than one starting Pokémon ({firsts})." + fix)
    if k == es.ISSUE_TARGET_GONE:
        return (f"Its eggs are set to hatch as {c}, which will no longer "
                "exist. The game will not build until this is changed."
                + fix)
    if k == es.ISSUE_KEY_GONE:
        return (f"There is an Egg Species setting for {n}, which will no "
                "longer exist. The game will not build until it is removed. "
                "Updating removes it.")
    return ""


class EggSpeciesReviewDialog(QDialog):
    def __init__(self, parent, issues: Sequence[es.EggIssue],
                 change_text: str, names: Dict[str, str],
                 icon_for: Callable[[str], Optional[QIcon]],
                 order: Sequence[str], *, cancel_label: str = "Cancel my edit",
                 saved_now: bool = False):
        super().__init__(parent)
        self.setWindowTitle("This edit affects what hatches from Eggs")
        self.resize(940, 520)
        self.issues = list(issues)
        self.choice = CANCEL
        self._names = names
        self._icon_for = icon_for
        self._order = list(order)
        lay = QVBoxLayout(self)

        what = QLabel(f"<b>What you changed.</b> {change_text}")
        what.setWordWrap(True)
        lay.addWidget(what)
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(intro)

        self.table = QTableWidget(len(self.issues), 4)
        self.table.setHorizontalHeaderLabels(
            ["Pokémon", "Eggs hatch as now", "Change to", "What this means"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.setIconSize(QSize(32, 32))
        h = self.table.horizontalHeader()
        for col in range(3):
            h.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tips = (
            "The Pokémon whose Egg Species setting is affected.",
            "What its eggs hatch as in the game right now (and after your "
            "edit, unless you update it).",
            "What its eggs will hatch as if you click Update Egg Species. "
            "Pick another Pokémon from the list if you prefer; its family is "
            "listed first.",
            "Why this Pokémon is listed and what updating would do.")
        for col, tip in enumerate(tips):
            self.table.horizontalHeaderItem(col).setToolTip(tip)
        self._combos: List[QComboBox] = []
        for r, issue in enumerate(self.issues):
            self._fill_row(r, issue)
        lay.addWidget(self.table, 1)
        # Wrapped text needs the final column width before rows are sized.
        h.sectionResized.connect(
            lambda *_: self.table.resizeRowsToContents())

        blocking = any(i.blocking for i in self.issues)
        later = ("It is saved right away, together with the deletion."
                 if saved_now else
                 "Nothing is written to your game until you click File → "
                 "Save.")
        row = QHBoxLayout()
        row.addStretch(1)
        self.update_btn = QPushButton("Update Egg Species")
        self.update_btn.setToolTip(
            "Keep your edit and change each listed Pokémon's Egg Species "
            "setting to the \"Change to\" column, so its eggs hatch as that "
            f"Pokémon. {later} You can change any of them again later from "
            "the Egg species dropdown in the Breeding box.")
        self.update_btn.setDefault(True)
        self.update_btn.clicked.connect(lambda: self._done(UPDATE))
        row.addWidget(self.update_btn)
        self.keep_btn = QPushButton("Keep as they are")
        self.keep_btn.setToolTip(
            "Keep your edit AND the Egg Species settings: eggs keep hatching "
            "as shown in \"Eggs hatch as now\". Choose this when that is what "
            "you want. PorySuite remembers the choice (saved with the family "
            "settings), so it will not warn about these Pokémon again unless "
            "something changes, and the Balance Report stops listing them."
            if not blocking else
            "Not available: some of these settings name a Pokémon that will "
            "no longer exist, and the game cannot build with them. Update "
            "them, or cancel your edit.")
        self.keep_btn.setEnabled(not blocking)
        self.keep_btn.clicked.connect(lambda: self._done(KEEP))
        row.addWidget(self.keep_btn)
        self.cancel_btn = QPushButton(cancel_label)
        self.cancel_btn.setToolTip(
            "Undo the edit you just made. Your evolutions, families and Egg "
            "Species settings stay exactly as they were.")
        self.cancel_btn.clicked.connect(lambda: self._done(CANCEL))
        row.addWidget(self.cancel_btn)
        lay.addLayout(row)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.table.resizeRowsToContents()

    # ── rows ──────────────────────────────────────────────────────────────
    def _name(self, sp: str) -> str:
        return _plain(self._names.get(sp) or sp)

    def _item(self, sp: str, text: Optional[str] = None) -> QTableWidgetItem:
        it = QTableWidgetItem(text if text is not None else self._name(sp))
        icon = self._icon_for(sp) if sp else None
        if icon is not None and not icon.isNull():
            it.setIcon(icon)
        return it

    def _fill_row(self, r: int, issue: es.EggIssue) -> None:
        self.table.setItem(r, 0, self._item(issue.species))
        now = self._item(issue.current)
        if issue.blocking:
            now.setForeground(_RED)
            now.setToolTip("This Pokémon will no longer exist.")
        self.table.setItem(r, 1, now)
        combo = QComboBox()
        combo.setIconSize(QSize(32, 32))
        try:
            from ui.custom_widgets.scroll_guard import install_scroll_guard
            install_scroll_guard(combo)
        except Exception:
            pass
        if issue.kind == es.ISSUE_KEY_GONE:
            combo.addItem("Remove this setting", None)
            combo.setEnabled(False)
        else:
            first = [*issue.firsts,
                     *[m for m in issue.family if m not in issue.firsts]]
            if issue.species not in first:
                first.append(issue.species)
            for sp in first:
                label = self._name(sp) + (" (itself)" if sp == issue.species
                                          else "")
                combo.addItem(self._icon_for(sp) or QIcon(), label, sp)
            combo.insertSeparator(combo.count())
            for sp in self._order:
                if sp not in first:
                    combo.addItem(self._icon_for(sp) or QIcon(),
                                  self._name(sp), sp)
            want = issue.suggested or issue.current
            i = combo.findData(want)
            combo.setCurrentIndex(max(i, 0) if i >= 0 else -1)
            if i < 0:
                combo.setPlaceholderText(self._name(want))
        combo.setToolTip(
            "What this Pokémon's eggs will hatch as after Update Egg "
            "Species. Choosing the Pokémon itself means it has no setting "
            "and hatches as itself.")
        self._combos.append(combo)
        self.table.setCellWidget(r, 2, combo)
        note = QTableWidgetItem(explain(issue, self._name))
        if issue.suggested is None and not issue.blocking:
            note.setForeground(_AMBER)
        if issue.blocking:
            note.setForeground(_RED)
        note.setToolTip(note.text())
        self.table.setItem(r, 3, note)

    def choices(self) -> Dict[str, Optional[str]]:
        """``{species: what it should hatch as}`` for Update (None removes
        the entry). Rows left on what they hatch as now are not changed."""
        out: Dict[str, Optional[str]] = {}
        for issue, combo in zip(self.issues, self._combos):
            if issue.kind == es.ISSUE_KEY_GONE:
                out[issue.species] = None
                continue
            target = combo.currentData()
            if target and target != issue.current:
                out[issue.species] = (None if target == issue.species
                                      else target)
            elif issue.kind == es.ISSUE_TARGET_GONE:
                # It cannot stay on a species that will not exist.
                out[issue.species] = None
        return out

    def set_choice(self, species: str, target: str) -> bool:
        for issue, combo in zip(self.issues, self._combos):
            if issue.species == species:
                i = combo.findData(target)
                if i >= 0:
                    combo.setCurrentIndex(i)
                    return True
        return False

    def _done(self, choice: str) -> None:
        self.choice = choice
        (self.reject if choice == CANCEL else self.accept)()

    def reject(self) -> None:  # Esc or the window's close button
        self.choice = CANCEL
        super().reject()


def review(parent, before: Sequence[es.EggIssue],
           after: Sequence[es.EggIssue], change_text: str, model, config,
           names: Dict[str, str], icon_for: Callable[[str], Optional[QIcon]],
           order: Sequence[str], *, cancel_label: str = "Cancel my edit",
           saved_now: bool = False,
           _dialog: Optional[Callable] = None) -> Optional[str]:
    """Ask about the issues *after* an edit has that *before* it did not.

    Returns None when there is nothing to ask (no new issue), else UPDATE,
    KEEP or CANCEL. On UPDATE the chosen settings are put in *model* (an
    ``EggSpeciesModel``, saved at Save); on KEEP each issue is recorded in
    *config* (``FamilyConfig.set_egg_kept``). On CANCEL nothing is changed
    here and the caller undoes its edit. *_dialog* replaces the dialog's
    ``exec`` in tests: it receives the dialog and picks a choice."""
    new = es.new_issues(before, after)
    if not new:
        return None
    dlg = EggSpeciesReviewDialog(parent, new, change_text, names, icon_for,
                                 order, cancel_label=cancel_label,
                                 saved_now=saved_now)
    if _dialog is not None:
        _dialog(dlg)
    else:
        dlg.exec()
    if dlg.choice == UPDATE:
        for sp, target in dlg.choices().items():
            model.set(sp, target)
    elif dlg.choice == KEEP and config is not None:
        for issue in new:
            config.set_egg_kept(issue.species, issue.current,
                                issue.suggested)
    return dlg.choice
