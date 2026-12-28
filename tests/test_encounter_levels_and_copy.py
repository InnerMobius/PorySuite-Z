"""Wild Pokemon editor: default level range, "apply to all slots" and copying
tables from one map to another.

* New category slots used to start at level 1-1; they now start at 5-8.
* ``EncounterProject.set_levels`` writes only values that differ, so applying
  the range a table already has is not an edit.
* ``EncounterProject.copy_categories`` deep-copies whole categories (split by
  time of day included) and leaves everything else on the target map alone.
"""
import json
import os
import shutil
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from PyQt6.QtGui import QStandardItemModel  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.encounter_edit import (  # noqa: E402
    DEFAULT_MAX_LEVEL, DEFAULT_MIN_LEVEL, PHASES_KEY, EncounterProject)
import ui.encounters_tab as et  # noqa: E402

_app = QApplication.instance() or QApplication([])

_REF = os.environ.get("PORYSUITE_REFERENCE_PROJECT",
                      r"C:\GBA\READONLYREFERENCE\pokefirered")


def _bare_ep():
    return EncounterProject.__new__(EncounterProject)


def test_new_category_slots_start_at_level_5_to_8():
    entry = {"map": "MAP_ROUTE1", "base_label": "sRoute1"}
    _bare_ep().add_category(entry, "land_mons", 3)
    for mon in entry["land_mons"]["mons"]:
        assert (mon["min_level"], mon["max_level"]) == (5, 8)
    assert (DEFAULT_MIN_LEVEL, DEFAULT_MAX_LEVEL) == (5, 8)


def test_set_levels_writes_only_what_differs_and_keeps_unknown_keys():
    table = {"encounter_rate": 20, "mons": [
        {"min_level": 5, "max_level": 8, "species": "SPECIES_PIDGEY"},
        {"min_level": 1, "max_level": 1, "species": "SPECIES_RATTATA",
         "custom": {"keep": [1, 2]}},
    ]}
    assert EncounterProject.set_levels(table, 5, 8) == 1
    assert table["mons"][1] == {"min_level": 5, "max_level": 8,
                                "species": "SPECIES_RATTATA",
                                "custom": {"keep": [1, 2]}}
    assert list(table["mons"][1]) == ["min_level", "max_level", "species",
                                      "custom"]
    assert EncounterProject.set_levels(table, 5, 8) == 0


class _FakeEp:
    def field_ratios(self, _cat):
        return [50, 50]


class _FakeTab:
    def __init__(self):
        self._ep = _FakeEp()
        self.edits = 0

    def _fishing_rod_labels(self):
        return []

    def _species_model(self):
        return QStandardItemModel()

    def _on_edited(self):
        self.edits += 1

    def __getattr__(self, name):
        return lambda *a, **k: None


def test_apply_to_all_updates_every_slot_and_its_boxes():
    table = {"encounter_rate": 10, "mons": [
        {"min_level": 1, "max_level": 1, "species": "SPECIES_NONE"},
        {"min_level": 3, "max_level": 4, "species": "SPECIES_NONE"}]}
    tab = _FakeTab()
    page = et._SlotTable(tab, table, "land_mons")
    page._all_min.setValue(12)
    page._all_max.setValue(15)
    page._apply_all_levels()
    assert [(m["min_level"], m["max_level"]) for m in table["mons"]] == \
        [(12, 15), (12, 15)]
    for r in range(2):
        assert page._grid.cellWidget(r, 3).value() == 12
        assert page._grid.cellWidget(r, 4).value() == 15
    assert tab.edits == 1
    page._apply_all_levels()          # same range again: not an edit
    assert tab.edits == 1


def test_copy_categories_deep_copies_and_leaves_the_rest_alone():
    src = {"map": "MAP_A", "base_label": "sA",
           "land_mons": {"time_of_day": [
               {"phase": "day", "encounter_rate": 20,
                "mons": [{"min_level": 5, "max_level": 8,
                          "species": "SPECIES_PIDGEY"}]}]},
           "water_mons": {"encounter_rate": 4, "mons": []},
           PHASES_KEY: ["day"]}
    dst = {"map": "MAP_B", "base_label": "sB",
           "water_mons": {"encounter_rate": 9, "mons": [{"x": 1}]},
           "fishing_mons": {"encounter_rate": 7, "mons": [{"y": 2}]},
           "custom_tail": {"keep": True}}
    done = _bare_ep().copy_categories(src, dst, ["land_mons", "water_mons"])
    assert done == ["land_mons", "water_mons"]
    assert dst["land_mons"] == src["land_mons"]
    assert dst["water_mons"] == {"encounter_rate": 4, "mons": []}
    assert dst["fishing_mons"] == {"encounter_rate": 7, "mons": [{"y": 2}]}
    assert dst["custom_tail"] == {"keep": True}
    # land goes before water; replaced water keeps its place
    assert list(dst)[:5] == ["map", "base_label", "land_mons", "water_mons",
                             "fishing_mons"]
    assert dst[PHASES_KEY] == ["day"]
    dst["land_mons"]["time_of_day"][0]["mons"][0]["species"] = "SPECIES_X"
    assert src["land_mons"]["time_of_day"][0]["mons"][0]["species"] == \
        "SPECIES_PIDGEY"


@pytest.mark.skipif(not os.path.isfile(os.path.join(
    _REF, "src", "data", "wild_encounters.json")),
    reason="reference project not present")
def test_copy_then_save_changes_only_the_target_map(tmp_path):
    data_dir = tmp_path / "src" / "data"
    data_dir.mkdir(parents=True)
    shutil.copyfile(os.path.join(_REF, "src", "data", "wild_encounters.json"),
                    data_dir / "wild_encounters.json")
    before = json.loads((data_dir / "wild_encounters.json").read_text("utf-8"))

    ep = EncounterProject.load(str(tmp_path))
    assert ep.save() is False                 # untouched: nothing written
    route1 = ep.entry_for_map("MAP_ROUTE1")
    route2 = ep.entry_for_map("MAP_ROUTE2")
    ep.copy_categories(route1, route2, ["land_mons"])
    assert ep.save() is True

    after = json.loads((data_dir / "wild_encounters.json").read_text("utf-8"))
    src_label, dst_label = route1["base_label"], route2["base_label"]

    def _entries(doc):
        return [e for g in doc["wild_encounter_groups"]
                for e in g.get("encounters", [])]
    b_entries, a_entries = _entries(before), _entries(after)
    assert len(a_entries) == len(b_entries)
    b_src = next(e for e in b_entries if e.get("base_label") == src_label)
    for b, a in zip(b_entries, a_entries):
        if b.get("base_label") == dst_label:
            assert a["land_mons"] == b_src["land_mons"]
            assert {k: v for k, v in a.items() if k != "land_mons"} == \
                {k: v for k, v in b.items() if k != "land_mons"}
        else:
            assert a == b
    assert {k: v for k, v in after.items() if k != "wild_encounter_groups"} \
        == {k: v for k, v in before.items() if k != "wild_encounter_groups"}


# ── copy to chosen times, clear a time, empty-slot warning ──────────────────

def _split_entry():
    def table(rate, sp):
        return {"encounter_rate": rate,
                "mons": [{"min_level": 5, "max_level": 8, "species": sp,
                          "extra": 1}]}
    return {"map": "MAP_A", "base_label": "sA", "land_mons": {"time_of_day": [
        dict(phase="morning", **table(10, "SPECIES_PIDGEY")),
        dict(phase="day", **table(0, "SPECIES_NONE")),
        dict(phase="night", **table(5, "SPECIES_HOOTHOOT"))]}}


def _phase(entry, pk):
    return EncounterProject.category_table(entry, "land_mons", pk)


def test_copy_phase_to_one_time_leaves_the_others_alone():
    e = _split_entry()
    day_before = json.loads(json.dumps(_phase(e, "day")))
    done = _bare_ep().copy_phase_to(e, "land_mons", "night", ["morning"])
    assert done == ["morning"]
    assert _phase(e, "morning")["mons"][0]["species"] == "SPECIES_HOOTHOOT"
    assert _phase(e, "morning")["encounter_rate"] == 5
    assert _phase(e, "day") == day_before
    assert list(_phase(e, "morning"))[0] == "phase"


def test_copy_phase_to_none_means_all_other_times():
    e = _split_entry()
    done = _bare_ep().copy_phase_to(e, "land_mons", "morning", None)
    assert done == ["day", "night"]
    assert all(_phase(e, p)["mons"][0]["species"] == "SPECIES_PIDGEY"
               for p in ("day", "night"))


def test_clear_table_turns_encounters_off_and_keeps_the_rest():
    e = _split_entry()
    t = _phase(e, "night")
    assert EncounterProject.clear_table(t) is True
    assert t == {"phase": "night", "encounter_rate": 0,
                 "mons": [{"min_level": 5, "max_level": 8,
                           "species": "SPECIES_NONE", "extra": 1}]}
    assert EncounterProject.clear_table(t) is False
    assert _phase(e, "morning")["mons"][0]["species"] == "SPECIES_PIDGEY"


def test_empty_slots_only_matter_when_encounters_are_on():
    on_empty = {"encounter_rate": 7, "mons": [{"species": "SPECIES_A"},
                                              {"species": "SPECIES_NONE"}]}
    off_empty = {"encounter_rate": 0, "mons": [{"species": "SPECIES_NONE"}]}
    on_full = {"encounter_rate": 7, "mons": [{"species": "SPECIES_A"}]}
    assert EncounterProject.has_empty_slots_while_on(on_empty)
    assert EncounterProject.empty_slot_count(on_empty) == 1
    assert not EncounterProject.has_empty_slots_while_on(off_empty)
    assert not EncounterProject.has_empty_slots_while_on(on_full)


def test_slot_table_warning_follows_the_rate():
    table = {"encounter_rate": 0, "mons": [
        {"min_level": 5, "max_level": 8, "species": "SPECIES_NONE"},
        {"min_level": 5, "max_level": 8, "species": "SPECIES_NONE"}]}
    page = et._SlotTable(_FakeTab(), table, "land_mons")
    assert page._warn.isHidden()
    page._rate.setValue(7)
    assert not page._warn.isHidden()
    assert "2 of 2" in page._warn.text()
    page._rate.setValue(0)
    assert page._warn.isHidden()


@pytest.mark.skipif(not os.path.isfile(os.path.join(
    _REF, "src", "data", "wild_encounters.json")),
    reason="reference project not present")
def test_tab_copy_to_one_time_and_clear_a_time(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox, QTabWidget
    data_dir = tmp_path / "src" / "data"
    data_dir.mkdir(parents=True)
    shutil.copyfile(os.path.join(_REF, "src", "data", "wild_encounters.json"),
                    data_dir / "wild_encounters.json")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    tab = et.EncountersTab()
    tab.load(str(tmp_path))
    entry = tab._ep.entry_for_map("MAP_ROUTE1")
    tab._ep.split_category(entry, "land_mons", ["morning", "day", "night"])
    label = tab._entry_label(entry)
    tab._show_entry(label)
    phase_tabs = tab._cat_tabs.currentWidget().findChild(QTabWidget)

    # Morning starts empty with encounters on -> warned
    morning = _phase(entry, "morning")
    for m in morning["mons"]:
        m["species"] = "SPECIES_NONE"
    tab._show_entry(label)
    phase_tabs = tab._cat_tabs.currentWidget().findChild(QTabWidget)
    assert phase_tabs.tabText(0).endswith(et._WARN_MARK)
    assert tab._cat_tabs.tabText(0).endswith(et._WARN_MARK)

    # Clear Day only
    phase_tabs.setCurrentIndex(1)
    tab._clear_phase(entry, "land_mons", phase_tabs)
    day = _phase(entry, "day")
    assert day["encounter_rate"] == 0
    assert all(m["species"] == "SPECIES_NONE" for m in day["mons"])
    assert _phase(entry, "night")["encounter_rate"] > 0

    # Copy Night onto Morning only: Day stays cleared
    phase_tabs = tab._cat_tabs.currentWidget().findChild(QTabWidget)
    assert phase_tabs.currentIndex() == 1          # landed back on Day
    phase_tabs.setCurrentIndex(2)
    tab._copy_phase_to(entry, "land_mons", phase_tabs, ["morning"])
    assert _phase(entry, "morning")["mons"] == _phase(entry, "night")["mons"]
    assert _phase(entry, "day")["encounter_rate"] == 0
    phase_tabs = tab._cat_tabs.currentWidget().findChild(QTabWidget)
    assert not phase_tabs.tabText(0).endswith(et._WARN_MARK)
    assert label in tab._dirty_labels


def test_copy_menu_lists_each_other_time_then_all():
    from PyQt6.QtWidgets import QMenu, QTabWidget, QWidget
    tab = et.EncountersTab()
    e = _split_entry()
    pt = QTabWidget()
    for p in ("Morning", "Day", "Night"):
        pt.addTab(QWidget(), p)
    pt.setCurrentIndex(1)
    menu = QMenu()
    tab._fill_copy_menu(menu, e, "land_mons", pt)
    texts = [a.text() for a in menu.actions() if not a.isSeparator()]
    assert texts == ["Morning", "Night", "All other times"]
