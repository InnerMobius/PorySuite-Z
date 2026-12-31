"""Tools → Engine Patches…: one window for every patch PorySuite applies.

The Tools menu was collecting one "Install X…" entry per engine patch, which
buried the real tools under setup buttons. This window replaces all of them,
styled after the first-run setup wizard (``core/programsetup.py``): a welcome
page that says what the window is, then a checklist of rows — bold name,
status badge, Install/Remove buttons — grouped by kind, with statuses checked
on a background thread so the window opens instantly.

The window owns no patch logic. It reads the list from
``core.engine_patches`` (a Qt-free registry) and calls each entry's own
install/remove wrapper, so adding a patch means adding a ``PatchSpec``, not
touching this file. Opening the window changes nothing in the game.
"""

from __future__ import annotations

import logging

from PyQt6.QtCore import Qt, QObject, QThread, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton,
    QWidget, QScrollArea, QStackedWidget, QMessageBox,
)

from core import engine_patches as ep

_log = logging.getLogger("PorySuite.EnginePatches")

_BADGE_PAD = ("border-radius:3px; padding:1px 6px; font-weight:bold; "
              "font-size:11px;")

_BADGES = {
    ep.INSTALLED:         ("✓ Installed",   "background:#2d6e2d; color:#ccffcc;"),
    ep.INSTALLED_BY_HAND: ("✓ By hand",     "background:#2d6e2d; color:#ccffcc;"),
    ep.NOT_INSTALLED:     ("Not installed", "background:#555533; color:#ffeecc;"),
    ep.PARTIAL:           ("◐ Partial",     "background:#7a5a20; color:#ffeecc;"),
    ep.NOT_APPLICABLE:    ("N/A",           "background:#444; color:#999;"),
    ep.UNKNOWN:           ("?",             "background:#7a2020; color:#ffeecc;"),
}

_KIND_HEADERS = [
    (ep.MANUAL, "Install on demand",
     "Optional engine changes. Each one says what it edits before anything "
     "is written; back up or commit your game first."),
    (ep.ONE_WAY, "One-way changes",
     "These permanently rewrite engine source. They cannot be undone from "
     "the app — only Git can bring the old code back."),
    (ep.AUTO, "Applied automatically by features",
     "PorySuite installs these the first time a feature needs them. They "
     "are listed here so nothing happens behind your back; each is managed "
     "from the tab that uses it."),
]


class _ScanWorker(QObject):
    """Runs every status probe off the main thread, one result at a time."""
    result = pyqtSignal(str, object)    # (patch key, PatchStatus or None)
    finished = pyqtSignal()

    def __init__(self, root: str):
        super().__init__()
        self._root = root

    def run(self):
        for spec in ep.available_patches():
            try:
                status = spec.status(self._root)
            except Exception:
                _log.exception("status probe failed: %s", spec.key)
                status = None
            self.result.emit(spec.key, status)
        self.finished.emit()


class _PatchRow(QWidget):
    """Wizard-style row: name | badge | buttons, with the explanation under it."""

    def __init__(self, spec: ep.PatchSpec, dialog: "EnginePatchesDialog",
                 parent=None):
        super().__init__(parent)
        self._spec = spec
        self._dialog = dialog
        self._status: ep.PatchStatus | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 6)
        outer.setSpacing(1)

        row = QHBoxLayout()
        row.setSpacing(8)

        name_lbl = QLabel(spec.title)
        name_font = QFont()
        name_font.setBold(True)
        name_lbl.setFont(name_font)
        name_lbl.setMinimumWidth(170)
        row.addWidget(name_lbl)

        if spec.kind == ep.AUTO:
            chip = QLabel("automatic")
            chip.setStyleSheet("color:#888; font-size:9px; border:1px solid "
                               "#555; border-radius:3px; padding:0 4px;")
            chip.setFixedHeight(16)
            row.addWidget(chip)

        row.addStretch(1)

        self._badge = QLabel("Checking…")
        self._badge.setMinimumWidth(100)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setStyleSheet(_BADGE_PAD + "background:#333; color:#aaa;")
        row.addWidget(self._badge)

        self._install_btn = QPushButton("Install…")
        self._remove_btn = QPushButton("Remove…")
        for btn in (self._install_btn, self._remove_btn):
            btn.setFixedHeight(24)
            btn.setMinimumWidth(90)
            btn.setAutoDefault(False)
            btn.setVisible(False)
            row.addWidget(btn)
        self._install_btn.clicked.connect(self._on_install)
        self._remove_btn.clicked.connect(self._on_remove)
        outer.addLayout(row)

        desc = spec.explanation
        if spec.kind == ep.AUTO and spec.managed_by:
            desc += f" Managed from the {spec.managed_by}."
        desc_lbl = QLabel(desc)
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color:#888888; font-size:9px;")
        outer.addWidget(desc_lbl)

        self._detail_lbl = QLabel("")
        self._detail_lbl.setWordWrap(True)
        self._detail_lbl.setStyleSheet("color:#aaaaaa; font-size:9px; "
                                       "font-style:italic;")
        self._detail_lbl.setVisible(False)
        outer.addWidget(self._detail_lbl)

    # ── public ───────────────────────────────────────────────

    def set_status(self, status: ep.PatchStatus | None):
        self._status = status
        if status is None:
            self._badge.setText("?")
            self._badge.setStyleSheet(_BADGE_PAD + _BADGES[ep.UNKNOWN][1])
            self._badge.setToolTip("The status check failed — see the log.")
            self._install_btn.setVisible(False)
            self._remove_btn.setVisible(False)
            self._detail_lbl.setVisible(False)
            return

        text, style = _BADGES.get(status.state, _BADGES[ep.UNKNOWN])
        self._badge.setText(text)
        self._badge.setStyleSheet(_BADGE_PAD + style)
        self._badge.setToolTip(status.detail)
        self._detail_lbl.setText(status.detail)
        self._detail_lbl.setVisible(bool(status.detail))

        spec = self._spec
        if spec.opens_dialog:
            # The patch has its own dialog (install, remove and details).
            self._install_btn.setText("Open…")
            self._install_btn.setVisible(spec.kind != ep.AUTO)
            self._remove_btn.setVisible(False)
            return
        can_install = (spec.install is not None
                       and status.state in (ep.NOT_INSTALLED, ep.PARTIAL))
        can_remove = (spec.remove is not None
                      and status.state in (ep.INSTALLED, ep.PARTIAL))
        self._install_btn.setText("Install…")
        self._install_btn.setVisible(can_install)
        self._remove_btn.setVisible(can_remove)

    # ── private ──────────────────────────────────────────────

    def _on_install(self):
        self._dialog.run_action(self._spec, installing=True)

    def _on_remove(self):
        self._dialog.run_action(self._spec, installing=False)


class EnginePatchesDialog(QDialog):
    """Every engine patch PorySuite applies, in one place."""

    def __init__(self, project_root: str, parent=None, log=None,
                 on_project_changed=None):
        super().__init__(parent)
        self.setWindowTitle("Engine Patches - PorySuite-Z")
        self.resize(720, 560)
        self.setMinimumSize(560, 420)

        self._root = project_root
        self._log_cb = log
        self._on_project_changed = on_project_changed
        self._rows: dict[str, _PatchRow] = {}
        self._scan_thread: QThread | None = None

        root_layout = QVBoxLayout(self)
        self._stack = QStackedWidget()
        root_layout.addWidget(self._stack)
        self._stack.addWidget(self._make_welcome_page())
        self._stack.addWidget(self._make_checklist_page())
        self._stack.setCurrentIndex(0)

    # ── Page 1 : welcome ─────────────────────────────────────

    def _make_welcome_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addStretch()

        title = QLabel("Engine Patches")
        title_font = QFont()
        title_font.setPointSize(24)
        title.setFont(title_font)
        layout.addWidget(title)

        body = QLabel(
            "Some PorySuite features need code paths the stock game doesn't "
            "have, so PorySuite patches them into your game's source.\n\n"
            "The next page lists every such patch: what it changes, why, and "
            "whether it is in this project — including the ones features "
            "install automatically, so nothing happens behind your back. "
            "Where a patch can be safely undone, there is a Remove button.\n\n"
            "Opening this window changes nothing. Before installing or "
            "removing anything, back up or commit your game project.\n\n"
            "Press Continue to check this project."
        )
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setAutoDefault(False)
        close_btn.clicked.connect(self.reject)
        btn_row.addWidget(close_btn)
        cont_btn = QPushButton("Continue")
        cont_btn.setDefault(True)
        cont_btn.clicked.connect(self._go_to_checklist)
        btn_row.addWidget(cont_btn)
        layout.addLayout(btn_row)
        return page

    # ── Page 2 : checklist ───────────────────────────────────

    def _make_checklist_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setSpacing(6)

        heading = QLabel("This project's patches")
        heading_font = QFont()
        heading_font.setPointSize(13)
        heading_font.setBold(True)
        heading.setFont(heading_font)
        layout.addWidget(heading)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(2)
        inner_layout.setContentsMargins(0, 0, 6, 0)

        for kind, header, note_text in _KIND_HEADERS:
            specs = [s for s in ep.available_patches() if s.kind == kind]
            if not specs:
                continue
            cat_lbl = QLabel(header)
            cat_font = QFont()
            cat_font.setBold(True)
            cat_font.setPointSize(10)
            cat_lbl.setFont(cat_font)
            cat_lbl.setStyleSheet("color: #cccccc; margin-top: 8px;")
            inner_layout.addWidget(cat_lbl)

            note = QLabel(note_text)
            note.setWordWrap(True)
            note.setStyleSheet("color: #888888; font-size: 9px; "
                               "margin-bottom: 2px;")
            inner_layout.addWidget(note)

            line = QFrame()
            line.setFrameShape(QFrame.Shape.HLine)
            line.setStyleSheet("color: #444;")
            inner_layout.addWidget(line)

            for spec in specs:
                row = _PatchRow(spec, self)
                self._rows[spec.key] = row
                inner_layout.addWidget(row)

        inner_layout.addStretch()
        scroll.setWidget(inner)
        layout.addWidget(scroll)

        btn_row = QHBoxLayout()
        recheck_btn = QPushButton("Check Again")
        recheck_btn.setAutoDefault(False)
        recheck_btn.clicked.connect(self._run_checks)
        btn_row.addWidget(recheck_btn)
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)
        return page

    # ── scanning ─────────────────────────────────────────────

    def _go_to_checklist(self):
        self._stack.setCurrentIndex(1)
        self._run_checks()

    def _run_checks(self):
        if self._scan_thread is not None and self._scan_thread.isRunning():
            return
        for row in self._rows.values():
            row._badge.setText("Checking…")
            row._badge.setStyleSheet(_BADGE_PAD + "background:#333; color:#aaa;")
        thread = QThread(self)
        worker = _ScanWorker(self._root)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.result.connect(self._on_status)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._scan_thread = thread
        self._scan_worker = worker   # keep a reference while it runs
        thread.start()

    def _on_status(self, key: str, status):
        row = self._rows.get(key)
        if row is not None:
            row.set_status(status)

    # ── actions ──────────────────────────────────────────────

    def run_action(self, spec: ep.PatchSpec, installing: bool):
        if spec.opens_dialog == "song_guard":
            from ui.dialogs.song_guard_dialog import open_song_guard_dialog
            open_song_guard_dialog(self, self._root)
            self._run_checks()
            return
        if spec.opens_dialog == "evolution_capacity":
            from ui.dialogs.evolution_capacity_dialog import (
                EvolutionCapacityDialog)
            # The evolution editor and the JSON import read the value
            # fresh, so no project reload is needed after a change.
            EvolutionCapacityDialog(self, self._root).exec()
            self._run_checks()
            return

        if spec.kind == ep.ONE_WAY and installing:
            if not self._confirm_one_way(spec):
                return
        else:
            verb = "install" if installing else "remove"
            reply = QMessageBox.question(
                self, f"{spec.title}",
                f"Back up or commit your game project first.\n\n"
                f"About to {verb} this patch:\n\n{spec.explanation}\n\n"
                f"Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if reply != QMessageBox.StandardButton.Yes:
                return

        fn = spec.install if installing else spec.remove
        try:
            result = fn(self._root)
        except ep.EnginePatchError as exc:
            QMessageBox.warning(self, spec.title,
                                f"Nothing was changed.\n\n{exc}")
            self._run_checks()
            return
        except Exception as exc:
            _log.exception("%s failed: %s", spec.key, exc)
            QMessageBox.critical(self, spec.title,
                                 f"An unexpected error occurred:\n{exc}")
            self._run_checks()
            return

        if self._log_cb:
            try:
                self._log_cb(f"[Engine Patches] {spec.title}: "
                             f"{result.splitlines()[0]}")
            except Exception:
                pass
        QMessageBox.information(self, spec.title, result)
        if spec.key == "deunown" and self._on_project_changed:
            try:
                self._on_project_changed()
            except Exception:
                _log.exception("post-deunown refresh failed")
        self._run_checks()

    def _confirm_one_way(self, spec: ep.PatchSpec) -> bool:
        """The loud, defaults-to-No confirm for permanent engine rewrites."""
        if spec.key == "deunown":
            reply = QMessageBox.warning(
                self, "Remove Unown letter-form system?",
                "This permanently removes the Unown letter-form mechanism "
                "from this project's game source — the 27 letter-form "
                "slots, the letter-from-personality machinery, and every "
                "engine special-case that referenced them.\n\n"
                "The mon that used the mechanism becomes a normal "
                "single-sprite mon. The base species and the numeric "
                "OLD_UNOWN slots are kept.\n\n"
                "This edits the game engine and can't be undone from the "
                "app (use Git to revert if needed). Proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            return reply == QMessageBox.StandardButton.Yes
        reply = QMessageBox.warning(
            self, spec.title,
            f"{spec.explanation}\n\nThis cannot be undone from the app "
            f"(use Git to revert if needed). Proceed?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return reply == QMessageBox.StandardButton.Yes
