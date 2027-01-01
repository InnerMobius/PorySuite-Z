"""Which automatic trainer movesets a learnset change alters.

A trainer party without a move list of its own gets each monster's last
level-up moves when the battle starts, so editing a learnset silently
changes trainers all over the game. This module works out those movesets
for two sets of learnsets and lists the party members that differ. Read
only, no Qt.

The rule is pokefirered's ``GiveBoxMonInitialMoveset``: walk the level-up
list from the top, stop at the first move above the monster's level, skip a
move it already knows, and drop the oldest when all slots are full. Whatever
cannot be worked out (a level written as a formula, a species without a
learnset) is reported, never guessed.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from core.move_distribution import _plain as plain_cell

__all__ = ["Learnsets", "Member", "Report", "automatic_moves", "analyse",
           "learnsets_from_document", "learnsets_from_entries",
           "moves_per_mon", "to_csv", "to_json"]

#: species -> its level-up list, [(level, move)] in the game's order
Learnsets = Dict[str, List[Tuple[int, str]]]


def moves_per_mon(root: str) -> int:
    """How many moves a monster knows at once in this project."""
    try:
        with open(os.path.join(root, "include", "constants", "global.h"),
                  encoding="utf-8", errors="replace") as fh:
            m = re.search(r"^\s*#define\s+MAX_MON_MOVES\s+(\d+)", fh.read(),
                          re.M)
    except OSError:
        m = None
    return int(m.group(1)) if m else 4


def learnsets_from_document(doc: Mapping) -> Learnsets:
    """The level-up lists of a species data export."""
    return {sp: [(e["level"], e.get("move"))
                 for e in rec["level_up_moves"]
                 if isinstance(e, Mapping) and isinstance(e.get("level"), int)]
            for sp, rec in (doc.get("species") or {}).items()
            if isinstance(rec.get("level_up_moves"), list)}


def learnsets_from_entries(species_moves: Optional[Mapping]) -> Learnsets:
    """The level-up lists of the editor's own learnset data."""
    return {sp: [(e["value"], e.get("move")) for e in entries
                 if isinstance(e, Mapping)
                 and str(e.get("method") or "").upper() == "LEVEL"
                 and isinstance(e.get("value"), int)]
            for sp, entries in (species_moves or {}).items()
            if isinstance(entries, list)}


def automatic_moves(level_up: Iterable[Tuple[int, str]], level: int,
                    slots: int = 4) -> List[str]:
    """The moves the game gives a monster of *level* by itself."""
    known: List[str] = []
    for at, move in level_up:
        if at > level:
            break
        if move in known:
            continue
        if len(known) >= slots:
            known.pop(0)
        known.append(move)
    return known


@dataclass
class Member:
    trainer: str                # TRAINER_ constant
    trainer_name: str
    party: str                  # the party's symbol
    slot: int                   # 1 = sent out first
    species: str
    level: Optional[int]
    before: Optional[List[str]] = None
    after: Optional[List[str]] = None
    problem: str = ""           # why it could not be worked out

    @property
    def changed(self) -> bool:
        return not self.problem and self.before != self.after

    @property
    def same_moves(self) -> bool:
        """Only the order of the moves differs."""
        return self.changed and set(self.before) == set(self.after)

    @property
    def lost(self) -> List[str]:
        return [m for m in self.before or [] if m not in (self.after or [])]

    @property
    def gained(self) -> List[str]:
        return [m for m in self.after or [] if m not in (self.before or [])]


@dataclass
class Report:
    members: List[Member] = field(default_factory=list)
    trainers: int = 0           # trainers with a party
    automatic: int = 0          # of those, with at least one automatic moveset
    own_moves: int = 0          # party members with a move list of their own
    missing_parties: List[str] = field(default_factory=list)

    @property
    def changed(self) -> List[Member]:
        return [m for m in self.members if m.changed]

    @property
    def changed_trainers(self) -> List[str]:
        return list(dict.fromkeys(m.trainer for m in self.changed))

    @property
    def problems(self) -> List[Member]:
        return [m for m in self.members if m.problem]


def _level(text) -> Optional[int]:
    try:
        return int(str(text).strip(), 0)
    except ValueError:
        return None


def _party_symbol(party) -> Optional[str]:
    """The array named by ``.party = MACRO(sParty_X)`` or ``= {.. sParty_X}``."""
    found = re.findall(r"\w+", str(party or ""))
    return found[-1] if found and found[-1] not in ("0", "NULL") else None


def analyse(before: Learnsets, after: Learnsets, trainers: Mapping[str, Mapping],
            parties: Mapping[str, Mapping],
            trainer_name: Callable[[str], str] = str,
            slots: int = 4) -> Report:
    """Every automatic moveset of every trainer, with *before* and *after*.

    *parties*: ``{symbol: {"members": [{"species", "lvl", "moves"?}]}}``, as
    the Trainers tab reads them. A member with a ``moves`` list keeps its own
    moves and is only counted."""
    rep = Report()
    for const, rec in trainers.items():
        symbol = _party_symbol((rec or {}).get("party"))
        if symbol is None:
            continue
        party = parties.get(symbol)
        if party is None:
            rep.missing_parties.append(const)
            continue
        rep.trainers += 1
        automatic = False
        for slot, mon in enumerate(party.get("members") or [], 1):
            if mon.get("moves"):
                rep.own_moves += 1
                continue
            automatic = True
            species = mon.get("species") or ""
            level = _level(mon.get("lvl"))
            m = Member(const, trainer_name(const), symbol, slot, species,
                       level)
            if level is None:
                m.problem = f"its level is written as “{mon.get('lvl')}”"
            elif species not in before and species not in after:
                m.problem = "its species has no learnset in the data"
            elif species not in before:
                m.problem = "its species is not in the older data"
            elif species not in after:
                m.problem = "its species is not in the newer data"
            else:
                m.before = automatic_moves(before[species], level, slots)
                m.after = automatic_moves(after[species], level, slots)
            rep.members.append(m)
        rep.automatic += automatic
    return rep


def to_csv(members: Iterable[Member], species_name: Callable[[str], str],
           move_name: Callable[[str], str]) -> str:
    def moves(values):
        return ", ".join(move_name(v) for v in values or [])
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Trainer", "Constant", "Party", "Slot", "Species", "Level",
                "Moves before", "Moves after", "Lost", "Gained", "Note"])
    for m in members:
        w.writerow([plain_cell(c) for c in (
            m.trainer_name, m.trainer, m.party, m.slot,
            species_name(m.species), "" if m.level is None else m.level,
            moves(m.before), moves(m.after), moves(m.lost), moves(m.gained),
            m.problem or ("new order only" if m.same_moves else ""))])
    return out.getvalue()


def to_json(rep: Report, members: Iterable[Member]) -> str:
    return json.dumps({
        "schema": "porysuite-z.trainer-moveset-impact", "schema_version": 1,
        "trainers": rep.trainers, "trainers_with_automatic_moves":
            rep.automatic,
        "trainers_changed": len(rep.changed_trainers),
        "members_with_their_own_moves": rep.own_moves,
        "trainers_without_a_readable_party": rep.missing_parties,
        "members": [{
            "trainer": m.trainer, "trainer_name": m.trainer_name,
            "party": m.party, "slot": m.slot, "species": m.species,
            "level": m.level, "before": m.before, "after": m.after,
            "changed": m.changed, "problem": m.problem or None}
            for m in members]}, indent=1, ensure_ascii=False)
