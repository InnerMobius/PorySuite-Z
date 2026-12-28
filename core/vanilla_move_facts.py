"""Builds core/vanilla_move_facts.json: who learns each move in vanilla FireRed.

The move labels (core/move_labels.py) are judged against the ORIGINAL game,
not the open project, so they stay put while a project's own move lists are
being redesigned or are still placeholders. The app only reads the JSON file;
this module is needed again only to rebuild it from an untouched copy of the
game's source:

    python core/vanilla_move_facts.py <folder of an unmodified pokefirered>

What each move's entry holds (counts are species, FireRed version):

  levels    sorted levels of ORDINARY level-up learning, one per species: the
            lowest level above 1 at which it learns the move
  start     species with no earlier stage that know it from level 1
  repeat    evolved species that list it only at level 1 while an earlier
            stage learns it by level-up (the move reminder's copy)
  reminder  evolved species that list it only at level 1 and no earlier stage
            learns it by level-up: reachable through the move reminder
  evolve    levels at which an evolved species learns it exactly on evolving,
            when no earlier stage learns it by level-up
  families  evolution families with at least one level-up learner
  machine   "TM35" / "HM03";  machine_species, tutor: species that can use it
  egg       evolution families that can breed it
  power, accuracy, pp, type
"""
from __future__ import annotations

import json
import os
import re
import sys

FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "vanilla_move_facts.json")


def _source(root: str, *parts: str) -> str:
    with open(os.path.join(root, *parts), encoding="utf-8") as f:
        text = f.read()
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    # Where the two versions differ, this is FireRed's half.
    return re.sub(r"#if defined\(FIRERED\)\n(.*?)#elif defined\(LEAFGREEN\)\n.*?#endif",
                  r"\1", text, flags=re.S)


def _playable(species: str) -> bool:
    return species != "SPECIES_NONE" and not species.startswith("SPECIES_OLD_UNOWN")


def build(root: str) -> dict:
    """The facts for every move, read from the source tree at *root*."""
    data = ("src", "data", "pokemon")

    earlier, evolves_at = {}, {}
    for m in re.finditer(r"\[(SPECIES_\w+)\]\s*=\s*\{(.*?\})\s*\}",
                         _source(root, *data, "evolution.h"), re.S):
        for method, param, target in re.findall(
                r"\{\s*(EVO_\w+)\s*,\s*(\w+)\s*,\s*(SPECIES_\w+)\s*\}", m.group(2)):
            earlier[target] = m.group(1)
            if method.startswith("EVO_LEVEL"):
                evolves_at[target] = int(param)

    def ancestors(species):
        while species in earlier:
            species = earlier[species]
            yield species

    def family(species):
        return ([species] + list(ancestors(species)))[-1]

    lists = {m.group(1): [(int(lv), mv) for lv, mv in re.findall(
                 r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*(MOVE_\w+)\s*\)", m.group(2))]
             for m in re.finditer(r"(s\w+LevelUpLearnset)\[\]\s*=\s*\{(.*?)\};",
                                  _source(root, *data, "level_up_learnsets.h"), re.S)}
    learnsets = {sp: lists[sym] for sp, sym in re.findall(
        r"\[(SPECIES_\w+)\]\s*=\s*(s\w+LevelUpLearnset)",
        _source(root, *data, "level_up_learnset_pointers.h")) if _playable(sp)}

    facts = {}
    for m in re.finditer(r"\[(MOVE_\w+)\]\s*=\s*\{(.*?)\n    \}",
                         _source(root, "src", "data", "battle_moves.h"), re.S):
        if m.group(1) == "MOVE_NONE":
            continue
        field = dict(re.findall(r"\.(\w+)\s*=\s*([^,\n]+)", m.group(2)))
        facts[m.group(1)] = {
            "levels": [], "start": 0, "repeat": 0, "reminder": 0, "evolve": [],
            "families": 0, "machine": "", "machine_species": 0, "tutor": 0, "egg": 0,
            "power": int(field["power"]), "accuracy": int(field["accuracy"]),
            "pp": int(field["pp"]), "type": field["type"]}

    families = {}
    for species, entries in learnsets.items():
        by_move = {}
        for level, move in entries:
            by_move.setdefault(move, []).append(level)
        for move, levels in by_move.items():
            f = facts[move]
            families.setdefault(move, set()).add(family(species))
            later = [lv for lv in levels if lv > 1]
            inherited = any(move == mv for a in ancestors(species)
                            for _lv, mv in learnsets.get(a, ()))
            if species not in earlier and min(levels) <= 1:
                f["start"] += 1
            elif not later:
                f["repeat" if inherited else "reminder"] += 1
            elif not inherited and evolves_at.get(species) in later:
                f["evolve"].append(evolves_at[species])
            else:
                f["levels"].append(min(later))
    for move, members in families.items():
        facts[move]["families"] = len(members)

    for species, body in re.findall(
            r"\[(SPECIES_\w+)\]\s*=\s*TMHM_LEARNSET\((.*?)\),\n",
            _source(root, *data, "tmhm_learnsets.h"), re.S):
        if _playable(species):
            for code, name in re.findall(r"TMHM\(([TH]M\d+)_(\w+)\)", body):
                f = facts["MOVE_" + name]
                f["machine"] = code
                f["machine_species"] += 1

    tutor = _source(root, *data, "tutor_learnsets.h")
    for species, body in re.findall(r"\[(SPECIES_\w+)\]\s*=\s*([^,]*TUTOR\([^,]*),",
                                    tutor[tutor.index("sTutorLearnsets"):]):
        if _playable(species):
            for move in re.findall(r"TUTOR\((MOVE_\w+)\)", body):
                facts[move]["tutor"] += 1
    # Three tutor moves are not in that table: the code names their species.
    for name, _species in re.findall(
            r"case TUTOR_(MOVE_\w+):\s*if \(species == (SPECIES_\w+)\)",
            _source(root, "src", "party_menu.c")):
        facts[name]["tutor"] += 1

    for body in re.findall(r"egg_moves\(\s*[A-Z]\w*\s*,(.*?)\)",
                           _source(root, *data, "egg_moves.h"), re.S):
        for move in re.findall(r"MOVE_\w+", body):
            facts[move]["egg"] += 1

    for f in facts.values():
        f["levels"].sort()
        f["evolve"].sort()
    return {"species": len(learnsets), "moves": facts}


def dump(result: dict) -> str:
    """One move per line, so a rebuilt file shows a readable difference."""
    rows = ",\n".join(f"{json.dumps(m)}: {json.dumps(f)}"
                      for m, f in result["moves"].items())
    return f'{{"species": {result["species"]},\n"moves": {{\n{rows}\n}}}}\n'


def load() -> dict:
    with open(FILE, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    with open(FILE, "w", encoding="utf-8", newline="\n") as out:
        out.write(dump(build(sys.argv[1])))
