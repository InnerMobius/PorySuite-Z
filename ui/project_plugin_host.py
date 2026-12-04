"""The window side of project plugins.

``core/project_plugins/manager.py`` decides what loads; this file puts the
result on screen: one page per plugin editor in the main window's stack, a
toolbar button and a View menu entry for each, the approval question, and the
Tools → Project Plugins window.

Every page a plugin adds is registered under the same names the built-in
pages use (``_page_indices``, ``_page_buttons``, ``_section_to_page``...), so
the dirty dots, Settings → Tabs, F5's marker reset and page switching treat
it exactly like a built-in page. ``remove_page`` takes every one of those
entries away again.
"""

from __future__ import annotations

import os

from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QToolButton, QVBoxLayout,
)

from core.app_info import VERSION
from core.project_plugins import trust
from core.project_plugins.discovery import plugins_dir
from core.project_plugins.manager import LOADED, PluginManager


def lettered_icon(text: str) -> QIcon:
    """A 32x32 rounded square with the first letter of *text*."""
    pm = QPixmap(32, 32)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#5c6bc0"))
    p.setPen(QColor("#283593"))
    p.drawRoundedRect(2, 2, 28, 28, 6, 6)
    p.setPen(QColor("#ffffff"))
    f = QFont()
    f.setBold(True)
    f.setPixelSize(18)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter,
               (text.strip()[:1] or "?").upper())
    p.end()
    return QIcon(pm)


class ProjectPluginHost:
    """Owned by the UnifiedMainWindow; one per window."""

    def __init__(self, window) -> None:
        self.window = window
        self.manager = PluginManager(VERSION, ui_host=self, ask=self._ask,
                                     log=window.log_message)

    # ── lifecycle (called by the window) ───────────────────────────────────

    def load_project(self, project_dir: str) -> None:
        self.manager.load_project(project_dir)

    def reload(self) -> None:
        self.manager.reload()

    def unload(self) -> None:
        self.manager.unload()

    def has_unsaved_changes(self) -> bool:
        return self.manager.has_unsaved_changes()

    def save_all(self, outcome) -> None:
        w = self.window
        self.manager.save_all(outcome, w._editor_dirty, w._confirm_saved)

    # ── the approval question ──────────────────────────────────────────────

    def _ask(self, manifest):
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Run this project's plugin?")
        lines = [
            f"<b>{_esc(manifest.name)}</b> {_esc(manifest.version)}"
            + (f" by {_esc(manifest.author)}" if manifest.author else ""),
        ]
        if manifest.description:
            lines.append(_esc(manifest.description))
        lines.append(f"<small>{_esc(manifest.folder)}</small>")
        lines.append(
            "This project comes with its own editor plugin. A plugin is "
            "program code: once it runs, it can do anything PorySuite-Z can, "
            "including changing files. Only run plugins from projects you "
            "trust.")
        lines.append(
            "Your answer is remembered for this project. You will be asked "
            "again if the plugin's code changes, unless you tick the box "
            "below. Tools → Project Plugins changes it later.")
        box.setText("<br><br>".join(lines))
        run = box.addButton("Run It", QMessageBox.ButtonRole.AcceptRole)
        no = box.addButton("Don't Run It", QMessageBox.ButtonRole.RejectRole)
        later = box.addButton("Ask Me Later",
                              QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(later)
        always = QCheckBox("Don't ask again for this plugin, even after its "
                           "code changes")
        always.setToolTip("With Run It: this plugin always runs for this "
                          "project. Undo it in Tools → Project Plugins.")
        box.setCheckBox(always)
        box.exec()
        clicked = box.clickedButton()
        if clicked is run:
            return trust.ALWAYS if always.isChecked() else trust.ALLOW
        if clicked is no:
            return trust.DENY
        return None

    # ── pages (the manager's ui_host interface) ────────────────────────────

    def add_page(self, rec) -> None:
        w = self.window
        key = rec.key
        rec.widget.setParent(None)
        w.stack.addWidget(rec.widget)
        w._page_indices[key] = w.stack.indexOf(rec.widget)
        icon = QIcon(rec.icon_path) if rec.icon_path else QIcon()
        if icon.isNull():
            icon = lettered_icon(rec.title)
        tip = rec.tooltip or f"{rec.title} (project plugin)"
        # The same button the built-in pages get (_make_page_button), built
        # here because that helper takes its icon from PorySuite's own art.
        btn = QToolButton()
        btn.setIcon(icon)
        btn.setToolTip(tip)
        btn.setCheckable(True)
        btn.setIconSize(QSize(32, 32))
        btn.setFixedSize(40, 40)
        w._page_button_group.addButton(btn)
        btn.clicked.connect(lambda _c=False, k=key: w._switch_page(k))
        w._page_buttons[key] = btn
        w._page_base_icons[key] = icon
        tb = getattr(w, "_toolbar2", None)
        play = getattr(w, "_play_action", None)
        if tb is not None:
            act = (tb.insertWidget(play, btn) if play is not None
                   else tb.addWidget(btn))
            w._page_button_actions[key] = act
        w._page_labels[key] = rec.title
        w._section_to_page[key] = key
        menu = getattr(w, "_view_menu", None)
        if menu is not None:
            vact = QAction(f"{rec.title} (plugin)", w)
            vact.triggered.connect(lambda _c=False, k=key: w._switch_to_page(k))
            menu.addAction(vact)
            w._view_actions[key] = vact
        try:
            from ui.custom_widgets.scroll_guard import (
                install_scroll_guard_recursive)
            install_scroll_guard_recursive(rec.widget)
        except Exception:
            pass
        hidden = w._load_hidden_tabs()
        visible = key not in hidden
        if key in w._page_button_actions:
            w._page_button_actions[key].setVisible(visible)
        if key in w._view_actions:
            w._view_actions[key].setVisible(visible)

    def remove_page(self, rec) -> None:
        w = self.window
        key = rec.key
        if getattr(w, "_current_page_name", "") == key:
            w._switch_page("pokemon")
        # Indices shift when a stack page goes; remember every page by widget.
        by_widget = {name: w.stack.widget(i)
                     for name, i in w._page_indices.items()}
        widget = by_widget.pop(key, None)
        if widget is not None:
            w.stack.removeWidget(widget)
            widget.setParent(None)
            widget.deleteLater()
        w._page_indices.clear()
        for name, page in by_widget.items():
            if page is not None and w.stack.indexOf(page) >= 0:
                w._page_indices[name] = w.stack.indexOf(page)
        btn = w._page_buttons.pop(key, None)
        if btn is not None:
            w._page_button_group.removeButton(btn)
        act = w._page_button_actions.pop(key, None)
        tb = getattr(w, "_toolbar2", None)
        if act is not None and tb is not None:
            tb.removeAction(act)
        if btn is not None:
            btn.deleteLater()
        w._page_base_icons.pop(key, None)
        w._page_labels.pop(key, None)
        w._section_to_page.pop(key, None)
        w._page_dirty_counts.pop(key, None)
        vact = w._view_actions.pop(key, None)
        menu = getattr(w, "_view_menu", None)
        if vact is not None:
            if menu is not None:
                menu.removeAction(vact)
            vact.deleteLater()

    def set_dirty(self, rec, dirty: bool) -> None:
        w = self.window
        w.set_page_dirty(rec.key, dirty)
        if dirty and not getattr(w, "_suppress_dirty", False):
            w.setWindowModified(True)

    def notify_file_saved(self, path: str) -> None:
        self.window.file_saved.emit(path)

    # ── navigation (ctx.show_editor / ctx.open_script_location) ────────────

    def show_page(self, rec) -> bool:
        w = self.window
        key = rec.key
        if key not in w._page_indices or key in w._load_hidden_tabs():
            return False
        w._switch_to_page(key)
        return self._current_key() == key

    def _current_key(self) -> str:
        """The page on screen, read from the stack itself."""
        w = self.window
        idx = w.stack.currentIndex()
        return next((n for n, i in w._page_indices.items() if i == idx), "")

    def open_script_location(self, path: str, line: int) -> bool:
        """EVENTide shows the line; on failure the page the user was on comes
        back (EVENTide has already said why)."""
        w = self.window
        before = self._current_key()
        w._switch_to_page("events")
        ev = getattr(w, "_eventide_window", None)
        eet = getattr(ev, "event_editor_tab", None) if ev else None
        ok = False
        if eet is not None and hasattr(eet, "open_script_location"):
            ok = bool(eet.open_script_location(path, line))
        if not ok and before and before != "events":
            w._switch_to_page(before)
        return ok

    # ── Tools → Project Plugins ────────────────────────────────────────────

    def open_manager_dialog(self) -> None:
        ProjectPluginsDialog(self, self.window).exec()


class ProjectPluginsDialog(QDialog):
    """Lists the open project's plugins: what each is, whether it runs, why
    not, and lets the user approve or refuse each one."""

    def __init__(self, host: ProjectPluginHost, parent=None) -> None:
        super().__init__(parent)
        self.host = host
        self.setWindowTitle("Project Plugins")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        folder = plugins_dir(host.manager.project_dir or "")
        intro = QLabel(
            "Editor plugins that belong to this project. They live in the "
            f"project's own folder:<br><small>{_esc(folder)}</small><br>"
            "They are never shipped with PorySuite-Z and only run once you "
            "approve them for this project.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        lay.addWidget(self.list, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.detail)
        row = QHBoxLayout()
        self.allow_btn = QPushButton("Run It")
        self.allow_btn.setToolTip("Approve this plugin for this project and "
                                  "load it now.")
        self.deny_btn = QPushButton("Stop Running It")
        self.deny_btn.setToolTip("Unload it and do not run it again for this "
                                 "project. Unsaved edits in it are lost, so "
                                 "save first.")
        self.folder_btn = QPushButton("Open Plugins Folder")
        self.always_box = QCheckBox("Don't ask again, even after its code "
                                    "changes")
        self.always_box.setToolTip(
            "Ticked: this plugin runs for this project without the approval "
            "question, whatever its code. Unticked: you are asked again when "
            "its code changes.")
        row.addWidget(self.allow_btn)
        row.addWidget(self.deny_btn)
        row.addWidget(self.always_box)
        row.addStretch()
        row.addWidget(self.folder_btn)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.list.currentRowChanged.connect(self._show_detail)
        self.allow_btn.clicked.connect(lambda: self._set(True))
        self.deny_btn.clicked.connect(lambda: self._set(False))
        self.always_box.toggled.connect(self._set_always)
        self.folder_btn.clicked.connect(self._open_folder)
        self._fill()

    def _fill(self, select: str = "") -> None:
        self.list.clear()
        states = self.host.manager.states
        if not states:
            self.list.addItem("This project has no plugins.")
            self.list.item(0).setFlags(Qt.ItemFlag.NoItemFlags)
        for st in states:
            item = QListWidgetItem(
                f"{st.manifest.label}  —  {st.status}")
            item.setData(Qt.ItemDataRole.UserRole, st.id)
            item.setIcon(lettered_icon(st.manifest.label))
            self.list.addItem(item)
            if st.id == select:
                self.list.setCurrentItem(item)
        if not select and states:
            self.list.setCurrentRow(0)
        self._show_detail()

    def _current(self):
        item = self.list.currentItem()
        pid = item.data(Qt.ItemDataRole.UserRole) if item else None
        return self.host.manager.state(pid) if pid else None

    def _show_detail(self, *_a) -> None:
        st = self._current()
        if st is None:
            self.detail.setText("")
            self.allow_btn.setEnabled(False)
            self.deny_btn.setEnabled(False)
            self._show_always(None)
            return
        m = st.manifest
        parts = [f"<b>{_esc(m.label)}</b> {_esc(m.version)}"
                 + (f" by {_esc(m.author)}" if m.author else ""),
                 _esc(m.description) if m.description else "",
                 f"Id: {_esc(m.id)} · plugin API {_esc(str(m.api_version))}",
                 f"Status: <b>{_esc(st.status)}</b>"
                 + (f" — {_esc(st.message)}" if st.message else "")]
        self.detail.setText("<br>".join(p for p in parts if p))
        can_change = not m.errors and st.status != "incompatible"
        self.allow_btn.setEnabled(can_change and st.status != LOADED)
        self.deny_btn.setEnabled(can_change and (
            st.status == LOADED or trust.decision(
                self.host.manager.project_dir, st.id,
                st.fingerprint) != trust.DENY))
        self._show_always(st if can_change else None)

    def _show_always(self, st) -> None:
        self.always_box.blockSignals(True)
        self.always_box.setChecked(bool(st) and trust.is_always(
            self.host.manager.project_dir, st.id))
        self.always_box.setEnabled(st is not None)
        self.always_box.blockSignals(False)

    def _set_always(self, on: bool) -> None:
        st = self._current()
        if st is None:
            return
        self.host.manager.set_always(st.id, on)
        self._fill(select=st.id)

    def _set(self, allow: bool) -> None:
        st = self._current()
        if st is None:
            return
        if not allow and st.status == LOADED and any(
                _safe_dirty(r) for r in st.editors):
            ans = QMessageBox.question(
                self, "Unsaved changes",
                f"{st.manifest.label} has unsaved changes. Stopping it "
                "discards them. Stop it anyway?",
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.host.manager.set_approval(st.id, allow)
        self._fill(select=st.id)

    def _open_folder(self) -> None:
        folder = plugins_dir(self.host.manager.project_dir or "")
        if os.path.isdir(folder):
            import app_util
            app_util.reveal_directory(folder)
        else:
            QMessageBox.information(
                self, "No plugins folder",
                f"This project has no plugins folder yet:\n{folder}\n\n"
                "Create it to add a plugin (see the developer guide, "
                "PROJECT_PLUGINS.md).")


def _safe_dirty(rec) -> bool:
    try:
        return bool(rec.widget and rec.widget.has_unsaved_changes())
    except Exception:
        return True


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))
