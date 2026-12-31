"""ui/dialogs/family_findings.py — the Family Balance Assistant's findings
list (Family tab "Analysis" page) and the dex-wide Balance Report window.

Both only draw what ``core/family_analysis.py`` found; nothing here changes
the project. The default filter shows problems and "worth a look" findings,
so findings vanilla FireRed itself shows often and design choices (labelled
"for information") stay out of the way until asked for. Findings of one kind
on several Pokémon are grouped under an expandable row.
"""
from __future__ import annotations

import logging
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QTabWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from core import family_analysis as fa
from ui.custom_widgets.scroll_guard import install_scroll_guard

_log = logging.getLogger("FamilyBalance")

SPECIES_ROLE = Qt.ItemDataRole.UserRole + 10
FINDING_ROLE = Qt.ItemDataRole.UserRole + 11   # index into the shown list
GROUP_ROLE = Qt.ItemDataRole.UserRole + 12     # indexes of a group's findings
_SEVERITY_COLOURS = {fa.SEV_ISSUE: QColor("#e57373"),
                     fa.SEV_ADVICE: QColor("#ffb74d"),
                     fa.SEV_NOTE: QColor("#90a4ae")}
# (label, severities shown)
SEVERITY_FILTERS = (
    ("Problems and worth a look", (fa.SEV_ISSUE, fa.SEV_ADVICE)),
    ("Problems only", (fa.SEV_ISSUE,)),
    ("Everything, including vanilla-common", fa.SEVERITIES),
)


class FindingsView(QWidget):
    """Filterable findings tree with the selected finding's details below.

    Findings of the same kind on several Pokémon are grouped under one
    expandable row ("Group similar findings", on by default). Double-click a
    finding, or use its right-click menu or the "Go to the data" button, to
    open the data it is about: :attr:`open_requested` carries the species
    and the finding's field (empty when none). :attr:`intentional_requested`
    asks for the field to be marked as an intentional difference."""

    open_requested = pyqtSignal(str, str)
    intentional_requested = pyqtSignal(str, str)

    def __init__(self, parent=None, *, search: bool = False):
        super().__init__(parent)
        self._findings: List[fa.Finding] = []
        self._names: Dict[str, str] = {}
        self._icons: Dict[str, object] = {}
        self._shown: List[fa.Finding] = []
        self._can_mark = False
        self._describe: Optional[Callable[[str], str]] = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show:"))
        self.severity = QComboBox()
        for label, _sev in SEVERITY_FILTERS:
            self.severity.addItem(label)
        self.severity.setToolTip(
            "Which findings to list.\n"
            "• Problem (red): data the game can never use, such as egg "
            "moves no egg can get.\n"
            "• Worth a look (amber): something vanilla FireRed (almost) "
            "never does.\n"
            "• For information (grey): a design choice or something vanilla "
            "does often — transformations, specialised stats and different "
            "move compatibility between stages are listed here, not as "
            "problems.")
        install_scroll_guard(self.severity)
        self.severity.currentIndexChanged.connect(self._rebuild)
        row.addWidget(self.severity)
        self.categories = QToolButton()
        self.categories.setText("All categories")
        self.categories.setToolTip("Untick a category to hide its findings.")
        self.categories.setPopupMode(
            QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.categories)
        self._cat_actions: Dict[str, QAction] = {}
        for key, label in fa.CATEGORY_LABELS.items():
            act = QAction(label, menu)
            act.setCheckable(True)
            act.setChecked(True)
            act.toggled.connect(self._rebuild)
            menu.addAction(act)
            self._cat_actions[key] = act
        self.categories.setMenu(menu)
        row.addWidget(self.categories)
        self.group = QCheckBox("Group similar findings")
        self.group.setChecked(True)
        self.group.setToolTip(
            "Put findings of the same kind on several Pokémon under one row "
            "you can expand, for example every Pokémon whose eggs hatch as "
            "another species. Untick to list every finding on its own row.")
        self.group.toggled.connect(self._rebuild)
        row.addWidget(self.group)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by Pokémon, move or text")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._rebuild)
        self.search.setVisible(search)
        row.addWidget(self.search, 1)
        if not search:
            row.addStretch(1)
        self.count = QLabel()
        self.count.setStyleSheet("color: #b0bec5;")
        row.addWidget(self.count)
        lay.addLayout(row)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Pokémon", "Severity", "Category",
                                   "Finding"])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection)
        hh = self.tree.header()
        hh.setStretchLastSection(True)
        for c in range(3):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._show_detail)
        self.tree.itemDoubleClicked.connect(self._on_double)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_menu)
        lay.addWidget(self.tree, 1)
        drow = QHBoxLayout()
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setMinimumHeight(48)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop)
        drow.addWidget(self.detail, 1)
        self.go_btn = QPushButton("Go to the data")
        self.go_btn.setToolTip(
            "Open the data the selected finding is about: the family page "
            "that edits it (Level-up Moves, Compatibility, Compare or "
            "Evolutions), selecting that Pokémon. Select a single finding "
            "(not a group row) to use it.")
        self.go_btn.clicked.connect(self._go_current)
        drow.addWidget(self.go_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(drow)

    # data
    def set_findings(self, findings: Sequence[fa.Finding],
                     names: Optional[Mapping[str, str]] = None,
                     icons: Optional[Mapping[str, object]] = None) -> None:
        self._findings = list(findings)
        self._names = dict(names or {})
        self._icons = dict(icons or {})
        self._rebuild()

    def set_move_describer(self, describe: Optional[Callable[[str], str]]
                           ) -> None:
        """Give a finding's hover text the details of the moves it names
        (the editor's move details)."""
        self._describe = describe

    def _moves_tip(self, f: fa.Finding, limit: int = 3) -> str:
        if self._describe is None or not f.moves:
            return ""
        parts = []
        for mv in f.moves[:limit]:
            try:
                t = self._describe(mv)
            except Exception:
                t = ""
            if t:
                parts.append(t)
        more = len(f.moves) - limit
        if parts and more > 0:
            parts.append(f"… and {more} more move(s).")
        return "\n\n".join(parts)

    def set_can_mark_intentional(self, on: bool) -> None:
        """Offer "mark as intentional" in the right-click menu."""
        self._can_mark = bool(on)

    def shown(self) -> List[fa.Finding]:
        cats = [k for k, a in self._cat_actions.items() if a.isChecked()]
        return fa.filter_findings(
            self._findings,
            severities=SEVERITY_FILTERS[self.severity.currentIndex()][1],
            categories=cats, text=self.search.text() if
            self.search.isVisible() or self.search.text() else "",
            names=self._names)

    def _name(self, sp: str) -> str:
        return self._names.get(sp) or sp.replace("SPECIES_", "").title()

    def _item(self, f: fa.Finding, index: int) -> QTreeWidgetItem:
        it = QTreeWidgetItem([self._name(f.species),
                              fa.SEVERITY_LABELS[f.severity],
                              fa.CATEGORY_LABELS[f.category], f.title])
        icon = self._icons.get(f.species)
        if icon is not None and not icon.isNull():
            it.setIcon(0, icon)
        it.setForeground(1, _SEVERITY_COLOURS[f.severity])
        it.setData(0, SPECIES_ROLE, f.species)
        it.setData(0, FINDING_ROLE, index)
        tip = "\n".join(x for x in (f.detail, f.basis) if x)
        moves = self._moves_tip(f)
        if moves:
            tip += "\n\n" + moves
        for c in range(4):
            it.setToolTip(c, tip)
        return it

    def _rebuild(self, *_):
        cats = [a for a in self._cat_actions.values() if a.isChecked()]
        self.categories.setText(
            "All categories" if len(cats) == len(self._cat_actions)
            else f"{len(cats)} of {len(self._cat_actions)} categories")
        shown = self.shown()
        hidden = len(self._findings) - len(shown)
        self.count.setText(f"{len(shown)} shown" +
                           (f", {hidden} hidden by the filter" if hidden
                            else ""))
        self._shown = shown
        self.tree.blockSignals(True)
        self.tree.clear()
        groups: Dict[str, List[int]] = {}
        order: List[str] = []
        for i, f in enumerate(shown):
            key = f.code if self.group.isChecked() else f"#{i}"
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append(i)
        for key in order:
            idx = groups[key]
            if len(idx) == 1:
                self.tree.addTopLevelItem(self._item(shown[idx[0]], idx[0]))
                continue
            first = shown[idx[0]]
            worst = min((shown[i].severity for i in idx),
                        key=fa.SEVERITIES.index)
            who = sorted({self._name(shown[i].species) for i in idx})
            head = QTreeWidgetItem([
                f"{len(who)} Pokémon" if len(who) > 1 else who[0],
                fa.SEVERITY_LABELS[worst],
                fa.CATEGORY_LABELS[first.category],
                f"{fa.group_label(first.code, first.category)} "
                f"({len(idx)})"])
            head.setForeground(1, _SEVERITY_COLOURS[worst])
            head.setData(0, GROUP_ROLE, idx)
            tip = ", ".join(who) + "\nExpand the row to see each one."
            for c in range(4):
                head.setToolTip(c, tip)
            for i in idx:
                head.addChild(self._item(shown[i], i))
            self.tree.addTopLevelItem(head)
        self.tree.blockSignals(False)
        first = self.tree.topLevelItem(0)
        if first is not None:
            self.tree.setCurrentItem(first)
        # Always redraw the details: selecting the same row again sends no
        # signal, and the old text would describe a finding no longer shown.
        self._show_detail()

    def _current(self) -> Optional[fa.Finding]:
        it = self.tree.currentItem()
        if it is None:
            return None
        i = it.data(0, FINDING_ROLE)
        return self._shown[i] if isinstance(i, int) and \
            0 <= i < len(self._shown) else None

    def current_finding(self) -> Optional[fa.Finding]:
        return self._current()

    def _show_detail(self, *_):
        from html import escape
        it = self.tree.currentItem()
        f = self._current()
        self.go_btn.setEnabled(f is not None)
        if it is None:
            self.detail.setText(
                "Nothing to show with this filter." if self._findings
                else "No findings.")
            return
        if f is None:
            idx = it.data(0, GROUP_ROLE) or []
            fs = [self._shown[i] for i in idx if 0 <= i < len(self._shown)]
            if not fs:
                self.detail.setText("")
                return
            lines = [f"<b>{escape(fa.group_label(fs[0].code, fs[0].category))}"
                     f" — {len(fs)} findings</b>"]
            for x in fs[:12]:
                lines.append(f"• {escape(self._name(x.species))}: "
                             f"{escape(x.title)}")
            if len(fs) > 12:
                lines.append(f"… and {len(fs) - 12} more (expand the row).")
            self.detail.setText("<br>".join(lines))
            return
        parts = [f"<b>{escape(self._name(f.species))}: "
                 f"{escape(f.title)}</b>"]
        if f.detail:
            parts.append(escape(f.detail))
        if f.basis:
            parts.append(f"<span style='color:#b0bec5'>Basis: "
                         f"{escape(f.basis)}</span>")
        self.detail.setText("<br>".join(parts))

    def _go_current(self) -> None:
        f = self._current()
        if f is not None:
            self.open_requested.emit(f.species, f.field)

    def _on_double(self, item, _col=0):
        i = item.data(0, FINDING_ROLE)
        if isinstance(i, int) and 0 <= i < len(self._shown):
            f = self._shown[i]
            self.open_requested.emit(f.species, f.field)

    def _on_menu(self, pos) -> None:
        it = self.tree.itemAt(pos)
        if it is None:
            return
        self.tree.setCurrentItem(it)
        f = self._current()
        if f is None:
            return
        menu = QMenu(self)
        go = menu.addAction(f"Go to {self._name(f.species)}'s data")
        mark = None
        if self._can_mark and f.field:
            from core import family_balance as fb
            mark = menu.addAction(
                f"Mark “{fb.FIELD_LABELS.get(f.field, f.field)}” of "
                f"{self._name(f.species)} as an intentional difference")
            mark.setToolTip("Findings about it are no longer reported.")
        act = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if act is go:
            self.open_requested.emit(f.species, f.field)
        elif mark is not None and act is mark:
            self.intentional_requested.emit(f.species, f.field)


class BalanceReportDialog(QDialog):
    """The dex-wide Balance Report: every family's findings, the dex
    summary beside vanilla's, and exports. Not modal, so the editor stays
    usable while it is open."""

    def __init__(self, parent, analyzer: fa.Analyzer,
                 findings: Sequence[fa.Finding], summary: Mapping,
                 names: Mapping[str, str], icons: Mapping[str, object],
                 root: str = "",
                 open_species: Optional[Callable[[str, str], None]] = None):
        super().__init__(parent)
        self.setWindowTitle("Balance Report")
        self.resize(1000, 720)
        self._analyzer = analyzer
        self._findings = list(findings)
        self._summary = dict(summary)
        self._root = root
        self._open_species = open_species
        lay = QVBoxLayout(self)
        intro = QLabel(
            "Advice for the whole Pokédex, measured against vanilla FireRed. "
            "Nothing here changes your project. Double-click a finding to "
            "open that Pokémon's data.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        tabs = QTabWidget()
        self.view = FindingsView(search=True)
        self.view.set_findings(self._findings, names, icons)
        self.view.open_requested.connect(self._activate)
        tabs.addTab(self.view, "Findings")
        self.summary_view = QTextBrowser()
        self.summary_view.setOpenLinks(False)
        md = fa.report_markdown(analyzer, [], self._summary,
                                "Dex summary")
        # The summary tab leaves out the (empty) findings table.
        self.summary_view.setMarkdown(md.split("\n## All findings")[0])
        tabs.addTab(self.summary_view, "Dex summary")
        lay.addWidget(tabs, 1)
        row = QHBoxLayout()
        self.json_btn = QPushButton("Export JSON…")
        self.json_btn.clicked.connect(lambda: self._export("json"))
        self.md_btn = QPushButton("Export Markdown…")
        self.md_btn.clicked.connect(lambda: self._export("md"))
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(self.json_btn)
        row.addWidget(self.md_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)

    def _activate(self, sp: str, field: str) -> None:
        if self._open_species:
            self._open_species(sp, field)

    def export_text(self, kind: str, findings: Sequence[fa.Finding]) -> str:
        if kind == "json":
            return fa.report_json(self._analyzer, findings, self._summary)
        return fa.report_markdown(self._analyzer, findings, self._summary)

    def _export(self, kind: str) -> None:
        from ui import project_file_dialogs as pfd
        ext, flt = (("json", "JSON (*.json)") if kind == "json"
                    else ("md", "Markdown (*.md)"))
        path = pfd.get_save_file_name(
            self, "Export Balance Report", "balance_report",
            f"balance_report.{ext}", flt, root=self._root or None)
        if not path:
            return
        findings = self.view.shown()
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(self.export_text(kind, findings))
        except OSError as e:
            _log.exception("Balance Report export failed")
            QMessageBox.warning(self, "Export Balance Report",
                                f"The report could not be written:\n{e}")
            return
        QMessageBox.information(
            self, "Export Balance Report",
            f"Exported {len(findings)} findings (the current filter) and "
            f"the dex summary to:\n{path}")
