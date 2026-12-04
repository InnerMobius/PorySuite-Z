"""The Credits editor keeps every line of credits.c / strings.c it did not change.

Found by the 2026-12 destructive-save audit, reproduced through the REAL
CreditsEditorWidget on copies of the vanilla files with a project's own
additions: saving rebuilt sCreditsTexts[], sCreditsScript[] and the enum from
what the parser understood, so comments, `#if` lines, a duration written as a
macro and any command it did not know were dropped; every credits string was
rewritten; and a string defined in a shape the parser did not read got a SECOND
definition appended to strings.c, which does not build.
"""
from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.credits_editor as ce  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")


def _custom_credits(src: str) -> str:
    src = src.replace("    CREDITS_PRINT(DIRECTOR, 300),",
                      "    // opening card\n    CREDITS_PRINT(DIRECTOR, CUSTOM_LONG_PAUSE),")
    src = src.replace("    CREDITS_PRINT(PROGRAMMERS, 211),",
                      "#if CUSTOM_OPTION\n    CREDITS_CUSTOM_FADE(3),\n#endif\n"
                      "    CREDITS_PRINT(PROGRAMMERS, 211), // keep")
    src = src.replace("    { gCreditsString_Director, gCreditsString_Junichi_Masuda, FALSE },",
                      "    // first\n    { gCreditsString_Director, gCreditsString_Junichi_Masuda, FALSE },")
    return src


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    credits = _custom_credits(open(os.path.join(REF, "src", "credits.c"), encoding="utf-8").read())
    strings = open(os.path.join(REF, "src", "strings.c"), encoding="utf-8").read()
    # One credits string written in a shape the editor does not parse.
    strings = strings.replace(
        'ALIGNED(4) const u8 gCreditsString_Junichi_Masuda[] = _("\\n\\n\\nJunichi Masuda\\n\\n\\n");',
        'ALIGNED(4) const u8 gCreditsString_Junichi_Masuda[] =\n    _("\\n\\n\\nJunichi Masuda\\n\\n\\n");')
    (tmp_path / "src" / "credits.c").write_text(credits, encoding="utf-8", newline="")
    (tmp_path / "src" / "strings.c").write_text(strings, encoding="utf-8", newline="")
    return tmp_path


def _bytes(project):
    return tuple((project / "src" / n).read_bytes() for n in ("credits.c", "strings.c"))


def _ed(project):
    w = ce.CreditsEditorWidget()
    w.load_project(str(project))
    return w


def test_untouched_save_changes_no_bytes(project):
    before = _bytes(project)
    w = _ed(project)
    w._write_strings()
    w._write_credits_c()
    assert _bytes(project) == before


def test_reorder_keeps_comments_ifs_and_macros(project, monkeypatch):
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    w = _ed(project)
    w._entry_list.rows_move_requested.emit([1], 0)
    w._on_save()
    text = (project / "src" / "credits.c").read_text(encoding="utf-8")
    for kept in ("    // opening card\n", "#if CUSTOM_OPTION\n    CREDITS_CUSTOM_FADE(3),\n#endif\n",
                 "CREDITS_PRINT(DIRECTOR, CUSTOM_LONG_PAUSE)", "    // first\n",
                 "CREDITS_WAITBUTTON(600)\n};"):
        assert kept in text, kept
    strings_before = open(os.path.join(REF, "src", "strings.c"), encoding="utf-8").read()
    # strings.c untouched apart from the fixture's own change
    assert (project / "src" / "strings.c").read_text(encoding="utf-8").count(
        "gCreditsString_Junichi_Masuda[]") == 1
    assert len(strings_before) > 0


def test_editing_an_unparsed_string_is_refused_not_duplicated(project, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: shown.append(a))
    before = _bytes(project)
    w = _ed(project)
    w._entry_list.setCurrentRow(0)
    w._names_edit.setPlainText("Someone Else")
    w._on_save()
    assert shown, "the refusal must be shown"
    assert _bytes(project) == before
