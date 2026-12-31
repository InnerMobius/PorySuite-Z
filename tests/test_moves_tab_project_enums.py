"""The Moves tab follows the open project, and an animation picked there is saved.

FireRed has 12-letter move names, six move flags and a category that comes from
the move's type. A project can change all three. The tab used to hard-code them:
longer names could not be typed, extra flags were invisible, the category shown
was wrong, and an existing move's Animation choice was dropped by Save without a
word. The animation editor also wrote its whole copy of the script file back,
undoing rows written since it was loaded.

DO NOT REGRESS: only the row asked for changes, byte for byte; a file that
changed underneath the animation editor is refused, not overwritten.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.battle_anim_script import (  # noqa: E402
    change_move_anim_rows, insert_move_anim_rows)
from core.move_enums import read_move_enums  # noqa: E402

REF = Path(r"C:\GBA\READONLYREFERENCE\pokefirered")
needs_ref = pytest.mark.skipif(not REF.is_dir(), reason="no vanilla reference")

CUSTOM_H = """\
#define MOVE_NAME_LENGTH 16
#define FLAG_MAKES_CONTACT (1 << 0)
#define FLAG_PROTECT_AFFECTED (1 << 1)
#define FLAG_TEST_EXTRA (1 << 9)
#define DAMAGE_CATEGORY_PHYSICAL 0
#define DAMAGE_CATEGORY_SPECIAL 1
#define DAMAGE_CATEGORY_STATUS 2
#define MOVE_TARGET_SELECTED 0
#define MOVE_TARGET_TEST_SIDE (1 << 7)
#define EFFECT_HIT 0
#define EFFECT_TEST_ONLY 214
struct BattleMove
{
    u8 effect;
    u8 category;
};
"""


def _custom(tmp_path):
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "moves_test.h").write_text(CUSTOM_H)
    # Event flags share the prefix and must not be offered as move flags.
    (tmp_path / "include" / "a_flags.h").write_text("#define FLAG_BEAT_GYM (1 << 3)\n")
    return read_move_enums(str(tmp_path))


def _tab(enums, moves):
    from ui.moves_tab_widget import MovesTabWidget
    tab = MovesTabWidget()
    tab.set_project_enums(enums)
    tab.load_moves(moves, {})
    return tab


def _move(**kw):
    return dict({"id": 2, "name": "Pound", "power": 40, "accuracy": 100, "pp": 35,
                 "priority": 0, "secondaryEffectChance": 0, "type": "TYPE_FIRE",
                 "effect": "EFFECT_HIT", "target": "MOVE_TARGET_SELECTED",
                 "flags": "FLAG_MAKES_CONTACT"}, **kw)


def test_a_project_without_the_names_gets_firered_values(tmp_path):
    e = read_move_enums(str(tmp_path))
    assert (e.name_length, e.flags, e.categories) == (12, [], [])


@needs_ref
def test_vanilla_is_read_as_vanilla():
    e = read_move_enums(str(REF))
    assert e.name_length == 12 and len(e.flags) == 6
    assert e.categories == [] and "EFFECT_HIT" in e.effects
    tab = _tab(e, {"MOVE_POUND": _move()})
    assert tab._detail.f_category.text() == "Special"      # by type
    assert "category" not in tab._detail.collect()[1]


def test_a_changed_project_is_followed(tmp_path):
    e = _custom(tmp_path)
    assert e.name_length == 16
    assert "FLAG_BEAT_GYM" not in e.flags
    tab = _tab(e, {"MOVE_POUND": _move(category="DAMAGE_CATEGORY_PHYSICAL",
                                       flags="FLAG_TEST_EXTRA | FLAG_ODD")})
    d = tab._detail
    assert d._flag_checks["FLAG_TEST_EXTRA"].isChecked()
    assert d.f_target.findData("MOVE_TARGET_TEST_SIDE") >= 0
    assert d.f_effect.findText("EFFECT_TEST_ONLY") >= 0
    assert d.f_category_combo.currentText() == "Physical"  # not Special, by type
    assert "Physical" in tab._list.item(0).toolTip()


def test_viewing_changes_nothing_and_one_edit_changes_one_field(tmp_path):
    e = _custom(tmp_path)
    moves = {"MOVE_POUND": _move(category="CATEGORY_ODD", flags="FLAG_ODD | FLAG_TEST_EXTRA"),
             "MOVE_CUT": _move(id=3)}                       # no category at all
    before = {k: dict(v) for k, v in moves.items()}
    tab = _tab(e, moves)
    for row in (1, 0, 1, 0):
        tab._list.setCurrentRow(row)
    assert not tab.has_unsaved_changes() and tab.get_moves_data() == before
    combo = tab._detail.f_category_combo
    combo.setCurrentIndex(combo.findData("DAMAGE_CATEGORY_SPECIAL"))
    tab.save_current()
    want = dict(before["MOVE_POUND"], category="DAMAGE_CATEGORY_SPECIAL")
    assert tab.get_moves_data()["MOVE_POUND"] == want
    tab._detail._flag_checks["FLAG_TEST_EXTRA"].setChecked(False)
    tab.save_current()
    assert tab.get_moves_data()["MOVE_POUND"]["flags"] == "FLAG_ODD"
    assert tab.get_moves_data()["MOVE_CUT"] == before["MOVE_CUT"]


def test_loading_the_tab_again_edits_nothing(tmp_path):
    """Every visit to the tab loads it again. The rebuilt (empty) flag boxes
    were taken for an edit of the move on screen: Save then wrote its flags as 0."""
    e = _custom(tmp_path)
    moves = {"MOVE_POUND": _move(), "MOVE_CUT": _move(id=3, effect="EFFECT_TEST_ONLY")}
    tab = _tab(e, {k: dict(v) for k, v in moves.items()})
    for _ in range(2):
        tab.set_project_enums(e)
        tab._detail.changed.emit()      # a field that reports being refilled
        tab.save_current()
        assert tab.get_moves_data() == moves
        tab.load_moves({k: dict(v) for k, v in moves.items()}, {})
        tab.populate_animations(["Move_POUND"])
        tab._list.setCurrentRow(1)
        tab.save_current()
        assert tab.get_moves_data() == moves and not tab.has_unsaved_changes()


# ── fields a project added to struct BattleMove ──────────────────────────

FIELDS_H = """\
#define MAX_TEST_EXTRAS 3
#define TEST_BIT_A (1 << 0)
#define TEST_BIT_B (1 << 1) // the second bit
#define TEST_WHEN_HIT 1
#define TEST_WHEN_MISSED 2 // it did not land
#define TEST_WHEN(x) (x)
struct TestExtra
{
    u8 when;     // TEST_WHEN_*
    u8 chance;   // percent, and the comment
                 // goes on here
    u8 bits;     // TEST_BIT_*
} __attribute__((packed));
struct BattleMove
{
    u8 effect;
    u8 testBonus;     // added at the end
    u8 testKind;      // a TEST_BIT_* mask or a TEST_WHEN_*
    struct TestExtra extras[MAX_TEST_EXTRAS];
    const u8 *testPointer;
    u8 testArray[4];
};
"""


def _fields(tmp_path):
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "moves_test.h").write_text(FIELDS_H)
    return read_move_enums(str(tmp_path))


def test_a_projects_own_move_fields_are_found(tmp_path):
    bonus, kind, extras = _fields(tmp_path).extra_fields   # no pointer, no array
    assert (bonus.name, bonus.note, bonus.choices) == ("testBonus", "added at the end", [])
    assert kind.choices == ["TEST_BIT_A", "TEST_BIT_B", "TEST_WHEN_HIT", "TEST_WHEN_MISSED"]
    assert kind.bits == ["TEST_BIT_A", "TEST_BIT_B"]
    assert kind.choice_notes == {"TEST_BIT_B": "the second bit",
                                 "TEST_WHEN_MISSED": "it did not land"}
    assert extras.count == 3 and [f.name for f in extras.fields] == ["when", "chance", "bits"]
    assert extras.fields[1].note == "percent, and the comment goes on here"


@needs_ref
def test_vanilla_has_no_project_fields():
    e = read_move_enums(str(REF))
    assert e.extra_fields == []
    assert _tab(e, {"MOVE_POUND": _move()})._detail._extra_card.isHidden()


def test_project_fields_are_shown_and_edited_one_at_a_time(tmp_path):
    e = _fields(tmp_path)
    moves = {"MOVE_POUND": _move(testBonus="ODD_VALUE + 1", testKind="TEST_BIT_A",
                                 extras="{ {.when = TEST_WHEN_HIT,  .chance = 30} }"),
             "MOVE_CUT": _move(id=3, extras="{ [1] = {.chance = 5} }"),
             "MOVE_TACKLE": _move(id=4)}
    before = {k: dict(v) for k, v in moves.items()}
    tab = _tab(e, moves)
    for row in (1, 2, 0, 2, 1, 0):
        tab._list.setCurrentRow(row)
    assert not tab.has_unsaved_changes() and tab.get_moves_data() == before
    boxes = tab._detail._extra._boxes
    assert boxes["testBonus"].text() == "ODD_VALUE + 1"
    boxes["testKind"]._toggle("TEST_BIT_B", True)
    assert boxes["testKind"].text() == "TEST_BIT_A | TEST_BIT_B"
    boxes["testKind"]._toggle("TEST_WHEN_HIT", True)       # not a bit: stands alone
    assert boxes["testKind"].text() == "TEST_WHEN_HIT"
    boxes["extras"]._rows[1]["chance"].set_text("10")
    tab.save_current()
    assert tab.get_moves_data()["MOVE_POUND"] == dict(
        before["MOVE_POUND"], testKind="TEST_WHEN_HIT",
        extras="{\n            {.when = TEST_WHEN_HIT, .chance = 30},\n"
               "            {.chance = 10},\n        }")
    # Written in a way the boxes cannot show: shown as text and left alone.
    tab._list.setCurrentRow(1)
    assert boxes["extras"]._table.isHidden() and "[1]" in boxes["extras"]._as_is.text()
    tab._detail.f_power.setValue(55)
    tab.save_current()
    assert tab.get_moves_data()["MOVE_CUT"] == dict(before["MOVE_CUT"], power=55)
    assert tab.get_moves_data()["MOVE_TACKLE"] == before["MOVE_TACKLE"]


def test_the_projects_notes_are_shown_beside_the_choices(tmp_path):
    tab = _tab(_fields(tmp_path), {"MOVE_POUND": _move()})
    boxes = tab._detail._extra._boxes
    combo = boxes["extras"]._rows[0]["when"]._combo
    tips = [combo.itemData(i, Qt.ItemDataRole.ToolTipRole) for i in range(combo.count())]
    assert tips == [None, None, "it did not land"]
    boxes["testKind"]._fill_menu()
    assert boxes["testKind"]._menu.toolTipsVisible()
    assert [a.toolTip() for a in boxes["testKind"]._menu.actions()] == [
        "TEST_BIT_A", "the second bit", "TEST_WHEN_HIT", "it did not land"]
    assert not tab.has_unsaved_changes()


def test_the_name_box_takes_the_projects_length(tmp_path):
    from ui.moves_tab_widget import NewMoveDialog
    assert NewMoveDialog(name_length=16).display_edit.maxLength() == 16
    assert NewMoveDialog().display_edit.maxLength() == 12


# ── the animation table ──────────────────────────────────────────────────

TABLE = ("\t.align 2\r\ngBattleAnims_Moves::\r\n\t.4byte Move_NONE\r\n"
         "\t.4byte Move_POUND   @ keep \xe9\r\n\t.4byte Move_COUNTER\r\n%s"
         "\r\ngOther::\r\n\t.4byte Move_POUND\r\nMove_POUND:\r\n\tend\r\n")


def test_only_the_asked_row_changes():
    text = TABLE % "\t.4byte Move_COUNT\r\n"
    out, refused = change_move_anim_rows(text, {1: ("Move_POUND", "Move_CUT")})
    assert refused == []
    assert out == text.replace("Move_POUND   @", "Move_CUT   @")
    assert change_move_anim_rows(text, {})[0] == text


def test_a_row_that_is_not_what_was_loaded_is_refused():
    text = TABLE % "\t.4byte Move_COUNT\r\n"
    out, refused = change_move_anim_rows(
        text, {1: ("Move_TACKLE", "Move_CUT"), 3: ("Move_COUNT", "Move_CUT")})
    assert out == text and refused == [1, 3]


@pytest.mark.parametrize("sentinel", ["\t.4byte Move_COUNT\r\n", ""])
def test_a_new_row_goes_after_the_last_move(sentinel):
    """Counter's row starts like the end marker; it is not the end marker."""
    text = TABLE % sentinel
    assert insert_move_anim_rows(text, ["Move_CUT"]) == text.replace(
        "Move_COUNTER\r\n", "Move_COUNTER\r\n\t.4byte Move_CUT\r\n")


class _Window:
    """The real writer of the main window, without the window."""
    def __init__(self, root, moves, at_load):
        import mainwindow as mw
        from types import SimpleNamespace
        self._write = mw.MainWindow._write_changed_move_animations.__get__(self)
        self.project_info = {"dir": str(root)}
        self._move_anims_at_load = at_load
        self.ui = SimpleNamespace(moves_widget=SimpleNamespace(
            get_moves_data=lambda: moves))


def test_save_writes_the_picked_animation_and_reports_a_refusal(tmp_path):
    path = tmp_path / "data" / "battle_anim_scripts.s"
    path.parent.mkdir()
    raw = (TABLE % "").encode("latin-1")                   # a byte that is not UTF-8
    path.write_bytes(raw)
    moves = {"MOVE_POUND": {"id": 2, "animation": "Move_POUND"}}
    w = _Window(tmp_path, moves, {"MOVE_POUND": "Move_POUND"})
    assert w._write() == 0 and path.read_bytes() == raw
    moves["MOVE_POUND"]["animation"] = "Move_COUNTER"
    assert w._write() == 1
    assert path.read_bytes() == raw.replace(b"Move_POUND   @", b"Move_COUNTER   @")
    assert w._write() == 0
    moves["MOVE_POUND"]["animation"] = "Move_NONE"
    path.write_bytes(raw)                                  # changed underneath
    assert w._write() == -1 and path.read_bytes() == raw


@needs_ref
def test_the_animation_editor_does_not_undo_a_newer_file(tmp_path):
    from ui.battle_anim_tab import BattleAnimTab
    for rel in ("data/battle_anim_scripts.s", "src/data/text/move_names.h"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REF / rel, tmp_path / rel)
    path = tmp_path / "data" / "battle_anim_scripts.s"
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    tab._project_root = str(tmp_path)
    tab.reload_move_table()
    edited = tab._scripts_text.replace("\tdelay 1\n", "\tdelay 2\n", 1)

    # Another tab adds a row: this tab takes it in, and its own edit keeps it.
    newer = insert_move_anim_rows(path.read_bytes().decode(), ["Move_POUND"])
    path.write_bytes(newer.encode())
    tab.reload_move_table()
    assert tab._scripts_text == newer

    # A change it did not hear of: refused, reported, and the edit is kept.
    tab._scripts_text, tab._scripts_dirty = edited, True
    path.write_bytes(newer.replace("Move_COUNTER", "Move_POUND", 1).encode())
    disk = path.read_bytes()
    saved, errors = tab.flush_to_disk()
    assert saved == 0 and errors and path.read_bytes() == disk
    assert tab._scripts_dirty and tab._scripts_text == edited


# ── the preview engine's build helper ────────────────────────────────────

def test_stand_ins_are_made_for_graphics_but_never_for_functions(tmp_path):
    sys.path.insert(0, os.path.join(_ROOT, "enginehost"))
    import gen_stub_gfx as g
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "graphics.h").write_text(
        "extern const u32 gTest_Gfx[];\nextern const u16 gTest_Pal[16];\n"
        "extern void TestFunc(u8 a);\n// extern const u8 gOld[];\n")
    log, out = tmp_path / "link.log", tmp_path / "stub.c"
    log.write_text("wasm-ld: error: x.o: undefined symbol: gTest_Gfx\n"
                   "wasm-ld: error: y.o: undefined symbol: gTest_Pal\n")
    assert g.main(str(tmp_path), str(log), str(out)) == 0
    assert "gTest_Gfx[" in out.read_text() and "gTest_Pal[" in out.read_text()
    out.unlink()
    log.write_text(log.read_text() + "error: z.o: undefined symbol: TestFunc\n")
    assert g.main(str(tmp_path), str(log), str(out)) == 1 and not out.exists()


def test_an_unsaved_animation_survives_leaving_the_tab(tmp_path):
    """The tab reads the animations from the script file again on every visit."""
    import contextlib
    from types import SimpleNamespace
    import mainwindow as mw
    from ui.moves_tab_widget import MovesTabWidget
    stored = {"MOVE_POUND": _move(flags="0")}
    w = SimpleNamespace(
        project_info={"dir": str(tmp_path)},
        ui=SimpleNamespace(moves_widget=MovesTabWidget()),
        source_data=SimpleNamespace(
            get_pokemon_moves=lambda: {k: dict(v) for k, v in stored.items()},
            get_move_description=lambda _m: "x"),
        _loading_guard=contextlib.nullcontext,
        _extract_move_animations=lambda: (["Move_POUND", "Move_CUT"],
                                          {"MOVE_POUND": "Move_POUND"}))
    load = lambda: mw.MainWindow.load_moves_defs_table(w)
    shown = lambda: w.ui.moves_widget.get_moves_data()["MOVE_POUND"]["animation"]
    load()
    w.ui.moves_widget.get_moves_data()["MOVE_POUND"]["animation"] = "Move_CUT"
    load()
    assert shown() == "Move_CUT"
    assert w._move_anims_at_load == {"MOVE_POUND": "Move_POUND"}   # still to save
    w.project_info = {"dir": str(tmp_path / "another")}
    load()
    assert shown() == "Move_POUND"


# ── the animation editor's command window ────────────────────────────────

@pytest.mark.parametrize("source", [
    "createsprite gTestTemplate, ANIM_TEST_SIDE, TEST_LAYER + 1, 0, 4",
    "createsprite gTestTemplate, ANIM_TARGET, 200, 0",
    "createsprite gTestTemplate, ANIM_ATTACKER, -3",
    "createvisualtask AnimTask_Test, 0x5, 1",
    "createvisualtask AnimTask_Test, TEST_PRIORITY, 1",
    "delay TEST_FRAMES",
    "delay 300",
])
def test_ok_without_a_change_gives_the_same_command(source, monkeypatch):
    """Values the boxes did not know became ANIM_TARGET, 2, 127 or 0."""
    from PyQt6.QtWidgets import QDialog, QSpinBox
    from core.battle_anim_script import parse_scripts_text
    from ui.battle_anim_tab import BattleAnimTab
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    cmd = parse_scripts_text("Move_POUND:\n\t%s\n\tend\n" % source)["Move_POUND"][0]
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    assert tab._command_editor_dialog("Move_POUND", cmd) == source

    def edit(self):
        for spin in self.findChildren(QSpinBox):
            spin.setValue(7)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", edit)
    assert "7" in tab._command_editor_dialog("Move_POUND", cmd)


@needs_ref
def test_the_animation_table_is_read_past_comments(tmp_path):
    from core.battle_anim_script import parse_move_anim_table
    whole = parse_move_anim_table(str(REF))
    assert len(whole) == 356 and whole[-1] == "Move_COUNT"
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "battle_anim_scripts.s").write_text(
        TABLE % "\t.4byte Move_COUNT\r\n", encoding="utf-8")
    assert parse_move_anim_table(str(tmp_path)) == [
        "Move_NONE", "Move_POUND", "Move_COUNTER", "Move_COUNT"]
