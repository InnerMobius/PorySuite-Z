"""Form creation / deletion edits only the rows it owns.

The row removers in core/append_species.py used a lazy regex that ran to the
next ``,\\n`` followed by ``[`` or ``}``:

* in a POSITIONAL table (vanilla ``sSpeciesToNationalPokedexNum`` holds
  ``SPECIES_TO_NATIONAL(X),`` rows) removing a form's ``[SPECIES_X - 1]`` row
  swallowed every row after it, leaving the table ``{};``;
* a comment after a row made the match run on and delete the NEXT row.

The form-change table writer kept three fields per row, so a fourth struct
field was lost on any rules save, and rebuilt the table even when nothing
changed. The form-species table writer regenerated the table, dropping
comments and ``#if`` lines.

Works on copies of the read-only vanilla reference / synthetic text only.
"""
import os
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import append_species as A  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"


def test_positional_table_survives_form_row_round_trip():
    with open(os.path.join(REF, "src", "pokemon.c"), encoding="utf-8") as fh:
        original = fh.read()
    added = A._upsert_first_entry(
        original, "sSpeciesToNationalPokedexNum",
        "[SPECIES_CUSTOM_FORM - 1] = NATIONAL_DEX_BULBASAUR,")
    assert added != original
    removed = A._remove_indexed_entry(added, "SPECIES_CUSTOM_FORM - 1", 1)
    assert removed == original


def test_comment_after_row_does_not_take_the_next_row():
    text = ("const u16 gTable[] = {\n"
            "    [SPECIES_CUSTOM_A] = 1, // CUSTOM note\n"
            "    [SPECIES_CUSTOM_B] = TUTOR(MOVE_POUND)\n"
            "                       | TUTOR(MOVE_CUT),\n"
            "    [SPECIES_CUSTOM_C] = 3,\n"
            "};\n")
    out = A._remove_indexed_entry(text, "SPECIES_CUSTOM_A", 1)
    assert out == text.replace("    [SPECIES_CUSTOM_A] = 1, // CUSTOM note\n", "")
    out = A._remove_indexed_entry(text, "SPECIES_CUSTOM_B", 1)
    assert "[SPECIES_CUSTOM_A] = 1, // CUSTOM note" in out
    assert "[SPECIES_CUSTOM_C] = 3," in out
    assert "TUTOR" not in out
    # upsert replaces the multi-line row instead of duplicating its key
    up = A._upsert_first_entry(text, "gTable", "[SPECIES_CUSTOM_B] = 0,")
    assert up.count("[SPECIES_CUSTOM_B]") == 1 and "TUTOR" not in up
    assert "[SPECIES_CUSTOM_C] = 3," in up


def test_remove_block_handles_nested_initializers():
    text = ("const struct S gInfo[] = {\n"
            "    [SPECIES_CUSTOM_A] =\n"
            "    {\n"
            "        .types = {TYPE_FIRE, TYPE_FIRE},\n"
            "        .nested = {\n"
            "            .x = 1,\n"
            "        },\n"
            "    },\n"
            "    [SPECIES_CUSTOM_B] =\n"
            "    {\n"
            "        .x = 2,\n"
            "    },\n"
            "};\n")
    out = A._remove_block(text, "SPECIES_CUSTOM_A")
    assert out == ("const struct S gInfo[] = {\n"
                   "    [SPECIES_CUSTOM_B] =\n"
                   "    {\n"
                   "        .x = 2,\n"
                   "    },\n"
                   "};\n")


@pytest.fixture
def fc_project(tmp_path):
    root = tmp_path / "proj"
    for rel in ("src/pokemon.c", "src/data/pokemon/species_info.h"):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    return str(root)


def _fct(root):
    return os.path.join(root, "src", "data", "pokemon", "form_change_tables.h")


def test_form_change_fourth_field_survives_rules_save(fc_project):
    table = A._fc_table_name("SPECIES_BULBASAUR")
    with open(_fct(fc_project), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(
            "// Per-species in-game form-change tables (PorySuite-Z Layer B).\n"
            '#include "constants/form_change_types.h"\n\n'
            f"static const struct FormChange {table}[] = {{\n"
            "    {FORM_CHANGE_ITEM_HOLD, SPECIES_IVYSAUR, (ITEM_POTION | 0x100), CUSTOM_FOURTH},\n"
            "    {FORM_CHANGE_END},\n"
            "};\n")
    rules = A.read_form_changes(fc_project, "SPECIES_BULBASAUR")
    assert rules == [{"method": "FORM_CHANGE_ITEM_HOLD", "target": "SPECIES_IVYSAUR",
                      "param": "(ITEM_POTION | 0x100)", "extra": ["CUSTOM_FOURTH"]}]
    with open(_fct(fc_project), encoding="utf-8") as fh:
        before = fh.read()
    # A no-change save (the UI hands back the rows without "extra") writes nothing.
    plain = [{k: v for k, v in r.items() if k != "extra"} for r in rules]
    A.wire_form_change_table(fc_project, "SPECIES_BULBASAUR", plain)
    with open(_fct(fc_project), encoding="utf-8") as fh:
        assert fh.read() == before
    # Adding a rule keeps the existing row's fourth field.
    plain.append({"method": "FORM_CHANGE_ITEM_USE", "target": "SPECIES_VENUSAUR",
                  "param": "ITEM_FIRE_STONE"})
    A.wire_form_change_table(fc_project, "SPECIES_BULBASAUR", plain)
    with open(_fct(fc_project), encoding="utf-8") as fh:
        after = fh.read()
    assert "(ITEM_POTION | 0x100), CUSTOM_FOURTH}" in after
    assert "{FORM_CHANGE_ITEM_USE, SPECIES_VENUSAUR, ITEM_FIRE_STONE}" in after


def test_form_change_table_with_comments_is_refused_not_stripped(fc_project):
    table = A._fc_table_name("SPECIES_BULBASAUR")
    content = (
        f"static const struct FormChange {table}[] = {{\n"
        "    // CUSTOM comment\n"
        "    {FORM_CHANGE_ITEM_HOLD, SPECIES_IVYSAUR, ITEM_POTION},\n"
        "    {FORM_CHANGE_END},\n"
        "};\n")
    with open(_fct(fc_project), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    with pytest.raises(RuntimeError, match="NOT saved"):
        A.wire_form_change_table(fc_project, "SPECIES_BULBASAUR", [
            {"method": "FORM_CHANGE_ITEM_HOLD", "target": "SPECIES_VENUSAUR",
             "param": "ITEM_POTION"}])
    with open(_fct(fc_project), encoding="utf-8") as fh:
        assert fh.read() == content


def test_form_species_table_keeps_its_comments(tmp_path):
    text = ("// header\n\n"
            "static const u16 sCustomFormSpeciesIdTable[] = {\n"
            "    SPECIES_BULBASAUR,\n"
            "    // CUSTOM comment\n"
            "#if CUSTOM_FLAG\n"
            "    SPECIES_IVYSAUR,\n"
            "#endif\n"
            "    FORM_SPECIES_END,\n"
            "};\n")
    same = A._patch_form_species_table(
        text, "sCustomFormSpeciesIdTable", ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"], "")
    assert same == text
    grown = A._patch_form_species_table(
        text, "sCustomFormSpeciesIdTable",
        ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_VENUSAUR"], "")
    assert "// CUSTOM comment\n#if CUSTOM_FLAG\n    SPECIES_IVYSAUR,\n    SPECIES_VENUSAUR,\n#endif" in grown
