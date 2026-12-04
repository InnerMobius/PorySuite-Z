"""The Config tab writes only the settings the user changed.

Found by the 2026-12 destructive-save audit, reproduced through the REAL
ConfigTabWidget on copies of vanilla config.mk / include/config.h:

* The make parser only knew `VAR := x`; vanilla writes `VAR ?= x`, so it hit
  the indented `MODERN := 1` inside `ifeq (modern,...)` instead, and every
  save appended new GAME_VERSION / GAME_REVISION / GAME_LANGUAGE / KEEP_TEMPS
  lines. Unticking Modern rewrote that ifeq line and broke `make modern`.
* A custom version/language showed (and saved) the combo's first item.
* `#define LOG_HANDLER (LOG_HANDLER_AGB_PRINT)` lost its parentheses; a
  custom value became the first item; the NDEBUG regex ate the next line.
* The prize-multiplier engine patch and every new-game setting were written
  on every save, changed or not.
"""
from __future__ import annotations

import os
import shutil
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

import ui.config_tab_widget as ctw  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    root = tmp_path / "proj"
    (root / "include").mkdir(parents=True)
    mk = open(os.path.join(REF, "config.mk"), encoding="utf-8").read()
    mk = mk.replace("GAME_LANGUAGE ?= ENGLISH", "GAME_LANGUAGE ?= CUSTOM_LANG  # ours")
    (root / "config.mk").write_text(mk, encoding="utf-8", newline="")
    h = open(os.path.join(REF, "include", "config.h"), encoding="utf-8").read()
    h = h.replace("#define PRETTY_PRINT_HANDLER (PRETTY_PRINT_OFF)",
                  "#define PRETTY_PRINT_HANDLER (PRETTY_PRINT_CUSTOM)")
    (root / "include" / "config.h").write_text(h, encoding="utf-8", newline="")
    return str(root)


def _read(root, rel):
    with open(os.path.join(root, rel), "rb") as f:
        return f.read()


def _tab(root, calls, monkeypatch):
    import core.battle_economy_patch as bep
    import core.text_coloring_patch as tcp
    import core.new_game_config as ngc
    tab = ctw.ConfigTabWidget()
    tab.load(root)
    # Record every engine-patch / new-game write save() makes.
    for mod, names in ((bep, ["write_prize_multiplier"]),
                       (tcp, ["write_gender_dialogue_enabled"]),
                       (ngc, ["set_starting_money", "set_start_location",
                              "set_national_dex", "set_run_indoors",
                              "set_default_text_speed", "set_default_battle_style",
                              "set_pc_items", "set_bag_items"])):
        for n in names:
            monkeypatch.setattr(mod, n, (lambda n: lambda *a, **k: calls.append(n) or (True, ""))(n))
    return tab


def test_untouched_save_writes_nothing(project, monkeypatch):
    before = (_read(project, "config.mk"), _read(project, "include/config.h"))
    calls: list = []
    tab = _tab(project, calls, monkeypatch)
    assert tab._game_language.currentText() == "CUSTOM_LANG"
    assert tab._pretty_print.currentText() == "PRETTY_PRINT_CUSTOM"
    tab._dirty = True
    tab.save()
    assert (_read(project, "config.mk"), _read(project, "include/config.h")) == before
    assert calls == []


def test_one_change_edits_only_its_own_line(project, monkeypatch):
    mk0 = _read(project, "config.mk").decode()
    h0 = _read(project, "include/config.h").decode()
    calls: list = []
    tab = _tab(project, calls, monkeypatch)
    tab._modern_cb.setChecked(True)
    tab._log_handler.setCurrentText("LOG_HANDLER_MGBA_PRINT")
    tab.save()
    mk1 = _read(project, "config.mk").decode()
    h1 = _read(project, "include/config.h").decode()
    assert mk1 == mk0.replace("MODERN        ?= 0", "MODERN        ?= 1")
    assert "  MODERN := 1\n" in mk1
    assert h1 == h0.replace("#define LOG_HANDLER (LOG_HANDLER_AGB_PRINT)",
                            "#define LOG_HANDLER (LOG_HANDLER_MGBA_PRINT)")
    assert calls == []


def test_define_parser_stays_on_its_line():
    text = "#if X\n#define NDEBUG\n#endif\n\n#define LOG_HANDLER (LOG_HANDLER_AGB_PRINT) // c\n"
    assert ctw._parse_define_value(text, "NDEBUG") == ""
    assert ctw._parse_define_value(text, "LOG_HANDLER") == "(LOG_HANDLER_AGB_PRINT)"
    off = ctw._set_define_active(text, "NDEBUG", False)
    assert off == text.replace("#define NDEBUG\n", "//#define NDEBUG\n")
    assert ctw._set_define_active(off, "NDEBUG", True) == text
