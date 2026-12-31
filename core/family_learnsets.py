"""core/family_learnsets.py — Family Balance Assistant, phase 4: learnsets
and move compatibility across a balancing family.

* ``level_up_grid`` lays the members' level-up moves side by side, one row
  per learning slot, with each move's relation to the previous stage
  (shared, learned later or earlier, new) and the moves a member no longer
  learns.
* ``level_up_warnings`` and ``reuse_entries`` serve the family designer
  (``core/family_designer.py``), which builds a whole family's level-up
  moves from its first stage.
* The compatibility helpers (``current_sets``, ``inherit``, ``matrix_rows``,
  ``matrix_suggestions``) back the TM/HM, tutor and egg-move tables: tick
  cells, inherit from the parent, fill a row or a column, then review.

Everything produces ``family_balance.Suggestion`` objects for the learnset
fields, so the ticked ones go through ``family_balance.build_document`` and
the species JSON import path like the other suggestions. Entries that stay
keep their stored objects (and any extra keys) exactly. Pure logic, no Qt.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple

from core import family_balance as fb

KIND_TMHM = fb.F_TMHM
KIND_TUTOR = fb.F_TUTOR
KIND_EGG = fb.F_EGG

REL_SAME = "same"          # the previous stage learns it at the same level
REL_LATER = "later"        # ... at a lower level
REL_EARLIER = "earlier"    # ... at a higher level
REL_NEW = "new"            # no previous stage learns it by level-up
REL_NONE = ""              # first stage


@dataclass
class Limits:
    """What the open project allows (from ``species_json.ProjectFacts``).
    ``None`` means "could not be read": nothing is refused for it here, the
    import check still applies."""
    max_level: Optional[int] = None
    max_level_up_moves: Optional[int] = None
    egg_moves_max: Optional[int] = None
    machines: Dict[str, str] = field(default_factory=dict)   # TM01 -> move
    tutor_table: List[str] = field(default_factory=list)
    tutor_readable: bool = True     # False: the project has no tutor table
    level_up_species: Optional[Set[str]] = None
    tmhm_species: Optional[Set[str]] = None
    tutor_species: Optional[Set[str]] = None


def limits_from_facts(facts) -> Limits:
    def num(v):
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    hi = num(facts.max_level)
    cap = num(getattr(facts, "level_up_level_max", None))
    if hi is not None and cap is not None:
        hi = min(hi, cap)
    return Limits(
        max_level=hi,
        max_level_up_moves=num(facts.max_level_up_moves),
        egg_moves_max=num(facts.egg_moves_array_count),
        machines=dict(facts.machines),
        tutor_table=list(facts.tutor_table),
        tutor_readable=bool(getattr(facts, "tutor_readable", True)),
        level_up_species=set(facts.level_up_species) or None,
        tmhm_species=set(facts.tmhm_species) or None,
        tutor_species=set(facts.tutor_species) or None)


def _lvl(v) -> Optional[int]:
    return fb._num(v)


def level_pairs(groups: Mapping) -> List[Tuple[Optional[int], str]]:
    out = []
    for o in groups.get("level_up_moves") or []:
        if isinstance(o, dict):
            out.append((_lvl(o.get("level")), str(o.get("move"))))
    return out


def entry_index(entries: Sequence, level: Optional[int], move: str,
                nth: int = 0) -> int:
    """Index in a ``level_up_moves`` list of the *nth* entry learning *move*
    at *level*; -1 when there is none."""
    seen = 0
    for i, o in enumerate(entries or []):
        if isinstance(o, dict) and str(o.get("move")) == move \
                and _lvl(o.get("level")) == level:
            if seen == nth:
                return i
            seen += 1
    return -1


def _sorted_by_level(entries: List) -> List:
    """Ascending by level, keeping the order of equal levels (the game
    learns a level's moves in list order). A list with an unreadable level
    is left in its order: there is nothing safe to sort it by."""
    if any(not isinstance(o, dict) or _lvl(o.get("level")) is None
           for o in entries):
        return entries
    return sorted(entries, key=lambda o: _lvl(o.get("level")))


def edit_entries(entries: Sequence, index: int, *, level: Optional[int] = None,
                 move: Optional[str] = None, remove: bool = False) -> List:
    """A copy of a ``level_up_moves`` list with one entry changed or
    removed. Every other entry, and every other key of the changed one, is
    kept as it is."""
    out = [copy.deepcopy(o) for o in (entries or [])]
    if not 0 <= index < len(out):
        raise IndexError("no such level-up entry")
    if remove:
        del out[index]
        return out
    entry = out[index]
    if move is not None:
        entry["move"] = move
    if level is not None and _lvl(entry.get("level")) != level:
        entry["level"] = level
        out = _sorted_by_level(out)
    return out


def add_entry(entries: Sequence, level: int, move: str) -> List:
    """A copy of a ``level_up_moves`` list with ``{level, move}`` added
    after the last entry at or below *level*."""
    out = [copy.deepcopy(o) for o in (entries or [])]
    at = len(out)
    for i, o in enumerate(out):
        lv = _lvl(o.get("level")) if isinstance(o, dict) else None
        if lv is not None and lv > level:
            at = i
            break
    out.insert(at, {"level": int(level), "move": move})
    return out


def _first_level(pairs) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for lvl, mv in pairs:
        if lvl is not None and (mv not in out or lvl < out[mv]):
            out[mv] = lvl
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Level-up comparison
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class GridCell:
    move: str
    level: Optional[int]
    relation: str = REL_NONE
    note: str = ""


@dataclass
class LevelUpGrid:
    rows: List[Tuple[str, Dict[str, GridCell]]]   # (level label, cells)
    lost: Dict[str, List[str]]                    # member -> moves dropped


def level_up_grid(view: "fb.FamilyView") -> LevelUpGrid:
    """One row per learning slot: a level with three moves for some member
    gets three rows, so every cell holds one move."""
    per = {m: level_pairs(view.groups[m]) for m in view.members}
    slots: Dict[object, int] = {}
    for m, pairs in per.items():
        count: Dict[object, int] = {}
        for lvl, _mv in pairs:
            k = lvl if lvl is not None else "?"
            count[k] = count.get(k, 0) + 1
        for k, n in count.items():
            slots[k] = max(slots.get(k, 0), n)
    order = sorted(slots, key=lambda k: (k == "?", k if k != "?" else 0))
    rows: List[Tuple[str, Dict[str, GridCell]]] = []
    lost: Dict[str, List[str]] = {}
    firsts = {m: _first_level(p) for m, p in per.items()}
    for m in view.members:
        mine = {mv for _l, mv in per[m]}
        gone = []
        for p in view.parents[m]:
            gone += [mv for mv in firsts[p] if mv not in mine
                     and mv not in gone]
        lost[m] = gone
    for k in order:
        for i in range(slots[k]):
            cells: Dict[str, GridCell] = {}
            for m in view.members:
                here = [(lvl, mv) for lvl, mv in per[m]
                        if (lvl if lvl is not None else "?") == k]
                if i >= len(here):
                    continue
                lvl, mv = here[i]
                cell = GridCell(mv, lvl)
                pars = view.parents[m]
                if pars:
                    known = [(view.name(p), firsts[p][mv]) for p in pars
                             if mv in firsts[p]]
                    if not known:
                        cell.relation = REL_NEW
                        cell.note = ("New in this stage: no previous stage "
                                     "learns it by level-up.")
                    else:
                        # A move known from the start and learned again
                        # later has two levels: compare like with like.
                        known = [
                            (view.name(p), pl) for p in pars
                            for pl, x in per[p] if x == mv and pl is not None
                            and lvl is not None and (pl > 1) == (lvl > 1)
                        ] or known
                        who, pl = min(known, key=lambda x: x[1])
                        if lvl is None or pl == lvl:
                            cell.relation = REL_SAME
                            cell.note = f"{who} learns it at the same level."
                        elif pl < lvl:
                            cell.relation = REL_LATER
                            cell.note = (f"Learned later: {who} learns it "
                                         f"at {pl}.")
                        else:
                            cell.relation = REL_EARLIER
                            cell.note = (f"Learned earlier: {who} learns it "
                                         f"at {pl}.")
                cells[m] = cell
            rows.append((str(k), cells))
    return LevelUpGrid(rows, lost)


# ─────────────────────────────────────────────────────────────────────────────
# Level-up helpers for the family designer
# ─────────────────────────────────────────────────────────────────────────────

def evolution_level(network, parent: str, child: str) -> Optional[int]:
    """The level a level-based evolution row from *parent* to *child* uses,
    or None (stone, trade, friendship ...)."""
    ln = network.link(parent, child)
    for method, param in (ln.methods if ln is not None else []):
        if "LEVEL" in str(method) and fb._num(param) is not None:
            return fb._num(param)
    return None


def level_up_warnings(pairs: Sequence[Tuple[Optional[int], str]],
                      limits: Optional[Limits] = None,
                      clamped: int = 0) -> List[str]:
    """What is worth knowing about a level-up list before applying it. None
    of these block applying, and nothing is ever cut from the list.

    ``MAX_LEVEL_UP_MOVES`` is not a limit on the list: levelling up and a new
    Pokémon's starting moves read the whole list (up to its end marker). It
    sizes only the Move Relearner's list and the daycare's copy of a
    parent's level-up moves, which stop after that many entries."""
    limits = limits or Limits()
    out: List[str] = []
    if not pairs:
        out.append("No level-up moves at all: it will know no moves when "
                   "caught or given (the game fills in nothing).")
    cap = limits.max_level_up_moves
    if cap is not None and len(pairs) > cap:
        out.append(
            f"{len(pairs)} moves, more than MAX_LEVEL_UP_MOVES ({cap}). "
            f"Levelling up and the starting moves still use all of them; "
            f"only the Move Relearner and breeding read just the first "
            f"{cap}, so the last {len(pairs) - cap} are missing there.")
    # A move known at level 1 and learned again later is vanilla practice
    # (an evolved form lists its previous stage's first moves at level 1),
    # so only repeats after the starting moves are mentioned.
    seen: Dict[str, Optional[int]] = {}
    twice = []
    for lvl, mv in pairs:
        if lvl is not None and lvl <= 1:
            continue
        if mv in seen and mv not in twice:
            twice.append(mv)
        seen.setdefault(mv, lvl)
    for mv in twice:
        lv = [str(lvl) for lvl, m in pairs
              if m == mv and (lvl is None or lvl > 1)]
        out.append(f"Learns {fb.move_name(mv)} more than once (levels "
                   f"{', '.join(lv)}).")
    if clamped:
        out.append(f"{clamped} move(s) came out above the highest level "
                   f"({limits.max_level}) and were set to it.")
    if limits.max_level is not None:
        high = [mv for lvl, mv in pairs
                if lvl is not None and lvl > limits.max_level]
        if high:
            out.append(f"{len(high)} move(s) are above the highest level "
                       f"({limits.max_level}) and could never be learned.")
    return out


def reuse_entries(cur_objs: List, pairs: List[Tuple[int, str]]) -> List:
    """Public name for :func:`_reuse` (the preview's hand edits)."""
    return _reuse(cur_objs, pairs)


def _reuse(cur_objs: List, pairs: List[Tuple[int, str]]) -> List:
    """Objects for *pairs*, reusing the member's stored object for a pair it
    already has (extra keys kept)."""
    pool = list(cur_objs)
    out = []
    for lvl, mv in pairs:
        hit = next((o for o in pool if isinstance(o, dict)
                    and _lvl(o.get("level")) == lvl
                    and str(o.get("move")) == mv), None)
        if hit is not None:
            pool.remove(hit)
            out.append(hit)
        else:
            out.append({"level": lvl, "move": mv})
    return out


# ─────────────────────────────────────────────────────────────────────────────
# TM/HM, tutor and egg-move compatibility
# ─────────────────────────────────────────────────────────────────────────────

def current_sets(view: "fb.FamilyView", kind: str) -> Dict[str, Set[str]]:
    """member -> the moves it has for *kind* (the move constant is the key
    for TM/HM too)."""
    return {m: {str(o.get("move")) for o in view.groups[m].get(kind) or []
                if isinstance(o, dict)} for m in view.members}


def matrix_rows(kind: str, limits: Limits,
                sets: Mapping[str, Set[str]]) -> List[str]:
    """The moves to show: every TM/HM or tutor move the project defines
    (plus any a member has that the table lacks), or every egg move a member
    has."""
    present = [mv for s in sets.values() for mv in sorted(s)]
    if kind == KIND_TMHM:
        def key(mach):
            return (mach[:2] != "TM", int(mach[2:]) if mach[2:].isdigit()
                    else 0)
        base = [limits.machines[k] for k in sorted(limits.machines, key=key)]
    elif kind == KIND_TUTOR:
        base = list(limits.tutor_table)
    else:
        base = []
    rows = list(dict.fromkeys(base))
    rows += sorted({mv for mv in present if mv not in rows})
    return rows


def machine_of(move: str, limits: Limits) -> str:
    for mach, mv in limits.machines.items():
        if mv == move:
            return mach
    return ""


def available(kind: str, member: str, limits: Limits) -> bool:
    table = {KIND_TMHM: limits.tmhm_species,
             KIND_TUTOR: limits.tutor_species}.get(kind)
    return table is None or member in table


def inherit(sets: Dict[str, Set[str]], view: "fb.FamilyView",
            member: str) -> Set[str]:
    """*member*'s moves plus every move its parents have."""
    out = set(sets.get(member, set()))
    for p in view.parents.get(member, []):
        out |= sets.get(p, set())
    return out


def inherit_down(sets: Dict[str, Set[str]], view: "fb.FamilyView"
                 ) -> Dict[str, Set[str]]:
    """Every member inherits from its parents, stage by stage, so a move
    reaches the whole line below the member that has it."""
    out = {m: set(v) for m, v in sets.items()}
    for m in sorted(view.members, key=lambda x: view.stages[x]):
        out[m] = inherit(out, view, m)
    return out


def matrix_suggestions(view: "fb.FamilyView", kind: str,
                       staged: Mapping[str, Set[str]], limits: Limits,
                       reason: str = "", config=None
                       ) -> Tuple[List["fb.Suggestion"], List["fb.Skipped"]]:
    """One suggestion per member whose staged set differs from its data.
    Kept entries keep their stored objects and order; additions follow in
    table order."""
    rows = matrix_rows(kind, limits, staged)
    out: List[fb.Suggestion] = []
    skipped: List[fb.Skipped] = []
    cur = current_sets(view, kind)
    for m in view.members:
        want = staged.get(m, cur[m])
        if want == cur[m]:
            continue
        if config is not None and config.is_intentional(m, kind):
            skipped.append(fb.Skipped(m, kind, "Marked as an intentional "
                                               "difference."))
            continue
        if kind == KIND_TUTOR and not limits.tutor_readable:
            skipped.append(fb.Skipped(m, kind, "This project's tutor move "
                                      "table could not be read."))
            continue
        if not available(kind, m, limits):
            skipped.append(fb.Skipped(m, kind, "It has no entry in the "
                                      "game's table for these moves."))
            continue
        objs = list(view.groups[m].get(kind) or [])
        after = [o for o in objs if not isinstance(o, dict)
                 or str(o.get("move")) in want]
        have = {str(o.get("move")) for o in after if isinstance(o, dict)}
        for mv in [r for r in rows if r in want] + sorted(want - set(rows)):
            if mv in have:
                continue
            if kind == KIND_TMHM:
                mach = machine_of(mv, limits)
                if not mach:
                    skipped.append(fb.Skipped(m, kind, f"No TM or HM teaches "
                                              f"{fb.move_name(mv)}."))
                    continue
                after.append({"machine": mach, "move": mv})
            else:
                after.append({"move": mv})
        if kind == KIND_EGG and limits.egg_moves_max is not None \
                and len(after) > limits.egg_moves_max:
            skipped.append(fb.Skipped(m, kind, f"{len(after)} egg moves; the "
                                      f"game reads at most "
                                      f"{limits.egg_moves_max}."))
            continue
        if after != objs:
            out.append(fb.Suggestion(m, kind, objs, after,
                                     f"{view.name(m)}: {reason or 'your edits in the table'}."))
    return out, skipped


def describe_vanilla(profiles, kind: str) -> str:
    """The vanilla basis shown beside the compatibility tools."""
    if kind == KIND_TMHM:
        a, b = profiles.tmhm_superset
        return (f"In vanilla FireRed an evolution keeps every TM/HM of the "
                f"stage before it in {a} of {b} evolutions.")
    if kind == KIND_TUTOR:
        a, b = profiles.tutor_superset
        return (f"In vanilla FireRed an evolution keeps every tutor move of "
                f"the stage before it in {a} of {b} evolutions.")
    n = profiles.egg_move_holders
    later = len(profiles.egg_moves_on_evolved)
    return (f"In vanilla FireRed egg moves sit on the first stage: "
            f"{n - later} of {n} species with egg moves are first stages "
            f"(an egg hatches into the first stage).")


# ── the game's level-up table ────────────────────────────────────────────

def point_learnset_at(text: str, species: str, symbol: str,
                      eol: str = "\n") -> Optional[str]:
    """``level_up_learnset_pointers.h`` with *species*' row naming *symbol*:
    the row is changed in place, or added at the end of the table when there
    is none. ``None`` when that cannot be done safely (no table, or several
    rows for the species, e.g. one per game version)."""
    # Comments blanked at the same length, so positions match *text*.
    code = re.sub(r"//[^\n]*|/\*.*?\*/",
                  lambda m: re.sub(r"[^\n]", " ", m.group(0)), text,
                  flags=re.S)
    head = re.search(r"\bgLevelUpLearnsets\s*\[[^\]]*\]\s*=\s*\{", code)
    end = code.find("}", head.end()) if head else -1
    if end < 0:
        return None
    rows = list(re.finditer(rf"\[\s*{re.escape(species)}\s*\]\s*=\s*(\w+)",
                            code[:end]))
    if len(rows) > 1:
        return None
    if rows:
        return text[:rows[0].start(1)] + symbol + text[rows[0].end(1):]
    last = len(code[:end].rstrip())
    line = code[code.rfind("\n", 0, last) + 1:last].lstrip()
    if code[last - 1] not in ",{" and not line.startswith("#"):
        text = text[:last] + "," + text[last:]
        end += 1
    at = text.rfind("\n", 0, end) + 1
    if text[at:end].strip():                 # "}" shares a line with a row
        at = end
    return text[:at] + f"    [{species}] = {symbol},{eol}" + text[at:]
