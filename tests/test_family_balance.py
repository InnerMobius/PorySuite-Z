"""Family Balance Assistant phase 3: comparison and normalization.

Runs on a COPY of the vanilla reference (``_species_json_helpers``). Covers
the advisory comparison marks and their basis, intentional differences, the
normalization suggestions (foundation never changed, intentional fields
skipped, values the module cannot read left alone), applying the ticked
suggestions through the species JSON import path, and the Family tab's
Compare page and Normalize dialog.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication  # noqa: E402

import _species_json_helpers as H  # noqa: E402
from core import family_balance as fb  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.family_config import (  # noqa: E402
    FamilyConfig, FamilyConfigStore, network_from_manager,
)
from core.family_profiles import vanilla_profiles  # noqa: E402

_APP = QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def proj(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("fb") / "proj")
    return root, H.load_manager(root)


def _view(m, root, species, config=None):
    net = network_from_manager(m, config or FamilyConfig())
    fam = net.family_of(species)
    return fb.family_view(fam, net, sj.current_groups(m, root, fam.members))


def _row(rows, key):
    return next(r for r in rows if r.key == key)


# ── comparison ──────────────────────────────────────────────────────────────

def test_comparison_marks_cocoon_stat_drops_with_their_basis(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_CATERPIE")
    assert view.keys == {"SPECIES_CATERPIE": "0/2", "SPECIES_METAPOD": "1/2",
                         "SPECIES_BUTTERFREE": "2/2"}
    rows = fb.compare_family(view, vanilla_profiles())
    atk = _row(rows, "stat:baseAttack").cells["SPECIES_METAPOD"]
    assert atk.level == fb.LEVEL_NOTE
    assert "Lower than CATERPIE (30)" in atk.reason
    assert "20 of 184 evolutions" in atk.reason
    # Bulbasaur's line breaks no pattern in its stats, types or EVs.
    clean = fb.compare_family(_view(m, root, "SPECIES_BULBASAUR"),
                              vanilla_profiles())
    for key in ("types", "ev", "abilities", "growth_rate", "gender"):
        assert not any(c.level for c in _row(clean, key).cells.values()), key


def test_comparison_flags_values_outside_vanilla_and_respects_intent(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_BULBASAUR")
    view.groups["SPECIES_BULBASAUR"]["ev_yield"]["evYield_HP"] = 3
    rows = fb.compare_family(view, vanilla_profiles())
    ev = _row(rows, "ev").cells["SPECIES_BULBASAUR"]
    assert ev.level == fb.LEVEL_FLAG and "No vanilla" in ev.reason
    cfg = FamilyConfig()
    cfg.set_intentional("SPECIES_BULBASAUR", fb.F_EV, True)
    ev = _row(fb.compare_family(view, vanilla_profiles(), cfg),
              "ev").cells["SPECIES_BULBASAUR"]
    assert ev.level == fb.LEVEL_INTENTIONAL
    assert ev.reasons[0] == "Marked as an intentional difference."


def test_values_the_module_cannot_read_are_shown_and_never_suggested(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_BULBASAUR")
    view.groups["SPECIES_IVYSAUR"]["base_stats"]["baseHP"] = "IVY_HP"
    rows = fb.compare_family(view, vanilla_profiles())
    assert _row(rows, "stat:baseHP").cells["SPECIES_IVYSAUR"].text == "IVY_HP"
    assert _row(rows, "bst").cells["SPECIES_IVYSAUR"].text == "—"
    sug, skipped = fb.suggest(view, vanilla_profiles(),
                              fb.Options("SPECIES_BULBASAUR",
                                         fields=(fb.F_STATS,)))
    assert [s.species for s in sug] == ["SPECIES_VENUSAUR"]
    assert [(k.species, k.field) for k in skipped] == [
        ("SPECIES_IVYSAUR", fb.F_STATS)]


# ── normalization ───────────────────────────────────────────────────────────

def test_stage_ratio_normalization_never_changes_the_foundation(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_ODDISH")
    sug, _ = fb.suggest(view, vanilla_profiles(), fb.Options(
        "SPECIES_GLOOM", fields=fb.NORMALIZABLE,
        shape_source=fb.SHAPE_FOUNDATION))
    assert sug and all(s.species != "SPECIES_GLOOM" for s in sug)
    stats = {s.species: s.after for s in sug if s.field == fb.F_STATS}
    gloom = view.groups["SPECIES_GLOOM"]["base_stats"]
    prof = vanilla_profiles()
    up = prof.bst_ratio_by_step["1->2 of 3"].median
    down = prof.bst_ratio_by_step["0->1 of 3"].median
    for sp, ratio in (("SPECIES_VILEPLUME", up), ("SPECIES_BELLOSSOM", up),
                      ("SPECIES_ODDISH", 1 / down)):
        vals = [stats[sp][k] for k in fb.STAT_FIELDS]
        assert sum(vals) == round(sum(gloom.values()) * ratio)
        assert all(1 <= v <= 255 for v in vals)
    # The two final-stage branches get the same suggestion.
    assert stats["SPECIES_VILEPLUME"] == stats["SPECIES_BELLOSSOM"]


def test_intentional_fields_and_missing_choices_are_skipped(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_BULBASAUR")
    cfg = FamilyConfig()
    cfg.set_intentional("SPECIES_VENUSAUR", fb.F_STATS, True)
    sug, skipped = fb.suggest(view, vanilla_profiles(), fb.Options(
        "SPECIES_BULBASAUR", fields=(fb.F_STATS,), bst_source=fb.BST_KEEP,
        shape_source=fb.SHAPE_FOUNDATION), cfg)
    assert {s.species for s in sug} == {"SPECIES_IVYSAUR"}
    assert ("SPECIES_VENUSAUR", fb.F_STATS) in {
        (k.species, k.field) for k in skipped}
    # A vanilla-family method with no family chosen suggests nothing.
    sug, skipped = fb.suggest(view, vanilla_profiles(), fb.Options(
        "SPECIES_BULBASAUR", fields=(fb.F_STATS,),
        bst_source=fb.BST_VANILLA_FAMILY))
    assert not sug and "vanilla family" in skipped[0].reason


def test_vanilla_family_progression_copies_ratios_not_values(proj):
    root, m = proj
    view = _view(m, root, "SPECIES_BULBASAUR")
    sug, _ = fb.suggest(view, vanilla_profiles(), fb.Options(
        "SPECIES_IVYSAUR", fields=(fb.F_STATS,),
        bst_source=fb.BST_VANILLA_FAMILY,
        shape_source=fb.SHAPE_VANILLA_FAMILY,
        vanilla_family="SPECIES_CHARMANDER"))
    after = {s.species: [s.after[k] for k in fb.STAT_FIELDS] for s in sug}
    # Ivysaur and Charmeleon share a total (405), so the ratios land exactly
    # on the Charmander line's totals and proportions.
    assert after["SPECIES_BULBASAUR"] == [39, 52, 43, 60, 50, 65]
    assert sum(after["SPECIES_VENUSAUR"]) == 534


def test_distribute_hits_the_total_within_byte_limits():
    for shape, total in (([1, 1, 1, 1, 1, 1], 601),
                         ([0.9, 0.02, 0.02, 0.02, 0.02, 0.02], 700),
                         ([0.2] * 5 + [0.0], 10)):
        vals = fb._distribute(shape, total)
        assert sum(vals) == total and all(1 <= v <= 255 for v in vals)


def test_build_document_changes_only_suggested_keys(proj):
    root, m = proj
    members = ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]
    export = sj.export_species(m, root, members)
    s = fb.Suggestion("SPECIES_IVYSAUR", fb.F_EXP, {"expYield": 141},
                      {"expYield": 150}, "test")
    doc, species, groups = fb.build_document(export, [s])
    assert species == ["SPECIES_IVYSAUR"] and groups == ["catch_and_exp"]
    rec, old = doc["species"]["SPECIES_IVYSAUR"], \
        export["species"]["SPECIES_IVYSAUR"]
    assert rec["catch_and_exp"] == {**old["catch_and_exp"], "expYield": 150}
    assert {k: v for k, v in rec.items() if k != "catch_and_exp"} == \
        {k: v for k, v in old.items() if k != "catch_and_exp"}
    assert doc["species"]["SPECIES_BULBASAUR"] == \
        export["species"]["SPECIES_BULBASAUR"]


def test_applying_suggestions_goes_through_the_import_path(tmp_path):
    """Applied suggestions change only the ticked values, in memory; the
    project's files are untouched until Save."""
    root = H.make_project(tmp_path / "apply")
    m = H.load_manager(root)
    before_files = H.tree_hashes(root)
    view = _view(m, root, "SPECIES_CATERPIE")
    sug, _ = fb.suggest(view, vanilla_profiles(), fb.Options(
        "SPECIES_CATERPIE", fields=(fb.F_STATS, fb.F_EXP)))
    chosen = [s for s in sug if s.species == "SPECIES_METAPOD"
              and s.field == fb.F_STATS]
    before = json.dumps(sj.current_groups(
        m, root, view.members), sort_keys=True)
    doc, species, groups = fb.build_document(
        sj.export_species(m, root, view.members), chosen)
    plan = sj.plan_import(m, root, doc, species=species, groups=groups)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, root, plan) == ["SPECIES_METAPOD"]
    after = sj.current_groups(m, root, view.members)
    assert after["SPECIES_METAPOD"]["base_stats"] == chosen[0].after
    want = json.loads(before)
    want["SPECIES_METAPOD"]["base_stats"] = chosen[0].after
    assert json.loads(json.dumps(after, sort_keys=True)) == want
    assert H.tree_hashes(root) == before_files


# ── intentional marks in the family settings ────────────────────────────────

def test_intentional_marks_round_trip_and_keep_unknown_shapes(tmp_path):
    cfg = FamilyConfig({"intentional": {"SPECIES_X": ["types", 7]}})
    assert cfg.is_intentional("SPECIES_X", "types")
    assert cfg.set_intentional("SPECIES_X", "ev_yield", True)
    assert cfg.doc["intentional"]["SPECIES_X"] == ["types", 7, "ev_yield"]
    assert cfg.set_intentional("SPECIES_X", "types", False)
    assert cfg.set_intentional("SPECIES_X", "ev_yield", False)
    assert cfg.doc["intentional"]["SPECIES_X"] == [7]   # unknown entry kept
    odd = FamilyConfig({"intentional": "hand-written note"})
    assert not odd.set_intentional("SPECIES_X", "types", True)
    assert odd.doc == {"intentional": "hand-written note"}
    store = FamilyConfigStore(str(tmp_path))
    cfg = store.load()
    cfg.set_intentional("SPECIES_BULBASAUR", "base_stats", True)
    assert store.save(cfg) == (True, "")
    again = FamilyConfigStore(str(tmp_path)).load()
    assert again.is_intentional("SPECIES_BULBASAUR", "base_stats")
    assert "SPECIES_BULBASAUR" in again.referenced_species()
    again.set_intentional("SPECIES_BULBASAUR", "base_stats", False)
    assert again.is_empty()


# ── the Family tab ──────────────────────────────────────────────────────────

class _Entry:
    def __init__(self, const):
        self.const = const
        self.label = const.replace("SPECIES_", "").title()
        self.tooltip = const
        self.icon = None
        self.dex = None
        self.parent = None
        self.name = self.label


def _tab(tmp_path, applied):
    from ui.family_tab import FamilyTab
    root = H.make_project(tmp_path / "tab")
    m = H.load_manager(root)
    entries = [_Entry(c) for c in sj.species_constants(m)]
    tab = FamilyTab(lambda: entries, lambda: m,
                    before_read=lambda: applied.append("flushed"),
                    apply_suggestions=lambda *a, **k: applied.append(a) or True)
    tab.load(root)
    tab.load_species("SPECIES_CATERPIE")
    return tab, root, m


def test_compare_page_and_intentional_mark_are_unsaved_settings(tmp_path):
    applied = []
    tab, root, _m = _tab(tmp_path, applied)
    tab._pages.setCurrentWidget(tab._cmp_page)
    tab.refresh()
    assert tab._grid.columnCount() == 3
    heads = [tab._grid.horizontalHeaderItem(c).text().split("\n")[0]
             for c in range(3)]
    assert heads == ["Caterpie", "Metapod", "Butterfree"]
    labels = [tab._grid.verticalHeaderItem(r).text()
              for r in range(tab._grid.rowCount())]
    r = labels.index("Attack")
    it = tab._grid.item(r, 1)
    assert "Lower than" in it.toolTip()
    assert not tab.has_unsaved_changes()
    tab._set_intentional("SPECIES_METAPOD", fb.F_STATS, True)
    assert tab.has_unsaved_changes()
    assert "intentional" in tab._grid.item(r, 1).toolTip()
    path = os.path.join(root, "src", "data", "family_balance.json")
    assert not os.path.exists(path)
    assert tab.flush_to_disk() == (1, [])
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh)["intentional"] == {
            "SPECIES_METAPOD": ["base_stats"]}


def test_normalize_previews_then_hands_the_ticked_changes_over(tmp_path,
                                                               monkeypatch):
    from PyQt6.QtWidgets import QDialog
    import ui.dialogs.family_normalize_dialog as nd
    from ui.dialogs.family_suggestion_table import KEY_ROLE
    applied = []
    tab, root, m = _tab(tmp_path, applied)
    seen = {}

    class _Dlg(nd.FamilyNormalizeDialog):
        def exec(self):
            seen["rows"] = self.table.rowCount()
            assert self.foundation.currentData() == "SPECIES_CATERPIE"
            # untick everything except Metapod's stats
            for r in range(self.table.rowCount()):
                key = self.table.item(r, 0).data(KEY_ROLE)
                if key != ("SPECIES_METAPOD", fb.F_STATS):
                    self.table.item(r, 0).setCheckState(
                        self.table.item(r, 0).checkState().__class__.Unchecked)
            seen["selected"] = [s.key for s in self.selected()]
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(nd, "FamilyNormalizeDialog", _Dlg)
    tab._on_normalize()
    assert applied[0] == "flushed"
    assert seen["rows"] > 1
    assert seen["selected"] == [("SPECIES_METAPOD", fb.F_STATS)]
    doc, species, groups = applied[1]
    assert species == ["SPECIES_METAPOD"] and groups == ["base_stats"]
    assert sj.plan_import(m, root, doc, species=species, groups=groups).ok


def test_compare_number_cell_edit_changes_only_that_value(tmp_path):
    """Double-click editing on the Compare page: the change carries only the
    edited value (a stat alone; a growth group with every other key as it
    was), goes through the apply path quietly, and text values are not
    editable."""
    from PyQt6.QtCore import Qt
    import ui.family_tab as ft
    applied = []
    tab, root, _m = _tab(tmp_path, applied)
    tab._pages.setCurrentWidget(tab._cmp_page)
    tab.refresh()
    labels = [tab._grid.verticalHeaderItem(r).text()
              for r in range(tab._grid.rowCount())]
    atk = tab._grid.item(labels.index("Attack"), 1)
    key = atk.data(ft._NUM_ROLE)
    assert key[:2] == ("SPECIES_METAPOD", "stat:baseAttack")
    assert atk.flags() & Qt.ItemFlag.ItemIsEditable
    types = tab._grid.item(labels.index("Types"), 1)
    assert not types.flags() & Qt.ItemFlag.ItemIsEditable
    applied.clear()
    tab._commit_number("SPECIES_METAPOD", "stat:baseAttack", 33)
    doc, species, groups = applied[-1]
    assert species == ["SPECIES_METAPOD"] and groups == ["base_stats"]
    rec = doc["species"]["SPECIES_METAPOD"]
    assert rec["base_stats"]["baseAttack"] == 33
    assert rec["base_stats"]["baseHP"] == 50          # untouched
    view = tab._view
    before = dict(view.groups["SPECIES_METAPOD"]["growth"])
    sug = fb.number_edit(view, "SPECIES_METAPOD", "friendship", 10)
    assert sug.after == dict(before, friendship=10)
    assert fb.number_edit(view, "SPECIES_METAPOD", "friendship",
                          before["friendship"]) is None
    import pytest
    with pytest.raises(ValueError):
        fb.number_edit(view, "SPECIES_METAPOD", "stat:baseHP", 0)
    view.groups["SPECIES_METAPOD"]["base_stats"]["baseHP"] = "SOME_MACRO"
    assert fb.number_range(view, "SPECIES_METAPOD", "stat:baseHP") is None


def test_level_up_page_edits_change_one_entry(tmp_path, monkeypatch):
    """Change, add and remove on the Level-up Moves page: the new list keeps
    every other entry (and any unknown key) and stays in level order."""
    from core import family_learnsets as fl
    import ui.family_tab as ft
    entries = [{"level": 1, "move": "MOVE_TACKLE", "note": "kept"},
               {"level": 7, "move": "MOVE_GROWL"},
               {"level": 7, "move": "MOVE_GROWL"},
               {"level": 13, "move": "MOVE_EMBER"}]
    i = fl.entry_index(entries, 7, "MOVE_GROWL", 1)
    assert i == 2
    out = fl.edit_entries(entries, i, level=20, move="MOVE_BITE")
    assert out == [entries[0], entries[1], entries[3],
                   {"level": 20, "move": "MOVE_BITE"}]
    assert out[0]["note"] == "kept" and entries[2]["move"] == "MOVE_GROWL"
    assert fl.add_entry(entries, 9, "MOVE_BITE")[3] == {
        "level": 9, "move": "MOVE_BITE"}
    assert fl.edit_entries(entries, 0, remove=True) == entries[1:]
    applied = []
    tab, root, _m = _tab(tmp_path, applied)
    tab._pages.setCurrentWidget(tab._lvl_page)
    tab.refresh()
    it = next(tab._lvl_grid.item(r, 2) for r in
              range(tab._lvl_grid.rowCount())
              if tab._lvl_grid.item(r, 2) is not None)
    key = it.data(ft._LVL_ROLE)
    assert key[0] == "SPECIES_BUTTERFREE"
    monkeypatch.setattr(tab, "_lvl_dialog",
                        lambda *a: (key[1] + 1, "MOVE_BITE"))
    applied.clear()
    tab._lvl_change(key)
    doc = applied[-1][0]
    new = doc["species"]["SPECIES_BUTTERFREE"]["level_up_moves"]
    old = tab._view.groups["SPECIES_BUTTERFREE"]["level_up_moves"]
    assert len(new) == len(old)
    assert {"level": key[1] + 1, "move": "MOVE_BITE"} in new
    applied.clear()
    tab._lvl_apply("SPECIES_BUTTERFREE", lambda e: fl.edit_entries(
        e, tab._lvl_index(e, key), remove=True), "removed")
    new = applied[-1][0]["species"]["SPECIES_BUTTERFREE"]["level_up_moves"]
    assert len(new) == len(old) - 1
