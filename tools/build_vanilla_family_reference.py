"""tools/build_vanilla_family_reference.py — build PorySuite-Z's bundled vanilla
FireRed reference for the Family Balance Assistant.

Usage::

    python tools/build_vanilla_family_reference.py <vanilla pokefirered folder> [output.json]

The output defaults to ``core/vanilla_family_reference.json``. The script only
READS the given folder. It parses the vanilla decompilation's own tables
directly (species info, level-up / TM-HM / tutor / egg-move learnsets,
evolutions, moves, names and the National Dex order), so the bundled file is
exactly what vanilla FireRed ships with — no editor, cache or project state is
involved.

The parsers are deliberately written for the VANILLA table layout only. They
are not a general project reader: a user's own project is always read through
the editor's normal data loading, never through this script.

``tests/test_vanilla_family_reference.py`` rebuilds the file from the read-only
reference copy and checks that the bundled file is identical.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Dict, List, Optional, Tuple

FORMAT_VERSION = 1

STAT_FIELDS = ("baseHP", "baseAttack", "baseDefense",
               "baseSpAttack", "baseSpDefense", "baseSpeed")
EV_FIELDS = ("evYield_HP", "evYield_Attack", "evYield_Defense",
             "evYield_SpAttack", "evYield_SpDefense", "evYield_Speed")


class ReferenceBuildError(RuntimeError):
    """The folder does not look like a vanilla pokefirered decompilation."""


def _read(root: str, *parts: str) -> str:
    path = os.path.join(root, *parts)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        raise ReferenceBuildError(f"cannot read {'/'.join(parts)}: {exc}")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _defines(text: str, prefix: str) -> Dict[str, int]:
    """``#define PREFIX_X <int or other define [+ int]>`` → value."""
    raw: Dict[str, str] = {}
    for m in re.finditer(r"^\s*#define\s+(" + prefix + r"\w*)\s+(.+?)\s*$",
                         _strip_comments(text), re.M):
        raw[m.group(1)] = m.group(2).strip()
    out: Dict[str, int] = {}
    for _ in range(4):
        for name, expr in raw.items():
            if name in out:
                continue
            e = expr.strip("() ")
            mm = re.fullmatch(r"(\w+)\s*(?:\+\s*(\d+))?", e)
            if not mm:
                continue
            base, add = mm.group(1), int(mm.group(2) or 0)
            if base.isdigit() or base.startswith("0x"):
                out[name] = int(base, 0) + add
            elif base in out:
                out[name] = out[base] + add
    return out


def _blocks(text: str, prefix: str) -> Dict[str, str]:
    """``[PREFIX_X] = { ... }`` designated entries → their brace body."""
    text = _strip_comments(text)
    out: Dict[str, str] = {}
    for m in re.finditer(r"\[(" + prefix + r"\w+)\]\s*=\s*\{", text):
        depth, i = 1, m.end()
        while depth and i < len(text):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        out[m.group(1)] = text[m.end():i - 1]
    return out


def _fields(body: str) -> Dict[str, str]:
    return {m.group(1): m.group(2).strip()
            for m in re.finditer(r"\.(\w+)\s*=\s*(\{[^}]*\}|[^,\n]+)", body)}


def _int(value: str) -> int:
    v = value.strip()
    if v in ("TRUE",):
        return 1
    if v in ("FALSE",):
        return 0
    return int(v, 0)


def _list(value: str) -> List[str]:
    return [p.strip() for p in value.strip("{} ").split(",") if p.strip()]


def _names(text: str, prefix: str) -> Dict[str, str]:
    return {m.group(1): m.group(2) for m in re.finditer(
        r"\[(" + prefix + r"\w+)\]\s*=\s*_\(\"(.*?)\"\)", text)}


def gender_ratio(expr: str) -> Tuple[int, Optional[float]]:
    """The editor's stored gender value and the female percentage.

    The value matches the editor's own model form (``round(percent*255/100)``
    for ``PERCENT_FEMALE``), so comparisons against a loaded project line up.
    """
    e = expr.strip()
    m = re.fullmatch(r"PERCENT_FEMALE\(\s*([0-9.]+)\s*\)", e)
    if m:
        pct = float(m.group(1))
        return int(round(pct * 255 / 100)), pct
    fixed = {"MON_MALE": (0, 0.0), "MON_FEMALE": (254, 100.0),
             "MON_GENDERLESS": (255, None)}
    if e in fixed:
        return fixed[e]
    raise ReferenceBuildError(f"unrecognised gender ratio {expr!r}")


def build(root: str) -> Dict:
    species_ids = _defines(_read(root, "include", "constants", "species.h"),
                           "(?:SPECIES_|NUM_SPECIES)")
    num_species = species_ids.get("NUM_SPECIES")
    if not num_species:
        raise ReferenceBuildError("NUM_SPECIES not found")
    type_ids = _defines(_read(root, "include", "constants", "pokemon.h"),
                        "TYPE_")
    if "TYPE_MYSTERY" not in type_ids:
        raise ReferenceBuildError("TYPE_MYSTERY not found")

    # National Dex order: the NATIONAL_DEX_* enum, matched by suffix.
    dex_text = _strip_comments(_read(root, "include", "constants",
                                     "pokedex.h"))
    enum = re.search(r"enum\s*\{(.*?NATIONAL_DEX_BULBASAUR.*?)\}", dex_text,
                     re.S)
    if not enum:
        raise ReferenceBuildError("National Dex enum not found")
    nat = [t.strip().split("=")[0].strip()
           for t in enum.group(1).split(",") if t.strip()]
    national = {n[len("NATIONAL_DEX_"):]: i for i, n in enumerate(nat)
                if n != "NATIONAL_DEX_NONE"}

    names = _names(_read(root, "src", "data", "text", "species_names.h"),
                   "SPECIES_")
    info = _blocks(_read(root, "src", "data", "pokemon", "species_info.h"),
                   "SPECIES_")

    # Level-up learnsets: array name → moves, then the pointer table.
    lv_text = _strip_comments(_read(root, "src", "data", "pokemon",
                                    "level_up_learnsets.h"))
    arrays: Dict[str, List[List]] = {}
    for m in re.finditer(r"(\w+LevelUpLearnset)\[\]\s*=\s*\{(.*?)\};",
                         lv_text, re.S):
        arrays[m.group(1)] = [
            [int(a), b] for a, b in re.findall(
                r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*(MOVE_\w+)\s*\)", m.group(2))]
    ptr_text = _read(root, "src", "data", "pokemon",
                     "level_up_learnset_pointers.h")
    level_up = {sp: arrays.get(arr, []) for sp, arr in re.findall(
        r"\[(SPECIES_\w+)\]\s*=\s*(\w+)", ptr_text)}

    # TM/HM: machine label → move via sTMHMMoves (party_menu.h).
    pm_text = _strip_comments(_read(root, "src", "data", "party_menu.h"))
    tm_table = re.search(r"sTMHMMoves\[\]\s*=\s*\{(.*?)\};", pm_text, re.S)
    if not tm_table:
        raise ReferenceBuildError("sTMHMMoves not found")
    tm_moves = re.findall(r"MOVE_\w+", tm_table.group(1))
    item_text = _read(root, "include", "constants", "items.h")
    item_ids = _defines(item_text, "ITEM_")
    first_tm = item_ids.get("ITEM_TM01_FOCUS_PUNCH", item_ids.get("ITEM_TM01"))
    if first_tm is None:
        raise ReferenceBuildError("ITEM_TM01 not found")
    tm_text = _strip_comments(_read(root, "src", "data", "pokemon",
                                    "tmhm_learnsets.h"))
    tmhm: Dict[str, List[str]] = {}
    for m in re.finditer(r"\[(SPECIES_\w+)\]\s*=\s*TMHM_LEARNSET\((.*?)\),\s*"
                         r"(?=\[|\})", tm_text, re.S):
        moves = []
        for label in re.findall(r"TMHM\((\w+)\)", m.group(2)):
            idx = item_ids["ITEM_" + label] - first_tm
            moves.append(tm_moves[idx])
        tmhm[m.group(1)] = moves

    tu_text = _strip_comments(_read(root, "src", "data", "pokemon",
                                    "tutor_learnsets.h"))
    tu_body = tu_text[tu_text.find("sTutorLearnsets"):]
    tutor = {}
    for m in re.finditer(r"\[(SPECIES_\w+)\]\s*=\s*([^\[]*?)(?=,\s*\[|,?\s*\};)",
                         tu_body, re.S):
        tutor[m.group(1)] = re.findall(r"TUTOR\((MOVE_\w+)\)", m.group(2))

    egg_text = _strip_comments(_read(root, "src", "data", "pokemon",
                                     "egg_moves.h"))
    egg = {"SPECIES_" + sp: re.findall(r"MOVE_\w+", body)
           for sp, body in re.findall(r"egg_moves\(\s*(\w+)\s*,(.*?)\)",
                                      egg_text, re.S)}

    evo_text = _strip_comments(_read(root, "src", "data", "pokemon",
                                     "evolution.h"))
    evolutions: Dict[str, List[List]] = {}
    for m in re.finditer(r"\[(SPECIES_\w+)\]\s*=\s*\{(.*?)\}\s*,\s*(?=\[|\})",
                         evo_text + "\n[", re.S):
        rows = re.findall(r"\{\s*(EVO_\w+)\s*,\s*(\w+)\s*,\s*(SPECIES_\w+)\s*",
                          m.group(2) + "}")
        evolutions[m.group(1)] = [
            [meth, int(p) if p.isdigit() else p, tgt] for meth, p, tgt in rows]

    species: Dict[str, Dict] = {}
    for const, sid in sorted(species_ids.items(), key=lambda kv: kv[1]):
        if (not const.startswith("SPECIES_") or not 0 < sid < num_species
                or const not in info):
            continue
        f = _fields(info[const])
        types = _list(f.get("types", ""))
        if "OLD_UNOWN" in const or not types:
            continue      # placeholder slots, not real species
        gval, gpct = gender_ratio(f["genderRatio"])
        species[const] = {
            "id": sid,
            "name": names.get(const, const[len("SPECIES_"):]),
            "national_dex": national.get(const[len("SPECIES_"):]),
            "stats": [_int(f[k]) for k in STAT_FIELDS],
            "types": types,
            "abilities": _list(f.get("abilities", "")),
            "catch_rate": _int(f["catchRate"]),
            "exp_yield": _int(f["expYield"]),
            "ev_yield": [_int(f[k]) for k in EV_FIELDS],
            "gender_ratio": gval,
            "female_percent": gpct,
            "egg_cycles": _int(f["eggCycles"]),
            "friendship": _int(f["friendship"]),
            "growth_rate": f["growthRate"],
            "egg_groups": _list(f["eggGroups"]),
            "safari_flee_rate": _int(f.get("safariZoneFleeRate", "0")),
            "level_up": level_up.get(const, []),
            "tmhm": tmhm.get(const, []),
            "tutor": tutor.get(const, []),
            "egg_moves": egg.get(const, []),
            "evolutions": evolutions.get(const, []),
        }
    if len(species) < 300:
        raise ReferenceBuildError(f"only {len(species)} species parsed")

    move_names = _names(_read(root, "src", "data", "text", "move_names.h"),
                        "MOVE_")
    moves: Dict[str, Dict] = {}
    for const, body in _blocks(_read(root, "src", "data", "battle_moves.h"),
                               "MOVE_").items():
        if const == "MOVE_NONE":
            continue
        f = _fields(body)
        moves[const] = {
            "name": move_names.get(const, const[len("MOVE_"):]),
            "type": f.get("type", "TYPE_NORMAL"),
            "power": _int(f.get("power", "0")),
            "accuracy": _int(f.get("accuracy", "0")),
            "pp": _int(f.get("pp", "0")),
            "effect": f.get("effect", "EFFECT_HIT"),
            "secondary_chance": _int(f.get("secondaryEffectChance", "0")),
            "priority": _int(f.get("priority", "0")),
            "target": f.get("target", ""),
        }

    return {
        "format_version": FORMAT_VERSION,
        "source": ("vanilla pokefirered decompilation: species_info.h, "
                   "level_up_learnsets.h, tmhm_learnsets.h, tutor_learnsets.h, "
                   "egg_moves.h, evolution.h, battle_moves.h"),
        "gender_ratio_note": ("gender_ratio uses the editor's model form: "
                              "round(percent * 255 / 100); 255 = genderless"),
        "types": {k: v for k, v in sorted(type_ids.items(),
                                          key=lambda kv: kv[1])},
        "physical_below": "TYPE_MYSTERY",
        "species": species,
        "moves": moves,
    }


def dumps(doc: Dict) -> str:
    """Stable text: one species / move per line, so a diff stays readable."""
    lines = ["{"]
    keys = list(doc)
    for ki, key in enumerate(keys):
        tail = "," if ki < len(keys) - 1 else ""
        val = doc[key]
        if key in ("species", "moves"):
            lines.append(f"  {json.dumps(key)}: {{")
            items = list(val.items())
            for i, (k, v) in enumerate(items):
                sep = "," if i < len(items) - 1 else ""
                lines.append(f"    {json.dumps(k)}: "
                             f"{json.dumps(v, ensure_ascii=False)}{sep}")
            lines.append("  }" + tail)
        else:
            lines.append(f"  {json.dumps(key)}: "
                         f"{json.dumps(val, ensure_ascii=False)}{tail}")
    lines.append("}")
    return "\n".join(lines) + "\n"


DEFAULT_OUTPUT = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "core", "vanilla_family_reference.json")


def main(argv: List[str]) -> int:
    if len(argv) < 2:
        sys.stderr.write(__doc__)
        return 2
    out = argv[2] if len(argv) > 2 else DEFAULT_OUTPUT
    text = dumps(build(argv[1]))
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
