"""Species data JSON export/import: round trips, the save path, selection,
missing-versus-empty, conflicts and project-specific data.

Every test runs on a COPY of the read-only vanilla reference inside the
test's temp folder (tests/_species_json_helpers.make_project). The import is
applied to the real data manager, and File > Save's real writers then write
the copy, so "the import goes through the editor's own save path" is tested,
not assumed.
"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import _species_json_helpers as H  # noqa: E402
from core import species_json as sj  # noqa: E402

needs_vanilla = pytest.mark.skipif(not H.pm.has_vanilla(),
                                   reason="needs the vanilla reference tree")
pytestmark = needs_vanilla


@pytest.fixture
def proj(tmp_path):
    root = H.make_project(tmp_path / "proj")
    return root, H.load_manager(root)


def _export(m, root, species=None):
    doc = sj.export_species(m, root, species, app_version="test",
                            project_name="proj")
    # through text, as a user's file would be
    return json.loads(sj.dumps(doc))


# ── lossless ────────────────────────────────────────────────────────────────

def test_export_changes_nothing(proj):
    root, m = proj
    before = H.data_snapshot(m)
    files = H.tree_hashes(root)
    sj.export_species(m, root)
    assert H.data_snapshot(m) == before
    assert H.tree_hashes(root) == files


def test_unchanged_round_trip_is_lossless_through_save(proj, tmp_path):
    """Export everything, import it all back, run File > Save's writers:
    not one byte of the project changes."""
    root, m = proj
    w, MW = H.save_window(root, m)
    files = H.tree_hashes(root)
    before = H.data_snapshot(m)
    path = str(tmp_path / "all.json")
    sj.write_export(sj.export_species(m, root), path)
    plan = sj.plan_import(m, root, sj.load_document(path))
    assert plan.ok, [p.text() for p in plan.errors]
    assert plan.changes == []
    assert sj.apply_import(m, root, plan) == []
    assert H.data_snapshot(m) == before
    res = H.run_save(w, MW)
    assert res["species_info"] == 0 and res["learnsets"] == 0, res
    assert w._write_failures == []
    assert H.tree_hashes(root) == files


def test_scopes_single_selection_all(proj):
    root, m = proj
    every = sj.species_constants(m)
    assert "SPECIES_NONE" not in every
    one = sj.export_species(m, root, ["SPECIES_BULBASAUR"])
    some = sj.export_species(m, root, ["SPECIES_BULBASAUR", "SPECIES_MEW"])
    whole = sj.export_species(m, root)
    assert one["scope"] == "single" and list(one["species"]) == [
        "SPECIES_BULBASAUR"]
    assert some["scope"] == "selection" and len(some["species"]) == 2
    assert whole["scope"] == "all" and list(whole["species"]) == every
    with pytest.raises(ValueError):
        sj.export_species(m, root, ["SPECIES_NOT_REAL"])


def test_export_has_every_group_and_reference(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    rec = doc["species"]["SPECIES_BULBASAUR"]
    for g in ("base_stats", "types", "abilities", "ev_yield", "catch_and_exp",
              "held_items", "breeding", "growth", "appearance", "safari",
              "evolutions", "level_up_moves", "tm_hm_moves", "tutor_moves",
              "egg_moves", "pokedex_entry", "pokedex_size", "dex_membership",
              "assets"):
        assert g in rec, g
    assert rec["identity"] == {
        "constant": "SPECIES_BULBASAUR", "name": "BULBASAUR",
        "species_id": 1,
        "national_dex_constant": "NATIONAL_DEX_BULBASAUR",
        "national_dex_number": 1}
    assert rec["dex_membership"] == {"regional_dex": False}
    assert rec["derived"] == {
        "base_stat_total": 318, "in_national_dex": True,
        "hoenn_dex_constant": "HOENN_DEX_BULBASAUR",
        "regional_dex_number": None}
    assert "unsupported" not in rec
    # vanilla has neither optional engine feature: both are listed, with why
    pu = sj.project_unsupported(sj._Data(m), sj.ProjectFacts(root))
    assert doc["unsupported"] == {k: pu[k] for k in ("innates", "egg_species")}
    assert {"level": 1, "move": "MOVE_TACKLE"} in rec["level_up_moves"]
    assert {"machine": "TM06", "move": "MOVE_TOXIC"} in rec["tm_hm_moves"]
    assert rec["pokedex_entry"]["categoryName"] == "SEED"
    assert "innates" not in rec          # vanilla has no innate system
    ref = doc["reference"]
    for k in ("types", "type_effectiveness", "evolution_methods", "abilities",
              "moves", "items", "tm_hm", "tutor_moves", "egg_groups",
              "growth_rates", "body_colors"):
        assert ref[k], k
    assert {"attacker": "TYPE_FIRE", "defender": "TYPE_GRASS",
            "multiplier": "TYPE_MUL_SUPER_EFFECTIVE", "factor": 2.0,
            "ignored_after_foresight": False} in ref["type_effectiveness"]
    assert any(r["ignored_after_foresight"] for r in ref["type_effectiveness"])
    lim = doc["engine_limits"]
    assert lim["evos_per_mon"] == 5 and lim["max_level"] == 100
    assert lim["category_name_max_bytes"] == 11
    assert lim["species_info_fields"]["evYield_HP"]["max"] == 3


def test_limits_come_from_the_open_project(proj):
    """Edit the copy's header: the export and the import both follow it."""
    root, m = proj
    path = os.path.join(root, "include", "constants", "pokemon.h")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "#define EVOS_PER_MON 5" in text
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("#define EVOS_PER_MON 5", "#define EVOS_PER_MON 2"))
    doc = _export(m, root, ["SPECIES_EEVEE"])
    assert doc["engine_limits"]["evos_per_mon"] == 2
    # Eevee already has 5 rows: unchanged is fine, any change is refused
    assert sj.plan_import(m, root, doc).ok
    doc["species"]["SPECIES_EEVEE"]["evolutions"].pop()
    plan = sj.plan_import(m, root, doc)
    assert not plan.ok
    assert "room for 2 (EVOS_PER_MON)" in plan.errors[0].message


# ── edits go through the editor's data and save path ────────────────────────

def test_edits_apply_to_editor_data_and_save_writes_only_them(proj):
    root, m = proj
    w, MW = H.save_window(root, m)
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    rec = doc["species"]["SPECIES_BULBASAUR"]
    rec["base_stats"]["baseHP"] = 50
    rec["types"] = ["TYPE_GRASS", "TYPE_GRASS"]
    rec["level_up_moves"].append({"level": 50, "move": "MOVE_PETAL_DANCE"})
    rec["evolutions"][0]["param"] = 18
    rec["pokedex_entry"]["categoryName"] = "BULB"
    rec["pokedex_size"]["weight"] = 70
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, root, plan) == ["SPECIES_BULBASAUR"]
    # in the editor's in-memory data, nowhere else yet
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 50
    assert m.get_evolutions("SPECIES_BULBASAUR")[0]["param"] == 18
    hdr = os.path.join(root, "src", "data", "pokemon", "species_info.h")
    with open(hdr, encoding="utf-8", newline="") as f:
        info_before = f.read()
    H.run_save(w, MW)
    # The Pokedex description writer also lists vanilla's 25 OLD_UNOWN dex
    # entries (no pokedex_entries.h entry) whenever Pokedex data is saved.
    # Pre-existing and unrelated to the import (docs/BUGS.md, 2026-12-28).
    assert [f for f in w._write_failures
            if not f.startswith("NATIONAL_DEX_OLD_UNOWN_")] == []
    with open(hdr, encoding="utf-8", newline="") as f:
        info_after = f.read()
    diff = [(a, b) for a, b in zip(info_before.splitlines(),
                                   info_after.splitlines()) if a != b]
    assert len(diff) == 2, diff                    # baseHP and types only
    assert any(".baseHP = 50" in b for _, b in diff)
    lvl = open(os.path.join(root, "src", "data", "pokemon",
                            "level_up_learnsets.h"), encoding="utf-8").read()
    assert "LEVEL_UP_MOVE(50, MOVE_PETAL_DANCE)" in lvl
    evo = open(os.path.join(root, "src", "data", "pokemon", "evolution.h"),
               encoding="utf-8").read()
    assert "{EVO_LEVEL, 18, SPECIES_IVYSAUR}" in evo
    ent = open(os.path.join(root, "src", "data", "pokemon",
                            "pokedex_entries.h"), encoding="utf-8").read()
    assert '_("BULB")' in ent
    # the re-export now matches the file exactly: nothing left to import
    again = sj.plan_import(m, root, _export(m, root, ["SPECIES_BULBASAUR"]))
    assert again.ok and again.changes == []


def test_selective_import_groups_and_species(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR", "SPECIES_CHARMANDER"])
    for sp in doc["species"].values():
        sp["base_stats"]["baseHP"] += 1
        sp["catch_and_exp"]["catchRate"] = 3
    plan = sj.plan_import(m, root, doc, species=["SPECIES_CHARMANDER"],
                          groups=["base_stats"])
    assert plan.ok and len(plan.changes) == 1
    sj.apply_import(m, root, plan)
    assert m.get_species_info("SPECIES_CHARMANDER", "baseHP") == 40
    assert m.get_species_info("SPECIES_CHARMANDER", "catchRate") == 45
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 45


def test_missing_means_unchanged_empty_means_clear(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    rec = doc["species"]["SPECIES_BULBASAUR"]
    egg_before = [e for e in m.get_species_moves("SPECIES_BULBASAUR")
                  if e["method"] == "EGG"]
    assert egg_before
    del rec["tm_hm_moves"]                 # missing group: unchanged
    del rec["base_stats"]["baseHP"]        # missing field: unchanged
    rec["base_stats"]["baseAttack"] = 60
    rec["egg_moves"] = []                  # explicitly empty: cleared
    rec["evolutions"] = []
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan)
    moves = m.get_species_moves("SPECIES_BULBASAUR")
    assert not [e for e in moves if e["method"] == "EGG"]
    assert [e for e in moves if e["method"] == "TM"]
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 45
    assert m.get_species_info("SPECIES_BULBASAUR", "baseAttack") == 60
    assert m.get_evolutions("SPECIES_BULBASAUR") == []


def test_evolution_shapes_are_carried_exactly(proj):
    """Branching, a cycle, two methods to one target and a cross-family
    transformation are imported exactly as written: never merged, sorted,
    deduplicated or 'repaired'."""
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"])
    a = doc["species"]["SPECIES_BULBASAUR"]
    b = doc["species"]["SPECIES_IVYSAUR"]
    a["evolutions"] = [
        {"method": "EVO_LEVEL", "param": 16, "targetSpecies": "SPECIES_IVYSAUR"},
        {"method": "EVO_ITEM", "param": "ITEM_LEAF_STONE",
         "targetSpecies": "SPECIES_IVYSAUR"},
        {"method": "EVO_TRADE", "param": 0, "targetSpecies": "SPECIES_ODDISH"},
        {"method": "EVO_LEVEL", "param": 16, "targetSpecies": "SPECIES_IVYSAUR"},
    ]
    b["evolutions"] = [  # back to Bulbasaur: a cycle (a devolution item)
        {"method": "EVO_ITEM", "param": "ITEM_MOON_STONE",
         "targetSpecies": "SPECIES_BULBASAUR"},
        {"method": "EVO_LEVEL", "param": 32, "targetSpecies": "SPECIES_VENUSAUR"},
    ]
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan)
    assert m.get_evolutions("SPECIES_BULBASAUR") == a["evolutions"]
    assert m.get_evolutions("SPECIES_IVYSAUR") == b["evolutions"]
    again = sj.plan_import(m, root, _export(
        m, root, ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]))
    assert again.ok and again.changes == []


# ── conflicts ───────────────────────────────────────────────────────────────

def test_conflict_when_project_changed_since_export(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    # the user edits Bulbasaur in the editor after exporting
    m.set_species_info("SPECIES_BULBASAUR", "baseHP", 99)
    # the file still holds the exported 45: importing it would undo the edit
    plan = sj.plan_import(m, root, doc)
    assert not plan.ok
    assert sj.conflict_problems(plan)
    assert plan.errors[0].group == "base_stats"
    # allowed explicitly: a warning, and the file wins
    plan = sj.plan_import(m, root, doc, allow_conflicts=True)
    assert plan.ok and plan.warnings
    sj.apply_import(m, root, plan)
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 45


def test_no_conflict_for_groups_the_file_leaves_as_they_are(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    m.set_species_info("SPECIES_BULBASAUR", "catchRate", 3)   # project edit
    doc["species"]["SPECIES_BULBASAUR"]["base_stats"]["baseHP"] = 50
    del doc["species"]["SPECIES_BULBASAUR"]["catch_and_exp"]
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan)
    assert m.get_species_info("SPECIES_BULBASAUR", "catchRate") == 3
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 50


def test_stale_plan_is_refused(proj):
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    doc["species"]["SPECIES_BULBASAUR"]["base_stats"]["baseHP"] = 50
    plan = sj.plan_import(m, root, doc)
    assert plan.ok
    m.set_species_info("SPECIES_BULBASAUR", "baseHP", 77)  # after preview
    before = H.data_snapshot(m)
    with pytest.raises(sj.StaleImportPlan):
        sj.apply_import(m, root, plan)
    assert H.data_snapshot(m) == before


# ── project-specific data is kept ───────────────────────────────────────────

def test_unknown_and_project_specific_data_survive(proj):
    root, m = proj
    si = m.get_pokemon_data()["SPECIES_BULBASAUR"]["species_info"]
    si["customFlag"] = "FLAG_X"                          # unknown field
    m.get_pokemon_data()["SPECIES_BULBASAUR"]["myRecordKey"] = {"a": 1}
    moves = m.get_species_moves("SPECIES_BULBASAUR")
    moves[0]["note"] = "starter move"                    # extra entry key
    m.get_evolutions("SPECIES_BULBASAUR")[0]["comment"] = "kept"
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    rec = doc["species"]["SPECIES_BULBASAUR"]
    assert rec["other_properties"] == {"customFlag": "FLAG_X"}
    assert rec["record_extras"] == {"myRecordKey": {"a": 1}}
    assert rec["level_up_moves"][0]["note"] == "starter move"
    before = H.data_snapshot(m)
    assert sj.plan_import(m, root, doc).changes == []
    # edit the same learnset section and another group
    rec["level_up_moves"].append({"level": 60, "move": "MOVE_PETAL_DANCE"})
    rec["base_stats"]["baseHP"] = 46
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan)
    assert si["customFlag"] == "FLAG_X"
    assert m.get_pokemon_data()["SPECIES_BULBASAUR"]["myRecordKey"] == {"a": 1}
    new_moves = m.get_species_moves("SPECIES_BULBASAUR")
    assert new_moves[0] == {"move": "MOVE_TACKLE", "method": "LEVEL",
                            "value": 1, "note": "starter move"}
    assert m.get_evolutions("SPECIES_BULBASAUR")[0]["comment"] == "kept"
    # every other species is byte-identical in the data
    after = H.data_snapshot(m)
    assert after["pokemon_abilities"] == before["pokemon_abilities"]


def test_untouched_learnset_sections_keep_their_order_and_place(proj):
    root, m = proj
    moves = m.get_species_moves("SPECIES_BULBASAUR")
    original = [dict(e) for e in moves]
    doc = _export(m, root, ["SPECIES_BULBASAUR"])
    doc["species"]["SPECIES_BULBASAUR"]["egg_moves"].pop()
    plan = sj.plan_import(m, root, doc)
    assert plan.ok
    sj.apply_import(m, root, plan)
    now = m.get_species_moves("SPECIES_BULBASAUR")
    non_egg = [e for e in original if e["method"] != "EGG"]
    assert [e for e in now if e["method"] != "EGG"] == non_egg
    assert len(now) == len(original) - 1


def test_evolution_family_sets_match_the_editor():
    import ui.mainwindow as mw
    MW = mw.MainWindow
    assert sj.EVO_ITEM_METHODS == MW._EVO_ITEM_METHODS
    assert sj.EVO_NO_PARAM_METHODS == MW._EVO_NO_PARAM_METHODS
    assert sj.EVO_LEVEL_METHODS == MW._EVO_LEVEL_METHODS
    assert sj.EVO_BEAUTY_METHODS == MW._EVO_BEAUTY_METHODS


# ── the dialogs ─────────────────────────────────────────────────────────────

def test_import_dialog_enables_apply_only_for_valid_changes(proj):
    from ui.dialogs.species_json_dialog import (
        SpeciesEntry, SpeciesExportDialog, SpeciesImportDialog)
    root, m = proj
    doc = _export(m, root, ["SPECIES_BULBASAUR", "SPECIES_MEW"])

    def plan_fn(species, groups, allow):
        return sj.plan_import(m, root, doc, species=species, groups=groups,
                              allow_conflicts=allow)
    entries = [SpeciesEntry("SPECIES_BULBASAUR", "BULBASAUR", 1),
               SpeciesEntry("SPECIES_MEW", "MEW", 151)]
    dlg = SpeciesImportDialog(None, doc, plan_fn, entries, path="x.json")
    assert dlg.picker.selected() == ["SPECIES_BULBASAUR", "SPECIES_MEW"]
    assert dlg.picker.count.text() == "2 of 2 selected"
    assert not dlg.apply_btn.isEnabled()            # nothing to change
    doc["species"]["SPECIES_MEW"]["base_stats"]["baseHP"] = 101
    dlg.refresh()
    assert dlg.apply_btn.isEnabled()
    doc["species"]["SPECIES_BULBASAUR"]["base_stats"]["baseHP"] = 300
    dlg.refresh()
    assert not dlg.apply_btn.isEnabled()            # one error blocks all
    dlg.close()
    exp = SpeciesExportDialog(None, entries, "SPECIES_MEW")
    exp._accept()
    assert exp.selection == ["SPECIES_MEW"]
    exp.close()


def test_export_dialog_offers_the_current_family(proj):
    from ui.dialogs.species_json_dialog import (SpeciesEntry,
                                                SpeciesExportDialog)
    entries = [SpeciesEntry("SPECIES_BULBASAUR", "BULBASAUR", 1),
               SpeciesEntry("SPECIES_IVYSAUR", "IVYSAUR", 2),
               SpeciesEntry("SPECIES_MEW", "MEW", 151)]
    fam = ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]
    dlg = SpeciesExportDialog(None, entries, "SPECIES_IVYSAUR", fam)
    assert dlg.r_current.isChecked()            # the default is unchanged
    assert "IVYSAUR" in dlg.r_family.text() and "2" in dlg.r_family.text()
    assert "#001  BULBASAUR" in dlg.r_family.toolTip()
    dlg.r_family.setChecked(True)
    assert dlg.ok_btn.isEnabled() and not dlg.picker.isVisible()
    dlg._accept()
    assert dlg.selection == fam
    dlg.close()
    alone = SpeciesExportDialog(None, entries, "SPECIES_MEW", ["SPECIES_MEW"])
    assert not alone.r_family.isEnabled()
    alone.close()


def test_export_family_members_forms_and_file_name(proj, tmp_path,
                                                   monkeypatch):
    from PyQt6.QtWidgets import QDialog, QFileDialog
    import ui.dialogs.species_json_dialog as dlgmod
    root, m = proj
    w, MW, info = _editor_stub(root, m, monkeypatch)
    want = ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_VENUSAUR"]
    for member in want:                         # same answer from any member
        assert w._species_json_family(member) == want
    assert w._species_json_family("SPECIES_MEW") == ["SPECIES_MEW"]
    assert w._species_json_family("SPECIES_NOT_THERE") == []
    # a form belongs to its base's family, and picking the form finds it
    data = m.get_pokemon_data()
    monkeypatch.setitem(data["SPECIES_IVYSAUR"], "forms",
                        {"SPECIES_IVYSAUR_X": {"name": "IVY X"}})
    assert w._species_json_family("SPECIES_IVYSAUR_X") == [
        "SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_IVYSAUR_X",
        "SPECIES_VENUSAUR"]
    monkeypatch.delitem(data["SPECIES_IVYSAUR"], "forms")

    class _Family(dlgmod.SpeciesExportDialog):
        def __init__(self, parent, *args):
            super().__init__(None, *args)       # the stub is not a widget

        def exec(self):
            self.r_family.setChecked(True)
            self._accept()
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(dlgmod, "SpeciesExportDialog", _Family)
    out, names = str(tmp_path / "fam.json"), []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(
        lambda *a, **k: names.append(os.path.basename(a[2])) or (out, "")))
    MW.export_species_json(w)
    assert names == ["bulbasaur_family.json"]
    doc = sj.load_document(out)
    assert list(doc["species"]) == want and doc["scope"] == "family"

    # ... and back in: the real import window, the editor data, File > Save
    sw, _ = H.save_window(root, m)
    species = doc["species"]
    for i, sp in enumerate(want):
        species[sp]["base_stats"]["baseHP"] = 61 + i
    species["SPECIES_IVYSAUR"]["level_up_moves"].append(
        {"level": 60, "move": "MOVE_PETAL_DANCE"})
    species["SPECIES_IVYSAUR"]["evolutions"][0]["param"] = 33
    sj.write_export(doc, out)
    seen = []

    class _Import(dlgmod.SpeciesImportDialog):
        def __init__(self, parent, *args, **kw):
            super().__init__(None, *args, **kw)

        def exec(self):
            seen.append((self.head.text(), self.picker.selected()))
            assert self.apply_btn.isEnabled(), self.status.text()
            self._accept()
            return self.result()
    monkeypatch.setattr(dlgmod, "SpeciesImportDialog", _Import)
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (out, "")))
    others = json.dumps(m.get_pokemon_data()["SPECIES_CHARMANDER"])
    MW.import_species_json(w)
    assert "evolution family of BULBASAUR, 3 species" in seen[0][0]
    assert seen[0][1] == want
    assert w.dirty_rows[-3:] == want            # every member marked unsaved
    H.run_save(sw, MW)
    fresh = H.load_manager(root)                # read back from the C files
    assert [fresh.get_species_info(sp, "baseHP") for sp in want] == [
        61, 62, 63]
    assert fresh.get_evolutions("SPECIES_IVYSAUR")[0]["param"] == 33
    again = sj.plan_import(fresh, root, doc, allow_conflicts=True)
    assert again.ok and again.changes == [], [p.text() for p in again.errors]
    assert json.dumps(m.get_pokemon_data()["SPECIES_CHARMANDER"]) == others


def test_export_dialog_shows_the_list_only_when_choosing(proj):
    from ui.dialogs.species_json_dialog import (SpeciesEntry,
                                                SpeciesExportDialog)
    entries = [SpeciesEntry("SPECIES_BULBASAUR", "BULBASAUR", 1),
               SpeciesEntry("SPECIES_IVYSAUR", "IVYSAUR", 2),
               SpeciesEntry("SPECIES_IVYSAUR_X", "IVY X", None,
                            "SPECIES_IVYSAUR")]
    exp = SpeciesExportDialog(None, entries, "SPECIES_BULBASAUR")
    exp.show()
    assert exp.r_current.text() == "Only BULBASAUR"
    assert exp.r_all.text() == "All 3 species and forms"
    assert not exp.picker.isVisible()
    exp.r_some.setChecked(True)
    assert exp.picker.isVisible()
    tree = exp.picker.tree
    top = tree.topLevelItem(1)
    # editor conventions: Dex number and name shown, constant in the tooltip,
    # forms nested under their base species
    assert top.text(0) == "#002  IVYSAUR"
    assert top.toolTip(0) == "SPECIES_IVYSAUR"
    assert top.child(0).text(0) == "IVY X"
    assert "Form of SPECIES_IVYSAUR" in top.child(0).toolTip(0)
    assert exp.picker.count.text() == "1 of 3 selected"
    exp.picker.search.setText("ivy x")          # a form match shows its base
    assert tree.topLevelItem(0).isHidden() and not top.isHidden()
    exp.picker._set_shown(True)
    assert exp.picker.selected() == ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR_X"]
    assert exp.picker.count.text() == "2 of 3 selected"
    exp.picker.search.setText("#002")
    exp.picker._set_shown(False)                # clears shown rows only
    assert exp.picker.selected() == ["SPECIES_BULBASAUR"]
    exp.picker.set_checked(["SPECIES_BULBASAUR"], False)
    assert not exp.ok_btn.isEnabled()           # nothing chosen
    exp.r_all.setChecked(True)
    assert not exp.picker.isVisible() and exp.ok_btn.isEnabled()
    exp._accept()
    assert exp.selection is None
    exp.close()


def test_editor_has_export_and_import_buttons(monkeypatch):
    import types
    from PyQt6.QtWidgets import QVBoxLayout, QWidget
    import ui.mainwindow as mw
    host = QWidget()
    w = types.SimpleNamespace(ui=types.SimpleNamespace(
        species_list_vbox=QVBoxLayout(host)))
    calls = []
    w.export_species_json = lambda: calls.append("export")
    w.import_species_json = lambda: calls.append("import")
    mw.MainWindow._build_species_json_buttons(w)
    w.species_json_export_btn.click()
    w.species_json_import_btn.click()
    assert calls == ["export", "import"]
    assert w.species_json_export_btn.toolTip()


# ── the Pokemon editor's own methods (dialogs and file pickers stubbed) ─────

class _Sig:
    def __init__(self):
        self.calls = []

    def emit(self, *a):
        self.calls.append(a)


def _editor_stub(root, m, monkeypatch):
    """The Pokemon editor window as the export/import methods see it."""
    import types
    import ui.mainwindow as mw
    MW = mw.MainWindow
    w = types.SimpleNamespace()
    w.source_data = m
    w.project_info = {"dir": root, "name": "proj"}
    w.previous_selected_species = "SPECIES_BULBASAUR"
    w.previous_selected_form = None
    w.sectionDirtyChanged = _Sig()
    w.modified = []
    w.setWindowModified = w.modified.append
    w.dirty_rows = []
    w._mark_list_item_dirty = lambda tree, d, **k: w.dirty_rows.append(
        k.get("match_value"))
    from PyQt6.QtWidgets import QTreeWidget, QTreeWidgetItem
    tree = QTreeWidget()
    for const, name in (("SPECIES_BULBASAUR", "BULBASAUR"),
                        ("SPECIES_IVYSAUR", "IVYSAUR")):
        tree.addTopLevelItem(QTreeWidgetItem([name, const]))
    w.ui = types.SimpleNamespace(tree_pokemon=tree)
    w.flushed = []
    w.save_species_data = lambda sp, form=None: w.flushed.append(sp) or False
    w._flush_pokedex_panel = lambda: None
    w.reloaded = []
    w.update_data = lambda sp, form=None: w.reloaded.append(sp)
    w._refresh_pokedex_display = lambda sp: None
    w._populate_regional_dex_list = lambda: None
    for name in ("_species_json_entries", "_species_json_family", "_flush_species_page_for_json",
                 "_after_species_json_import"):
        setattr(w, name, getattr(MW, name).__get__(w))
    info = []
    monkeypatch.setattr(mw.QMessageBox, "information",
                        lambda *a, **k: info.append(a))
    monkeypatch.setattr(mw.QMessageBox, "critical",
                        lambda *a, **k: pytest.fail(f"error dialog: {a}"))
    monkeypatch.setattr(mw.QMessageBox, "warning",
                        lambda *a, **k: pytest.fail(f"warning dialog: {a}"))
    return w, MW, info


def test_editor_export_and_import_methods(proj, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QFileDialog
    import ui.dialogs.species_json_dialog as dlgmod
    root, m = proj
    w, MW, info = _editor_stub(root, m, monkeypatch)
    out = str(tmp_path / "bulbasaur.json")

    class _Export:
        def __init__(self, parent, entries, current, family):
            assert current == "SPECIES_BULBASAUR"
            assert family == ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR",
                              "SPECIES_VENUSAUR"]
            # the editor's list order first, then everything it lacks
            assert [e.const for e in entries[:2]] == [
                "SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]
            assert entries[0].label == "#001  BULBASAUR"
            assert len(entries) == len(sj.species_constants(m))
            self.selection = [current]

        def exec(self):
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(dlgmod, "SpeciesExportDialog", _Export)
    starts = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: starts.append(a[2])
                                     or (out, "")))
    MW.export_species_json(w)
    # A first export starts in the project's own folder, never in the
    # application folder or the folder above the project.
    assert starts == [os.path.join(os.path.abspath(root), "bulbasaur.json")]
    assert w.flushed == ["SPECIES_BULBASAUR"]     # page flushed first
    doc = sj.load_document(out)
    assert list(doc["species"]) == ["SPECIES_BULBASAUR"]
    doc["species"]["SPECIES_BULBASAUR"]["base_stats"]["baseHP"] = 52
    with open(out, "w", encoding="utf-8") as f:
        f.write(sj.dumps(doc))

    class _Import:
        def __init__(self, parent, doc, plan_fn, entries=None, path=""):
            self.plan = plan_fn(None, None, False)

        def exec(self):
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(dlgmod, "SpeciesImportDialog", _Import)
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: starts.append(a[2])
                                     or (out, "")))
    MW.import_species_json(w)
    # The import remembers the folder the export went to, for this project.
    assert starts[-1] == str(tmp_path)
    assert m.get_species_info("SPECIES_BULBASAUR", "baseHP") == 52
    assert True in w.modified
    assert ("species", True) in w.sectionDirtyChanged.calls
    assert w.dirty_rows[-1] == "SPECIES_BULBASAUR"
    assert w.reloaded == ["SPECIES_BULBASAUR"]    # page shows the import


# ── data added in schema version 2 ──────────────────────────────────────────

def test_regional_dex_membership_round_trips_through_save(proj):
    """Ticking a species into the Regional Pokedex in the file moves it the
    way the species page's tick does, and Save writes only that move."""
    root, m = proj
    w, MW = H.save_window(root, m)
    doc = _export(m, root, ["SPECIES_BULBASAUR", "SPECIES_TREECKO"])
    assert doc["species"]["SPECIES_TREECKO"]["dex_membership"] == {
        "regional_dex": True}
    count = m.data["pokedex"].data["regional_count"]
    doc["species"]["SPECIES_BULBASAUR"]["dex_membership"]["regional_dex"] = \
        True
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert [(c.group, c.before, c.after) for c in plan.changes] == [
        ("dex_membership", False, True)]
    hdr = os.path.join(root, "include", "constants", "pokedex.h")
    with open(hdr, encoding="utf-8", newline="") as f:
        before = f.read()
    sj.apply_import(m, root, plan)
    pdd = m.data["pokedex"].data
    assert pdd["regional_count"] == count + 1
    assert pdd["hoenn_order"][count]["hoenn_constant"] == "HOENN_DEX_BULBASAUR"
    assert len(pdd["regional_dex"]) == count + 1
    m.data["pokedex"].parse_to_c_code()
    with open(hdr, encoding="utf-8", newline="") as f:
        after = f.read()
    # Bulbasaur's line moved inside the Hoenn order (and the boundary
    # define now names it); nothing else rewritten
    assert before != after
    assert len(before.splitlines()) == len(after.splitlines())
    end = "// End of Hoenn Dex"
    assert before.index("HOENN_DEX_BULBASAUR,") > before.index(end)
    assert after.index("HOENN_DEX_BULBASAUR,") < after.index(end)
    old_lines = set(before.splitlines())
    new_lines = [ln for ln in after.splitlines() if ln not in old_lines]
    assert new_lines == ["#define HOENN_DEX_COUNT HOENN_DEX_BULBASAUR"]
    again = _export(m, root, ["SPECIES_BULBASAUR"])
    assert again["species"]["SPECIES_BULBASAUR"]["derived"][
        "regional_dex_number"] == count + 1
    assert sj.plan_import(m, root, again).changes == []


def test_empty_evolutions_differ_from_unsupported(proj):
    root, m = proj
    facts = sj.ProjectFacts(root)
    # no row in the evolution table, but the table has room: an empty list
    m.data["pokemon_evolutions"].data.pop("SPECIES_VENUSAUR", None)
    doc = json.loads(sj.dumps(sj.export_species(
        m, root, ["SPECIES_VENUSAUR"], facts=facts)))
    assert doc["species"]["SPECIES_VENUSAUR"]["evolutions"] == []
    assert "unsupported" not in doc["species"]["SPECIES_VENUSAUR"]
    # a table too small for the species: not exported, and the reason given
    facts.evo_table_rows = 3
    doc = json.loads(sj.dumps(sj.export_species(
        m, root, ["SPECIES_VENUSAUR"], facts=facts)))
    rec = doc["species"]["SPECIES_VENUSAUR"]
    assert "evolutions" not in rec
    assert "past the end of the game's evolution table" in \
        rec["unsupported"]["evolutions"]
    rec["evolutions"] = []
    plan = sj.plan_import(m, root, doc, facts=facts)
    assert not plan.ok
    assert "past the end" in plan.errors[0].message


def test_innates_are_the_real_ones_without_padding(proj):
    root, m = proj
    facts = sj.ProjectFacts(root)
    facts.supports_innates, facts.innate_slots = True, 3
    data = m.get_pokemon_data()
    for sp, rec in data.items():
        if isinstance(rec, dict) and "species_info" in rec:
            rec["species_info"]["innates"] = ["ABILITY_NONE"] * 3
    data["SPECIES_BULBASAUR"]["species_info"]["innates"] = [
        "ABILITY_NONE", "ABILITY_LEVITATE", "ABILITY_NONE"]
    sps = ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]
    doc = json.loads(sj.dumps(sj.export_species(m, root, sps, facts=facts)))
    assert "innates" not in doc.get("unsupported", {})
    assert doc["species"]["SPECIES_BULBASAUR"]["innates"] == [
        "ABILITY_LEVITATE"]
    assert doc["species"]["SPECIES_IVYSAUR"]["innates"] == []   # none, not 3
    before = H.data_snapshot(m)
    assert sj.plan_import(m, root, doc, facts=facts).changes == []
    # a version 1 file listed the padding: still no change
    v1 = json.loads(json.dumps(doc))
    v1["schema_version"] = 1
    v1["species"]["SPECIES_IVYSAUR"]["innates"] = ["ABILITY_NONE"] * 3
    assert sj.plan_import(m, root, v1, facts=facts).changes == []
    assert H.data_snapshot(m) == before
    doc["species"]["SPECIES_BULBASAUR"]["innates"] = []
    doc["species"]["SPECIES_IVYSAUR"]["innates"] = ["ABILITY_LEVITATE",
                                                    "ABILITY_STENCH"]
    plan = sj.plan_import(m, root, doc, facts=facts)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan, facts=facts)
    assert data["SPECIES_BULBASAUR"]["species_info"]["innates"] == [
        "ABILITY_NONE"] * 3
    assert data["SPECIES_IVYSAUR"]["species_info"]["innates"] == [
        "ABILITY_LEVITATE", "ABILITY_STENCH", "ABILITY_NONE"]
    doc["species"]["SPECIES_IVYSAUR"]["innates"] = ["ABILITY_STENCH"] * 4
    plan = sj.plan_import(m, root, doc, facts=facts)
    assert not plan.ok and "3 innate slots" in plan.errors[0].message


def test_forms_and_form_tables_are_described(proj):
    """A base species lists its forms and the game's form tables; a form
    names its base, and the data it cannot have says why."""
    root, m = proj
    pk = os.path.join(root, "src", "data", "pokemon")
    with open(os.path.join(pk, "form_species_tables.h"), "w",
              encoding="utf-8") as f:
        f.write("static const u16 sBulbasaurFormSpeciesIdTable[] = {\n"
                "    SPECIES_BULBASAUR,\n    SPECIES_BULBASAUR_BLOOM,\n"
                "    FORM_SPECIES_END,\n};\n")
    with open(os.path.join(pk, "form_change_tables.h"), "w",
              encoding="utf-8") as f:
        f.write("static const struct FormChange sBulbasaurFormChangeTable[] ="
                " {\n    {FORM_CHANGE_ITEM_HOLD, SPECIES_BULBASAUR_BLOOM, "
                "ITEM_MIRACLE_SEED},\n    {FORM_CHANGE_END},\n};\n")
    base = m.get_pokemon_data()["SPECIES_BULBASAUR"]
    base["species_info"]["formSpeciesIdTable"] = \
        "sBulbasaurFormSpeciesIdTable"
    base["species_info"]["formChangeTable"] = "sBulbasaurFormChangeTable"
    import copy
    form_info = copy.deepcopy(base["species_info"])
    form_info["speciesName"] = "BLOOM"
    base.setdefault("forms", {})["SPECIES_BULBASAUR_BLOOM"] = {
        "species_info": form_info, "name": "BLOOM"}
    doc = _export(m, root, ["SPECIES_BULBASAUR", "SPECIES_BULBASAUR_BLOOM"])
    b = doc["species"]["SPECIES_BULBASAUR"]
    f_ = doc["species"]["SPECIES_BULBASAUR_BLOOM"]
    assert b["form_data"] == {
        "forms": ["SPECIES_BULBASAUR_BLOOM"],
        "form_species_table": {
            "name": "sBulbasaurFormSpeciesIdTable",
            "members": ["SPECIES_BULBASAUR", "SPECIES_BULBASAUR_BLOOM"]},
        "form_change_table": {
            "name": "sBulbasaurFormChangeTable",
            "entries": [{"method": "FORM_CHANGE_ITEM_HOLD",
                         "target": "SPECIES_BULBASAUR_BLOOM",
                         "param": "ITEM_MIRACLE_SEED"}]}}
    assert f_["identity"]["form_of"] == "SPECIES_BULBASAUR"
    assert f_["form_data"]["form_species_table"] == \
        b["form_data"]["form_species_table"]
    for g in ("pokedex_entry", "pokedex_size", "dex_membership"):
        assert g not in f_ and "base species' Pokedex entry" in \
            f_["unsupported"][g]
    plan = sj.plan_import(m, root, doc)
    assert plan.ok and plan.changes == [], [p.text() for p in plan.errors]
    f_["pokedex_entry"] = {"categoryName": "SEED"}
    plan = sj.plan_import(m, root, doc)
    assert not plan.ok and "base species' Pokedex entry" in \
        plan.errors[0].message
