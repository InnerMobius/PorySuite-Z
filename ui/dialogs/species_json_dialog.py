"""Dialogs for the species data JSON export / import.

The work is done by ``core/species_json.py``; these windows only ask what to
export, and show the import preview so the user can pick what to apply.
Nothing here writes project files: an applied import becomes ordinary unsaved
edits in the Pokemon editor.

Species are listed the way the Pokemon editor's species list shows them: in
its order, with its icons, Pokedex numbers and forms nested under their base
species. Constants are kept to tooltips.
"""
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QRadioButton,
    QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core import species_json as sj

_CONST_ROLE = Qt.ItemDataRole.UserRole
_SEARCH_ROLE = Qt.ItemDataRole.UserRole + 1
_CONTEXT_ROLE = Qt.ItemDataRole.UserRole + 2


@dataclass
class SpeciesEntry:
    """One row of a species picker, as the editor's species list shows it."""
    const: str
    name: str
    dex: int | None = None
    parent: str | None = None      # base species of a form
    icon: QIcon | None = None

    @property
    def label(self) -> str:
        if self.parent is None and isinstance(self.dex, int):
            return f"#{self.dex:03d}  {self.name}"
        return self.name

    @property
    def tooltip(self) -> str:
        if self.parent:
            return f"{self.const}\nForm of {self.parent}"
        return self.const


def entries_from_tree(tree, dex_of=None) -> list[SpeciesEntry]:
    """Species entries read from the Pokemon editor's species tree (column 0
    name + icon, column 1 constant, forms as children), so the dialogs show
    exactly what the editor shows. *dex_of(const)* gives a Pokedex number."""
    out = []
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        const = top.text(1)
        if not const:
            continue
        out.append(SpeciesEntry(const, top.text(0) or const,
                                dex_of(const) if dex_of else None, None,
                                top.icon(0)))
        for j in range(top.childCount()):
            ch = top.child(j)
            if ch.text(1):
                out.append(SpeciesEntry(ch.text(1), ch.text(0) or ch.text(1),
                                        None, const, ch.icon(0)))
    return out


def _check(item, on: bool):
    item.setCheckState(0, Qt.CheckState.Checked if on
                       else Qt.CheckState.Unchecked)


def _is_checked(item) -> bool:
    return item.checkState(0) == Qt.CheckState.Checked


class SpeciesPicker(QWidget):
    """Checkable species tree with a filter box, bulk buttons and a count."""

    changed = pyqtSignal()

    def __init__(self, entries, checked=(), parent=None, notes=None):
        """*entries*: SpeciesEntry list in display order. *checked*: the
        constants ticked to start with. *notes*: {const: extra text} shown
        after the name (e.g. "not in this project")."""
        super().__init__(parent)
        notes = notes or {}
        checked = set(checked)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by name, number or constant…")
        self.search.setClearButtonEnabled(True)
        row.addWidget(self.search, 1)
        self.b_all = QPushButton("Select shown")
        self.b_none = QPushButton("Clear shown")
        self.b_all.setToolTip("Tick every species the filter shows.")
        self.b_none.setToolTip("Untick every species the filter shows.")
        row.addWidget(self.b_all)
        row.addWidget(self.b_none)
        lay.addLayout(row)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIconSize(QSize(32, 32))   # as the editor's species list
        lay.addWidget(self.tree, 1)
        self.count = QLabel()
        lay.addWidget(self.count)

        self._items: dict[str, QTreeWidgetItem] = {}
        self.tree.blockSignals(True)
        for e in entries:
            text = e.label + (f"  — {notes[e.const]}" if e.const in notes
                              else "")
            parent = self._items.get(e.parent) if e.parent else None
            it = QTreeWidgetItem([text])
            it.setData(0, _CONST_ROLE, e.const)
            it.setToolTip(0, e.tooltip)
            if e.icon is not None and not e.icon.isNull():
                it.setIcon(0, e.icon)
            if e.const in notes:
                it.setForeground(0, QColor("#e57373"))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            _check(it, e.const in checked)
            if parent is not None:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            self._items[e.const] = it
            it.setData(0, _SEARCH_ROLE, " ".join(
                x for x in (e.name.lower(), e.const.lower(),
                            f"#{e.dex:03d} {e.dex}" if isinstance(e.dex, int)
                            else "") if x))
        self.tree.blockSignals(False)
        self.search.textChanged.connect(self._filter)
        self.b_all.clicked.connect(lambda: self._set_shown(True))
        self.b_none.clicked.connect(lambda: self._set_shown(False))
        self.tree.itemChanged.connect(lambda *_: self._changed())
        self._update_count()

    # ── state ──
    def constants(self) -> list[str]:
        return list(self._items)

    def selected(self) -> list[str]:
        return [c for c, it in self._items.items() if _is_checked(it)]

    def set_checked(self, consts, on=True):
        self.tree.blockSignals(True)
        for c in consts:
            if c in self._items:
                _check(self._items[c], on)
        self.tree.blockSignals(False)
        self._changed()

    def scroll_to(self, const):
        it = self._items.get(const)
        if it is not None:
            if it.parent() is not None:
                it.parent().setExpanded(True)
            self.tree.scrollToItem(it)

    # ── internals ──
    def _changed(self):
        self._update_count()
        self.changed.emit()

    def _update_count(self):
        n = len(self.selected())
        self.count.setText(f"{n} of {len(self._items)} selected")

    def _filter(self, text):
        q = text.strip().lower()

        def hit(it):
            return q in (it.data(0, _SEARCH_ROLE) or "")
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            top_match = not q or hit(top)
            any_child = False
            for j in range(top.childCount()):
                ch = top.child(j)
                ch.setHidden(not (top_match or hit(ch)))
                any_child = any_child or (bool(q) and hit(ch))
            top.setHidden(not (top_match or any_child))
            # shown only to hold a matching form: not itself a match, so
            # "Select shown" leaves it alone
            top.setData(0, _CONTEXT_ROLE, bool(not top_match and any_child))
            if q and any_child:
                top.setExpanded(True)

    def _set_shown(self, on):
        self.tree.blockSignals(True)
        for it in self._items.values():
            if it.isHidden() or it.data(0, _CONTEXT_ROLE) or (
                    it.parent() is not None and it.parent().isHidden()):
                continue
            _check(it, on)
        self.tree.blockSignals(False)
        self._changed()


class SpeciesExportDialog(QDialog):
    """Ask which species to export: the current one, its evolution family, a
    selection, or all."""

    def __init__(self, parent, entries, current=None, family=()):
        """*entries*: SpeciesEntry list in the editor's order. *family*: the
        constants of *current*'s family, itself and forms included."""
        super().__init__(parent)
        self.setWindowTitle("Export Species Data (JSON)")
        lay = QVBoxLayout(self)
        intro = QLabel("Save species data to a JSON file, with reference "
                       "tables for moves, abilities, items and types. "
                       "Unsaved edits are included.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        by_const = {e.const: e for e in entries}
        cur = by_const.get(current) if current else None
        self.r_current = QRadioButton(
            f"Only {cur.name}" if cur else "Only the species shown in the "
            "editor")
        if cur:
            self.r_current.setToolTip(cur.tooltip)
        self._family = [c for c in family if c in by_const] if cur else []
        if len(self._family) > 1:
            self.r_family = QRadioButton(
                f"{cur.name}'s whole evolution family "
                f"({len(self._family)} species and forms)")
            self.r_family.setToolTip(
                "\n".join(by_const[c].label for c in self._family))
        else:
            self.r_family = QRadioButton("The whole evolution family")
            self.r_family.setEnabled(False)
            self.r_family.setToolTip(
                f"{cur.name} has no evolution relatives or forms." if cur
                else "Select a species in the editor first.")
        self.r_some = QRadioButton("Choose species…")
        self.r_all = QRadioButton(f"All {len(entries)} species and forms")
        modes = (self.r_current, self.r_family, self.r_some, self.r_all)
        for r in modes:
            lay.addWidget(r)
        self.picker = SpeciesPicker(entries, [current] if cur else [])
        lay.addWidget(self.picker, 1)
        if cur:
            self.r_current.setChecked(True)
        else:
            self.r_current.setEnabled(False)
            self.r_all.setChecked(True)
        self._current = current if cur else None
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = bb.addButton("Export…",
                                   QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for r in modes:
            r.toggled.connect(self._mode_changed)
        self.picker.changed.connect(self._update_ok)
        self.selection = None
        self._mode_changed()

    def _mode_changed(self, *_):
        some = self.r_some.isChecked()
        self.picker.setVisible(some)
        if some:
            self.resize(max(self.width(), 480), max(self.height(), 560))
            if self._current:
                self.picker.scroll_to(self._current)
        else:
            self.setMinimumHeight(0)
            self.resize(max(self.width(), 480), 1)
            self.adjustSize()
        self._update_ok()

    def _update_ok(self):
        self.ok_btn.setEnabled(not self.r_some.isChecked()
                               or bool(self.picker.selected()))

    def _accept(self):
        if self.r_all.isChecked():
            self.selection = None
        elif self.r_current.isChecked():
            self.selection = [self._current]
        elif self.r_family.isChecked():
            self.selection = list(self._family)
        else:
            self.selection = self.picker.selected()
            if not self.selection:
                return  # nothing ticked: stay open
        self.accept()


def _data_list(groups) -> QListWidget:
    lst = QListWidget()
    for g in groups:
        it = QListWidgetItem(sj.GROUP_LABELS.get(g, g))
        it.setData(_CONST_ROLE, g)
        it.setToolTip(f'"{g}" in the file')
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked)
        lst.addItem(it)
    return lst


def _list_checked(lst: QListWidget) -> list:
    return [lst.item(i).data(_CONST_ROLE) for i in range(lst.count())
            if lst.item(i).checkState() == Qt.CheckState.Checked]


class SpeciesImportDialog(QDialog):
    """Preview an import, choose species and data, then apply.

    *plan_fn(species, groups, allow_conflicts)* returns an ImportPlan for the
    current choices. The dialog never applies anything itself: on Apply it
    accepts, and the caller applies ``self.plan``.
    """

    def __init__(self, parent, doc, plan_fn, entries=None, path=""):
        super().__init__(parent)
        self.setWindowTitle("Import Species Data (JSON)")
        self.resize(1040, 720)
        self._plan_fn = plan_fn
        self.plan = None
        recs = doc.get("species") if isinstance(doc, dict) else None
        recs = recs if isinstance(recs, dict) else {}
        entries = list(entries or [])
        self._entries = {e.const: e for e in entries}
        lay = QVBoxLayout(self)

        proj = (doc.get("project") or {}).get("name") \
            if isinstance(doc.get("project"), dict) else None
        when = str(doc.get("exported_at") or "?").replace("T", " ")[:16]
        what = f"{len(recs)} species"
        if doc.get("scope") == "family" and recs:
            first = next(iter(recs))
            e = self._entries.get(first)
            what = f"evolution family of {e.name if e else first}, {what}"
        head = QLabel(f"<b>{path}</b> — {what}, exported {when}"
                      + (f" from “{proj}”" if proj else ""))
        head.setTextFormat(Qt.TextFormat.RichText)
        self.head = head
        lay.addWidget(head)
        note = QLabel("Applying makes ordinary unsaved edits: File → Save "
                      "keeps them, F5 discards them.")
        note.setStyleSheet("color: palette(placeholder-text);")
        lay.addWidget(note)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        g_sp = QGroupBox("Species")
        gl = QVBoxLayout(g_sp)
        # The file's species, in the editor's order; any the project does not
        # have go last, marked, so their problem shows in the preview.
        in_file = set(recs)
        shown = [e for e in entries if e.const in in_file]
        known = {e.const for e in shown}
        # a form whose base is not in the file is still listed, at top level
        shown = [SpeciesEntry(e.const, e.name, e.dex,
                              e.parent if e.parent in known else None, e.icon)
                 if e.parent and e.parent not in known else e for e in shown]
        missing = [c for c in recs if c not in known]
        shown += [SpeciesEntry(c, c) for c in missing]
        self.picker = SpeciesPicker(
            shown, list(recs),
            notes={c: "not in this project" for c in missing})
        gl.addWidget(self.picker)
        ll.addWidget(g_sp, 3)

        g_gr = QGroupBox("Data")
        grl = QVBoxLayout(g_gr)
        present = set()
        for rec in recs.values():
            if isinstance(rec, dict):
                present.update(g for g in rec if g in sj.EDITABLE_GROUPS)
        self.gr_list = _data_list(
            [g for g in sj.EDITABLE_GROUPS if g in present])
        grl.addWidget(self.gr_list)
        brow = QHBoxLayout()
        b_all = QPushButton("Select all")
        b_none = QPushButton("Clear")
        b_all.clicked.connect(lambda: self._set_groups(True))
        b_none.clicked.connect(lambda: self._set_groups(False))
        brow.addWidget(b_all)
        brow.addWidget(b_none)
        brow.addStretch(1)
        grl.addLayout(brow)
        ll.addWidget(g_gr, 2)
        self.allow_conflicts = QCheckBox(
            "Overwrite data changed in the project since the export")
        self.allow_conflicts.setToolTip(
            "Off: data the file would change, that was also changed in the "
            "editor after the file was exported, blocks the import.\n"
            "On: the file's values win.")
        ll.addWidget(self.allow_conflicts)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.RichText)
        rl.addWidget(self.status)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Species / data", "Details"])
        self.tree.setColumnWidth(0, 300)
        self.tree.setIconSize(QSize(24, 24))
        rl.addWidget(self.tree, 1)
        split.addWidget(right)
        split.setSizes([380, 660])
        lay.addWidget(split, 1)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_btn = bb.addButton("Apply to editor",
                                      QDialogButtonBox.ButtonRole.AcceptRole)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self.refresh)
        self.picker.changed.connect(self._timer.start)
        self.gr_list.itemChanged.connect(lambda *_: self._timer.start())
        self.allow_conflicts.toggled.connect(lambda *_: self._timer.start())
        self.refresh()

    def _set_groups(self, on):
        self.gr_list.blockSignals(True)
        for i in range(self.gr_list.count()):
            self.gr_list.item(i).setCheckState(
                Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.gr_list.blockSignals(False)
        self._timer.start()

    def choices(self):
        return (self.picker.selected(), _list_checked(self.gr_list),
                self.allow_conflicts.isChecked())

    def _species_cell(self, item, col, const):
        e = self._entries.get(const)
        if e is None:
            item.setText(col, const or "File")
            return
        item.setText(col, e.label if e.parent is None
                     else f"{e.name} (form)")
        item.setToolTip(col, e.tooltip)
        if e.icon is not None and not e.icon.isNull():
            item.setIcon(col, e.icon)

    def refresh(self):
        species, groups, allow = self.choices()
        plan = self._plan_fn(species, groups, allow)
        self.plan = plan
        self.tree.clear()
        bold = self.tree.font()
        bold.setBold(True)

        def section(title, colour):
            top = QTreeWidgetItem([title, ""])
            top.setFont(0, bold)
            top.setForeground(0, colour)
            top.setFirstColumnSpanned(True)
            self.tree.addTopLevelItem(top)
            return top

        def problem_rows(top, problems):
            by_sp: dict = {}
            for p in problems:
                by_sp.setdefault(p.species, []).append(p)
            for sp, ps in by_sp.items():
                node = QTreeWidgetItem(top)
                self._species_cell(node, 0, sp)
                if len(ps) == 1:
                    node.setText(1, self._problem_text(ps[0]))
                    continue
                node.setText(1, f"{len(ps)} problems")
                for p in ps:
                    QTreeWidgetItem(node, [self._where(p),
                                           p.message]).setToolTip(1, p.message)
                node.setExpanded(True)

        if plan.errors:
            top = section(f"Problems ({len(plan.errors)})",
                          QColor("#e57373"))
            problem_rows(top, plan.errors)
            top.setExpanded(True)
        if plan.warnings:
            top = section(f"Warnings ({len(plan.warnings)})",
                          QColor("#ffb74d"))
            problem_rows(top, plan.warnings)
            top.setExpanded(len(plan.warnings) <= 20)
        changed = plan.changed_species()
        if changed:
            top = section(f"Changes ({len(plan.changes)} in "
                          f"{len(changed)} species)", QColor("#81c784"))
            by_sp: dict = {}
            for ch in plan.changes:
                by_sp.setdefault(ch.species, []).append(ch)
            for sp, chs in by_sp.items():
                node = QTreeWidgetItem(top)
                self._species_cell(node, 0, sp)
                node.setText(1, f"{len(chs)} change(s)")
                for ch in chs:
                    text = sj.summarise_change(ch, with_label=False)
                    QTreeWidgetItem(node, [
                        sj.GROUP_LABELS.get(ch.group, ch.group),
                        text]).setToolTip(1, text)
                node.setExpanded(len(by_sp) <= 10)
            top.setExpanded(True)
        if not species or not groups:
            self.status.setText("Tick at least one species and one kind of "
                                "data.")
        elif plan.errors:
            self.status.setText(
                f"<b style='color:#e57373'>{len(plan.errors)} problem(s) — "
                "nothing can be applied.</b> Fix them in the file, or untick "
                "the species or data they belong to.")
        elif not changed:
            self.status.setText("The selected data already matches the "
                                "project. There is nothing to apply.")
        else:
            self.status.setText(
                f"<b>Ready:</b> {len(plan.changes)} change(s) to "
                f"{len(changed)} species passed every check.")
        self.apply_btn.setEnabled(plan.ok and bool(changed))

    @staticmethod
    def _where(p) -> str:
        if p.group:
            label = sj.GROUP_LABELS.get(p.group, p.group)
            sub = p.path[len(p.group):].lstrip(".") \
                if p.path.startswith(p.group) else p.path
            return f"{label} — {sub}" if sub else label
        return p.path or "File"

    def _problem_text(self, p) -> str:
        where = self._where(p)
        return f"{where}: {p.message}" if (p.group or p.path) else p.message

    def _accept(self):
        self._timer.stop()
        self.refresh()  # the plan applied is the one shown
        if self.plan is not None and self.plan.ok and \
                self.plan.changed_species():
            self.accept()
