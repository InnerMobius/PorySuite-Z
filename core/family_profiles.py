"""core/family_profiles.py — vanilla FireRed reference data and the
evolutionary design benchmarks derived from it (Family Balance Assistant,
phase 1).

Pure logic: no Qt, no project access, no writes. The data comes from
``core/vanilla_family_reference.json``, which
``tools/build_vanilla_family_reference.py`` builds from the vanilla
decompilation (and a test keeps in step with the read-only reference copy).

What this module provides:

* ``VanillaReference`` — the vanilla species, moves and type order, with each
  species' family, evolution stage and line depth.
* Generic family helpers (``family_components``, ``assign_stages``) that take
  any forward-evolution mapping, so the project-side family configuration
  reuses exactly the same rules.
* Benchmarks: distributions of stats, step ratios, yields and learnset shapes
  by evolution stage, how often family properties stay the same, and a
  classification of every vanilla evolution's learnset pattern.

Everything here DESCRIBES vanilla. Benchmarks are reference points with
their exceptions listed, never rules a project must follow.
"""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

_log = logging.getLogger("FamilyBalance")

REFERENCE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "vanilla_family_reference.json")
READABLE_FORMAT_VERSIONS = (1,)

STAT_NAMES = ("HP", "Attack", "Defense", "Sp. Atk", "Sp. Def", "Speed")

#: Evolution methods grouped the way the benchmarks compare them.
METHOD_CLASSES = ("level", "stone", "trade", "friendship", "other")

#: Learnset patterns an evolution can follow (see ``classify_learnset_edge``).
PATTERN_IDENTICAL = "identical"
PATTERN_PROGRESSIVE = "progressive"
PATTERN_RESTRICTED = "restricted"
PATTERN_PARALLEL = "parallel"
PATTERN_METAMORPHIC = "metamorphic"
PATTERNS = (PATTERN_IDENTICAL, PATTERN_PROGRESSIVE, PATTERN_RESTRICTED,
            PATTERN_PARALLEL, PATTERN_METAMORPHIC)

PATTERN_LABELS = {
    PATTERN_IDENTICAL: "Identical progression — shared moves at the same "
                       "levels",
    PATTERN_PROGRESSIVE: "Progressive delay — moves after the evolution "
                         "level come later",
    PATTERN_RESTRICTED: "Restricted — mostly level-1 moves (typical of stone "
                        "evolutions)",
    PATTERN_PARALLEL: "Parallel branch — a split evolution keeping the "
                      "shared base",
    PATTERN_METAMORPHIC: "Metamorphic — the child's list largely replaces "
                         "the parent's",
}


def method_class(method: str) -> str:
    m = str(method or "")
    if m.startswith("EVO_LEVEL"):
        return "level"
    if m == "EVO_ITEM":
        return "stone"
    if m.startswith("EVO_TRADE"):
        return "trade"
    if m.startswith("EVO_FRIENDSHIP"):
        return "friendship"
    return "other"


# ─────────────────────────────────────────────────────────────────────────────
# Distributions
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Distribution:
    """Summary of a list of numbers. Percentiles use the nearest rank on
    the sorted values, so every reported number is a real data point."""
    n: int
    minimum: float
    p10: float
    p25: float
    median: float
    p75: float
    p90: float
    maximum: float

    @classmethod
    def of(cls, values: Iterable[float]) -> Optional["Distribution"]:
        vals = sorted(values)
        if not vals:
            return None

        def q(f: float) -> float:
            return vals[int(round(f * (len(vals) - 1)))]

        n = len(vals)
        med = (vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2)
        return cls(n, vals[0], q(0.10), q(0.25), med, q(0.75), q(0.90),
                   vals[-1])

    def position(self, value: float) -> str:
        """Where *value* sits: ``below``, ``low``, ``typical``, ``high`` or
        ``above`` (outside the 10th–90th percentile range is low/high,
        outside min–max is below/above)."""
        if value < self.minimum:
            return "below"
        if value > self.maximum:
            return "above"
        if value < self.p10:
            return "low"
        if value > self.p90:
            return "high"
        return "typical"

    def as_dict(self) -> Dict[str, float]:
        return {"n": self.n, "min": self.minimum, "p10": self.p10,
                "p25": self.p25, "median": self.median, "p75": self.p75,
                "p90": self.p90, "max": self.maximum}


# ─────────────────────────────────────────────────────────────────────────────
# Generic family structure
# ─────────────────────────────────────────────────────────────────────────────

def family_components(nodes: Iterable[str],
                      forward: Mapping[str, Sequence[str]]
                      ) -> List[frozenset]:
    """Group species connected by any evolution link, in either direction.
    Every node appears in exactly one component (single-stage species form
    their own). Order follows the first appearance in *nodes*."""
    adj: Dict[str, set] = {}
    order: List[str] = []
    for n in nodes:
        if n not in adj:
            adj[n] = set()
            order.append(n)
    for src, targets in forward.items():
        for t in targets or ():
            for x in (src, t):
                if x not in adj:
                    adj[x] = set()
                    order.append(x)
            adj[src].add(t)
            adj[t].add(src)
    seen: set = set()
    out: List[frozenset] = []
    for start in order:
        if start in seen:
            continue
        comp, stack = set(), [start]
        while stack:
            x = stack.pop()
            if x in comp:
                continue
            comp.add(x)
            stack.extend(adj[x] - comp)
        seen |= comp
        out.append(frozenset(comp))
    return out


def assign_stages(component: Iterable[str],
                  forward: Mapping[str, Sequence[str]]) -> Dict[str, int]:
    """Evolution stage of each species in a component: 0 for species with no
    forward parent inside it, otherwise the shortest distance from one.
    Survives cycles (a visited check per walk); when every member has a
    parent (a pure loop), the member that comes first in *component*'s
    iteration order is treated as stage 0, so callers should pass a
    deterministic order or an explicit override."""
    members = list(component)
    inside = set(members)
    parents: Dict[str, List[str]] = {m: [] for m in members}
    for src in members:
        for t in forward.get(src, ()) or ():
            if t in inside and t != src:
                parents[t].append(src)
    roots = [m for m in members if not parents[m]] or members[:1]
    stage: Dict[str, int] = {}
    queue = [(r, 0) for r in roots]
    while queue:
        node, d = queue.pop(0)
        if node in stage and stage[node] <= d:
            continue
        stage[node] = d
        for t in forward.get(node, ()) or ():
            if t in inside and t != node:
                queue.append((t, d + 1))
    for m in members:              # unreachable leftovers inside a loop
        stage.setdefault(m, 0)
    return stage


# ─────────────────────────────────────────────────────────────────────────────
# Vanilla reference
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RefSpecies:
    const: str
    name: str
    national_dex: Optional[int]
    stats: Tuple[int, int, int, int, int, int]
    types: Tuple[str, ...]
    abilities: Tuple[str, ...]
    catch_rate: int
    exp_yield: int
    ev_yield: Tuple[int, int, int, int, int, int]
    gender_ratio: int
    egg_cycles: int
    friendship: int
    growth_rate: str
    egg_groups: Tuple[str, ...]
    level_up: Tuple[Tuple[int, str], ...]
    tmhm: frozenset
    tutor: frozenset
    egg_moves: frozenset
    evolutions: Tuple[Tuple[str, object, str], ...]

    @property
    def bst(self) -> int:
        return sum(self.stats)

    @property
    def type_set(self) -> frozenset:
        return frozenset(t for t in self.types if t != "TYPE_NONE")

    def first_level(self) -> Dict[str, int]:
        """Each level-up move → the first level it is learned at."""
        out: Dict[str, int] = {}
        for lvl, mv in self.level_up:
            out.setdefault(mv, lvl)
        return out


@dataclass(frozen=True)
class Edge:
    parent: str
    child: str
    method: str
    param: object

    @property
    def method_class(self) -> str:
        return method_class(self.method)


class VanillaReference:
    """The bundled vanilla FireRed data with family structure attached."""

    def __init__(self, doc: Dict):
        version = doc.get("format_version")
        if version not in READABLE_FORMAT_VERSIONS:
            raise ValueError(f"unsupported reference format {version!r}")
        self.types: Dict[str, int] = dict(doc["types"])
        self.physical_below: str = doc.get("physical_below", "TYPE_MYSTERY")
        self.moves: Dict[str, Dict] = dict(doc["moves"])
        self.species: Dict[str, RefSpecies] = {}
        for const, s in doc["species"].items():
            self.species[const] = RefSpecies(
                const=const, name=s["name"], national_dex=s["national_dex"],
                stats=tuple(s["stats"]), types=tuple(s["types"]),
                abilities=tuple(s["abilities"]),
                catch_rate=s["catch_rate"], exp_yield=s["exp_yield"],
                ev_yield=tuple(s["ev_yield"]),
                gender_ratio=s["gender_ratio"], egg_cycles=s["egg_cycles"],
                friendship=s["friendship"], growth_rate=s["growth_rate"],
                egg_groups=tuple(s["egg_groups"]),
                level_up=tuple((int(a), b) for a, b in s["level_up"]),
                tmhm=frozenset(s["tmhm"]), tutor=frozenset(s["tutor"]),
                egg_moves=frozenset(s["egg_moves"]),
                evolutions=tuple(tuple(r) for r in s["evolutions"]))
        self.edges: List[Edge] = [
            Edge(src, tgt, meth, param)
            for src, sp in self.species.items()
            for meth, param, tgt in sp.evolutions
            if tgt in self.species and tgt != src]
        self.children: Dict[str, List[str]] = {}
        self.parents: Dict[str, List[str]] = {}
        for e in self.edges:
            kids = self.children.setdefault(e.parent, [])
            if e.child not in kids:
                kids.append(e.child)
            pars = self.parents.setdefault(e.child, [])
            if e.parent not in pars:
                pars.append(e.parent)
        self.families = family_components(self.species, self.children)
        self._family_of: Dict[str, frozenset] = {}
        self._stage: Dict[str, int] = {}
        for fam in self.families:
            ordered = [c for c in self.species if c in fam]
            for c, st in assign_stages(ordered, self.children).items():
                self._stage[c] = st
            for c in fam:
                self._family_of[c] = fam

    # -- structure ---------------------------------------------------------

    def family_of(self, const: str) -> frozenset:
        return self._family_of[const]

    def stage(self, const: str) -> int:
        return self._stage[const]

    def line_depth(self, const: str) -> int:
        return max(self._stage[c] for c in self._family_of[const])

    def stage_key(self, const: str) -> str:
        """``"single"`` for a species with no evolution relatives, otherwise
        ``"<stage>/<last stage>"`` — ``"0/2"`` is the first stage of a
        three-stage line."""
        if len(self._family_of[const]) == 1:
            return "single"
        return f"{self.stage(const)}/{self.line_depth(const)}"

    def is_physical_type(self, type_const: str) -> bool:
        return is_physical_type(type_const, self.types, self.physical_below)

    def is_damaging(self, move: str) -> bool:
        return int((self.moves.get(move) or {}).get("power") or 0) > 1


def is_physical_type(type_const: str, type_ids: Mapping[str, int],
                     boundary: str = "TYPE_MYSTERY") -> Optional[bool]:
    """The Generation 3 engine's split: a move is physical when its TYPE's
    number is below ``TYPE_MYSTERY`` (``IS_TYPE_PHYSICAL`` in
    ``include/battle.h``). Returns None when either number is unknown —
    a project with a per-move category field must use that field instead."""
    t, b = type_ids.get(type_const), type_ids.get(boundary)
    if t is None or b is None:
        return None
    return t < b


@lru_cache(maxsize=4)
def _load_cached(path: str, mtime: float) -> VanillaReference:
    with open(path, "r", encoding="utf-8") as fh:
        return VanillaReference(json.load(fh))


def load_vanilla_reference(path: Optional[str] = None) -> VanillaReference:
    """The bundled reference (read once and cached)."""
    p = path or REFERENCE_PATH
    return _load_cached(p, os.path.getmtime(p))


# ─────────────────────────────────────────────────────────────────────────────
# Learnset pattern classification
# ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class LearnsetEdge:
    """How one evolution's level-up list relates to its parent's."""
    edge: Edge
    pattern: str
    kept_share: float           # share of the parent's moves the child keeps
    same_level: int             # shared moves at the same level
    later: int                  # shared moves learned later by the child
    earlier: int
    new_moves: Tuple[str, ...]  # child moves the parent never learns
    level1_count: int
    level1_from_parent: int
    delay_factors: Tuple[float, ...]  # (child - evo) / (parent - evo)


def classify_learnset_edge(parent: RefSpecies, child: RefSpecies,
                           edge: Edge, siblings: int = 1) -> LearnsetEdge:
    """Classify one evolution's learnset pattern. The order of the checks
    is deliberate: the stone-style restricted list first (a child whose
    list is almost all level-1 moves, from a parent with a full list — it
    naturally keeps little of the parent's list, which must not read as a
    replacement), then replacement (a metamorphic child shares too little for
    any other label to mean anything), then split branches, then delayed
    versus identical timing."""
    pm, cm = parent.first_level(), child.first_level()
    shared = set(pm) & set(cm)
    kept = len(shared) / len(pm) if pm else 1.0
    same = sum(1 for m in shared if cm[m] == pm[m])
    later = sum(1 for m in shared if cm[m] > pm[m])
    earlier = len(shared) - same - later
    new = tuple(m for m, _l in sorted(cm.items(), key=lambda kv: kv[1])
                if m not in pm)
    lv1 = [m for lvl, m in child.level_up if lvl == 1]
    evo_level = (edge.param if edge.method_class == "level"
                 and isinstance(edge.param, int) else None)
    factors: List[float] = []
    if evo_level:
        for m in shared:
            if pm[m] > evo_level:
                factors.append((cm[m] - evo_level) / (pm[m] - evo_level))
    above_one = [lvl for lvl, _m in child.level_up if lvl > 1]

    if lv1 and len(above_one) <= 2 and len(pm) >= 6:
        pattern = PATTERN_RESTRICTED
    elif pm and kept < 1 / 3:
        pattern = PATTERN_METAMORPHIC
    elif siblings > 1:
        pattern = PATTERN_PARALLEL
    elif later:
        pattern = PATTERN_PROGRESSIVE
    else:
        pattern = PATTERN_IDENTICAL
    return LearnsetEdge(edge, pattern, kept, same, later, earlier, new,
                        len(lv1), sum(1 for m in lv1 if m in pm),
                        tuple(factors))


# ─────────────────────────────────────────────────────────────────────────────
# Benchmarks
# ─────────────────────────────────────────────────────────────────────────────

#: Family properties compared across each evolution.
FAMILY_PROPERTIES = ("growth_rate", "egg_cycles", "gender_ratio",
                     "egg_groups", "friendship", "types", "abilities")


@dataclass(frozen=True)
class Invariant:
    prop: str
    same: int
    total: int
    exceptions: Tuple[Tuple[str, str], ...]   # (parent, child)

    @property
    def share(self) -> float:
        return self.same / self.total if self.total else 1.0


class FamilyProfiles:
    """Benchmarks computed from a ``VanillaReference``. Built once; every
    attribute is plain data a UI or an analysis can read."""

    def __init__(self, ref: VanillaReference):
        self.ref = ref
        sp = ref.species
        by_stage: Dict[str, List[str]] = {}
        for c in sp:
            by_stage.setdefault(ref.stage_key(c), []).append(c)
        self.stage_members = by_stage

        def per_stage(fn) -> Dict[str, Distribution]:
            return {k: Distribution.of(fn(sp[c]) for c in v)
                    for k, v in sorted(by_stage.items())}

        self.bst_by_stage = per_stage(lambda s: s.bst)
        self.stat_by_stage = {
            i: per_stage(lambda s, i=i: s.stats[i]) for i in range(6)}
        self.catch_rate_by_stage = per_stage(lambda s: s.catch_rate)
        self.exp_yield_by_stage = per_stage(lambda s: s.exp_yield)
        self.ev_total_by_stage: Dict[str, Counter] = {
            k: Counter(sum(sp[c].ev_yield) for c in v)
            for k, v in sorted(by_stage.items())}

        # Step ratios and stat changes across each evolution.
        ratio_by_method: Dict[str, List[float]] = {}
        ratio_by_step: Dict[str, List[float]] = {}
        gain: Dict[int, List[int]] = {i: [] for i in range(6)}
        drops: List[Tuple[str, str, int, int, int]] = []
        top_kept = 0
        for e in ref.edges:
            a, b = sp[e.parent], sp[e.child]
            r = b.bst / a.bst
            ratio_by_method.setdefault(e.method_class, []).append(r)
            step = f"{ref.stage(e.parent)}->{ref.stage(e.child)} of " \
                   f"{ref.line_depth(e.parent) + 1}"
            ratio_by_step.setdefault(step, []).append(r)
            for i in range(6):
                gain[i].append(b.stats[i] - a.stats[i])
                if b.stats[i] < a.stats[i]:
                    drops.append((e.parent, e.child, i, a.stats[i],
                                  b.stats[i]))
            top_kept += (a.stats.index(max(a.stats))
                         == b.stats.index(max(b.stats)))
        self.bst_ratio_by_method = {k: Distribution.of(v)
                                    for k, v in sorted(ratio_by_method.items())}
        self.bst_ratio_by_step = {k: Distribution.of(v)
                                  for k, v in sorted(ratio_by_step.items())}
        self.bst_ratio = Distribution.of(
            sp[e.child].bst / sp[e.parent].bst for e in ref.edges)
        self.stat_gain = {i: Distribution.of(v) for i, v in gain.items()}
        self.stat_drops = tuple(drops)
        self.top_stat_kept = (top_kept, len(ref.edges))
        self.exp_yield_ratio = Distribution.of(
            sp[e.child].exp_yield / sp[e.parent].exp_yield
            for e in ref.edges)
        self.exp_yield_fit = _linear_fit(
            [(s.bst, s.exp_yield) for s in sp.values()])
        # Ties count: a yield on any of the joint-highest stats qualifies.
        ev_top = sum(1 for s in sp.values()
                     if any(s.ev_yield[i] for i in range(6)
                            if s.stats[i] == max(s.stats)))
        self.ev_includes_top_stat = (ev_top, len(sp))

        # Family property invariants.
        inv = {}
        for prop in FAMILY_PROPERTIES:
            exc = tuple((e.parent, e.child) for e in ref.edges
                        if getattr(sp[e.parent], prop)
                        != getattr(sp[e.child], prop))
            inv[prop] = Invariant(prop, len(ref.edges) - len(exc),
                                  len(ref.edges), exc)
        self.invariants = inv
        self.types_share_one = sum(
            1 for e in ref.edges
            if sp[e.parent].type_set & sp[e.child].type_set)

        # Learnset patterns.
        self.learnset_edges = tuple(
            classify_learnset_edge(sp[e.parent], sp[e.child], e,
                                   len(ref.children.get(e.parent, [])))
            for e in ref.edges)
        self.pattern_counts = Counter(le.pattern for le in self.learnset_edges)
        self.delay_factor = Distribution.of(
            f for le in self.learnset_edges for f in le.delay_factors)
        self.kept_share = Distribution.of(
            le.kept_share for le in self.learnset_edges)
        self.level1_count = Counter(le.level1_count
                                    for le in self.learnset_edges)
        l1 = sum(le.level1_count for le in self.learnset_edges)
        self.level1_from_parent_share = (
            sum(le.level1_from_parent for le in self.learnset_edges) / l1
            if l1 else 0.0)
        # Per evolution method: how often each pattern is used (the learnset
        # designer's starting pattern for a link of that method); per
        # pattern: how many level-1 moves the evolved form has; per stage of
        # the parent: the level a level evolution happens at (the designer's
        # "known by" level for an evolution with no level).
        by_method: Dict[str, Counter] = {}
        lv1_by_pattern: Dict[str, List[int]] = {}
        for le in self.learnset_edges:
            by_method.setdefault(le.edge.method_class, Counter())[
                le.pattern] += 1
            lv1_by_pattern.setdefault(le.pattern, []).append(le.level1_count)
        self.pattern_by_method = by_method
        self.level1_count_by_pattern = {
            k: Distribution.of(v) for k, v in sorted(lv1_by_pattern.items())}
        evo_levels: Dict[int, List[int]] = {}
        for e in ref.edges:
            if e.method_class == "level" and isinstance(e.param, int):
                evo_levels.setdefault(ref.stage(e.parent), []).append(e.param)
        self.evolution_level_by_stage = {
            k: Distribution.of(v) for k, v in sorted(evo_levels.items())}
        self.learnset_size_by_stage = per_stage(lambda s: len(s.level_up))
        self.last_level_by_stage = per_stage(
            lambda s: max([lvl for lvl, _m in s.level_up] or [0]))
        self.gap_by_stage = {
            k: Distribution.of(g for c in v for g in _gaps(sp[c]))
            for k, v in sorted(by_stage.items())}
        self.metamorphic_species = tuple(
            c for c, s in sp.items() if len(s.level_up) <= 3)

        # Machine, tutor and egg moves.
        self.tmhm_superset = (sum(1 for e in ref.edges
                                  if sp[e.parent].tmhm <= sp[e.child].tmhm),
                              len(ref.edges))
        self.tutor_superset = (sum(1 for e in ref.edges
                                   if sp[e.parent].tutor <= sp[e.child].tutor),
                               len(ref.edges))
        egg_holders = [c for c, s in sp.items() if s.egg_moves]
        self.egg_move_holders = len(egg_holders)
        self.egg_moves_on_evolved = tuple(c for c in egg_holders
                                          if ref.stage(c) > 0)

        # STAB timing and the move distribution.
        first: List[int] = []
        none: List[str] = []
        for c, s in sp.items():
            lvl = first_stab_level(s, ref)
            if lvl is None:
                none.append(c)
            else:
                first.append(lvl)
        self.first_stab_level = Distribution.of(first)
        self.no_level_up_stab = tuple(none)
        counts: Counter = Counter()
        for s in sp.values():
            counts.update(set(m for _l, m in s.level_up))
        self.level_up_move_counts = counts
        self.moves_never_levelled = tuple(
            m for m in ref.moves if m not in counts)
        self.damaging_level_up_by_type = Counter(
            ref.moves[m]["type"] for m in counts
            if m in ref.moves and ref.is_damaging(m))

    def summary(self) -> Dict:
        """The headline benchmarks as plain JSON-ready data."""
        return {
            "species": len(self.ref.species),
            "families": len(self.ref.families),
            "edges": len(self.ref.edges),
            "bst_by_stage": {k: d.as_dict()
                             for k, d in self.bst_by_stage.items()},
            "bst_ratio_by_method": {k: d.as_dict() for k, d
                                    in self.bst_ratio_by_method.items()},
            "delay_factor": self.delay_factor.as_dict(),
            "pattern_counts": dict(self.pattern_counts),
            "invariants": {k: [v.same, v.total]
                           for k, v in self.invariants.items()},
            "ev_total_by_stage": {k: dict(v) for k, v
                                  in self.ev_total_by_stage.items()},
        }


def _gaps(s: RefSpecies) -> List[int]:
    levels = sorted(set(lvl for lvl, _m in s.level_up if lvl > 1))
    return [b - a for a, b in zip(levels, levels[1:])]


def first_stab_level(s: RefSpecies, ref: VanillaReference) -> Optional[int]:
    """Lowest level at which the species learns a damaging move of its own
    type by level-up; None when it never does."""
    for lvl, mv in sorted(s.level_up):
        move = ref.moves.get(mv)
        if move and ref.is_damaging(mv) and move["type"] in s.type_set:
            return lvl
    return None


def _linear_fit(points: Sequence[Tuple[float, float]]
                ) -> Tuple[float, float, float]:
    """Least squares ``y = slope * x + intercept``, plus Pearson r."""
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    slope = sxy / sxx if sxx else 0.0
    r = sxy / (sxx * syy) ** 0.5 if sxx and syy else 0.0
    return slope, my - slope * mx, r


@lru_cache(maxsize=1)
def vanilla_profiles() -> FamilyProfiles:
    """Benchmarks for the bundled reference (computed once)."""
    return FamilyProfiles(load_vanilla_reference())
