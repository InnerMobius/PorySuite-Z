"""The Rename window's preview keeps up with typing (2026-12-23).

Every letter searched the whole project again (twice for a trainer: the
constant and its party symbol), about two seconds each. A letter typed during
a search started another one inside it, and the older answer was shown last,
so the preview crept along letter by letter behind the text.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

import core.refactor_service as rs  # noqa: E402
from ui.custom_widgets.rename_dialog import RenameDialog  # noqa: E402
from tests.test_rename_sets_the_name import (  # noqa: E402,F401
    project, quiet, _select_trainer, _service,
    _trainer_window, _trainers,
)

LETTERS = "ROWAN"


@pytest.fixture
def scans(monkeypatch):
    """Every folder walk the rename service starts."""
    seen = []
    walk = os.walk

    def _walk(top, *a, **k):
        seen.append(top)
        return walk(top, *a, **k)
    monkeypatch.setattr(rs.os, "walk", _walk)
    return seen


def _type_letters(monkeypatch, scans, box="suffix_edit"):
    """Stand in for the person: type LETTERS one at a time, then Cancel.
    Returns the preview text and the number of folder walks after each."""
    steps = []

    def _exec(dlg):
        edit = getattr(dlg, box)
        for n in range(1, len(LETTERS) + 1):
            edit.setText(LETTERS[:n])
            steps.append((dlg.preview.toPlainText(), len(scans)))
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(RenameDialog, "exec", _exec)
    return steps


def _check(steps, prefix):
    for n, (text, _walks) in enumerate(steps, 1):
        assert f"{prefix}{LETTERS[:n]}" in text
        if n < len(LETTERS):
            assert prefix + LETTERS not in text
    walks = [w for _t, w in steps]
    assert walks[0] > 0, "the first letter must read the project"
    assert walks[-1] == walks[0], "a later letter searched the project again"


def test_a_trainer_preview_reads_the_project_once(project, tmp_path,
                                                  monkeypatch, quiet, scans):
    (project / "include/constants/opponents.h").write_text(
        "#define TRAINER_LEADER_BROCK 414\n")
    main, win, tab, svc, _calls = _trainer_window(project, tmp_path, _trainers())
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    scans.clear()
    steps = _type_letters(monkeypatch, scans)
    main._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")
    _check(steps, "TRAINER_")
    assert svc.pending == []


@pytest.mark.parametrize("handler,old,prefix,box", [
    ("rename_item", "ITEM_LETTER", "ITEM_", "suffix_edit"),
    ("rename_move", "MOVE_POUND", "MOVE_", "display_edit"),
    ("rename_ability", "ABILITY_STENCH", "ABILITY_", "display_edit"),
])
def test_the_other_kinds_read_the_project_once(project, tmp_path, monkeypatch,
                                               scans, handler, old, prefix, box):
    (project / "src/uses.c").write_text(f"int a = {old};\n")
    svc = _service(project, tmp_path)
    dlg = RenameDialog(None, prefix=prefix, entity_type="Move",
                       name_drives_constant=box == "display_edit")
    dlg.set_old_constant(old)
    steps = _type_letters(monkeypatch, scans, box)
    dlg.exec_with_preview(svc, lambda new, name: getattr(svc, handler)(
        old, new, name, preview=True))
    _check(steps, prefix)


def test_a_letter_typed_during_a_search_is_shown_last(project, tmp_path,
                                                      monkeypatch):
    dlg = RenameDialog(None, prefix="ITEM_", entity_type="Item",
                       name_drives_constant=False)
    dlg.set_old_constant("ITEM_LETTER")
    depth, deepest, asked = 0, 0, []

    def _slow(new, _name):
        nonlocal depth, deepest
        depth += 1
        deepest = max(deepest, depth)
        asked.append(new)
        if new == "ITEM_R":             # two more letters arrive meanwhile
            dlg.suffix_edit.setText("RO")
            dlg.suffix_edit.setText("ROW")
        depth -= 1
        return [("a.c", 1, "ITEM_LETTER", new)]
    monkeypatch.setattr(RenameDialog, "exec",
                        lambda self: self.suffix_edit.setText("R"))
    dlg.exec_with_preview(_service(project, tmp_path), _slow)
    assert dlg.preview.toPlainText().endswith("ITEM_ROW")
    assert asked == ["ITEM_R", "ITEM_ROW"] and deepest == 1


def test_typing_the_old_constant_back_empties_the_preview(project, tmp_path,
                                                          monkeypatch):
    dlg = RenameDialog(None, prefix="ITEM_", entity_type="Item",
                       name_drives_constant=False)
    dlg.set_old_constant("ITEM_LETTER")
    monkeypatch.setattr(RenameDialog, "exec", lambda self: (
        self.suffix_edit.setText("ROW"), self.suffix_edit.setText("LETTER")))
    dlg.exec_with_preview(_service(project, tmp_path),
                          lambda new, _n: [("a.c", 1, "x", new)])
    assert dlg.preview.toPlainText() == ""


def test_remembered_lines_are_right_and_forgotten_at_the_end(project, tmp_path):
    svc = _service(project, tmp_path)
    fresh = svc.rename_item("ITEM_LETTER", "ITEM_NOTE", "", preview=True)
    assert fresh
    with svc.preview_session():
        svc.rename_item("ITEM_LETTER", "ITEM_N", "", preview=True)
        assert svc.rename_item(
            "ITEM_LETTER", "ITEM_NOTE", "", preview=True) == fresh
    (project / "src/more.c").write_text("int a = ITEM_LETTER;\n")
    after = svc.rename_item("ITEM_LETTER", "ITEM_NOTE", "", preview=True)
    assert len(after) == len(fresh) + 1, "a closed window's scan was reused"
