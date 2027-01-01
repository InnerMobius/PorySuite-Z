"""Every species of a project in one table, with what looks unfinished.

Works on a species data document (``core/species_json.py``): the open
project's own data or any exported file. Read only, no Qt. No number of
species, types, abilities or machines is assumed, and a group the document
does not hold is left blank instead of being counted as zero.

"Looks unfinished" is judged only from the data itself: a value that is
missing, or that is the same as in a species of another family. Neither is
necessarily a mistake, so every mark says what was seen.
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from core.move_distribution import _plain as plain_cell
from core.stat_balance import STAT_KEYS, STAT_LABELS, STAT_SOURCE_FIELDS

__all__ = ["DexRow", "build_rows", "families", "COLUMNS", "STAT_COLUMNS",
           "MARK_LABELS", "PLACEHOLDER", "summary", "to_csv", "to_json",
           "nice_name", "display_name"]

NO_TYPES = "no_types"
NO_STATS = "no_stats"
NO_ABILITY = "no_ability"
NO_LEVEL_MOVES = "no_level_moves"
NO_DAMAGE = "no_damaging_move"
NO_STAB = "no_stab"
NO_MACHINES = "no_machines"
NO_DEX_TEXT = "no_dex_text"
SAME_MOVES = "same_moves"
SAME_STATS = "same_stats"
SAME_DEX_TEXT = "same_dex_text"
FLAT_STATS = "flat_stats"

#: Marks that say the data was never filled in, for the "placeholder" filter.
PLACEHOLDER = frozenset({NO_TYPES, NO_STATS, NO_ABILITY, NO_LEVEL_MOVES,
                         SAME_MOVES, SAME_STATS, SAME_DEX_TEXT, FLAT_STATS,
                         NO_DEX_TEXT})

#: Mark -> what a filter calls it.
MARK_LABELS = {
    NO_TYPES: "No type", NO_STATS: "No base stats",
    FLAT_STATS: "All base stats equal",
    SAME_STATS: "Base stats of another family",
    NO_ABILITY: "No ability", NO_LEVEL_MOVES: "No level-up moves",
    SAME_MOVES: "Level-up moves of another family",
    NO_DAMAGE: "No damaging level-up move",
    NO_STAB: "No damaging level-up move of its own type",
    NO_MACHINES: "No TM/HM or tutor move",
    NO_DEX_TEXT: "No Pokedex text",
    SAME_DEX_TEXT: "Pokedex text of another family",
}


def nice_name(const: str, prefix: str = "") -> str:
    """``ABILITY_WATER_ABSORB`` -> ``Water Absorb``."""
    s = str(const or "")
    if prefix and s.startswith(prefix):
        s = s[len(prefix):]
    return s.replace("_", " ").title()


def display_name(table: Mapping, const: str, prefix: str) -> str:
    """The name the game shows for *const*, else one made from it."""
    info = table.get(const) if isinstance(table, Mapping) else None
    if isinstance(info, Mapping):
        for key in ("display_name", "name", "english"):
            v = info.get(key)
            if isinstance(v, str) and v.strip() and "$" not in v:
                return v
    return nice_name(const, prefix)


@dataclass
class DexRow:
    species: str
    name: str
    number: Optional[int] = None        # the National Dex number
    species_id: Optional[int] = None
    form_of: str = ""
    types: List[str] = field(default_factory=list)
    stats: Dict[str, int] = field(default_factory=dict)
    abilities: List[str] = field(default_factory=list)
    innates: Optional[List[str]] = None  # None = the project has none
    #: None = the document has no such list for it.
    level_up: Optional[int] = None
    machines: Optional[int] = None
    tutor: Optional[int] = None
    egg: Optional[int] = None
    last_level: Optional[int] = None
    stab: int = 0                       # damaging level-up moves of its type
    attack_types: List[str] = field(default_factory=list)
    marks: Dict[str, str] = field(default_factory=dict)  # mark -> detail

    @property
    def total(self) -> Optional[int]:
        if not self.stats:
            return None
        return sum(self.stats.values())

    @property
    def placeholder(self) -> bool:
        return bool(PLACEHOLDER & set(self.marks))

    @property
    def marks_text(self) -> str:
        return "; ".join(self.marks.values())


def families(species: Mapping[str, Mapping]) -> Dict[str, str]:
    """Species -> one fixed member of its family (evolutions, forms and what
    its eggs hatch as)."""
    parent = {sp: sp for sp in species}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join(a, b):
        if a in parent and b in parent:
            parent[find(b)] = find(a)

    for sp, rec in species.items():
        for evo in rec.get("evolutions") or []:
            if isinstance(evo, Mapping):
                join(sp, evo.get("targetSpecies"))
        join(sp, (rec.get("identity") or {}).get("form_of"))
        join(sp, rec.get("egg_species"))
    return {sp: find(sp) for sp in species}


def _is_none(const) -> bool:
    return not const or str(const).endswith("_NONE")


def _unique(values: Iterable) -> List:
    return list(dict.fromkeys(v for v in values or [] if not _is_none(v)))


def _damaging(move: Mapping) -> bool:
    power = move.get("power")
    return isinstance(power, int) and power > 0


def _shared(keys: Mapping[str, object], family: Mapping[str, str]
            ) -> Dict[str, List[str]]:
    """Species -> the species of OTHER families holding the same value."""
    groups = defaultdict(list)
    for sp, key in keys.items():
        if key:
            groups[key].append(sp)
    out = {}
    for members in groups.values():
        if len({family[m] for m in members}) < 2:
            continue
        for sp in members:
            out[sp] = [m for m in members if family[m] != family[sp]]
    return out


def build_rows(doc: Mapping) -> List[DexRow]:
    """One row per species and form of *doc*, in the document's order."""
    species = doc.get("species") or {}
    ref = doc.get("reference") or {}
    moves = ref.get("moves") or {}
    ability_names = ref.get("abilities") or {}
    type_names = ref.get("types") or {}
    family = families(species)
    rows: List[DexRow] = []
    stats_key, moves_key, text_key = {}, {}, {}

    def ab(values):
        return [display_name(ability_names, a, "ABILITY_")
                for a in _unique(values)]

    for sp, rec in species.items():
        ident = rec.get("identity") or {}
        row = DexRow(sp, ident.get("name") or nice_name(sp, "SPECIES_"),
                     ident.get("national_dex_number"),
                     ident.get("species_id"), ident.get("form_of") or "")
        types = _unique(rec.get("types"))
        row.types = [display_name(type_names, t, "TYPE_") for t in types]
        stats = rec.get("base_stats") or {}
        row.stats = {k: stats[STAT_SOURCE_FIELDS[k]] for k in STAT_KEYS
                     if isinstance(stats.get(STAT_SOURCE_FIELDS[k]), int)}
        row.abilities = ab(rec.get("abilities"))
        if "innates" in rec:
            row.innates = ab(rec["innates"])
        for attr, group in (("level_up", "level_up_moves"),
                            ("machines", "tm_hm_moves"),
                            ("tutor", "tutor_moves"), ("egg", "egg_moves")):
            if isinstance(rec.get(group), list):
                setattr(row, attr, len(rec[group]))
        level = [e for e in rec.get("level_up_moves") or [] if isinstance(e, Mapping)]
        levels = [e["level"] for e in level if isinstance(e.get("level"), int)]
        row.last_level = max(levels) if levels else None
        attacks = [moves[m] for m in _unique(e.get("move") for e in level)
                   if isinstance(moves.get(m), Mapping)
                   and _damaging(moves[m])]
        row.stab = sum(m.get("type") in types for m in attacks)
        row.attack_types = [display_name(type_names, t, "TYPE_")
                            for t in _unique(m.get("type") for m in attacks)]

        def mark(key):
            row.marks[key] = MARK_LABELS[key]

        if "types" in rec and not types:
            mark(NO_TYPES)
        if "base_stats" in rec and not any(row.stats.values()):
            mark(NO_STATS)
        elif len(row.stats) > 1 and len(set(row.stats.values())) == 1:
            mark(FLAT_STATS)
        if "abilities" in rec and not row.abilities:
            mark(NO_ABILITY)
        if row.level_up == 0:
            mark(NO_LEVEL_MOVES)
        elif row.level_up and moves:
            if not attacks:
                mark(NO_DAMAGE)
            elif types and not row.stab:
                mark(NO_STAB)
        if row.machines == 0 and not row.tutor:
            mark(NO_MACHINES)
        entry = rec.get("pokedex_entry")
        if isinstance(entry, Mapping):
            text = re.sub(r"\s+", " ", str(entry.get("description") or ""))
            if text.strip():
                text_key[sp] = text.strip().casefold()
            else:
                mark(NO_DEX_TEXT)
        if any(row.stats.values()):
            stats_key[sp] = tuple(sorted(row.stats.items()))
        if len(level) > 1:
            moves_key[sp] = tuple((e.get("level"), e.get("move"))
                                  for e in level)
        rows.append(row)

    names = {r.species: r.name for r in rows}
    for key, held, what in ((SAME_STATS, stats_key, "Same base stats as"),
                            (SAME_MOVES, moves_key,
                             "Same level-up moves as"),
                            (SAME_DEX_TEXT, text_key,
                             "Same Pokedex text as")):
        shared = _shared(held, family)
        for row in rows:
            others = shared.get(row.species)
            if others:
                more = len(others) - 1
                row.marks[key] = f"{what} {names[others[0]]}" + (
                    f" and {more} more" if more else "")
    return rows


def _num(v):
    return "" if v is None else v


STAT_COLUMNS = tuple((STAT_LABELS.get(k, k),
                      lambda r, k=k: _num(r.stats.get(k)))
                     for k in STAT_KEYS)

#: (title, value of a row, tooltip) of the table and of the CSV.
COLUMNS: Tuple = (
    ("Dex", lambda r: _num(r.number), "National Dex number"),
    ("Species", lambda r: r.name, ""),
    ("Types", lambda r: " / ".join(r.types), ""),
    *((t, f, "") for t, f in STAT_COLUMNS),
    ("Total", lambda r: _num(r.total), "Base stat total"),
    ("Abilities", lambda r: ", ".join(r.abilities), ""),
    ("Innates", lambda r: ", ".join(r.innates or []),
     "Innate abilities, in projects that have them"),
    ("Level-up", lambda r: _num(r.level_up), "Level-up moves"),
    ("Last level", lambda r: _num(r.last_level),
     "The level of its last level-up move"),
    ("Own type", lambda r: r.stab if r.level_up is not None else "",
     "Damaging level-up moves of its own type"),
    ("Attack types", lambda r: (len(r.attack_types) if r.level_up is not None
                                else ""),
     "Different types among its damaging level-up moves"),
    ("TM/HM", lambda r: _num(r.machines), "TM and HM moves it can use"),
    ("Tutor", lambda r: _num(r.tutor), "Tutor moves it can learn"),
    ("Egg", lambda r: _num(r.egg), "Egg moves"),
    ("To check", lambda r: r.marks_text,
     "What is missing, or the same as in an unrelated species"),
)


def summary(rows: Iterable[DexRow]) -> Counter:
    """How many rows carry each mark."""
    return Counter(m for r in rows for m in r.marks)


def to_csv(rows: Iterable[DexRow]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([c[0] for c in COLUMNS]
               + ["Constant", "Species ID", "Form of", "Attack type list"])
    for r in rows:
        w.writerow([plain_cell(c[1](r)) for c in COLUMNS]
                   + [r.species, _num(r.species_id), r.form_of,
                      ", ".join(r.attack_types)])
    return out.getvalue()


def to_json(rows: Iterable[DexRow]) -> str:
    return json.dumps({
        "schema": "porysuite-z.dex-overview", "schema_version": 1,
        "species": [{
            "constant": r.species, "name": r.name,
            "national_dex_number": r.number, "species_id": r.species_id,
            "form_of": r.form_of or None, "types": r.types,
            "base_stats": r.stats, "base_stat_total": r.total,
            "abilities": r.abilities, "innates": r.innates,
            "level_up_moves": r.level_up, "last_level": r.last_level,
            "own_type_attacks": r.stab, "attack_types": r.attack_types,
            "tm_hm_moves": r.machines, "tutor_moves": r.tutor,
            "egg_moves": r.egg, "to_check": r.marks} for r in rows]},
        indent=1, ensure_ascii=False)
