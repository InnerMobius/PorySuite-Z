"""How every move of a project reaches its monsters.

For each move: who learns it by level-up, from a machine, from a tutor and as
an egg move, how many different species that makes, which machine teaches it,
and whether the game ever hands that machine out or has somebody teach the
tutor move. Read only. Works from the open project's own tables and scripts;
no number of moves, machines or tutor moves is assumed.

"No species can learn it" and "nothing teaches it" are different answers and
are kept apart: a move may have a machine nobody is compatible with, or
compatible species and no machine.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Set

from core.teaching import TeachingData, blank_comments, read_source

__all__ = ["MoveRow", "Sources", "find_sources", "build_rows", "move_numbers",
           "COLUMNS", "to_csv", "to_json", "NO_SPECIES", "NO_TEACHER",
           "MACHINE_NOWHERE", "TUTOR_NOWHERE"]

#: What can be said about a move besides its numbers.
NO_SPECIES = "no_species"            # no species learns it in any way
NO_TEACHER = "no_teacher"            # no machine and no tutor move for it
MACHINE_NOWHERE = "machine_nowhere"  # it has a machine nothing hands out
TUTOR_NOWHERE = "tutor_nowhere"      # a tutor move no script in use teaches

STATUS_TEXT = {
    NO_SPECIES: "No species learns it",
    NO_TEACHER: "No machine or tutor teaches it",
    MACHINE_NOWHERE: "Its machine was not found anywhere in the game",
    TUTOR_NOWHERE: "A tutor move, but no tutor was found teaching it",
}


def _playable(species: str) -> bool:
    return (species not in ("SPECIES_NONE", "SPECIES_EGG")
            and not species.startswith("SPECIES_OLD_UNOWN"))


@dataclass
class MoveRow:
    move: str
    number: Optional[int]
    name: str
    type: str
    category: str
    power: object = ""
    accuracy: object = ""
    pp: object = ""
    level_up: Dict[str, List[int]] = field(default_factory=dict)
    machine_species: List[str] = field(default_factory=list)
    tutor_species: List[str] = field(default_factory=list)
    egg_species: List[str] = field(default_factory=list)
    machines: List[str] = field(default_factory=list)
    machine_places: List[str] = field(default_factory=list)
    is_tutor_move: bool = False
    tutor_places: List[str] = field(default_factory=list)
    status: Set[str] = field(default_factory=set)

    @property
    def species(self) -> Set[str]:
        """Everyone who can learn it, each counted once."""
        return (set(self.level_up) | set(self.machine_species)
                | set(self.tutor_species) | set(self.egg_species))

    @property
    def machine_text(self) -> str:
        return ", ".join(self.machines)

    @property
    def tutor_text(self) -> str:
        if not self.is_tutor_move:
            return ""
        return "Taught" if self.tutor_places else "No tutor found"

    @property
    def status_text(self) -> str:
        return "; ".join(t for k, t in STATUS_TEXT.items() if k in self.status)


@dataclass
class Sources:
    """Where the game hands out machines and teaches tutor moves."""
    machines: Dict[str, List[str]] = field(default_factory=dict)  # code
    tutors: Dict[str, List[str]] = field(default_factory=dict)    # move
    #: Tutor moves outside the tutor list, for one species each, as FireRed's
    #: code names them: move -> species.
    special: Dict[str, List[str]] = field(default_factory=dict)


def move_numbers(root: str) -> Dict[str, int]:
    """``MOVE_*`` -> its number, from the project's own header."""
    code = blank_comments(read_source(
        os.path.join(root, "include", "constants", "moves.h")))
    raw = dict(re.findall(
        r"^[ \t]*#[ \t]*define[ \t]+(MOVE_\w+)[ \t]+(\w+)", code, re.M))
    out = {}
    for name in raw:
        value, hops = raw[name], 8
        while value in raw and hops:
            value, hops = raw[value], hops - 1
        if value.isdigit():
            out[name] = int(value)
    return out


def _numbers(text: str, prefix: str) -> Dict[str, int]:
    return {n: int(v) for n, v in re.findall(
        rf"^[ \t]*#[ \t]*define[ \t]+({prefix}\w+)[ \t]+(\d+)\b", text, re.M)}


_LABEL = re.compile(r"^(\w+)::?")
# What a block can end with without running on into the next one: a command that
# leaves, or plain data (a list of items or moves, a text).
_ENDS = re.compile(r"^\s*(?:(?:end|return|goto|step_end)\b|\.\w)")
_ALIGN = re.compile(r"^\s*\.(?:align|balign|p2align)\b")


def _blocks(root: str):
    """Every script block: label -> (words in it, file, next block or '')."""
    out = {}
    for folder, _dirs, files in os.walk(os.path.join(root, "data")):
        for name in sorted(files):
            if not name.endswith((".inc", ".s", ".pory")):
                continue
            path = os.path.join(folder, name)
            label, words, last = None, [], ""
            rel = os.path.relpath(path, root).replace("\\", "/")

            def close(follow):
                if label is not None:
                    runs_on = follow if not _ENDS.match(last) else ""
                    out[label] = (set(words), rel, runs_on)

            for line in read_source(path).splitlines():
                line = line.split("@", 1)[0]
                m = _LABEL.match(line)
                if m:
                    close(m.group(1))
                    label, words, last = m.group(1), [], ""
                    line = line[m.end():]
                if line.strip() and not _ALIGN.match(line):
                    words += re.findall(r"\w+", line)
                    last = line
            close("")
    return out


def find_sources(root: str, teaching: TeachingData) -> Sources:
    """Look through the scripts the game can actually reach (from a map's own
    objects, signs and triggers, or called from code) for machines given,
    sold or hidden, and for tutor moves taught."""
    found = Sources()
    if not root:
        return found
    blocks = _blocks(root)
    roots: Dict[str, Set[str]] = {}          # label -> maps that start it
    hidden: Dict[str, Set[str]] = {}         # item -> maps
    maps = os.path.join(root, "data", "maps")
    for folder, _dirs, files in os.walk(maps):
        if "map.json" not in files:
            continue
        try:
            data = json.loads(read_source(os.path.join(folder, "map.json")))
        except ValueError:
            continue
        name = str(data.get("name") or os.path.basename(folder))
        for group in ("object_events", "bg_events", "coord_events"):
            for ev in data.get(group) or []:
                if not isinstance(ev, dict):
                    continue
                if ev.get("script"):
                    roots.setdefault(str(ev["script"]), set()).add(name)
                if ev.get("item"):
                    hidden.setdefault(str(ev["item"]), set()).add(name)
        roots.setdefault(f"{name}_MapScripts", set()).add(name)
    tutor_no = _numbers(read_source(os.path.join(
        root, "include", "constants", "moves.h")), "MOVETUTOR_")
    if not tutor_no:
        tutor_no = _numbers(read_source(os.path.join(
            root, "include", "constants", "party_menu.h")), "TUTOR_MOVE_")
    tutors: Dict[str, Set[str]] = {}

    def taught(word, where) -> None:
        if word in tutor_no and tutor_no[word] < len(teaching.tutor_moves):
            tutors.setdefault(teaching.tutor_moves[tutor_no[word]],
                              set()).update(where)
        elif word.startswith("MOVETUTOR_") and \
                "MOVE_" + word[10:] in found.special:
            tutors.setdefault("MOVE_" + word[10:], set()).update(where)

    for move, sp in re.findall(
            r"case TUTOR_(MOVE_\w+):\s*if \(species == (SPECIES_\w+)\)",
            blank_comments(read_source(os.path.join(root, "src",
                                                    "party_menu.c")))):
        if move not in teaching.tutor_moves:
            found.special.setdefault(move, []).append(sp)

    # Labels the C code starts by itself, and tutor moves it hands out.
    for folder, _dirs, files in os.walk(os.path.join(root, "src")):
        for n in files:
            if n.endswith(".c"):
                text = read_source(os.path.join(folder, n))
                for word in set(re.findall(r"\b\w*Script\w*\b", text)):
                    if word in blocks:
                        roots.setdefault(word, set()).add("")
                for word in set(re.findall(r"\bMOVETUTOR_\w+", text)):
                    taught(word, {f"src/{n}"})

    # Spread every starting point over what it reaches.
    reach: Dict[str, Set[str]] = {}
    work = [(label, place) for label, places in roots.items()
            for place in places if label in blocks]
    while work:
        label, place = work.pop()
        seen = reach.setdefault(label, set())
        if place in seen:
            continue
        seen.add(place)
        words, _rel, follow = blocks[label]
        for word in words | ({follow} if follow else set()):
            if word in blocks:
                work.append((word, place))

    items_h = read_source(os.path.join(root, "include", "constants",
                                       "items.h"))
    alias = dict(re.findall(
        r"^[ \t]*#[ \t]*define[ \t]+(ITEM_\w+)[ \t]+(ITEM_\w+)", items_h,
        re.M))

    def base(item):
        hops = 8
        while item in alias and hops:
            item, hops = alias[item], hops - 1
        return item

    by_item = {base(m.item or "ITEM_" + m.code): m.code
               for m in teaching.machines}
    machines: Dict[str, Set[str]] = {}
    for item, places in hidden.items():
        code = by_item.get(base(item))
        if code:
            machines.setdefault(code, set()).update(
                f"{p} (hidden)" for p in places)
    for label, places in reach.items():
        words, rel, _follow = blocks[label]
        where = {p for p in places if p} or {rel}
        for word in words:
            if word.startswith("ITEM_"):
                code = by_item.get(base(word))
                if code:
                    machines.setdefault(code, set()).update(where)
            else:
                taught(word, where)
    found.machines = {k: sorted(v) for k, v in machines.items()}
    found.tutors = {k: sorted(v) for k, v in tutors.items()}
    return found


def build_rows(moves: Mapping[str, dict], species_moves: Mapping[str, list],
               teaching: TeachingData, sources: Optional[Sources],
               numbers: Mapping[str, int],
               name_of: Callable[[str], str],
               facts_of: Callable[[str], tuple],
               species: Optional[Iterable[str]] = None) -> List[MoveRow]:
    """One row per move, in move number order. *species* limits who counts
    (default: everyone with a learnset, without the unused slots)."""
    rows: Dict[str, MoveRow] = {}
    for move, info in moves.items():
        if move == "MOVE_NONE" or not isinstance(info, dict):
            continue
        _const, type_name, category = facts_of(move)
        rows[move] = MoveRow(
            move, numbers.get(move), name_of(move), type_name, category,
            info.get("power", ""), info.get("accuracy", ""),
            info.get("pp", ""))
    who = [sp for sp in (species if species is not None else species_moves)
           if _playable(sp)]
    for sp in dict.fromkeys(who):
        for e in species_moves.get(sp) or []:
            row = rows.get(e.get("move")) if isinstance(e, dict) else None
            if row is None:
                continue
            method = str(e.get("method") or "").upper()
            if method == "LEVEL":
                try:
                    level = int(e.get("value") or 0)
                except (TypeError, ValueError):
                    level = 0
                row.level_up.setdefault(sp, []).append(level)
                continue
            group = {"TM": row.machine_species, "HM": row.machine_species,
                     "TUTOR": row.tutor_species,
                     "EGG": row.egg_species}.get(method)
            if group is not None and sp not in group:
                group.append(sp)
    for m in teaching.machines:
        if m.move in rows:
            rows[m.move].machines.append(m.code)
            if sources:
                rows[m.move].machine_places += sources.machines.get(m.code, [])
    special = sources.special if sources else {}
    for mv, who_can in special.items():
        if mv in rows:
            rows[mv].tutor_species += [
                sp for sp in who_can if sp not in rows[mv].tutor_species]
    for mv in [*teaching.tutor_moves, *special]:
        if mv in rows:
            rows[mv].is_tutor_move = True
            if sources:
                rows[mv].tutor_places = list(sources.tutors.get(mv, []))
    for row in rows.values():
        if not row.species:
            row.status.add(NO_SPECIES)
        if not row.machines and not row.is_tutor_move:
            row.status.add(NO_TEACHER)
        if sources and row.machines and not row.machine_places:
            row.status.add(MACHINE_NOWHERE)
        if sources and row.is_tutor_move and not row.tutor_places:
            row.status.add(TUTOR_NOWHERE)
    return sorted(rows.values(), key=lambda r: (
        r.number is None, r.number or 0, r.move))


#: (title, value of a row) of the table and the report's first columns.
COLUMNS = (
    ("ID", lambda r: r.number if r.number is not None else ""),
    ("Move", lambda r: r.name),
    ("Type", lambda r: r.type),
    ("Category", lambda r: r.category),
    ("Power", lambda r: r.power),
    ("Accuracy", lambda r: r.accuracy),
    ("PP", lambda r: r.pp),
    ("Level-up", lambda r: len(r.level_up)),
    ("TM/HM", lambda r: len(r.machine_species)),
    ("Tutor", lambda r: len(r.tutor_species)),
    ("Egg", lambda r: len(r.egg_species)),
    ("All species", lambda r: len(r.species)),
    ("Machine", lambda r: r.machine_text),
    ("Tutor move", lambda r: r.tutor_text),
    ("Notes", lambda r: r.status_text),
)


def _plain(text) -> object:
    """A cell a spreadsheet will not take for a formula."""
    return "'" + text if isinstance(text, str) and text[:1] in "=+-@" \
        and len(text) > 1 else text


def to_csv(rows: Iterable[MoveRow], species_name: Callable[[str], str]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([t for t, _f in COLUMNS] + [
        "Constant", "Level-up species (levels)", "TM/HM species",
        "Tutor species", "Egg move species", "Machine found in",
        "Tutor found in"])
    for r in rows:
        w.writerow([_plain(f(r)) for _t, f in COLUMNS] + [
            r.move,
            "; ".join(f"{species_name(sp)} ({', '.join(map(str, lv))})"
                      for sp, lv in r.level_up.items()),
            *("; ".join(species_name(sp) for sp in group) for group in (
                r.machine_species, r.tutor_species, r.egg_species)),
            "; ".join(r.machine_places), "; ".join(r.tutor_places)])
    return out.getvalue()


def to_json(rows: Iterable[MoveRow]) -> str:
    return json.dumps({"schema": "porysuite-z.move-distribution",
                       "schema_version": 1, "moves": [{
                           "id": r.number, "move": r.move, "name": r.name,
                           "type": r.type, "category": r.category,
                           "power": r.power, "accuracy": r.accuracy,
                           "pp": r.pp, "level_up": r.level_up,
                           "tm_hm_species": r.machine_species,
                           "tutor_species": r.tutor_species,
                           "egg_species": r.egg_species,
                           "unique_species": len(r.species),
                           "machines": r.machines,
                           "machine_found_in": r.machine_places,
                           "tutor_move": r.is_tutor_move,
                           "tutor_found_in": r.tutor_places,
                           "notes": sorted(r.status)} for r in rows]},
                      indent=1, ensure_ascii=False)
