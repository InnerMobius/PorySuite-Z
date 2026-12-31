"""core/family_designer.py — design a whole evolutionary family's level-up
moves from its first stage, the way vanilla FireRed families are built.

How a family is designed
------------------------
* The **foundation** (each member with no earlier stage in the family) starts
  from its own learnset in the open project, unsaved edits included. It is a
  fully editable column.
* Every later stage is **generated from its immediate parent's proposed
  list** — never from its own existing learnset, which may be unrelated
  placeholder moves — through that evolution's **link plan**: a pattern and
  its settings. Each link of a family can follow a different pattern.
* The user's changes are **operations** (add, remove, replace, reschedule)
  kept per species. Each either passes on to the later stages or stays on
  that species. They are re-applied every time the family is regenerated, so
  editing the foundation or an intermediate stage flows down without losing
  deliberate overrides. An operation that no longer finds its move is kept
  and reported, never dropped.

Patterns (from the Phase 1 research of vanilla's 184 evolutions,
``core.family_profiles``):

* ``progressive`` — the parent's moves; moves after a starting level come
  later by the delay factor: ``start + (level − start) × factor``. The start
  is the evolution level; an evolution without one (stone, trade, friendship)
  starts at level 1, so its whole list comes later — it can happen at any
  level, and a made-up start left every earlier move the same as the
  parent's. A "latest level" (default: the
  level by which 9 in 10 vanilla Pokémon of that stage learn their last
  move) lowers the factor for that link when the delay would go past it;
  one the parent's own list already reaches is passed over. Moves a delay
  would push past the highest level are stacked at the end (…, 99, 100).
* ``identical`` — the parent's moves at the parent's levels.
* ``parallel`` — for branches: every evolution of one Pokémon set to
  parallel gets ONE shared list, built from that Pokémon with one shared set
  of settings (by default its levels unchanged, like Eevee's evolutions), so
  the branches stay level-for-level aligned; each branch then replaces or
  adds moves of its own. Never a default: the user chooses it (branching
  alone does not imply a shared progression).
* ``split`` — the parent's moves up to the evolution; after it the levels
  stay and the moves are the evolution's own (Nincada's evolutions).
* ``own_late`` / ``keep_last`` — a level-1 starting set with one move of its
  own, then two late moves of its own (Politoed) / the parent's last move
  (Vileplume).
* ``restricted`` — a small starting set at level 1 (the last moves the
  parent knows by a level) plus, optionally, the parent's moves from a
  late level.
* ``metamorphic`` — an independent list: the stage's own learnset (or an
  empty one), which its own evolutions then build on.

Moves of an evolution's own are never invented: ``FamilyDesign.open_slots``
lists where its style has them, for the user to pick.

Vanilla supplies numbers and structure only (the delay factor, the default
pattern per evolution method, how many level-1 moves evolved forms keep,
typical evolution levels). Every move in a proposal comes from the open
project's foundation learnset, the project's own move list or the user's
choices — never from the species that occupied a slot in vanilla, and never
guessed from a creature's name.

Pure logic, no Qt.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core import family_balance as fb
from core import family_learnsets as fl

# The patterns are the ones the Phase 1 research classifies vanilla's
# evolutions into (``core.family_profiles.classify_learnset_edge``).
# Every evolution starts as Progressive (``DEFAULT_PATTERN``); the others
# are the user's choices, whatever the evolution method or the branching.
from core.family_profiles import (  # noqa: E402
    PATTERN_IDENTICAL, PATTERN_METAMORPHIC, PATTERN_PARALLEL,
    PATTERN_PROGRESSIVE, PATTERN_RESTRICTED)

# Finer styles, found by comparing vanilla's branching families
# (2026-12-29); the research classes above lump them together.
#: Nincada -> Ninjask / Shedinja: the parent's list up to the evolution, then
#: every later slot holds a move of its own
PATTERN_SPLIT = "split"
#: Poliwhirl -> Politoed / Poliwrath: a level-1 set (one move its own) and
#: two late moves of its own
PATTERN_OWN_LATE = "own_late"
#: Gloom -> Vileplume / Bellossom: a level-1 set (one move its own) and the
#: parent's last move
PATTERN_KEEP_LAST = "keep_last"

PATTERNS = (PATTERN_PROGRESSIVE, PATTERN_IDENTICAL, PATTERN_PARALLEL,
            PATTERN_SPLIT, PATTERN_OWN_LATE, PATTERN_KEEP_LAST,
            PATTERN_RESTRICTED, PATTERN_METAMORPHIC)
#: the styles that stop after a level-1 starting set and at most a few moves
SMALL_PATTERNS = (PATTERN_RESTRICTED, PATTERN_OWN_LATE, PATTERN_KEEP_LAST)
#: every evolution's starting progression (the owner's decision, 2026-12-28:
#: an evolution method is not a learnset design; people change the rest)
DEFAULT_PATTERN = PATTERN_PROGRESSIVE
#: the patterns whose list is the parent's, possibly delayed
DELAYED_PATTERNS = (PATTERN_PROGRESSIVE, PATTERN_PARALLEL)
#: each style by its best-known vanilla example …
PATTERN_LABELS = {
    PATTERN_PROGRESSIVE: "Progressive: same moves, learned later",
    PATTERN_IDENTICAL: "Identical: same moves, same levels",
    PATTERN_PARALLEL: "Eevee style: same levels, mostly own moves",
    PATTERN_SPLIT: "Nincada style: own moves after evolving",
    PATTERN_OWN_LATE: "Politoed style: few moves, then 2 late ones",
    PATTERN_KEEP_LAST: "Vileplume style: few moves, then the last one",
    PATTERN_RESTRICTED: "Raichu style: few moves, then no more",
    PATTERN_METAMORPHIC: "Hitmonlee style: a separate list",
}
#: … and in short, for the narrow columns
PATTERN_SHORT = {
    PATTERN_PROGRESSIVE: "Progressive",
    PATTERN_IDENTICAL: "Identical",
    PATTERN_PARALLEL: "Eevee",
    PATTERN_SPLIT: "Nincada",
    PATTERN_OWN_LATE: "Politoed",
    PATTERN_KEEP_LAST: "Vileplume",
    PATTERN_RESTRICTED: "Raichu",
    PATTERN_METAMORPHIC: "Hitmonlee",
}

# Where an entry of a proposal came from.
SRC_FOUNDATION = "foundation"    # the foundation's own learnset
SRC_INHERITED = "inherited"      # the parent's move at the parent's level
SRC_DELAYED = "delayed"          # the parent's move, later by the pattern
SRC_EARLIER = "earlier"          # … or earlier, to end by the latest level
SRC_RELEARN = "relearn"          # a level-1 relearning entry
SRC_START = "start"              # restricted: the level-1 starting set
SRC_INDEPENDENT = "independent"  # metamorphic: the stage's own list
SRC_KEPT = "kept"                # a move it learns now, kept beside the rest
SRC_ADDED = "added"              # added by the user
SRC_REPLACED = "replaced"        # replaced by the user
SRC_RESCHEDULED = "rescheduled"  # level set by the user

# Operations.
OP_ADD = "add"
OP_REMOVE = "remove"
OP_REPLACE = "replace"
OP_LEVEL = "level"


#: the parent's move, at whatever level the settings put it
_MOVED = (SRC_INHERITED, SRC_DELAYED, SRC_EARLIER)


@dataclass
class Entry:
    level: int
    move: str
    source: str
    #: plain-language note (``"was Lv 20 in Bulbasaur"``)
    note: str = ""
    #: for a replacement: the move it replaced; for a delay: the parent's
    #: level
    was: object = None

    @property
    def pair(self) -> Tuple[int, str]:
        return (self.level, self.move)


@dataclass(frozen=True)
class Slot:
    """A place where the style gives an evolution a move of its own and the
    user has not picked one yet: *move* is the parent's move still there, or
    "" for a move to add. A hint, never a requirement."""
    level: int
    move: str = ""


@dataclass
class Op:
    """One change the user made to a species' list."""
    kind: str
    move: str
    new_move: str = ""
    level: int = 0
    #: True: the later stages inherit the change; False: this species only
    propagate: bool = True

    def to_dict(self) -> Dict:
        d = {"op": self.kind, "move": self.move,
             "propagate": self.propagate}
        if self.new_move:
            d["new_move"] = self.new_move
        if self.kind in (OP_ADD, OP_LEVEL):
            d["level"] = self.level
        return d

    @classmethod
    def from_dict(cls, d) -> Optional["Op"]:
        if not isinstance(d, dict):
            return None
        kind, move = d.get("op"), d.get("move")
        if kind not in (OP_ADD, OP_REMOVE, OP_REPLACE, OP_LEVEL) \
                or not isinstance(move, str):
            return None
        level = d.get("level", 0)
        if not isinstance(level, int) or isinstance(level, bool):
            return None
        new = d.get("new_move", "")
        if kind == OP_REPLACE and not (isinstance(new, str) and new):
            return None
        return cls(kind, move, new if isinstance(new, str) else "", level,
                   bool(d.get("propagate", True)))

    def describe(self, name=fb.move_name) -> str:
        where = "" if self.propagate else " (this Pokémon only)"
        if self.kind == OP_ADD:
            return f"Add {name(self.move)} at Lv {self.level}{where}"
        if self.kind == OP_REMOVE:
            return f"Remove {name(self.move)}{where}"
        if self.kind == OP_REPLACE:
            return (f"Replace {name(self.move)} with "
                    f"{name(self.new_move)}{where}")
        return f"Move {name(self.move)} to Lv {self.level}{where}"


@dataclass
class LinkPlan:
    """How one evolution's list is built from its parent's."""
    parent: str
    child: str
    pattern: str = PATTERN_PROGRESSIVE
    #: the evolution's own level; None for one without (stone, trade, …)
    evolution_level: Optional[int] = None
    #: progressive / parallel: moves after this level are delayed (starts as
    #: the evolution level, or 1 = every move)
    delay_after: int = 1
    #: the small styles: the starting set is what the parent knows by this
    #: level; Nincada style: the moves after it are the evolution's own
    known_by: int = 1
    factor: float = 1.53
    #: how many of the parent's first moves the evolved form knows at level 1
    relearn: int = 4
    #: the small styles: the size of the level-1 starting set (Politoed and
    #: Vileplume style: one of them is the evolution's own)
    start_count: int = 4
    #: restricted: also keep the parent's moves from this level (0 = none)
    late_from: int = 0
    #: metamorphic: start from the stage's current learnset (else empty)
    from_current: bool = True
    #: progressive / parallel: the latest level a delayed move may land on
    #: (0 = no limit). When the delay would go past it, this link's factor
    #: is lowered just enough; the column says so.
    top_level: int = 0
    #: the latest level was set by the user, so it is always kept, even
    #: when that means learning moves earlier than the source does
    top_exact: bool = False
    #: parallel: the delay shared by the branches (1.0 = the parent's
    #: levels, as Eevee's evolutions keep Eevee's)
    branch_factor: float = 1.0
    #: the family member whose list it is built from ("" = the stage before)
    build_from: str = ""
    #: also keep the moves it learns now, at their levels
    keep_own: bool = False
    #: at least this many levels between two learning levels (0 = off)
    min_gap: int = 0

    _KEYS = ("pattern", "delay_after", "known_by", "factor", "relearn",
             "start_count", "late_from", "from_current", "top_level",
             "branch_factor", "build_from", "keep_own", "min_gap", "top_exact")

    #: the settings parallel branches of one parent share
    SHARED_KEYS = ("delay_after", "branch_factor", "top_level", "relearn",
                   "build_from", "min_gap", "top_exact")

    def delay(self) -> float:
        return self.branch_factor if self.pattern == PATTERN_PARALLEL \
            else self.factor

    def default_delay_after(self) -> int:
        return max(1, self.evolution_level or 1)

    def to_dict(self) -> Dict:
        d = {k: getattr(self, k) for k in self._KEYS}
        # The evolution's own level is read each time, never frozen.
        if self.delay_after == self.default_delay_after():
            d.pop("delay_after")
        if self.evolution_level is not None:
            d.pop("known_by")
        return d

    def update_from(self, d: Mapping) -> None:
        """Take the stored settings that are valid; keep the rest."""
        if not isinstance(d, Mapping):
            return
        if d.get("pattern") in PATTERNS:
            self.pattern = d["pattern"]
        for k in ("relearn", "start_count", "late_from", "top_level",
                  "min_gap"):
            v = d.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                setattr(self, k, v)
        for k in ("delay_after", "known_by"):
            v = d.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 1 \
                    and (k == "delay_after" or self.evolution_level is None):
                setattr(self, k, v)
        for k in ("factor", "branch_factor"):
            v = d.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) \
                    and 0.5 <= v <= 10:
                setattr(self, k, float(v))
        for k in ("from_current", "keep_own", "top_exact"):
            if isinstance(d.get(k), bool):
                setattr(self, k, d[k])
        if isinstance(d.get("build_from"), str):
            self.build_from = d["build_from"]


@dataclass
class Proposal:
    species: str
    entries: List[Entry]
    #: the list the later stages build on (before this species' own
    #: changes that stay on it)
    shared: List[Entry]
    warnings: List[str] = field(default_factory=list)
    #: those of the warnings that only tell what was done (nothing to fix)
    notes: List[str] = field(default_factory=list)
    #: the user's operations on this species that found nothing to change
    unused: List[Op] = field(default_factory=list)
    #: the rate that was really used, when a latest level lowered it
    used_rate: Optional[float] = None
    #: a latest level the user set: (the last level the rate still made, how
    #: many moves after it were squeezed in to end by the latest level)
    squeezed: Optional[Tuple[int, int]] = None
    #: how it was built, in plain words
    basis: str = ""
    #: entries above the project's highest level (shown, never clamped)
    over_cap: List[Entry] = field(default_factory=list)

    @property
    def pairs(self) -> List[Tuple[int, str]]:
        return [e.pair for e in self.entries]


# ── defaults from the vanilla research ─────────────────────────────────────

def _last_level(stage_key: str, profiles):
    """Phase 1's distribution of the level vanilla species learn their last
    level-up move at, for this stage key (``"1/2"`` = stage 2 of a
    three-stage line, as ``family_balance.vanilla_stage_key`` makes it)."""
    table = getattr(profiles, "last_level_by_stage", {}) or {}
    d = table.get(stage_key)
    if d is None and "/" in str(stage_key):
        # A deeper line than vanilla has: its last stage is compared with
        # vanilla's last stages.
        d = table.get("2/2")
    return d


def default_top_level(stage_key: str, profiles) -> int:
    """9 in 10 vanilla Pokémon of this stage learn their last move by this
    level (the 90th percentile)."""
    d = _last_level(stage_key, profiles)
    return int(d.p90) if d is not None else 0


def default_relearn(pattern: str, profiles) -> int:
    d = (getattr(profiles, "level1_count_by_pattern", {}) or {}).get(pattern)
    return int(round(d.median)) if d is not None else 4


def default_known_by(parent_stage: int, profiles) -> int:
    """For an evolution with no level: the level vanilla's level evolutions
    from this stage happen at (median)."""
    table = getattr(profiles, "evolution_level_by_stage", {}) or {}
    d = table.get(parent_stage) or (table.get(max(table)) if table else None)
    return int(round(d.median)) if d is not None else 20


def link_method(network, parent: str, child: str) -> Tuple[str, Optional[int]]:
    """(method class, evolution level or None) of the project's link."""
    from core.family_profiles import method_class
    ln = network.link(parent, child) if network is not None else None
    methods = [m for m, _p in (ln.methods if ln is not None else [])]
    level = fl.evolution_level(network, parent, child) \
        if network is not None else None
    cls = method_class(methods[0]) if methods else "other"
    if level is not None:
        cls = "level"
    return cls, level


# ── the design ─────────────────────────────────────────────────────────────

class FamilyDesign:
    """One family's design: link plans and the user's operations, over the
    family's members and stages (a ``family_balance.FamilyView``)."""

    def __init__(self, view: "fb.FamilyView", network, profiles,
                 limits: Optional[fl.Limits] = None,
                 known_moves: Optional[Iterable[str]] = None):
        self.view = view
        self.network = network
        self.profiles = profiles
        self.limits = limits or fl.Limits()
        self.known_moves = set(known_moves) if known_moves is not None \
            else None
        self.members = sorted(view.members, key=lambda m: (
            view.stages[m], view.members.index(m)))
        #: each member's one parent in the design (its first parent: a
        #: stage built from two parents would have no single source)
        self.parent: Dict[str, Optional[str]] = {
            m: (view.parents.get(m) or [None])[0] for m in self.members}
        self.children: Dict[str, List[str]] = {m: [] for m in self.members}
        for m in self.members:
            p = self.parent[m]
            if p is not None:
                self.children[p].append(m)
        self.roots = [m for m in self.members if self.parent[m] is None]
        self.current: Dict[str, List[Tuple[Optional[int], str]]] = {
            m: fl.level_pairs(view.groups.get(m) or {}) for m in self.members}
        #: what was applied while designing. The design keeps building from
        #: ``current`` (a first stage's changes are not made twice); only the
        #: comparison with the project uses this (``now``).
        self.applied: Dict[str, List[Tuple[int, str]]] = {}
        self.links: Dict[Tuple[str, str], LinkPlan] = {}
        for m in self.members:
            p = self.parent[m]
            if p is not None:
                self.links[(p, m)] = self._default_link(p, m)
        self.ops: Dict[str, List[Op]] = {m: [] for m in self.members}
        #: names the window shows (``name()`` falls back to the view's)
        self.display_names: Dict[str, str] = {}
        #: stored design entries for species or links not in the family now
        #: (kept so saving the design never drops them)
        self._extra: Dict = {}
        #: settings from an earlier time were loaded
        self.was_stored = False

    # -- who is built from whom ------------------------------------------
    def source(self, sp: str) -> Optional[str]:
        """The member *sp*'s list is built from: the stage before, unless
        another was chosen. None for a first stage."""
        p = self.parent[sp]
        if p is None:
            return None
        other = self.links[(p, sp)].build_from
        return other if other in self.parent and other != sp else p

    def builds_on(self, sp: str, species: Iterable[str]) -> bool:
        """*sp*'s list depends on one of *species* (itself not counted)."""
        want, seen = set(species), {sp}
        p = self.source(sp)
        while p is not None and p not in seen:
            if p in want:
                return True
            seen.add(p)
            p = self.source(p)
        return False

    def sources(self, sp: str) -> List[str]:
        """The members *sp* can be built from: all that do not depend on it."""
        return [m for m in self.members
                if m != sp and not self.builds_on(m, [sp])]

    # -- links -----------------------------------------------------------
    def _default_link(self, p: str, c: str) -> LinkPlan:
        _cls, level = link_method(self.network, p, c)
        pattern = DEFAULT_PATTERN
        delay = getattr(self.profiles, "delay_factor", None)
        plan = LinkPlan(p, c, pattern,
                        evolution_level=level,
                        factor=round(delay.median, 2) if delay else 1.53,
                        relearn=default_relearn(pattern, self.profiles),
                        start_count=default_relearn(PATTERN_RESTRICTED,
                                                    self.profiles),
                        top_level=default_top_level(
                            self.view.keys.get(c, ""), self.profiles))
        plan.delay_after = plan.default_delay_after()
        plan.known_by = level if level is not None \
            else self._typical_level(p)
        return plan

    def _typical_level(self, p: str) -> int:
        base = default_known_by(self.view.stages.get(p, 0), self.profiles)
        gp = self.parent.get(p)
        if gp is not None and (gp, p) in self.links:
            base = max(base, self.links[(gp, p)].known_by + 1)
        return base

    def top_reason(self, c: str) -> str:
        key = self.view.keys.get(c, "")
        d = _last_level(key, self.profiles)
        if d is None:
            return ""
        st, _s, depth = str(key).partition("/")
        where = (f"stage {int(st) + 1} of {int(depth) + 1}"
                 if st.isdigit() and depth.isdigit() else "this stage")
        return (f"9 in 10 vanilla Pokémon at {where} of their family learn "
                f"their last level-up move by Lv {int(d.p90)} (median "
                f"{d.median:g}, from {d.n} species). "
                "Without a latest level, the delay compounds from stage to "
                "stage and late moves can end up past level 100.")

    def reset_link(self, p: str, c: str) -> None:
        self.links[(p, c)] = self._default_link(p, c)

    def parallel_siblings(self, p: str, c: str) -> List[str]:
        """The evolutions of *p* that share *c*'s parallel list (*c*
        included), in member order. Empty when *c* is not parallel."""
        if self.links.get((p, c)) is None or \
                self.links[(p, c)].pattern != PATTERN_PARALLEL:
            return []
        return [k for k in self.children.get(p, [])
                if self.links[(p, k)].pattern == PATTERN_PARALLEL]

    def set_pattern(self, p: str, c: str, pattern: str) -> None:
        """Set one evolution's progression. A branch that joins its parent's
        parallel group takes the group's shared settings, so it lines up."""
        plan = self.links[(p, c)]
        if pattern == PATTERN_PARALLEL:
            group = [k for k in self.parallel_siblings(p, c) if k != c] \
                if plan.pattern == PATTERN_PARALLEL else \
                [k for k in self.children.get(p, []) if k != c and
                 self.links[(p, k)].pattern == PATTERN_PARALLEL]
            if group:
                lead = self.links[(p, group[0])]
                for k in LinkPlan.SHARED_KEYS:
                    setattr(plan, k, getattr(lead, k))
        plan.pattern = pattern

    def keep_now(self, sp: str) -> None:
        """*sp* keeps exactly the moves it learns now, and whoever is built
        from it starts from those. It takes nothing from the stage before,
        so changes planned for its old list go."""
        self.current[sp] = list(self.now(sp))
        self.set_pattern(self.parent[sp], sp, PATTERN_METAMORPHIC)
        self.links[(self.parent[sp], sp)].from_current = True
        self.ops[sp] = []

    def set_link_settings(self, p: str, c: str, values: Mapping) -> None:
        """Change settings of one evolution; for a parallel branch the
        shared ones change on every branch of its group."""
        targets = [c]
        if self.links[(p, c)].pattern == PATTERN_PARALLEL:
            targets = self.parallel_siblings(p, c)
        for k, v in values.items():
            for t in ([c] if k not in LinkPlan.SHARED_KEYS else targets):
                plan = self.links[(p, t)]
                if k == "known_by" and plan.evolution_level is not None:
                    continue
                setattr(plan, k, v)
                if k == "build_from":
                    self._follow_source(plan)

    def other_parents(self, c: str) -> List[str]:
        """The members besides the stage before that evolve into *c* too."""
        return [m for m in self.members if m not in (c, self.parent[c])
                and self.network is not None
                and self.network.link(m, c) is not None
                and m in (self.view.parents.get(c) or [])]

    def _follow_source(self, plan: LinkPlan) -> None:
        """An evolution built from another member that evolves into it too
        goes by THAT evolution's level. A delay start the user set stays."""
        src = plan.build_from if plan.build_from in self.other_parents(
            plan.child) else plan.parent
        _cls, level = link_method(self.network, src, plan.child)
        started = plan.delay_after == plan.default_delay_after()
        plan.evolution_level = level
        if started:
            plan.delay_after = plan.default_delay_after()
        if level is not None:
            plan.known_by = level

    def lost(self, species: str, prop: "Proposal") -> List[str]:
        """Moves *species* learns now that the plan leaves out, other than
        those the user took out themselves."""
        if self.parent[species] is None:
            return []
        asked = {o.move for o in self.ops.get(species) or []}
        for m in self.members:
            if self.builds_on(species, [m]):
                asked |= {o.move for o in self.ops[m]
                          if o.propagate and o.kind != OP_ADD}
        have = {mv for _l, mv in prop.pairs} | asked
        return list(dict.fromkeys(mv for lv, mv in self.current[species]
                                  if lv is not None and mv not in have))

    def delay_after_reason(self, p: str, c: str) -> str:
        plan = self.links[(p, c)]
        pname, cname = self.name(self.source(c)), self.name(c)
        if plan.evolution_level is not None:
            return (f"{cname} evolves at level {plan.evolution_level}, so the "
                    f"delay starts there: moves {pname} learns up to it keep "
                    f"their level. Set it to 1 to make {cname}'s whole list "
                    "come later.")
        cls, _lvl = link_method(
            self.network, plan.build_from if plan.build_from
            in self.other_parents(c) else p, c)
        how = {"stone": "with an item", "trade": "by trading",
               "friendship": "by friendship"}.get(cls, "without a level")
        return (f"{cname} evolves {how}, so there is no evolution level: the "
                "delay starts at level 1 and the whole list comes later. "
                f"Raise it to keep {pname}'s levels up to that level.")

    def known_by_reason(self, p: str, c: str) -> str:
        plan = self.links[(p, c)]
        if plan.evolution_level is not None:
            return (f"{self.name(c)} evolves at level "
                    f"{plan.evolution_level}.")
        return (f"{self.name(c)} has no evolution level: this is the level "
                "you expect players to evolve it at. Nincada style: the moves "
                "after it are its own. Politoed, Vileplume and Raichu style: "
                f"it starts with the last moves {self.name(self.source(c))} "
                "knows by it. "
                "The starting value is the median level vanilla's level "
                "evolutions from this stage use.")

    # -- operations ------------------------------------------------------
    def add_op(self, species: str, op: Op) -> None:
        """Record a change. A later change to the same move replaces an
        earlier one of the same kind (no pile-up of edits)."""
        ops = self.ops.setdefault(species, [])
        if op.kind in (OP_LEVEL, OP_REPLACE):
            ops[:] = [o for o in ops if not (o.kind == op.kind
                                             and o.move == op.move)]
        if op.kind == OP_REMOVE:
            # Removing a move this species added just undoes the addition.
            adds = [o for o in ops if o.kind == OP_ADD and o.move == op.move]
            if adds:
                for o in adds:
                    ops.remove(o)
                return
        ops.append(op)

    def remove_op(self, species: str, index: int) -> None:
        ops = self.ops.get(species) or []
        if 0 <= index < len(ops):
            del ops[index]

    # -- names -----------------------------------------------------------
    def name(self, sp: str) -> str:
        return self.display_names.get(sp) or self.view.name(sp)

    # -- generation ------------------------------------------------------
    def generate(self) -> Dict[str, Proposal]:
        out: Dict[str, Proposal] = {}
        #: per member: notes from building its list (shown as warnings)
        self._notes: Dict[str, List[str]] = {}
        #: per member: the rate a latest level lowered its own to
        self._rates: Dict[str, float] = {}
        #: per member: what a latest level the user set squeezed
        self._squeezed: Dict[str, Tuple[int, int]] = {}
        #: per member: why the wanted distance between moves is not kept
        self._gaps: Dict[str, str] = {}
        order: List[str] = []              # sources before what they build
        for m in self.members:
            chain, x = [], m
            while x is not None and x not in order and x not in chain:
                chain.append(x)
                x = self.source(x)
            order += reversed(chain)
        for m in order:
            p = self.source(m)
            if p is None:
                base = [Entry(lvl, mv, SRC_FOUNDATION)
                        for lvl, mv in self.current[m] if lvl is not None]
                basis = ("Foundation: its own learnset in the project "
                         "(unsaved edits included), with your changes.")
                bad = any(lvl is None for lvl, _mv in self.current[m])
            else:
                plan = self.links[(self.parent[m], m)]
                base, basis = self._derive(out[p], plan)
                base = self._keep_own(m, base, plan)
                bad = False
            prop = self._apply(m, base, basis)
            if bad:
                prop.warnings.insert(0, "A level in its current list is not "
                                     "a plain number; that entry is left "
                                     "out of the proposal.")
            out[m] = prop
        return {m: out[m] for m in self.members}

    def _keep_own(self, sp: str, base: List[Entry], plan: LinkPlan
                  ) -> List[Entry]:
        """Add the moves it learns now that its new list does not have."""
        if not plan.keep_own or plan.pattern == PATTERN_METAMORPHIC:
            return base
        ops = self.ops.get(sp) or []
        have = {e.move for e in base} | {o.new_move for o in ops}
        return base + [Entry(lvl, mv, SRC_KEPT) for lvl, mv
                       in self.current[sp]
                       if lvl is not None and mv not in have]

    def limit(self, sp: str) -> Optional[int]:
        """The latest level *sp* may learn a move at: its own latest level
        when that is in use, else the project's highest level."""
        p = self.parent.get(sp)
        plan = self.links.get((p, sp))
        if plan is not None and plan.pattern in DELAYED_PATTERNS \
                and plan.top_level and (plan.top_exact or sp in self._rates):
            return plan.top_level
        return self.limits.max_level

    def _space(self, sp: str, entries: List[Entry]) -> List[Entry]:
        """Keep the moves after level 1 the wanted number of levels apart
        (at least one when a latest level squeezed them). Levels the user
        set stay; the others go later, past those, and only where the end is
        reached earlier. What does not fit is said."""
        plan = self.links.get((self.parent.get(sp), sp))
        if plan is None or plan.pattern == PATTERN_METAMORPHIC:
            return entries
        want = plan.min_gap or (1 if sp in self._rates
                                or sp in self._squeezed else 0)
        mine = sorted((e for e in entries if e.level > 1),
                      key=lambda e: e.level)               # stable
        if not want or len(mine) < 2:
            return entries
        fixed = [e.source in (SRC_ADDED, SRC_RESCHEDULED, SRC_KEPT)
                 for e in mine]
        end = self.limit(sp)
        levels = None
        for gap in range(want, 0, -1):
            levels = _spaced([e.level for e in mine], fixed, gap, end)
            if levels is not None:
                break
        if levels is None:
            gap = 0
            levels = [e.level for e in mine]
        if gap < plan.min_gap:
            self._gaps[sp] = (
                f"{plan.min_gap} levels between moves do not fit: "
                f"{len(mine)} moves"
                + (f" up to Lv {end}" if end is not None else "")
                + (", some at levels that stay" if any(fixed) else "")
                + (f". They are at least {gap} apart instead." if gap
                   else ". Their levels were left as they are.")
                + " Fewer moves, a smaller number or a later last level "
                  "makes room.")
        for e, lvl in zip(mine, levels):
            if lvl != e.level:
                e.note = "; ".join(x for x in (
                    e.note, f"moved from Lv {e.level} to keep moves "
                    "apart") if x)
                if e.source in _MOVED:      # later or earlier than its parent
                    e.was = e.level if e.source == SRC_INHERITED else e.was
                    e.source = (SRC_DELAYED if lvl > e.was else SRC_EARLIER
                                if lvl < e.was else SRC_INHERITED)
                e.level = lvl
        return sorted(entries, key=lambda e: e.level)

    def _derive(self, parent: Proposal, plan: LinkPlan
                ) -> Tuple[List[Entry], str]:
        pname = self.name(parent.species)
        src = parent.shared
        pat = plan.pattern
        if pat == PATTERN_METAMORPHIC:
            own = [Entry(lvl, mv, SRC_INDEPENDENT)
                   for lvl, mv in self.current[plan.child]
                   if lvl is not None] if plan.from_current else []
            return own, ("Hitmonlee style: an independent list, "
                         + ("its own current learnset" if plan.from_current
                            else "starting empty")
                         + f" — nothing comes from {pname}.")
        if pat in SMALL_PATTERNS:
            own = 0 if pat == PATTERN_RESTRICTED else 1
            known = [e.move for e in src if e.level <= plan.known_by]
            start = list(dict.fromkeys(reversed(known)))[
                :max(1, plan.start_count - own)]
            out = [Entry(1, mv, SRC_START, f"starting move: {pname} knows it "
                         f"by Lv {plan.known_by}")
                   for mv in reversed(start)]
            if pat == PATTERN_KEEP_LAST and src and src[-1].level > 1:
                e = src[-1]
                out.append(Entry(e.level, e.move, SRC_INHERITED,
                                 f"{pname}'s last move, at its level"))
                return out, (
                    f"Vileplume style: level 1 has the last {len(start)} "
                    f"move(s) {pname} knows by Lv {plan.known_by} and one of "
                    f"its own (missing until you pick it), then only "
                    f"{pname}'s last move at Lv {e.level}.")
            if pat == PATTERN_OWN_LATE:
                return out, (
                    f"Politoed style: level 1 has the last {len(start)} "
                    f"move(s) {pname} knows by Lv {plan.known_by} and one of "
                    "its own, then two late moves of its own. Its own moves "
                    "are missing until you pick them.")
            if plan.late_from > 0:
                out += [Entry(e.level, e.move, SRC_INHERITED,
                              f"{pname} learns it at Lv {e.level}")
                        for e in src if e.level >= plan.late_from]
            late = (f", plus {pname}'s moves from Lv {plan.late_from}"
                    if plan.late_from > 0 else
                    "; it learns nothing after that")
            return out, (f"Raichu style: level 1 has the last {len(start)} "
                         f"move(s) {pname} knows by Lv {plan.known_by}{late}.")
        out: List[Entry] = []
        child = plan.child
        if pat == PATTERN_PARALLEL:
            # One list for the whole group: built from the first branch's
            # plan, so the branches cannot drift apart.
            group = self.parallel_siblings(plan.parent, plan.child)
            if group:
                plan = self.links[(plan.parent, group[0])]
        factor, fitted = plan.delay(), False
        start = max(1, plan.delay_after)
        last = max((e.level for e in src), default=0)
        top = plan.top_level
        # A STARTING latest level lowers the starting rate to fit. One the
        # parent's own list already reaches leaves no room for any delay, so
        # it is passed over and the delay applies in full.
        exact = pat in DELAYED_PATTERNS and plan.top_exact and top > 0
        if pat in DELAYED_PATTERNS and not exact \
                and start < last < top \
                and start + (last - start) * factor > top:
            factor, fitted = (top - start) / (last - start), True
            self._rates[child] = factor
        levels = [int(round(start + (e.level - start) * factor))
                  if pat in DELAYED_PATTERNS and e.level > start
                  else e.level for e in src]
        if exact:
            # One the USER set: the rate is used as it is and only the end is
            # squeezed in, so an evolution stays later as long as it can.
            done = _squeeze_end(levels, top)
            if done:
                self._squeezed[child] = done
        packed = self._pack_at_end(src, levels)
        if packed:
            ends = [levels[i] for i in packed]
            stuck = sum(levels[i] == src[i].level for i in packed)
            self._notes.setdefault(child, []).append(
                f"No room for {len(packed)} late move(s) at this rate: "
                f"stacked at Lv {min(ends)}–{max(ends)}. A lower rate or a "
                "latest level spreads them out."
                + (f" ({stuck} of them cannot come later than {pname}'s.)"
                   if stuck else ""))
        for e, lvl in zip(src, levels):
            if lvl != e.level:
                out.append(Entry(lvl, e.move, SRC_DELAYED if lvl > e.level
                                 else SRC_EARLIER,
                                 f"{pname} learns it at Lv {e.level}",
                                 e.level))
            else:
                out.append(Entry(lvl, e.move, SRC_INHERITED,
                                 f"{pname} learns it at Lv {e.level}"))
        if pat == PATTERN_PROGRESSIVE:
            basis = (f"Progressive: {pname}'s moves; those after Lv "
                     f"{start} come later: {start} + (level − "
                     f"{start}) × {factor:.2f}.")
        elif pat == PATTERN_PARALLEL:
            group = self.parallel_siblings(plan.parent, child)
            names = ", ".join(self.name(k) for k in group[:4]) + \
                ("…" if len(group) > 4 else "")
            basis = (f"Eevee style: one list shared by {len(group)} evolution(s) "
                     f"of {self.name(plan.parent)} ({names}), lined up level for level; "
                     + (f"{pname}'s levels" if factor == 1.0 else
                        f"moves after Lv {start} come later: {start} + "
                        f"(level − {start}) × {factor:.2f}")
                     + ". Each branch's own replacements and additions are "
                     f"made on that branch only; {pname}'s move stays wherever "
                     "you pick none.")
        if fitted:
            basis += (f" (The rate was lowered from ×{plan.delay():.2f} so "
                      f"the last move lands by Lv {top}, the latest level "
                      "set for this evolution.)")
        if child in self._squeezed:
            upto, n = self._squeezed[child]
            basis += (f" The {n} moves after Lv {upto} are squeezed in to end "
                      f"by Lv {top}, the latest level you set.")
        after = [i for i, e in enumerate(src) if e.level > 1]
        if pat in DELAYED_PATTERNS and factor != 1.0 and after:
            later = sum(levels[i] > src[i].level for i in after)
            sooner = sum(levels[i] < src[i].level for i in after)
            basis += (f" {later} of {len(after)} moves after level 1 come "
                      f"later than {pname}'s"
                      + (f", {sooner} earlier." if sooner else "."))
        if pat not in DELAYED_PATTERNS:
            basis = f"Identical: {pname}'s moves at {pname}'s levels."
        if pat == PATTERN_SPLIT:
            basis = (f"Nincada style: {pname}'s moves up to Lv "
                     f"{plan.known_by}; after that the levels stay and the "
                     f"moves are its own. {pname}'s move stays wherever you "
                     "pick none.")
        n = max(0, plan.relearn)
        if n:
            first = list(dict.fromkeys(
                e.move for e in sorted(src, key=lambda x: x.level)))[:n]
            ones = [e for e in out if e.level == 1]
            have = {e.move: e for e in ones}
            add = [Entry(1, mv, SRC_RELEARN,
                         f"relearn entry: one of {pname}'s first moves")
                   for mv in first if mv not in have]
            # Level 1 lists the parent's first moves in the parent's order,
            # then any other level-1 moves.
            lead = [have.get(mv) or next(a for a in add if a.move == mv)
                    for mv in first]
            out = lead + [e for e in ones if e not in lead] + \
                [e for e in out if e.level != 1]
            if add:
                basis += (f" Level 1 also lists {pname}'s first {n} moves, "
                          "as vanilla's evolved forms do.")
        return out, basis

    def open_slots(self, species: str,
                   proposals: Mapping[str, Proposal]) -> List[Slot]:
        """Where this evolution's style gives it moves of its own that are
        not picked yet, in level order. From vanilla: Eevee's evolutions keep
        the first and third move after level 1, swap the rest and add two,
        five levels apart; Ninjask and Shedinja swap every move after the
        evolution; Politoed and Poliwrath have one own level-1 move and own
        moves at Poliwhirl's third-last and last levels; Vileplume and
        Bellossom have an own level-1 move."""
        p = self.source(species) if species in self.parent else None
        if p is None or species not in proposals:
            return []
        plan = self.links[(self.parent[species], species)]
        cap = self.limit(species)
        entries = proposals[species].entries
        kept = [e for e in entries if e.level > 1
                and e.source in (SRC_INHERITED, SRC_DELAYED, SRC_EARLIER)]
        levels = sorted({e.level for e in proposals[p].shared if e.level > 1})
        swap: List[Entry] = []
        add: List[int] = []
        if plan.pattern == PATTERN_PARALLEL:
            base, _basis = self._derive(proposals[p], plan)
            later = self._finish([e for e in base if e.level > 1])
            stay = {e.pair for i, e in enumerate(later) if i in (0, 2)}
            swap = [e for e in kept if e.pair not in stay]
            if later:
                add = [later[-1].level + 5, later[-1].level + 10]
        elif plan.pattern == PATTERN_SPLIT:
            swap = [e for e in kept if e.level > plan.known_by]
        elif plan.pattern == PATTERN_OWN_LATE:
            add = [1] + levels[::-1][:3:2]
        elif plan.pattern == PATTERN_KEEP_LAST:
            add = [1]
        added = [e.level for e in entries if e.source == SRC_ADDED]
        for lvl in sorted(added):
            # An added move fills the nearest slot of its kind.
            near = [a for a in add if (a == 1) == (lvl == 1)]
            if near:
                add.remove(min(near, key=lambda a: abs(a - lvl)))
        out = [Slot(e.level, e.move) for e in swap] + \
            [Slot(a) for a in add if cap is None or a <= cap]
        return sorted(out, key=lambda s: s.level)

    def _pack_at_end(self, src: List[Entry], levels: List[int]
                     ) -> List[int]:
        """Moves the delay would push past the highest level are stacked at
        the end instead, one level apart in the parent's order (…, 98, 99,
        100), never earlier than the parent learns them. Changes *levels*
        (*src* is in level order); returns the indexes it moved."""
        cap = self.limits.max_level
        packed: List[int] = []
        if cap is None:
            return packed
        room = cap
        for i in range(len(src) - 1, -1, -1):
            if levels[i] <= room or levels[i] <= src[i].level:
                break
            levels[i] = max(room, src[i].level)
            packed.insert(0, i)
            room = levels[i] - 1
        return packed

    def _apply(self, species: str, base: List[Entry], basis: str
               ) -> Proposal:
        ops = self.ops.get(species) or []
        shared, unused = _run_ops(base, [o for o in ops if o.propagate])
        final, unused2 = _run_ops(shared, [o for o in ops if not o.propagate])
        unused += unused2
        shared = self._finish(self._space(species, shared))
        self._gaps.pop(species, None)          # judged on the final list
        final = self._finish(self._space(species, final))
        cap = self.limits.max_level
        prop = Proposal(species, final, shared, basis=basis,
                        unused=unused,
                        over_cap=[e for e in final
                                  if cap is not None and e.level > cap])
        prop.used_rate = self._rates.get(species)
        prop.squeezed = self._squeezed.get(species)
        prop.warnings = self._warnings(species, prop)
        if species in self._gaps:
            prop.warnings.append(self._gaps[species])
        ones = [e.move for e in final if e.level <= 1]
        if len(ones) > 4:
            # The game gives a new one its level-1 moves in list order and
            # drops the oldest for each past the fourth.
            note = (f"{len(ones)} moves at level 1, but it can know 4: one "
                    "caught at level 1 lacks "
                    + ", ".join(fb.move_name(m) for m in ones[:-4]) + ".")
            self._notes.setdefault(species, []).append(note)
            prop.warnings.append(note)
        prop.notes = list(self._notes.get(species, []))
        return prop

    def _finish(self, entries: List[Entry]) -> List[Entry]:
        out: List[Entry] = []
        at: Dict[Tuple[int, str], int] = {}
        for e in sorted(entries, key=lambda x: x.level):   # stable
            if e.pair not in at:
                at[e.pair] = len(out)
                out.append(e)
            elif e.source in (SRC_ADDED, SRC_REPLACED, SRC_RESCHEDULED):
                # The same move twice at one level: the user's own is shown.
                out[at[e.pair]] = e
        return out

    def _warnings(self, species: str, prop: Proposal) -> List[str]:
        out: List[str] = list(self._notes.get(species, []))
        out += fl.level_up_warnings(prop.pairs, self.limits)
        if prop.over_cap:
            moves = ", ".join(f"{fb.move_name(e.move)} (Lv {e.level})"
                              for e in prop.over_cap)
            out.append(
                f"{len(prop.over_cap)} move(s) are above the highest level "
                f"({self.limits.max_level}) and could never be learned: "
                f"{moves}. Double-click a level to change it.")
        for op in prop.unused:
            out.append(f"Your change “{op.describe()}” finds no "
                       f"{fb.move_name(op.move)} to change any more. It is "
                       "kept (undo it in the changes list if it is no "
                       "longer wanted).")
        if self.known_moves is not None:
            missing = sorted({e.move for e in prop.entries
                              if e.move not in self.known_moves})
            if missing:
                out.append("Not a move in this project: "
                           + ", ".join(missing) + ".")
        if self.limits.level_up_species is not None \
                and species not in self.limits.level_up_species:
            out.append("The game's level-up learnset table has no room for "
                       "it, so this list cannot be applied.")
        return out

    # -- comparison with the project ------------------------------------
    def now(self, species: str) -> List[Tuple[Optional[int], str]]:
        """What the species learns in the open project at this moment."""
        return self.applied.get(species, self.current[species])

    def changes(self, species: str, prop: Proposal) -> bool:
        cur = list(self.now(species))
        return cur != prop.pairs

    def suggestion(self, species: str, prop: Proposal) -> "fb.Suggestion":
        cur_objs = list(self.view.groups.get(species, {})
                        .get("level_up_moves") or [])
        after = fl.reuse_entries(cur_objs, prop.pairs)
        return fb.Suggestion(species, fb.F_LEVEL_UP, cur_objs, after,
                             f"{self.name(species)}: {prop.basis}",
                             tuple(prop.warnings))

    # -- storing the design ---------------------------------------------
    def to_dict(self) -> Dict:
        d = copy.deepcopy(self._extra) if isinstance(self._extra, dict) \
            else {}
        links = d.get("links") if isinstance(d.get("links"), dict) else {}
        for (p, c), plan in self.links.items():
            links[f"{p}>{c}"] = plan.to_dict()
        ops = d.get("ops") if isinstance(d.get("ops"), dict) else {}
        for m in self.members:
            if self.ops.get(m):
                ops[m] = [o.to_dict() for o in self.ops[m]]
            else:
                ops.pop(m, None)
        d["links"], d["ops"] = links, ops
        return d

    def load_dict(self, d: Mapping) -> List[str]:
        """Take a stored design. Entries for links or species that are not
        in the family now are kept for the next save. Returns problems."""
        problems: List[str] = []
        if not isinstance(d, Mapping):
            return ["The stored design is not in a form this version reads; "
                    "it was left as it is."]
        self._extra = copy.deepcopy(dict(d))
        self.was_stored = True
        links = d.get("links") if isinstance(d.get("links"), Mapping) else {}
        for key, val in links.items():
            p, _s, c = str(key).partition(">")
            if (p, c) in self.links:
                plan = self.links[(p, c)]
                plan.update_from(val)
                if plan.build_from:
                    start = plan.delay_after
                    self._follow_source(plan)
                    if isinstance(val, Mapping) and "delay_after" in val:
                        plan.delay_after = start      # the user's own
        for (p, c), plan in self.links.items():
            if plan.build_from and (self.source(c) != plan.build_from
                                    or self.builds_on(plan.build_from, [c])):
                problems.append(
                    f"{self.name(c)} was set to build on {plan.build_from}, "
                    "which is not possible in this family; it builds on "
                    f"{self.name(p)} instead.")
                plan.build_from = ""
                self._follow_source(plan)
        ops = d.get("ops") if isinstance(d.get("ops"), Mapping) else {}
        for m, rows in ops.items():
            if m not in self.ops or not isinstance(rows, list):
                continue
            got = [Op.from_dict(r) for r in rows]
            if any(o is None for o in got):
                problems.append(f"Some stored changes of {self.name(m)} "
                                "could not be read and were left out.")
            self.ops[m] = [o for o in got if o is not None]
        return problems

    def key(self) -> str:
        """The name the design is stored under: its foundation(s)."""
        return "+".join(self.roots)


def _spaced(levels: List[int], fixed: Sequence[bool], gap: int,
            end: Optional[int]) -> Optional[List[int]]:
    """*levels* (ascending, after level 1) with every two at least *gap*
    apart and none past *end*. The *fixed* ones do not move; the others keep
    their order and go later, past a fixed one where needed, and earlier only
    when the end leaves no room. None when that cannot be."""
    walls = [lv for lv, f in zip(levels, fixed) if f]
    if any(b - a < gap for a, b in zip(walls, walls[1:])) or (
            end is not None and walls and walls[-1] > end):
        return None

    def free(lv: int) -> bool:
        return all(abs(lv - w) >= gap for w in walls)
    out = list(levels)
    moving = [i for i, f in enumerate(fixed) if not f]
    low = 0
    for i in moving:
        out[i] = max(out[i], low)
        while not free(out[i]):
            out[i] += 1
        low = out[i] + gap
    room = end
    for i in reversed(moving):
        if room is None or out[i] <= room:
            break                        # it and all before it fit
        out[i] = room
        while not free(out[i]):
            out[i] -= 1
        if out[i] <= 1:
            return None
        room = out[i] - gap
    return out


def _squeeze_end(levels: List[int], top: int) -> Optional[Tuple[int, int]]:
    """Make *levels* (ascending) end by *top*, moving as few of the last ones
    as leaves them about three levels apart (two or one when there is no room
    for that). Changes *levels*; returns (the last level left alone, how many
    were moved), or None when nothing had to move."""
    late = [i for i, lv in enumerate(levels) if lv > 1]
    if not late or levels[late[-1]] <= top:
        return None
    for gap in (3, 2, 1, 0):
        for stay in range(len(late) - 1, -1, -1):
            base = levels[late[stay - 1]] if stay else 1
            n = len(late) - stay
            if base + n * gap <= top:
                for j, i in enumerate(late[stay:], start=1):
                    levels[i] = min(levels[i], max(
                        2, round(base + (top - base) * j / n)))
                return base, n
    return None


def _run_ops(entries: List[Entry], ops: Sequence[Op]
             ) -> Tuple[List[Entry], List[Op]]:
    out = [copy.copy(e) for e in entries]
    unused: List[Op] = []
    for op in ops:
        hit = False
        if op.kind == OP_ADD:
            if not any(e.pair == (op.level, op.move) for e in out):
                out.append(Entry(op.level, op.move, SRC_ADDED,
                                 "added by you"))
            hit = True
        elif op.kind == OP_REMOVE:
            keep = [e for e in out if e.move != op.move]
            hit = len(keep) != len(out)
            out = keep
        elif op.kind == OP_REPLACE:
            for e in out:
                if e.move == op.move:
                    e.was, e.move = e.move, op.new_move
                    e.source = SRC_REPLACED
                    e.note = f"replaces {fb.move_name(op.move)}"
                    hit = True
        elif op.kind == OP_LEVEL:
            cands = [e for e in out if e.move == op.move and e.level > 1] \
                or [e for e in out if e.move == op.move]
            if cands:
                e = cands[0]
                e.note = f"was Lv {e.level}; level set by you"
                e.was, e.level = e.level, op.level
                e.source = SRC_RESCHEDULED
                hit = True
        if not hit:
            unused.append(op)
        out.sort(key=lambda x: x.level)
    return out, unused


# ── stored designs (the project's family settings) ─────────────────────────

DESIGNS_KEY = "learnset_designs"


def stored_design(config, key: str) -> Optional[Mapping]:
    raw = (config.doc.get(DESIGNS_KEY) if config is not None else None)
    if isinstance(raw, dict) and isinstance(raw.get(key), dict):
        return raw[key]
    return None


def store_design(config, design: FamilyDesign) -> bool:
    """Keep *design* in the family settings (saved with File → Save).
    Returns False, changing nothing, when the stored entry is in a shape
    this version does not understand."""
    raw = config.doc.get(DESIGNS_KEY)
    if raw is None:
        raw = config.doc[DESIGNS_KEY] = {}
    if not isinstance(raw, dict):
        return False
    raw[design.key()] = design.to_dict()
    return True
