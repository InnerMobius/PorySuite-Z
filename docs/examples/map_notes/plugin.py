"""Map Notes: the example project plugin from docs/PROJECT_PLUGINS.md.

Copy this folder to <your project>/porysuite_plugins/map_notes/ and reopen the
project. It lists the project's maps (data/maps/<MapName>/) and lets you keep
a note for each one in notes.json next to this file. It changes nothing else.
"""

import json
import os

from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QListWidget, QPlainTextEdit, QVBoxLayout, QWidget)

EDITOR_ID = "notes"


def register(ctx):
    ctx.add_editor(EDITOR_ID, "Map Notes",
                   lambda parent: MapNotesEditor(ctx, parent),
                   tooltip="Map Notes (project plugin)")


class MapNotesEditor(QWidget):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._notes = {}          # map name -> note text, as on disk + edits
        self._dirty = False
        self._loading = False
        self._current = None
        lay = QHBoxLayout(self)
        self.maps = QListWidget()
        lay.addWidget(self.maps, 1)
        right = QVBoxLayout()
        self.title = QLabel("Select a map")
        right.addWidget(self.title)
        self.text = QPlainTextEdit()
        right.addWidget(self.text, 1)
        lay.addLayout(right, 2)
        self.maps.currentTextChanged.connect(self._show)
        self.text.textChanged.connect(self._edited)

    # ── the three methods every plugin editor has ──────────────────────────

    def load(self):
        """Read the disk again; forget every unsaved edit (F5 calls this)."""
        self._loading = True
        try:
            try:
                with open(self._notes_path(), encoding="utf-8") as f:
                    self._notes = json.load(f)
            except (OSError, ValueError):
                self._notes = {}
            maps_dir = self.ctx.project_path("data", "maps")
            names = sorted(n for n in os.listdir(maps_dir)
                           if os.path.isdir(os.path.join(maps_dir, n))) \
                if os.path.isdir(maps_dir) else []
            self.maps.clear()
            self.maps.addItems(names)
            self._current = None
            self.title.setText("Select a map")
            self.text.setPlainText("")
            self._set_dirty(False)
        finally:
            self._loading = False

    def has_unsaved_changes(self):
        return self._dirty

    def save(self):
        notes = {k: v for k, v in sorted(self._notes.items()) if v.strip()}
        with open(self._notes_path(), "w", encoding="utf-8",
                  newline="\n") as f:
            json.dump(notes, f, indent=2, ensure_ascii=False)
            f.write("\n")
        self._set_dirty(False)
        self.ctx.notify_file_saved(self._notes_path())
        return True

    # ── the rest is ordinary Qt ────────────────────────────────────────────

    def _notes_path(self):
        return self.ctx.plugin_path("notes.json")

    def _show(self, name):
        self._loading = True
        try:
            self._current = name or None
            self.title.setText(name or "Select a map")
            self.text.setPlainText(self._notes.get(name, "") if name else "")
        finally:
            self._loading = False

    def _edited(self):
        if self._loading or not self._current:
            return
        self._notes[self._current] = self.text.toPlainText()
        self._set_dirty(True)

    def _set_dirty(self, dirty):
        self._dirty = dirty
        self.ctx.set_dirty(EDITOR_ID, dirty)
