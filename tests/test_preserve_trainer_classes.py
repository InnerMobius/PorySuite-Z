"""Trainer Classes: an edit that did not reach disk is never marked saved.

Found by the 2026-12 destructive-save audit (ui/trainer_class_editor.py writers,
called by MainWindow._save_trainer_classes):

* The writers' result was ignored and clear_dirty() ran regardless, so a class
  whose money is written as a macro (the writer only matched digits), or a
  class missing from a table, lost its edit silently on Save.
* A class name with a backslash was used as a regex TEMPLATE (`\\1`-style
  escapes), corrupting the line or raising.
* Files were read with errors="replace" and written with forced LF.
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.trainer_class_editor as tce  # noqa: E402

NAMES = ('const u8 gTrainerClassNames[][13] = {\r\n'
         '    [TRAINER_CLASS_HIKER] = _("HIKER"),\r\n'
         '    [TRAINER_CLASS_LASS] = _("LASS"),\r\n'
         '};\r\n')
MONEY = ('const struct TrainerMoney gTrainerMoneyTable[] =\n{\n'
         '    {TRAINER_CLASS_HIKER, 10},\n'
         '    {TRAINER_CLASS_LASS, CUSTOM_LASS_MONEY},\n'
         '    {0xFF, 5},\n};\n')


def _project(tmp_path):
    (tmp_path / "src" / "data" / "text").mkdir(parents=True)
    (tmp_path / "src" / "data" / "text" / "trainer_class_names.h").write_bytes(NAMES.encode())
    (tmp_path / "src" / "battle_main.c").write_bytes(MONEY.encode())
    return str(tmp_path)


def test_backslash_name_is_written_verbatim_and_crlf_kept(tmp_path):
    root = _project(tmp_path)
    assert tce.write_trainer_class_names(root, {"TRAINER_CLASS_HIKER": r"HI\nKER"}) == []
    out = (tmp_path / "src/data/text/trainer_class_names.h").read_bytes().decode()
    assert out == NAMES.replace('_("HIKER")', r'_("HI\nKER")')


def test_unwritable_edits_are_reported(tmp_path):
    root = _project(tmp_path)
    assert tce.write_trainer_class_names(
        root, {"TRAINER_CLASS_LASS": 'SAY "HI"', "TRAINER_CLASS_GHOST": "X"}) == [
        "TRAINER_CLASS_LASS", "TRAINER_CLASS_GHOST"]
    assert (tmp_path / "src/data/text/trainer_class_names.h").read_bytes() == NAMES.encode()


def test_macro_money_is_replaced_only_when_edited(tmp_path):
    root = _project(tmp_path)
    assert tce.write_money_table(root, {"TRAINER_CLASS_LASS": 7}) == []
    out = (tmp_path / "src/battle_main.c").read_text(encoding="utf-8")
    assert out == MONEY.replace("CUSTOM_LASS_MONEY", "7")


def test_clear_dirty_keeps_failed_edits_pending():
    ed = tce.TrainerClassEditor()
    ed._dirty_names = {"TRAINER_CLASS_HIKER": "Hiker", "TRAINER_CLASS_LASS": "Lass"}
    ed.clear_dirty({"names": ["TRAINER_CLASS_LASS"]})
    assert ed._dirty_names == {"TRAINER_CLASS_LASS": "Lass"}
    assert ed._names["TRAINER_CLASS_HIKER"] == "Hiker"
    assert ed.has_edits()
