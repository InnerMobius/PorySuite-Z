"""porysuite_labels.json is the user's document: Save changes only what was edited.

Found by the 2026-12 destructive-save audit, reproduced through the REAL
LabelManagerWidget: saving rebuilt the file from {label, notes} only, with
version 1 — every other key on an entry, every other top-level key, and every
entry holding only other keys were deleted. A file that failed to load was
silently treated as empty and then overwritten by the next save.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.label_manager as lm  # noqa: E402

DOC = {
    "version": 3,
    "author_note": {"kept": [1, 2, 3]},
    "labels": {
        "FLAG_HIDE_SHOPKEEPER": {"label": "  Shop ", "notes": "n", "color": "#ff0000",
                                 "extra": {"nested": True}},
        "FLAG_ONLY_EXTRA": {"pinned": True},
        "VAR_TEMP_0": {"label": "Temp", "notes": ""},
    },
}


@pytest.fixture
def widget(tmp_path):
    (tmp_path / "porysuite_labels.json").write_text(
        json.dumps(DOC, indent=4), encoding="utf-8")
    w = lm.LabelManagerWidget()
    w._project_dir = str(tmp_path)
    w._load_labels()
    return w, tmp_path / "porysuite_labels.json"


def test_one_edit_keeps_everything_else(widget):
    w, path = widget
    w._labels.setdefault("VAR_TEMP_0", {})["label"] = "Counter"
    w._save_labels()
    saved = json.loads(path.read_text(encoding="utf-8"))
    expect = json.loads(json.dumps(DOC))
    expect["labels"]["VAR_TEMP_0"] = {"label": "Counter"}
    assert saved == expect


def test_save_with_no_edits_keeps_the_data(widget):
    w, path = widget
    w._save_labels()
    assert json.loads(path.read_text(encoding="utf-8")) == DOC


def test_unreadable_file_is_never_overwritten(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a))
    path = tmp_path / "porysuite_labels.json"
    path.write_text('{"labels": {"FLAG_X": {"label": "A"}', encoding="utf-8")  # truncated
    before = path.read_bytes()
    w = lm.LabelManagerWidget()
    w._project_dir = str(tmp_path)
    w._load_labels()
    w._labels["FLAG_Y"] = {"label": "B"}
    w._save_labels()
    assert path.read_bytes() == before
    assert shown
