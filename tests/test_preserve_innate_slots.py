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
