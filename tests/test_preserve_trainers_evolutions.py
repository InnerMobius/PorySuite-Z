"""Saving trainers / evolutions must keep everything PorySuite does not model.

trainers.h and evolution.h used to be regenerated whole from the JSON model on
every save that touched them. That threw away comments, ``#if`` blocks, extra
struct fields, and any entry the parser had skipped; a non-trainer value in
trainers.json (or an evolution row without a ``method``) raised part-way through
and left the file CUT SHORT. The writers now patch only the entries whose data
changed since load, and a failed write leaves the file untouched.

Every test works on copies of the read-only vanilla reference in ``tmp_path``.
"""
import json
import os
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.pokemon_data import PokemonTrainers, PokemonEvolutions  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"

_TRAINER_FILES = (
    "src/data/trainers.h",
    "include/constants/opponents.h",
    "src/data/trainer_parties.h",
    "include/constants/trainers.h",
)


class _Svc:
    def __init__(self):
        self.pending = []


class _Parent:
    SOURCE_PREFIX = ""

    def __init__(self):
        self.refactor_service = _Svc()


def _copy(root, rels):
    for rel in rels:
        src = os.path.join(REF, rel)
        dst = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _info(root):
    return {"dir": root, "project_name": "proj", "source_prefix": ""}


# ── trainers ────────────────────────────────────────────────────────────────

_CUSTOM_HEAD = "// CUSTOM_HEADER comment kept\n"
_CUSTOM_IN_TABLE = (
    "    // CUSTOM_TABLE comment kept\n"
    "#if CUSTOM_FLAG\n"
    "    [TRAINER_CUSTOM_ODD] =\n"
    "    {\n"
    "        .trainerClass = TRAINER_CLASS_NONE,\n"
    "        .customField = 7,\n"
    "    },\n"
    "#endif\n"
)


@pytest.fixture
def trainer_project(tmp_path):
    root = str(tmp_path / "proj")
    _copy(root, _TRAINER_FILES)
    th = os.path.join(root, "src/data/trainers.h")
    text = _read(th)
    text = _CUSTOM_HEAD + text
    # Custom content inside the table: a comment, an #if block holding an
    # entry the parser skips ('{' on the next line) with a field PorySuite
    # does not know.
    anchor = "    [TRAINER_AQUA_LEADER] = {"
    assert anchor in text
    text = text.replace(anchor, _CUSTOM_IN_TABLE + anchor, 1)
    # A comment and an unknown field inside the trainer that will be edited.
    text = text.replace(
        "        .party = NO_ITEM_DEFAULT_MOVES(sParty_AquaLeader),",
        "        .party = NO_ITEM_DEFAULT_MOVES(sParty_AquaLeader), // CUSTOM_IN_BLOCK",
        1)
    # A trailing comment on one field of an untouched trainer.
    text = text.replace(
        "        .party = NO_ITEM_DEFAULT_MOVES(sParty_AquaGruntM),",
        "        .party = NO_ITEM_DEFAULT_MOVES(sParty_AquaGruntM), // CUSTOM_TRAIL",
        1)
    _write(th, text)
    # opponents.h: define the skipped trainer BEFORE the others so a
    # positional rename pairing would pick it.
    oh = os.path.join(root, "include/constants/opponents.h")
    otext = _read(oh)
    otext = otext.replace("#define TRAINER_NONE",
                          "#define TRAINER_CUSTOM_ODD 9000\n#define TRAINER_NONE", 1)
    _write(oh, otext)
    return root


def _trainers(root):
    parent = _Parent()
    t = PokemonTrainers(_info(root), parent)
    return t, parent


def test_trainers_untouched_save_changes_nothing(trainer_project):
    th = os.path.join(trainer_project, "src/data/trainers.h")
    before = _read(th)
    t, _ = _trainers(trainer_project)
    t.parse_to_c_code()
    assert _read(th) == before


def test_trainers_one_edit_keeps_custom_content(trainer_project):
    th = os.path.join(trainer_project, "src/data/trainers.h")
    before = _read(th)
    t, _ = _trainers(trainer_project)
    t.data["TRAINER_AQUA_LEADER"]["doubleBattle"] = "TRUE"
    t.save()
    t.parse_to_c_code()
    after = _read(th)
    assert after != before
    for marker in ("CUSTOM_HEADER", "CUSTOM_TABLE", "#if CUSTOM_FLAG",
                   ".customField = 7", "CUSTOM_TRAIL", "[TRAINER_CUSTOM_ODD]",
                   "CUSTOM_IN_BLOCK"):
        assert marker in after, marker
    # Exactly one line differs.
    diff = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines())
    assert len(diff) == 1 and "doubleBattle = TRUE" in diff[0][1]


def test_trainers_bad_value_never_truncates(trainer_project):
    th = os.path.join(trainer_project, "src/data/trainers.h")
    before = _read(th)
    t, _ = _trainers(trainer_project)
    t.data["_note"] = "x"                                   # not a trainer
    t.data["TRAINER_AQUA_GRUNT_F"]["items"] = ["ITEM_POTION"]  # no C spelling
    t.data["TRAINER_AQUA_LEADER"]["doubleBattle"] = "TRUE"
    t.save()
    with pytest.raises(ValueError, match="TRAINER_AQUA_GRUNT_F"):
        t.parse_to_c_code()
    after = _read(th)
    # The good edit landed, the refused trainer kept its old entry, and the
    # file was not cut short.
    assert "doubleBattle = TRUE" in after
    assert after.rstrip().endswith("};")
    assert len(after.splitlines()) == len(before.splitlines())


def test_trainer_rename_uses_staged_op_not_position(trainer_project):
    oh = os.path.join(trainer_project, "include/constants/opponents.h")
    th = os.path.join(trainer_project, "src/data/trainers.h")
    t, parent = _trainers(trainer_project)
    data = t.data
    data["TRAINER_CUSTOM_RENAMED"] = data.pop("TRAINER_AQUA_LEADER")
    parent.refactor_service.pending.append({
        "op": "rename_trainer", "old": "TRAINER_AQUA_LEADER",
        "new": "TRAINER_CUSTOM_RENAMED",
        "old_party": "sParty_AquaLeader", "new_party": "sParty_AquaLeader"})
    t.save()
    t.parse_to_c_code()
    otext = _read(oh)
    assert "#define TRAINER_CUSTOM_ODD 9000" in otext      # untouched
    assert "TRAINER_CUSTOM_RENAMED" in otext
    assert "TRAINER_AQUA_LEADER " not in otext
    ttext = _read(th)
    assert ttext.count("[TRAINER_CUSTOM_RENAMED]") == 1
    assert "[TRAINER_AQUA_LEADER]" not in ttext
    assert "[TRAINER_CUSTOM_ODD]" in ttext


# ── evolutions ──────────────────────────────────────────────────────────────

@pytest.fixture
def evo_project(tmp_path):
    root = str(tmp_path / "proj")
    _copy(root, ("src/data/pokemon/evolution.h",))
    eh = os.path.join(root, "src/data/pokemon/evolution.h")
    text = _read(eh)
    text = "// CUSTOM_HEADER\n" + text
    anchor = "    [SPECIES_IVYSAUR]"
    assert anchor in text
    text = text.replace(
        anchor,
        "    // CUSTOM_TABLE comment\n"
        "#if CUSTOM_FLAG\n"
        "    [SPECIES_CUSTOM_EXTRA] = {{EVO_LEVEL, 5, SPECIES_PIDGEY, 9}},\n"
        "#endif\n" + anchor, 1)
    _write(eh, text)
    return root


def test_evolutions_untouched_save_changes_nothing(evo_project):
    eh = os.path.join(evo_project, "src/data/pokemon/evolution.h")
    before = _read(eh)
    e = PokemonEvolutions(_info(evo_project), _Parent())
    e.parse_to_c_code()
    assert _read(eh) == before


def test_evolutions_one_edit_keeps_custom_content(evo_project):
    eh = os.path.join(evo_project, "src/data/pokemon/evolution.h")
    before = _read(eh)
    e = PokemonEvolutions(_info(evo_project), _Parent())
    # The 4-field row was cached without a target; untouched, it must survive.
    assert e.data["SPECIES_CUSTOM_EXTRA"][0]["targetSpecies"] is None
    e.data["SPECIES_BULBASAUR"][0]["param"] = 18
    e.save()
    e.parse_to_c_code()
    after = _read(eh)
    for marker in ("CUSTOM_HEADER", "CUSTOM_TABLE", "#if CUSTOM_FLAG",
                   "{EVO_LEVEL, 5, SPECIES_PIDGEY, 9}"):
        assert marker in after, marker
    assert "None" not in after
    diff = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines())
    assert len(diff) == 1 and "18" in diff[0][1] and "SPECIES_BULBASAUR" in diff[0][1]


def test_evolutions_unwritable_row_is_refused_not_mangled(evo_project):
    eh = os.path.join(evo_project, "src/data/pokemon/evolution.h")
    e = PokemonEvolutions(_info(evo_project), _Parent())
    # The user edits the species whose row PorySuite could not read, and
    # breaks another row so it has no method at all.
    e.data["SPECIES_CUSTOM_EXTRA"].append(
        {"method": "EVO_LEVEL", "param": 7, "targetSpecies": "SPECIES_RATTATA"})
    del e.data["SPECIES_CHARMANDER"][0]["method"]
    e.data["SPECIES_BULBASAUR"][0]["param"] = 18
    e.save()
    with pytest.raises(ValueError) as info:
        e.parse_to_c_code()
    msg = str(info.value)
    assert "SPECIES_CUSTOM_EXTRA" in msg and "SPECIES_CHARMANDER" in msg
    after = _read(eh)
    assert "{EVO_LEVEL, 5, SPECIES_PIDGEY, 9}" in after
    assert "None" not in after
    assert after.rstrip().endswith("};")
    assert "{EVO_LEVEL, 18, SPECIES_IVYSAUR}" in after


def test_evolutions_cleared_species_entry_removed(evo_project):
    eh = os.path.join(evo_project, "src/data/pokemon/evolution.h")
    e = PokemonEvolutions(_info(evo_project), _Parent())
    e.data["SPECIES_BULBASAUR"] = []
    e.data["SPECIES_RATTATA"].append(
        {"method": "EVO_ITEM", "param": "ITEM_FIRE_STONE",
         "targetSpecies": "SPECIES_VULPIX"})
    e.save()
    e.parse_to_c_code()
    after = _read(eh)
    assert "[SPECIES_BULBASAUR]" not in after
    assert "ITEM_FIRE_STONE, SPECIES_VULPIX" in after
    assert "CUSTOM_TABLE" in after
