"""The Pokedex's wild-encounter reader sees time-of-day tables.

The Wild Encounters tab can split a category into one table per phase
(`{"time_of_day": [{"phase": "morning", "mons": [...]}, ...]}`), leaving the
category's own `mons` as a placeholder. The reader used to read only that
placeholder, so every time-of-day encounter vanished from the Pokedex.
"""
from __future__ import annotations

import json
import os

from core.encounter_data import load_encounter_database


def _mon(species, lo=3, hi=6):
    return {"min_level": lo, "max_level": hi, "species": species}


def _project(tmp_path, encounters):
    data = {"wild_encounter_groups": [{
        "label": "gWildMonHeaders", "for_maps": True,
        "fields": [{"type": "land_mons"}, {"type": "water_mons"},
                   {"type": "fishing_mons",
                    "groups": {"old_rod": [0, 1], "good_rod": [2, 3]}}],
        "encounters": encounters}]}
    os.makedirs(tmp_path / "src" / "data")
    (tmp_path / "src" / "data" / "wild_encounters.json").write_text(
        json.dumps(data), encoding="utf-8")
    return str(tmp_path)


def _split(phases):
    return {"encounter_rate": 0,
            "mons": [_mon("SPECIES_NONE", 0, 0)] * 12,
            "time_of_day": [{"phase": p, "encounter_rate": 7, "mons": mons}
                            for p, mons in phases]}


def test_time_of_day_grass_is_read(tmp_path):
    root = _project(tmp_path, [{
        "map": "MAP_ROUTE1", "base_label": "gRoute1",
        "land_mons": _split([
            ("morning", [_mon("SPECIES_PIDGEY", 2, 3), _mon("SPECIES_RATTATA")]),
            ("day", [_mon("SPECIES_PIDGEY", 4, 5)]),
            ("night", [_mon("SPECIES_RATTATA")])]),
        "water_mons": {"encounter_rate": 2,
                       "mons": [_mon("SPECIES_PIDGEY", 5, 5)]},
    }])
    db = load_encounter_database(root)
    pidgey = {r.method: r for r in db.get("SPECIES_PIDGEY")}
    assert set(pidgey) == {"Grass", "Surfing"}
    assert (pidgey["Grass"].min_level, pidgey["Grass"].max_level) == (2, 5)
    assert pidgey["Grass"].time_note() == "Morning, Day"
    assert pidgey["Surfing"].time_note() == ""
    # Not at Day: the note says when it does appear.
    rattata = db.get("SPECIES_RATTATA")
    assert [r.method for r in rattata] == ["Grass"]
    assert rattata[0].time_note() == "Morning, Night"
    # The placeholder SPECIES_NONE rows are not encounters.
    assert db.get("SPECIES_NONE") == []


def test_a_species_in_every_phase_has_no_time_note(tmp_path):
    root = _project(tmp_path, [{
        "map": "MAP_ROUTE1", "base_label": "gRoute1",
        "land_mons": _split([(p, [_mon("SPECIES_PIDGEY")])
                             for p in ("morning", "day", "night")])}])
    (rec,) = load_encounter_database(root).get("SPECIES_PIDGEY")
    assert rec.time_note() == ""


def test_time_of_day_fishing_keeps_its_rods(tmp_path):
    rods = [_mon("SPECIES_MAGIKARP", 5, 5), _mon("SPECIES_MAGIKARP", 5, 5),
            _mon("SPECIES_POLIWAG", 10, 10), _mon("SPECIES_POLIWAG", 10, 10)]
    root = _project(tmp_path, [{
        "map": "MAP_ROUTE1", "base_label": "gRoute1",
        "fishing_mons": _split([("night", rods)])}])
    db = load_encounter_database(root)
    (karp,) = db.get("SPECIES_MAGIKARP")
    assert karp.method == "Old Rod" and karp.time_note() == ""
    (wag,) = db.get("SPECIES_POLIWAG")
    assert wag.method == "Good Rod"


def test_plain_tables_read_as_before(tmp_path):
    root = _project(tmp_path, [{
        "map": "MAP_ROUTE1", "base_label": "gRoute1",
        "land_mons": {"encounter_rate": 20,
                      "mons": [_mon("SPECIES_PIDGEY"), _mon("SPECIES_PIDGEY")]}}])
    (rec,) = load_encounter_database(root).get("SPECIES_PIDGEY")
    assert (rec.method, rec.slot_count, rec.time_note()) == ("Grass", 2, "")
