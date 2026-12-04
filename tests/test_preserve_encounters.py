"""Wild-encounter editing keeps what it does not edit.

* ``EncounterProject.add_category`` rebuilt the entry from the four vanilla
  category names, so a project's own ``*_mons`` category was deleted (and
  non-category keys after the categories moved) when a category was added.
* The level spin boxes were clamped to 1-100: viewing a slot with a level of
  150 showed 100, and changing the OTHER box of that row wrote 100 back.
* A refused time-of-day patch (customised template) was reported as a generic
  "wild_encounters.json" failure instead of the patch's own explanation.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtGui import QStandardItemModel  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.encounter_edit import EncounterProject  # noqa: E402
import ui.encounters_tab as et  # noqa: E402

_app = QApplication.instance() or QApplication([])


def test_add_category_keeps_custom_category_and_key_order():
    entry = {"map": "MAP_ROUTE1", "base_label": "sRoute1",
             "land_mons": {"encounter_rate": 20, "mons": []},
             "hidden_mons": {"encounter_rate": 5, "mons": [{"x": 1}]},
             "custom_tail": {"keep": True}}
    ep = EncounterProject.__new__(EncounterProject)
    ep.add_category(entry, "water_mons", 1)
    assert list(entry) == ["map", "base_label", "land_mons", "hidden_mons",
                           "water_mons", "custom_tail"]
    assert entry["hidden_mons"] == {"encounter_rate": 5, "mons": [{"x": 1}]}


class _FakeEp:
    def field_ratios(self, _cat):
        return [100]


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

    def __getattr__(self, name):           # icon lookups etc.: no-ops
        return lambda *a, **k: None


def test_level_boxes_show_and_keep_out_of_range_levels():
    table = {"encounter_rate": 10,
             "mons": [{"min_level": 150, "max_level": 160,
                       "species": "SPECIES_NONE"}]}
    tab = _FakeTab()
    page = et._SlotTable(tab, table, "land_mons")
    mn = page._grid.cellWidget(0, 3)
    mx = page._grid.cellWidget(0, 4)
    assert mn.value() == 150 and mx.value() == 160
    assert table["mons"][0] == {"min_level": 150, "max_level": 160,
                                "species": "SPECIES_NONE"}
    mx.setValue(155)   # edit only the max box
    assert table["mons"][0]["min_level"] == 150
    assert table["mons"][0]["max_level"] == 155


def test_refused_tod_patch_reports_its_own_message(monkeypatch):
    import core.wild_encounter_tod_patch as tod

    def _refuse(_root, _cap):
        raise tod.TodPatchError("CUSTOM plain-English reason")

    monkeypatch.setattr(tod, "apply", _refuse)

    class _Ep:
        def save(self):
            return True

        def entries(self):
            return [{}]

    class _Cap:
        present = True

    tab = et.EncountersTab.__new__(et.EncountersTab)
    tab._ep = _Ep()
    tab._cap = _Cap()
    tab._project_dir = ""
    tab._rod_reach_dirty = False
    tab._rod_reach = None
    tab._dirty_labels = set()
    monkeypatch.setattr(EncounterProject, "is_time_aware", staticmethod(lambda e: True))
    wrote, errs = tab.flush_to_disk()
    assert wrote == 1
    assert errs == ["CUSTOM plain-English reason"]
