"""Rebuilding moves.json from the headers keeps what only the cache held
(preserve-unknown-data audit, round 3, 2026-12-04).

Old code: when moves.json had one learnset entry that was not a list (or the
file did not parse at all), the whole cache was rebuilt from the C headers and
the old file was overwritten. Everything only the cache held was lost without
a word: tutor moves that are not in sTutorMoves (the headers cannot hold
them), extra keys on moves and learnset entries, top-level keys -- and, for a
file with one typo, the entire hand-edited file.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(__file__))
import _project_mirror as pm  # noqa: E402

needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason="needs the vanilla FireRed reference")

_FILES = ["src/data/battle_moves.h", "src/move_descriptions.c",
          "src/data/text/move_names.h",
          "src/data/pokemon/level_up_learnsets.h",
          "src/data/pokemon/level_up_learnset_pointers.h",
          "src/data/pokemon/tmhm_learnsets.h",
          "src/data/pokemon/tutor_learnsets.h",
          "src/data/pokemon/egg_moves.h"]


def _project(tmp_path):
    root = tmp_path / "proj"
    for rel in _FILES:
        src = Path(pm.VANILLA) / rel
        if src.is_file():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, root / rel)
    (root / "src" / "data").mkdir(parents=True, exist_ok=True)
    return root


def _extract(root):
    from core.pokemon_data_extractor import MovesDataExtractor
    ext = MovesDataExtractor({"dir": str(root), "project_name": "p"},
                             "moves.json")
    return ext.extract_data()


def _first_build(root):
    data = _extract(root)
    assert data and data.get("species_moves")
    return data


@needs_vanilla
def test_rebuild_keeps_json_only_tutor_moves_and_extra_keys(tmp_path):
    root = _project(tmp_path)
    data = _first_build(root)
    sm = data["species_moves"]
    # What only the cache holds:
    sm["SPECIES_BULBASAUR"].append(
        {"move": "MOVE_SPLASH", "method": "TUTOR", "value": ""})   # not in table
    sm["SPECIES_BULBASAUR"].append(
        {"move": "MOVE_POUND", "method": "EVENT", "value": "ribbon"})  # unknown method
    sm["SPECIES_BULBASAUR"][0]["note"] = "kept"                    # extra entry key
    data["moves"]["MOVE_POUND"]["my_flag"] = 1                     # extra move key
    data["my_top_level"] = {"a": 1}                                # extra top key
    # A move the user removed BY HAND from the header must not come back.
    tut = root / "src/data/pokemon/tutor_learnsets.h"
    text = tut.read_text(encoding="utf-8")
    i = text.index("[SPECIES_BULBASAUR]", text.index("sTutorLearnsets"))
    j = text.index("[SPECIES_IVYSAUR]", i)
    assert "TUTOR(MOVE_MIMIC)" in text[i:j]
    tut.write_text(text[:i] + text[i:j].replace("TUTOR(MOVE_MIMIC)", "0")
                   .replace("| 0", "").replace("0\n                         | ", "")
                   + text[j:], encoding="utf-8")
    sm["SPECIES_CHARMANDER"] = "corrupt"          # forces the rebuild
    (root / "src/data/moves.json").write_text(json.dumps(data, indent=2),
                                              encoding="utf-8")

    out = _extract(root)
    bulba = out["species_moves"]["SPECIES_BULBASAUR"]
    assert {"move": "MOVE_SPLASH", "method": "TUTOR", "value": ""} in bulba
    assert {"move": "MOVE_POUND", "method": "EVENT", "value": "ribbon"} in bulba
    assert any(e.get("note") == "kept" for e in bulba)
    assert out["moves"]["MOVE_POUND"]["my_flag"] == 1
    assert out["my_top_level"] == {"a": 1}
    assert not any(e["move"] == "MOVE_MIMIC" and e["method"] == "TUTOR"
                   for e in bulba)                 # the header decides this one
    assert isinstance(out["species_moves"]["SPECIES_CHARMANDER"], list)
    on_disk = json.loads((root / "src/data/moves.json").read_text(encoding="utf-8"))
    assert {"move": "MOVE_SPLASH", "method": "TUTOR", "value": ""} in \
        on_disk["species_moves"]["SPECIES_BULBASAUR"]


@needs_vanilla
def test_an_unreadable_cache_is_copied_before_it_is_rebuilt(tmp_path):
    from core.app_info import state_path
    root = _project(tmp_path)
    broken = b'{"moves": {"MOVE_POUND": {"power": 40,}}  // my hand edit\n'
    (root / "src/data/moves.json").write_bytes(broken)
    folder = Path(state_path("cache_backups"))
    before = set(folder.glob("moves.json.*")) if folder.is_dir() else set()
    out = _extract(root)
    assert out and out["species_moves"]
    copies = set(folder.glob("moves.json.*")) - before
    assert len(copies) == 1 and next(iter(copies)).read_bytes() == broken


def test_no_previous_cache_carries_nothing():
    from core.pokemon_data_extractor import _carry_over_moves_cache
    fresh = {"moves": {}}
    sm = {"SPECIES_X": []}
    assert _carry_over_moves_cache(fresh, sm, None, "") == []
    assert fresh == {"moves": {}} and sm == {"SPECIES_X": []}


def test_unreadable_tutor_table_carries_no_tutor_move():
    """With no readable sTutorMoves the code cannot tell a JSON-only tutor
    move from one removed by hand, so it does not resurrect any."""
    from core.pokemon_data_extractor import _carry_over_moves_cache
    sm = {"SPECIES_X": []}
    prev = {"species_moves": {"SPECIES_X": [
        {"move": "MOVE_SPLASH", "method": "TUTOR", "value": ""}]}}
    notes = _carry_over_moves_cache({"moves": {}}, sm, prev, "")
    assert sm == {"SPECIES_X": []}
    assert any("SPECIES_X MOVE_SPLASH" in n for n in notes)   # never silent
