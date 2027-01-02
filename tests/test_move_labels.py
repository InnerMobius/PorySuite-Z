"""Move labels on the Level-Up and Egg Moves lists (2026-12-26).

What must stay true:
  * the labels describe VANILLA FireRed; the open project's own move lists
    never change them (owner's decision: a half-redesigned roster would
    otherwise judge moves by its own placeholders);
  * learning level, strength, rarity and source are separate facts: a status
    move is never "weak", and power never decides Basic / Advanced;
  * level-1, evolution and move-reminder entries stay out of the typical level;
  * display only: looking marks nothing unsaved and Save writes nothing.
"""
import copy
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QObject, Qt  # noqa: E402
from PyQt6.QtGui import QColor  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QGridLayout, QTableWidget, QWidget,
)

_APP = QApplication.instance() or QApplication([])

import _project_mirror as pm  # noqa: E402
import ui.mainwindow as mw  # noqa: E402
from core import move_labels as ml  # noqa: E402
from core import vanilla_move_facts as vf  # noqa: E402
from ui.delegates import move_label_delegate as mld  # noqa: E402

MW = mw.MainWindow
needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason="needs the vanilla reference tree")


# ── the data file ─────────────────────────────────────────────────────────────

@needs_vanilla
def test_the_data_file_is_exactly_what_vanilla_gives():
    with open(vf.FILE, encoding="utf-8") as f:
        assert f.read() == vf.dump(vf.build(pm.VANILLA))


def test_level_1_evolution_and_reminder_moves_are_told_apart():
    facts = vf.load()
    moves = facts["moves"]
    assert facts["species"] == 386
    # Metapod, Kakuna, Silcoon and Cascoon learn Harden as they evolve.
    assert moves["MOVE_HARDEN"]["evolve"] == [7, 7, 7, 7]
    # Bulbasaur 10, its evolutions 10 and 10: not the level-1 copies.
    assert moves["MOVE_VINE_WHIP"]["levels"][:3] == [10, 10, 10]
    # Charizard only gets Heat Wave from the move reminder.
    assert moves["MOVE_HEAT_WAVE"]["reminder"] == 1
    # Handled by code, not by the tutor table.
    assert moves["MOVE_BLAST_BURN"]["tutor"] == 1


# ── the rules ─────────────────────────────────────────────────────────────────

def _facts(**over):
    f = {"levels": [], "start": 0, "repeat": 0, "reminder": 0, "evolve": [],
         "families": 0, "machine": "", "machine_species": 0, "tutor": 0,
         "egg": 0, "power": 60, "accuracy": 100, "pp": 20, "type": "TYPE_NORMAL"}
    f.update(over)
    return f


def _text(**over):
    return ml.MoveLabels({"species": 100, "moves": {"MOVE_X": _facts(**over)}}
                         ).label("MOVE_X").text.split(" \u00b7 ")


def test_each_fact_has_its_own_note():
    assert _text(levels=[20, 22, 24, 26, 50], families=5, power=90,
                 machine="TM35", machine_species=40, egg=1) == [
        "Mid Lv 22\u201326", "Strong", "Uncommon", "Usually TM", "also Egg"]


def test_level_1_and_evolution_entries_do_not_pull_the_level():
    assert _text(levels=[40, 42], repeat=30, reminder=5, evolve=[7, 7],
                 families=2)[0] == "Advanced Lv 40\u201342"
    assert _text(start=20, levels=[30], families=20)[0] == "Start Lv 1"
    assert _text(evolve=[16], families=1)[0] == "Evolving Lv 16"
    assert _text(reminder=1, families=1)[0] == "Reminder"


def test_power_never_decides_basic_or_advanced():
    assert _text(levels=[5], families=1, power=150)[:2] == ["Basic Lv 5", "Strong"]
    # No level to go by: no level note, however strong it is.
    assert _text(power=150, machine="HM03", machine_species=9) == ["Strong", "HM only"]


def test_status_and_formula_moves_are_not_called_weak():
    assert _text(levels=[45], families=1, power=0)[:2] == ["Advanced Lv 45", "Status"]
    assert _text(levels=[45], families=1, power=1)[1] == "Varies"


def test_sources():
    assert _text(tutor=3, egg=2)[-1] == "Tutor + Egg only"
    assert _text()[-1] == "Not learnable"
    # Egg moves are listed per family, so they are weighed against families:
    # 3 families breed it, 1 family of three species learns it.
    assert _text(levels=[9, 9, 9], families=1, egg=3)[-1] == "Usually Egg"


def test_unknown_and_empty_moves():
    labels = ml.vanilla_labels()
    assert labels.label("MOVE_MADE_UP").text == "Not in vanilla"
    assert "not in vanilla" in labels.detail("MOVE_MADE_UP")[1]
    for nothing in ("MOVE_NONE", "", None):
        assert labels.label(nothing) is None


def test_the_details_have_every_figure():
    text = "\n".join(ml.vanilla_labels().detail(
        "MOVE_HYPER_BEAM", {"type": "TYPE_NORMAL", "power": 120, "accuracy": 90,
                            "pp": 5}, "Physical", "Powerful, but\\nslow."))
    for part in ("Normal \u00b7 Physical", "Power 120 (vanilla 150)", "Accuracy 90",
                 "PP 5", "Powerful, but slow.", "Halfway point (median): Lv 65",
                 "Middle half: Lv 57\u201365", "Earliest to latest: Lv 50\u201377",
                 "23 of 386 species", "2 at the moment they evolve, at Lv 36\u201340",
                 "TM15: 189 species"):
        assert part in text, part


def test_the_key_explains_every_note_the_lists_can_show():
    """"also Egg" was missing from it: the key only gave TM examples."""
    import re
    shown = set()
    for move in [*vf.load()["moves"], "MOVE_MADE_UP"]:
        for tag in ml.vanilla_labels().label(move).tags:
            words = re.sub(r" Lv [\d\u2013]+$", "", tag.text)
            if words.startswith("also "):
                words = {"also " + w for w in words[5:].split(", ")}
            shown |= {words} if isinstance(words, str) else words
    explained = {w for _title, notes in ml.MoveLabels.legend()
                 for _kind, words, _meaning in notes for w in words}
    assert "also Egg" in shown
    assert shown <= explained, shown - explained
    # Nothing is explained that never appears; the level example aside.
    assert {w for w in explained - shown if not w.startswith("Lv ")} == set()


def test_colours_are_readable_and_never_the_unsaved_amber():
    def light(c):
        ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
              for v in (c.redF(), c.greenF(), c.blueF())]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    def contrast(a, b):
        a, b = sorted((light(QColor(a)), light(QColor(b))))
        return (b + 0.05) / (a + 0.05)
    for kind in [*mld.TYPE_COLORS, "TYPE_MADE_UP"]:
        assert contrast(*mld.type_colours(kind)) >= 4.5, kind
    for kind, (on_dark, on_light) in mld.COLOURS.items():
        assert contrast(on_dark, "#3c3c3c") >= 4.5, kind     # a selected row
        assert contrast(on_light, "#f3f3f3") >= 4.5, kind
        for c in map(QColor, (on_dark, on_light)):
            assert not (30 <= c.hue() <= 65 and c.saturation() > 100), kind
    for _title, notes in ml.MoveLabels.legend():
        assert all(kind in mld.COLOURS for kind, _note, _meaning in notes)
    for f in vf.load()["moves"]:
        assert all(t.kind in mld.COLOURS for t in ml.vanilla_labels().label(f).tags)


# ── the lists, built, loaded and saved by the real code ───────────────────────

_MOVES = {"MOVE_NONE": {"name": "None"},
          **{m: {"name": n, "type": "TYPE_NORMAL", "power": p, "accuracy": 100, "pp": 20}
             for m, n, p in (("MOVE_TACKLE", "Tackle", 35), ("MOVE_SURF", "Surf", 95),
                             ("MOVE_HYPER_BEAM", "Hyper Beam", 150),
                             ("MOVE_CURSE", "Curse", 0), ("MOVE_MADE_UP", "Made Up", 9))}}
_LIST = [{"move": "MOVE_TACKLE", "method": "LEVEL", "value": 1, "note": "kept"},
         {"move": "MOVE_HYPER_BEAM", "method": "LEVEL", "value": 5},
         {"move": "MOVE_CURSE", "method": "EGG", "value": ""}]

_METHODS = [n for n in MW.__dict__ if "learnset" in n.lower() or "move_label" in n
            or n.startswith(("_level_up_", "_egg_", "_tmhm_", "_tutor_"))] + [
    "_refresh_move_notes", "_show_move_notes", "_fit_move_popup", "_describe_move", "_project_move", "_move_stat_tags", "_attach_move_text_commit",
    "_move_display_name", "_guard_wheel", "_UNRESOLVED_MOVE_PREFIX", "_focused_row",
    "_note_unresolved_move", "_build_teachable_list", "_fill_teachable",
    "_filter_teachable", "_check_teachable", "_teachable_item_changed", "_move_facts",
    "_TEACH_MOVE_ROLE", "_TEACH_FACTS_ROLE", "_edit_family_teaching",
    "_open_machine_assignments",
    # The Level-Up tab's "Plan the family's level-up moves..." button.
    "_plan_family_level_up",
    # The note about a list the game would not read whole.
    "_show_level_up_limits"]


def _window(tmp_path):
    # A QObject like the real window: it owns the timers the page creates.
    w = type("Win", (QObject,), {n: MW.__dict__[n] for n in _METHODS})()
    w.dirty = []
    w.setWindowModified = lambda *_a: w.dirty.append(1)
    w.page = QWidget()
    w.ui = types.SimpleNamespace(
        tab_pokemon_moves=w.page, tab_pokemon_moves_grid=QGridLayout(w.page),
        moves_table=QTableWidget(w.page))
    w.source_data, w.learnset_move_options = None, []
    w._build_learnset_ui()
    w.store = {"moves": copy.deepcopy(_MOVES),
               "species_moves": {"SPECIES_BULBASAUR": copy.deepcopy(_LIST)}}
    sm = w.store["species_moves"]
    w.source_data = types.SimpleNamespace(
        data={"pokemon_moves": types.SimpleNamespace(data=w.store)},
        get_species_moves=sm.get, set_species_moves=sm.__setitem__,
        get_pokemon_moves=lambda: w.store["moves"],
        get_move_description=lambda m: "")
    w.project_info = {"dir": str(tmp_path)}
    return w


@pytest.fixture(autouse=True)
def _nothing_remembered():
    """What the bar remembers belongs to one test only."""
    s = mld.QSettings(mld.get_settings_path(), mld.QSettings.Format.IniFormat)
    s.remove("move_notes")
    s.sync()


def _details(table):
    return " ".join(label.text() for label in table._move_notes_panel._details)


def _notes(table):
    col = table.columnCount() - 1
    return [table.item(r, col).text() for r in range(table.rowCount())]


def test_rows_show_the_labels(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    assert _notes(w._level_up_table) == [
        "Normal \u00b7 PP 20 \u00b7 Start Lv 1 \u00b7 Weak \u00b7 Common",
        "Normal \u00b7 PP 20 \u00b7 Advanced Lv 57\u201365 \u00b7 Strong \u00b7 Common \u00b7 Usually TM"]
    assert _notes(w._egg_table) == [
        "Normal \u00b7 PP 20 \u00b7 Mid Lv 13\u201320 \u00b7 Status \u00b7 Uncommon \u00b7 Usually Egg"]


def test_the_projects_own_lists_and_edits_never_change_a_label(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    before = _notes(w._level_up_table)
    for i in range(200):        # a roster of placeholders
        w.store["species_moves"][f"SPECIES_{i}"] = [
            {"move": "MOVE_HYPER_BEAM", "method": "LEVEL", "value": 1}]
    w.store["moves"]["MOVE_HYPER_BEAM"]["power"] = 10
    w._learnset_cache_valid = False
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    assert _notes(w._level_up_table) == before


def test_looking_changes_nothing(tmp_path):
    w = _window(tmp_path)
    stored = copy.deepcopy(w.store)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    combo = w._level_up_table.cellWidget(0, 1)
    # Entries carry exactly the name and the constant, nothing of the label.
    assert [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())] == [
        (_MOVES[m]["name"], m) for m in sorted(_MOVES)]
    w.page.show()
    combo.showPopup()
    _APP.processEvents()
    combo.view().grab()                                 # paints every label
    combo.hidePopup()
    w._level_up_table.grab()
    w._learnset_tabs.setCurrentIndex(3)
    _APP.processEvents()
    w.page.hide()
    assert w.dirty == []
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is False
    assert w.store == stored


def test_an_edited_row_gets_its_new_label_and_saves_only_the_move(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    combo = w._level_up_table.cellWidget(1, 1)
    combo.lineEdit().setText("Surf")                    # typed, then left
    combo.lineEdit().editingFinished.emit()
    assert _notes(w._level_up_table)[1] == "Normal \u00b7 PP 20 \u00b7 Strong \u00b7 HM only"
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is True
    assert w.store["species_moves"]["SPECIES_BULBASAUR"] == [
        _LIST[0], {"move": "MOVE_SURF", "method": "LEVEL", "value": 5}, _LIST[2]]


def test_labels_follow_added_moved_and_removed_rows(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    t = w._level_up_table
    tackle, beam = _notes(t)
    w._level_up_add_row()
    assert _notes(t) == [tackle, beam, ""]              # no move, no label
    t.selectRow(1)
    w._learnset_step_row(t, -1)
    assert _notes(t) == [beam, tackle, ""]
    t.selectRow(0)
    w._level_up_remove_row()
    combo = t.cellWidget(1, 1)
    combo.setCurrentIndex(combo.findData("MOVE_MADE_UP"))
    assert _notes(t) == [
        tackle, "Normal \u00b7 PP 20 \u00b7 Not in vanilla"]


def test_type_pp_and_details_follow_a_move_edited_on_another_page(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    w._level_up_table._move_notes_panel._details_btn.click()
    w.page.show()
    w.page.hide()
    w.store["moves"]["MOVE_TACKLE"].update(power=77, pp=5, type="TYPE_FAIRY")
    w.page.show()
    # The project's own type and PP; the rest stays vanilla's (Weak, not Medium).
    assert _notes(w._level_up_table)[0] == (
        "Fairy \u00b7 PP 5 \u00b7 Start Lv 1 \u00b7 Weak \u00b7 Common")
    assert "Power 77 (vanilla 35)" in _details(w._level_up_table)
    w.page.hide()


def test_without_the_data_file_the_lists_still_work(tmp_path, monkeypatch):
    def missing():
        raise FileNotFoundError("vanilla_move_facts.json")
    monkeypatch.setattr(ml, "vanilla_labels", missing)
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    assert w._level_up_table.isColumnHidden(2)
    assert w._level_up_table.cellWidget(0, 1).currentData() == "MOVE_TACKLE"
    w._level_up_add_row()
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is False


# ── nothing floats over the list ──────────────────────────────────────────────

def test_no_move_or_note_has_a_hover_box(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    for t in (w._level_up_table, w._egg_table):
        for r in range(t.rowCount()):
            combo = t.cellWidget(r, t.columnCount() - 2)
            assert combo.toolTip() == combo.lineEdit().toolTip() == ""
            assert t.item(r, t.columnCount() - 1).toolTip() == ""
        panel = t._move_notes_panel
        assert not [c for c in panel.findChildren(QWidget) if c.toolTip()]
    assert "helpEvent" not in vars(mld.MoveLabelDelegate)


def test_the_details_are_folded_away_until_asked_for_and_remembered(tmp_path):
    w = _window(tmp_path)
    panel = w._level_up_table._move_notes_panel
    assert panel._pages.isHidden()
    panel._details_btn.click()
    assert not panel._pages.isHidden() and panel._pages.currentIndex() == 0
    panel._key_btn.click()              # one area: the key replaces the details
    assert panel._pages.currentIndex() == 1 and panel._opened == "key"
    assert "by Lv 15" in panel._key[0].text()
    again = _window(tmp_path)._egg_table._move_notes_panel
    assert again._opened == "key" and not again._pages.isHidden()
    again._key_btn.click()
    assert again._pages.isHidden()


def test_the_details_follow_the_row_and_the_entry_pointed_at(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    t = w._level_up_table
    t._move_notes_panel._details_btn.click()
    w.page.show()
    assert "<b>Tackle</b>" in _details(t)
    t.selectRow(1)
    assert "<b>Hyper Beam</b>" in _details(t)
    combo = t.cellWidget(0, 1)
    combo.setFocus()                    # as a click on it does
    combo.showPopup()
    combo.highlighted.emit(combo.findData("MOVE_SURF"))
    assert "<b>Surf</b>" in _details(t)
    combo.hidePopup()                   # nothing picked: the row's own move
    _APP.processEvents()
    assert "<b>Tackle</b>" in _details(t)
    combo.setCurrentIndex(combo.findData("MOVE_CURSE"))
    assert "<b>Curse</b>" in _details(t)
    w.dirty.clear()
    w.load_species_learnset_table("SPECIES_BULBASAUR")   # its rows are new
    assert "<b>Tackle</b>" in _details(t)
    assert w.dirty == []
    w.page.hide()


def test_notes_can_be_switched_off(tmp_path):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    t = w._level_up_table
    combo = t.cellWidget(0, 1)
    assert combo.view().minimumWidth() > 300            # the notes fit
    t._move_notes_panel._show_notes.click()
    assert t.isColumnHidden(2) and combo.view().minimumWidth() == 0
    assert t._move_label_popup._tags_at(combo.model().index(1, 0)) == ()
    w._level_up_add_row()                               # new rows follow suit
    assert t.cellWidget(2, 1).view().minimumWidth() == 0
    t._move_notes_panel._show_notes.click()
    assert not t.isColumnHidden(2) and combo.view().minimumWidth() > 300


# ── the tick lists: TM / HM and Tutor ─────────────────────────────────────────

def _tick_window(tmp_path):
    """A window whose project has two machines and two tutor moves."""
    w = _window(tmp_path)
    w._refresh_learnset_option_cache()
    w.learnset_tmhm_options = ["HM03", "TM15"]
    w.learnset_tmhm_move_map = {"HM03": "MOVE_SURF", "TM15": "MOVE_HYPER_BEAM"}
    w.learnset_tutor_moves = ["MOVE_CURSE", "MOVE_TACKLE"]
    w._refresh_learnset_option_cache = lambda: None
    w._learnset_cache_valid = True
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    return w


def test_the_tick_lists_show_the_same_notes(tmp_path):
    w = _tick_window(tmp_path)
    assert _notes(w._tmhm_table) == [
        "Normal \u00b7 PP 20 \u00b7 Strong \u00b7 HM only",
        "Normal \u00b7 PP 20 \u00b7 Advanced Lv 57\u201365 \u00b7 Strong \u00b7 Common \u00b7 Usually TM"]
    assert _notes(w._tutor_table)[1] == (
        "Normal \u00b7 PP 20 \u00b7 Start Lv 1 \u00b7 Weak \u00b7 Common")


def test_looking_at_a_tick_list_changes_nothing_and_a_tick_still_does(tmp_path):
    w = _tick_window(tmp_path)
    stored = copy.deepcopy(w.store)
    w.page.show()
    for i, t in ((1, w._tmhm_table), (2, w._tutor_table)):
        w._learnset_tabs.setCurrentIndex(i)
        panel = t._move_notes_panel
        if panel._opened != "details":
            panel._details_btn.click()
        first = _details(t)
        t.cellClicked.emit(1, 0)                        # as a click on its tick box
        assert _details(t) != first
        panel._show_notes.click()
        assert t.isColumnHidden(t.columnCount() - 1)
        panel._show_notes.click()
        t.grab()
    w.page.hide()
    assert w.dirty == []
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is False
    assert w.store == stored
    w._tmhm_table.item(1, 0).setCheckState(Qt.CheckState.Checked)
    assert w.dirty
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is True
    after = w.store["species_moves"]["SPECIES_BULBASAUR"]
    assert [e for e in after if e["method"] in ("LEVEL", "EGG")] == _LIST
    assert [(e["move"], e["value"]) for e in after if e not in _LIST] == [
        ("MOVE_HYPER_BEAM", "TM15")]


def test_searching_a_tick_list_never_matches_the_notes(tmp_path):
    w = _tick_window(tmp_path)
    w._tmhm_filter.search.setText("strong")
    assert all(w._tmhm_table.isRowHidden(r) for r in range(2))
    w._tmhm_filter.search.setText("hyper")
    assert [w._tmhm_table.isRowHidden(r) for r in range(2)] == [True, False]
    w._tmhm_table._move_notes_panel._details_btn.click()
    assert "<b>Hyper Beam</b>" in _details(w._tmhm_table)   # the row in view


# ── Clear All ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("table, kind, method", [
    ("_level_up_table", "level-up", "LEVEL"), ("_egg_table", "egg", "EGG")])
def test_clear_all_empties_one_list_after_asking(tmp_path, monkeypatch, table, kind, method):
    w = _window(tmp_path)
    w.load_species_learnset_table("SPECIES_BULBASAUR")
    t = getattr(w, table)
    t._move_notes_panel._details_btn.click()
    button = next(b for b in t.parentWidget().findChildren(mw.QPushButton)
                  if b.text() == "Clear All")
    asked = []
    box = mw.QMessageBox
    answer = box.StandardButton.No
    monkeypatch.setattr(box, "question",
                        lambda *a: (asked.append(a), answer)[1])
    rows = t.rowCount()
    button.click()                                      # asked, declined
    assert t.rowCount() == rows and w.dirty == []
    assert f"{rows} {kind} moves" in asked[0][2]
    assert asked[0][4] == box.StandardButton.No         # the safe answer is the default
    answer = box.StandardButton.Yes
    button.click()
    assert t.rowCount() == 0 and w.dirty
    assert t._move_notes_panel._HINT in _details(t)
    assert w.save_species_learnset_table("SPECIES_BULBASAUR") is True
    assert w.store["species_moves"]["SPECIES_BULBASAUR"] == [
        e for e in _LIST if e["method"] != method]      # the other list, untouched
    asked.clear()
    button.click()                                      # nothing to clear, no question
    assert asked == []
