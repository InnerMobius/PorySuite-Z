"""Innate abilities: a project with more than three innate slots keeps every
slot when PorySuite re-reads its species (preserve-unknown-data audit,
2026-12-04). The extractor used to cut each row to three slots, so the next
species save wrote the fourth slot away."""
from __future__ import annotations

from core.pokemon_data_extractor import _pad_innates, _parse_innate_abilities


def test_a_fourth_innate_slot_survives_the_re_read(tmp_path):
    hdr = tmp_path / "src" / "data" / "innate_abilities.h"
    hdr.parent.mkdir(parents=True)
    hdr.write_text(
        "const u16 gSpeciesInnates[NUM_SPECIES][NUM_INNATE_SLOTS] = {\n"
        "    [SPECIES_BULBASAUR] = { ABILITY_A, ABILITY_B, ABILITY_C, ABILITY_D },\n"
        "};\n", encoding="utf-8")
    rows = _parse_innate_abilities(str(tmp_path))
    assert rows["SPECIES_BULBASAUR"] == ["ABILITY_A", "ABILITY_B",
                                         "ABILITY_C", "ABILITY_D"]
    assert _pad_innates(rows["SPECIES_BULBASAUR"]) == rows["SPECIES_BULBASAUR"]


def test_short_rows_are_still_padded_to_three():
    assert _pad_innates(["ABILITY_A"]) == ["ABILITY_A", "ABILITY_NONE",
                                           "ABILITY_NONE"]


# ── species added after NUM_SPECIES ──────────────────────────────────────────

_SPECIES_H = ("#define SPECIES_BULBASAUR 1\n#define SPECIES_EGG 2\n"
              "#define NUM_SPECIES SPECIES_EGG\n"
              "#define SPECIES_ADDED (NUM_SPECIES + 1)\n"
              "#define SPECIES_BULBASAUR_ALT (NUM_SPECIES + 2)\n")
_FORMS_H = ("static const u16 sBulbasaurFormSpeciesIdTable[] = {\n"
            "    SPECIES_BULBASAUR,\n    SPECIES_BULBASAUR_ALT,\n"
            "    FORM_SPECIES_END,\n};\n")


def _project(root, limit, total=True):
    from core import innate_patch
    files = {
        "include/pokemon.h": "#define NUM_INNATE_SLOTS 3\n",
        "include/constants/species.h": _SPECIES_H + (
            "#define NUM_TOTAL_SPECIES (NUM_SPECIES + 3)\n" if total else ""),
        "src/data/pokemon/form_species_tables.h": _FORMS_H,
        "src/battle_util.c": innate_patch._ACCESSOR_HOOKED.replace(
            "NELEMS(gSpeciesInnates)", limit),
    }
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(root)


def _save(root, innates):
    import types
    import ui.mainwindow as mw
    species = {c: {"species_info": {"innates": v}} for c, v in innates.items()}
    w = types.SimpleNamespace(
        project_info={"dir": root}, _write_failures=[],
        _plugin_data_unchanged=lambda key: False,
        source_data=types.SimpleNamespace(
            data={"species_data": types.SimpleNamespace(data=species)}))
    n = mw.MainWindow._write_innate_abilities_header(w)
    with open(root + "/src/data/innate_abilities.h", encoding="utf-8") as f:
        return n, f.read(), w._write_failures


_ALL = {"SPECIES_BULBASAUR": ["ABILITY_A"], "SPECIES_ADDED": ["ABILITY_B"],
        "SPECIES_BULBASAUR_ALT": ["ABILITY_A"]}


def test_an_added_species_keeps_its_innates(tmp_path):
    root = _project(tmp_path, "NELEMS(gSpeciesInnates)")
    n, text, failures = _save(root, {k: v for k, v in _ALL.items()
                                     if k != "SPECIES_BULBASAUR_ALT"})
    assert (n, failures) == (2, [])
    assert "gSpeciesInnates[NUM_TOTAL_SPECIES][NUM_INNATE_SLOTS]" in text
    assert "[SPECIES_ADDED] = { ABILITY_B }" in text


def test_a_table_that_stops_early_reports_what_it_could_not_save(tmp_path):
    for i, (limit, total) in enumerate((("NUM_SPECIES", True),
                                        ("NELEMS(gSpeciesInnates)", False))):
        root = _project(tmp_path / str(i), limit, total)
        n, text, failures = _save(root, _ALL)
        assert n == 1 and "gSpeciesInnates[NUM_SPECIES]" in text
        assert "SPECIES_ADDED]" not in text     # it would not compile
        assert len(failures) == 1 and "SPECIES_ADDED" in failures[0]


def test_only_alternate_forms_go_without_a_row(tmp_path):
    from core import innate_patch
    root = _project(tmp_path, "NUM_TOTAL_SPECIES")
    assert innate_patch.species_without_innate_row(root) == {
        "SPECIES_BULBASAUR_ALT"}


def test_an_accessor_that_stopped_early_is_extended_once(tmp_path):
    from core import innate_patch
    root = _project(tmp_path, "NUM_SPECIES")
    assert innate_patch._wire_accessor(root) is True
    assert innate_patch.table_dimension(root) == "NUM_TOTAL_SPECIES"
    assert innate_patch._wire_accessor(root) is False
