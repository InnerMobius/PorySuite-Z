"""core/family_balance.py — Family Balance Assistant, phase 3: compare the
members of a balancing family, and suggest normalized values.

* ``compare_family`` lays the members side by side (stats, BST, types,
  abilities, innates, breeding, growth, catch rate, EXP and EV yield) and
  marks cells that break the patterns vanilla FireRed families follow. Every
  mark carries its basis in plain English. The marks are ADVICE: nothing is
  changed, and a field the user marked as an intentional difference
  (``FamilyConfig.set_intentional``) is shown as such instead.
* ``suggest`` works out normalized values from a foundation species the user
  picks: stats from vanilla stage ratios or a chosen vanilla family's
  progression, each member's stat shape (its own, the foundation's, the
  nearest vanilla species of the same stage, or the chosen vanilla family's),
  catch rate, EXP and EV yield from the vanilla stage models, and family
  properties copied from the foundation. The foundation itself is never
  changed, and intentional differences are skipped.
* ``build_document`` turns the suggestions the user ticked into a species
  JSON document, so they are checked and applied by
  ``core.species_json.plan_import`` / ``apply_import`` exactly like an
  import: validated, refused if the data changed meanwhile, and applied as
  ordinary unsaved edits (Save keeps them, F5 drops them).

Species data is read with ``species_json.current_groups`` — the same reading
the JSON export uses — so values this module does not understand (a macro, a
constant) are shown as text, never compared as numbers and never suggested
over. Pure logic, no Qt; writes nothing.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core.family_profiles import STAT_NAMES, FamilyProfiles
from core.stat_balance import STAT_KEYS

STAT_FIELDS = ("baseHP", "baseAttack", "baseDefense",
               "baseSpAttack", "baseSpDefense", "baseSpeed")
EV_FIELDS = ("evYield_HP", "evYield_Attack", "evYield_Defense",
             "evYield_SpAttack", "evYield_SpDefense", "evYield_Speed")

# Fields: the unit of comparison rows, normalization and intentional marks.
F_STATS = "base_stats"
F_TYPES = "types"
F_ABILITIES = "abilities"
F_INNATES = "innates"
F_GROWTH = "growth"
F_BREEDING = "breeding"
F_CATCH = "catch_rate"
F_EXP = "exp_yield"
F_EV = "ev_yield"
# Learnset fields (phase 4, core/family_learnsets.py): whole lists.
F_LEVEL_UP = "level_up_moves"
F_TMHM = "tm_hm_moves"
F_TUTOR = "tutor_moves"
F_EGG = "egg_moves"
LEARNSET_FIELDS = (F_LEVEL_UP, F_TMHM, F_TUTOR, F_EGG)

FIELD_LABELS = {
    F_STATS: "Base stats", F_TYPES: "Types", F_ABILITIES: "Abilities",
    F_INNATES: "Innate abilities", F_GROWTH: "Growth rate and friendship",
    F_BREEDING: "Breeding (gender, egg groups, egg cycles)",
    F_CATCH: "Catch rate", F_EXP: "EXP yield", F_EV: "EV yield",
    F_LEVEL_UP: "Level-up moves", F_TMHM: "TM/HM moves",
    F_TUTOR: "Tutor moves", F_EGG: "Egg moves",
}

#: Fields normalization can suggest, in the order they are worked out
#: (EXP and EV yield use the suggested stats).
NORMALIZABLE = (F_STATS, F_CATCH, F_EXP, F_EV, F_GROWTH, F_BREEDING,
                F_ABILITIES, F_INNATES)
#: Fields copied from the foundation (vanilla keeps them across a family).
COPY_FIELDS = (F_GROWTH, F_BREEDING, F_ABILITIES, F_INNATES)

#: field -> (species JSON group, keys inside it; None = the whole value)
FIELD_GROUPS: Dict[str, Tuple[str, Optional[Tuple[str, ...]]]] = {
    F_STATS: ("base_stats", STAT_FIELDS),
    F_CATCH: ("catch_and_exp", ("catchRate",)),
    F_EXP: ("catch_and_exp", ("expYield",)),
    F_EV: ("ev_yield", EV_FIELDS),
    F_GROWTH: ("growth", None),
    F_BREEDING: ("breeding", None),
    F_ABILITIES: ("abilities", None),
    F_INNATES: ("innates", None),
    F_TYPES: ("types", None),
    F_LEVEL_UP: ("level_up_moves", None),
    F_TMHM: ("tm_hm_moves", None),
    F_TUTOR: ("tutor_moves", None),
    F_EGG: ("egg_moves", None),
}

LEVEL_OK = ""
LEVEL_NOTE = "note"            # worth a look
LEVEL_FLAG = "flag"            # outside everything vanilla does
LEVEL_INTENTIONAL = "intentional"
_RANK = {LEVEL_OK: 0, LEVEL_NOTE: 1, LEVEL_FLAG: 2}

BST_KEEP = "keep"
BST_STAGE_RATIOS = "stage_ratios"
BST_VANILLA_FAMILY = "vanilla_family"
BST_SOURCES = {
    BST_KEEP: "Keep each member's current total",
    BST_STAGE_RATIOS: "Vanilla stage ratios from the foundation",
    BST_VANILLA_FAMILY: "A vanilla family's progression",
}
SHAPE_OWN = "own"
SHAPE_FOUNDATION = "foundation"
SHAPE_NEAREST = "nearest_vanilla"
SHAPE_VANILLA_FAMILY = "vanilla_family"
SHAPE_SOURCES = {
    SHAPE_OWN: "Each member's own stat shape",
    SHAPE_FOUNDATION: "The foundation's stat shape",
    SHAPE_NEAREST: "The nearest vanilla species of the same stage",
    SHAPE_VANILLA_FAMILY: "The vanilla family's shapes",
}


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────

def _num(v) -> Optional[int]:
    """An int value, or None for anything else (macros, constants, text)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        t = v.strip()
        if t.lstrip("-").isdigit():
            return int(t)
    return None


def _stats(groups: Mapping) -> Optional[List[int]]:
    bs = groups.get("base_stats")
    if not isinstance(bs, dict):
        return None
    vals = [_num(bs.get(k)) for k in STAT_FIELDS]
    return None if any(v is None for v in vals) else vals


def _evs(groups: Mapping) -> Optional[List[int]]:
    ev = groups.get("ev_yield")
    if not isinstance(ev, dict):
        return None
    vals = [_num(ev.get(k)) for k in EV_FIELDS]
    return None if any(v is None for v in vals) else vals


def _get(groups: Mapping, group: str, key: Optional[str] = None):
    g = groups.get(group)
    if key is None:
        return g
    return g.get(key) if isinstance(g, dict) else None


def _short(const, prefix: str) -> str:
    t = str(const)
    if t.startswith(prefix):
        t = t[len(prefix):]
    return t.replace("_", " ").title()


def _list_text(values, prefix: str) -> str:
    if not isinstance(values, list):
        return "—" if values is None else str(values)
    # A repeated entry (vanilla writes a single type or egg group twice)
    # is shown once; the stored value is not touched.
    shown = dict.fromkeys(_short(v, prefix) for v in values
                          if str(v) not in (prefix + "NONE", "NONE", ""))
    return ", ".join(shown) or "—"


def gender_text(v) -> str:
    n = _num(v)
    if n is None:
        return "—" if v is None else str(v)
    if n == 255:
        return "Genderless"
    if n == 254:
        return "Always female"
    if n == 0:
        return "Always male"
    return f"{n * 100 / 255:.1f}% female"


def ev_text(evs: Optional[Sequence[int]]) -> str:
    if evs is None:
        return "—"
    parts = [f"+{v} {STAT_NAMES[i]}" for i, v in enumerate(evs) if v]
    return ", ".join(parts) or "none"


def stage_text(stage: int) -> str:
    """A stage as people count it: stored stages start at 0, shown ones at
    1 (``stage_text(0)`` -> ``"stage 1"``)."""
    return f"stage {int(stage) + 1}"


def stage_label(key: str, plural: bool = True) -> str:
    """``"first stages of three-stage lines"`` (or singular)."""
    pl = "s" if plural else ""
    if key == "single":
        return "single-stage species"
    s, d = key.split("/")
    words = {1: "two", 2: "three"}
    pos = "first" if s == "0" else "final" if s == d else "middle"
    return (f"{pos} stage{pl} of {'a ' if not plural else ''}"
            f"{words.get(int(d), int(d) + 1)}-stage line{pl}")


def vanilla_stage_key(stage: int, depth: int, size: int) -> str:
    """The vanilla benchmark key for a project stage. Vanilla lines have at
    most three stages, so deeper project lines are mapped by position."""
    if size <= 1 or depth <= 0:
        return "single"
    if depth <= 2:
        return f"{stage}/{depth}"
    return f"{int(round(2 * stage / depth))}/2"


def ev_category(key: str) -> str:
    """The ``core.ev_yield`` stage category for a vanilla key."""
    if key == "single":
        return "standalone"
    s, d = key.split("/")
    return "first" if s == "0" else "final" if s == d else "middle"


def _distribute(shape: Sequence[float], target: int) -> List[int]:
    """Six stats with the proportions *shape* adding up to *target*, each
    1–255 (the engine stores them in a byte)."""
    target = max(6, min(6 * 255, int(round(target))))
    raw = [max(0.0, s) * target for s in shape]
    vals = [min(255, max(1, int(math.floor(r)))) for r in raw]
    rest = target - sum(vals)
    order = sorted(range(6), key=lambda i: raw[i] - math.floor(raw[i]),
                   reverse=rest > 0)
    guard = 0
    while rest and guard < 6 * 300:
        i = order[guard % 6]
        if rest > 0 and vals[i] < 255:
            vals[i] += 1
            rest -= 1
        elif rest < 0 and vals[i] > 1:
            vals[i] -= 1
            rest += 1
        guard += 1
    return vals


def _shape(stats: Sequence[int]) -> Optional[List[float]]:
    total = sum(stats)
    return [s / total for s in stats] if total > 0 else None


# ─────────────────────────────────────────────────────────────────────────────
# The family as seen by comparison and normalization
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class FamilyView:
    members: List[str]
    stages: Dict[str, int]
    keys: Dict[str, str]                 # member -> vanilla stage key
    parents: Dict[str, List[str]]        # member -> previous-stage members
    names: Dict[str, str]
    groups: Dict[str, Dict]              # member -> species JSON groups

    def name(self, sp: str) -> str:
        return self.names.get(sp) or sp.replace("SPECIES_", "").title()


def family_view(family, network, groups: Mapping[str, Mapping],
                names: Optional[Mapping[str, str]] = None) -> FamilyView:
    """*family* is a ``family_config.BalanceFamily``; *groups* comes from
    ``species_json.current_groups``. A member's parents are the family
    members linked to it from an earlier stage by a balancing link, or, in
    a hand-made group with no such link, the members one stage earlier."""
    members = [m for m in family.members if m in groups]
    inside = set(members)
    stages = {m: family.stages[m] for m in members}
    depth = max(stages.values()) if stages else 0
    keys = {m: vanilla_stage_key(stages[m], depth, len(members))
            for m in members}
    parents: Dict[str, List[str]] = {m: [] for m in members}
    for p, cs in network.balance_forward.items():
        if p not in inside:
            continue
        for c in cs:
            if c in inside and stages[c] > stages[p] and p not in parents[c]:
                parents[c].append(p)
    for m in members:
        if not parents[m] and stages[m] > 0:
            parents[m] = [x for x in members if stages[x] == stages[m] - 1]
    nm = {m: (names or {}).get(m) or network.display(m) for m in members}
    return FamilyView(members, stages, keys, parents, nm,
                      {m: dict(groups[m]) for m in members})


# ─────────────────────────────────────────────────────────────────────────────
# Comparison
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Cell:
    text: str
    level: str = LEVEL_OK
    reasons: List[str] = field(default_factory=list)

    def mark(self, level: str, reason: str) -> None:
        if _RANK.get(level, 0) > _RANK.get(self.level, 0):
            self.level = level
        self.reasons.append(reason)

    @property
    def reason(self) -> str:
        return "\n".join(self.reasons)


@dataclass
class Row:
    key: str
    label: str
    field: str
    cells: Dict[str, Cell]


def _position_mark(cell: Cell, value: int, dist, what: str,
                   key: str, strong: bool = True) -> None:
    if dist is None:
        return
    pos = dist.position(value)
    if pos == "typical":
        return
    band = (f"vanilla {stage_label(key)}: {what} {dist.minimum:g}–"
            f"{dist.maximum:g}, usually {dist.p10:g}–{dist.p90:g} "
            f"(median {dist.median:g})")
    if pos in ("below", "above"):
        cell.mark(LEVEL_FLAG if strong else LEVEL_NOTE,
                  f"{'Lower' if pos == 'below' else 'Higher'} than any "
                  f"vanilla species at this stage — {band}.")
    else:
        cell.mark(LEVEL_NOTE, f"Unusually {pos} for its stage — {band}.")


def compare_family(view: FamilyView, profiles: FamilyProfiles,
                   config=None) -> List[Row]:
    """The comparison rows for *view*. See the module docstring."""
    ref = profiles.ref
    inv = profiles.invariants
    n_edges = len(ref.edges)
    rows: List[Row] = []
    members = view.members
    g = view.groups

    def parent_names(m):
        return ", ".join(view.name(p) for p in view.parents[m])

    # Stats and BST.
    drop_edges = len({(p, c) for p, c, *_ in profiles.stat_drops})
    for i, (fld, label) in enumerate(zip(STAT_FIELDS, STAT_NAMES)):
        cells = {}
        for m in members:
            v = _get(g[m], "base_stats", fld)
            cell = Cell("—" if v is None else str(v))
            nv = _num(v)
            for p in view.parents[m]:
                pv = _num(_get(g[p], "base_stats", fld))
                if nv is not None and pv is not None and nv < pv:
                    cell.mark(LEVEL_NOTE,
                              f"Lower than {view.name(p)} ({pv}). Vanilla "
                              f"lowers a stat in {drop_edges} of {n_edges} "
                              f"evolutions (cocoons and trade-offs).")
            cells[m] = cell
        rows.append(Row(f"stat:{fld}", label, F_STATS, cells))
    cells = {}
    for m in members:
        st = _stats(g[m])
        if st is None:
            cells[m] = Cell("—")
            continue
        total = sum(st)
        cell = Cell(str(total))
        key = view.keys[m]
        _position_mark(cell, total, profiles.bst_by_stage.get(key), "BST", key)
        for p in view.parents[m]:
            ps = _stats(g[p])
            if not ps or not sum(ps):
                continue
            r = total / sum(ps)
            d = view.stages[m]
            depth = max(view.stages.values())
            dist = (profiles.bst_ratio_by_step.get(
                f"{d - 1}->{d} of {depth + 1}") or profiles.bst_ratio)
            pos = dist.position(r)
            if pos != "typical":
                cell.mark(
                    LEVEL_FLAG if pos in ("below", "above") else LEVEL_NOTE,
                    f"×{r:.2f} of {view.name(p)}'s total. Vanilla steps "
                    f"like this are ×{dist.minimum:.2f}–×{dist.maximum:.2f}"
                    f", usually ×{dist.p10:.2f}–×{dist.p90:.2f} (median "
                    f"×{dist.median:.2f}).")
        cells[m] = cell
    rows.append(Row("bst", "BST", F_STATS, cells))

    # Types.
    cells = {}
    for m in members:
        types = _get(g[m], "types")
        cell = Cell(_list_text(types, "TYPE_"))
        mine = {t for t in (types or []) if t != "TYPE_NONE"} \
            if isinstance(types, list) else None
        for p in view.parents[m]:
            pt = _get(g[p], "types")
            theirs = {t for t in (pt or []) if t != "TYPE_NONE"} \
                if isinstance(pt, list) else None
            if mine is not None and theirs is not None \
                    and not (mine & theirs):
                cell.mark(LEVEL_NOTE,
                          f"Shares no type with {view.name(p)}. Vanilla "
                          f"keeps at least one type in "
                          f"{profiles.types_share_one} of {n_edges} "
                          f"evolutions.")
        cells[m] = cell
    rows.append(Row("types", "Types", F_TYPES, cells))

    def same_as_parent_row(key, label, fld, getter, text, prop=None):
        cells = {}
        any_value = False
        for m in members:
            v = getter(g[m])
            any_value = any_value or v is not None
            cell = Cell(text(v))
            for p in view.parents[m]:
                pv = getter(g[p])
                if v is not None and pv is not None and v != pv:
                    basis = ""
                    if prop and prop in inv:
                        basis = (f" Vanilla keeps it in {inv[prop].same} of "
                                 f"{inv[prop].total} evolutions.")
                    cell.mark(LEVEL_NOTE, f"Differs from {view.name(p)} "
                                          f"({text(pv)}).{basis}")
            cells[m] = cell
        if any_value:
            rows.append(Row(key, label, fld, cells))

    same_as_parent_row("abilities", "Abilities", F_ABILITIES,
                       lambda x: _get(x, "abilities"),
                       lambda v: _list_text(v, "ABILITY_"), "abilities")
    same_as_parent_row("innates", "Innate abilities", F_INNATES,
                       lambda x: _get(x, "innates"),
                       lambda v: _list_text(v, "ABILITY_"))
    same_as_parent_row("growth_rate", "Growth rate", F_GROWTH,
                       lambda x: _get(x, "growth", "growthRate"),
                       lambda v: "—" if v is None else _short(v, "GROWTH_"),
                       "growth_rate")
    same_as_parent_row("friendship", "Base friendship", F_GROWTH,
                       lambda x: _get(x, "growth", "friendship"),
                       lambda v: "—" if v is None else str(v), "friendship")
    same_as_parent_row("gender", "Gender ratio", F_BREEDING,
                       lambda x: _get(x, "breeding", "genderRatio"),
                       gender_text, "gender_ratio")
    same_as_parent_row("egg_groups", "Egg groups", F_BREEDING,
                       lambda x: _get(x, "breeding", "eggGroups"),
                       lambda v: _list_text(v, "EGG_GROUP_"), "egg_groups")
    same_as_parent_row("egg_cycles", "Egg cycles", F_BREEDING,
                       lambda x: _get(x, "breeding", "eggCycles"),
                       lambda v: "—" if v is None else str(v), "egg_cycles")

    # Catch rate and EXP yield.
    for key_, label, fld, gkey, dists, falls in (
            ("catch", "Catch rate", F_CATCH, "catchRate",
             profiles.catch_rate_by_stage, True),
            ("exp", "EXP yield", F_EXP, "expYield",
             profiles.exp_yield_by_stage, False)):
        cells = {}
        for m in members:
            v = _get(g[m], "catch_and_exp", gkey)
            cell = Cell("—" if v is None else str(v))
            nv = _num(v)
            if nv is not None:
                _position_mark(cell, nv, dists.get(view.keys[m]),
                               label.lower(), view.keys[m], strong=False)
                for p in view.parents[m]:
                    pv = _num(_get(g[p], "catch_and_exp", gkey))
                    if pv is None:
                        continue
                    if falls and nv > pv:
                        cell.mark(LEVEL_NOTE,
                                  f"Easier to catch than {view.name(p)} "
                                  f"({pv}). Vanilla catch rates fall or stay "
                                  f"the same as a line evolves.")
                    if not falls and nv < pv:
                        cell.mark(LEVEL_NOTE,
                                  f"Gives less EXP than {view.name(p)} "
                                  f"({pv}). Vanilla EXP yield rises with "
                                  f"each stage (median ×"
                                  f"{profiles.exp_yield_ratio.median:.2f}).")
            cells[m] = cell
        rows.append(Row(key_, label, fld, cells))

    # EV yield.
    cells = {}
    for m in members:
        evs = _evs(g[m])
        cell = Cell(ev_text(evs))
        if evs is not None:
            key = view.keys[m]
            totals = profiles.ev_total_by_stage.get(key)
            total = sum(evs)
            if totals:
                usual = ", ".join(f"{t} point{'s' if t != 1 else ''} "
                                  f"({n})" for t, n in totals.most_common())
                if total not in totals:
                    cell.mark(LEVEL_FLAG,
                              f"{total} EV point(s). No vanilla "
                              f"{stage_label(key)} gives that many — they "
                              f"give {usual}.")
                elif total != totals.most_common(1)[0][0]:
                    cell.mark(LEVEL_NOTE,
                              f"{total} EV point(s). Vanilla "
                              f"{stage_label(key)} give {usual}.")
            st = _stats(g[m])
            if st and not any(evs[i] for i in range(6) if st[i] == max(st)):
                a, b = profiles.ev_includes_top_stat
                cell.mark(LEVEL_NOTE,
                          f"Does not yield its highest stat. {a} of {b} "
                          f"vanilla species do.")
        cells[m] = cell
    rows.append(Row("ev", "EV yield", F_EV, cells))

    if config is not None:
        for row in rows:
            for m, cell in row.cells.items():
                if cell.level and config.is_intentional(m, row.field):
                    cell.level = LEVEL_INTENTIONAL
                    cell.reasons.insert(
                        0, "Marked as an intentional difference.")
    return rows


# ─────────────────────────────────────────────────────────────────────────────
# Normalization
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Options:
    foundation: str
    fields: Tuple[str, ...] = (F_STATS, F_CATCH, F_EXP, F_EV)
    bst_source: str = BST_STAGE_RATIOS
    shape_source: str = SHAPE_OWN
    vanilla_family: str = ""      # any vanilla species of the chosen family


@dataclass
class Suggestion:
    species: str
    field: str
    before: Any                   # the field's current value(s)
    after: Any                    # the suggested value(s)
    reason: str
    warnings: Tuple[str, ...] = ()   # shown beside it; never block applying

    @property
    def key(self) -> Tuple[str, str]:
        return (self.species, self.field)


@dataclass
class Skipped:
    species: str
    field: str
    reason: str


#: Compare rows whose cells can be edited in place: row key ->
#: (field, group, key, lowest, highest). The highest grows to fit a project
#: whose current value is already larger (a wider field in its struct).
NUMBER_ROWS: Dict[str, Tuple[str, str, str, int, int]] = {
    **{f"stat:{f}": (F_STATS, "base_stats", f, 1, 255) for f in STAT_FIELDS},
    "catch": (F_CATCH, "catch_and_exp", "catchRate", 0, 255),
    "exp": (F_EXP, "catch_and_exp", "expYield", 0, 255),
    "friendship": (F_GROWTH, "growth", "friendship", 0, 255),
    "egg_cycles": (F_BREEDING, "breeding", "eggCycles", 0, 255),
}


def number_range(view: FamilyView, species: str, row_key: str
                 ) -> Optional[Tuple[int, int, int]]:
    """``(current value, lowest, highest)`` when *species*'s cell of the
    Compare row *row_key* can be edited as a number; None when the row is
    not a number row, or the value is not a plain number (a macro or a
    constant is kept as it is, never turned into a number)."""
    spec = NUMBER_ROWS.get(row_key)
    if spec is None:
        return None
    _fld, group, key, lo, hi = spec
    data = _get(view.groups.get(species) or {}, group)
    if not isinstance(data, dict) or key not in data:
        return None
    cur = _num(data[key])
    if cur is None:
        return None
    return cur, lo, (65535 if cur > hi else hi)


def number_edit(view: FamilyView, species: str, row_key: str, value: int
                ) -> Optional[Suggestion]:
    """The change that sets one Compare cell to *value*, or None when it
    changes nothing. Only that key changes: a group applied whole (growth,
    breeding) carries every other key of the species exactly as it is."""
    rng = number_range(view, species, row_key)
    if rng is None:
        raise ValueError(f"{row_key} of {species} cannot be edited here")
    cur, lo, hi = rng
    if not lo <= int(value) <= hi:
        raise ValueError(f"{value} is outside {lo}–{hi}")
    if int(value) == cur:
        return None
    fld, group, key, _lo, _hi = NUMBER_ROWS[row_key]
    data = view.groups[species][group]
    if FIELD_GROUPS[fld][1] is None:
        before, after = dict(data), dict(data)
        after[key] = int(value)
    else:
        before, after = {key: data[key]}, {key: int(value)}
    return Suggestion(species, fld, before, after,
                      f"Edited on the Compare page: {key} {cur} → {value}.")


def available_fields(view: FamilyView) -> List[str]:
    """The normalizable fields this family has data for (innate abilities
    only exist in some projects)."""
    return [f for f in NORMALIZABLE
            if any(FIELD_GROUPS[f][0] in g for g in view.groups.values())]


def vanilla_family_choices(profiles: FamilyProfiles) -> List[Tuple[str, str]]:
    """``(first species, "A → B → C")`` for every vanilla family with more
    than one member, in National Dex order."""
    ref = profiles.ref
    out = []
    for fam in ref.families:
        if len(fam) < 2:
            continue
        ms = sorted(fam, key=lambda c: (ref.stage(c),
                                        ref.species[c].national_dex or 9999))
        first = min(fam, key=lambda c: ref.species[c].national_dex or 9999)
        out.append((ref.species[first].national_dex or 9999, first,
                    " → ".join(ref.species[c].name.title() for c in ms)))
    out.sort()
    return [(c, label) for _n, c, label in out]


def _vanilla_family_by_stage(profiles, const) -> Dict[int, str]:
    ref = profiles.ref
    by: Dict[int, str] = {}
    for c in sorted(ref.family_of(const),
                    key=lambda c: ref.species[c].national_dex or 9999):
        by.setdefault(ref.stage(c), c)
    return by


def _map_stage(stage: int, depth: int, vdepth: int) -> int:
    if depth <= 0 or vdepth <= 0:
        return 0
    return int(round(stage * vdepth / depth))


def _step_ratio(profiles, i: int, depth: int) -> float:
    d = profiles.bst_ratio_by_step.get(f"{i}->{i + 1} of {depth + 1}")
    return (d or profiles.bst_ratio).median


def _quantile_map(value: int, src: Sequence[int], dst: Sequence[int]) -> int:
    """The value at *value*'s position in *src*, taken from *dst*."""
    src, dst = sorted(src), sorted(dst)
    below = sum(1 for v in src if v < value)
    equal = sum(1 for v in src if v == value)
    frac = (below + equal / 2) / len(src)
    return dst[min(len(dst) - 1, int(frac * len(dst)))]


def suggest(view: FamilyView, profiles: FamilyProfiles, options: Options,
            config=None) -> Tuple[List[Suggestion], List[Skipped]]:
    """Suggestions for every member except the foundation, for the fields
    in *options*. Members whose value already matches get none."""
    from core.ev_yield import suggest_ev_yield
    ref = profiles.ref
    f = options.foundation
    if f not in view.groups:
        raise ValueError(f"{f} is not a member of this family")
    fields = [x for x in NORMALIZABLE if x in options.fields]
    depth = max(view.stages.values()) if view.stages else 0
    fname = view.name(f)
    out: List[Suggestion] = []
    skipped: List[Skipped] = []
    others = [m for m in view.members if m != f]
    new_stats: Dict[str, List[int]] = {}
    fstats = _stats(view.groups[f])
    if fstats:
        new_stats[f] = fstats

    vfam = (_vanilla_family_by_stage(profiles, options.vanilla_family)
            if options.vanilla_family in ref.species else {})
    vdepth = max(vfam) if vfam else 0
    if (options.bst_source == BST_VANILLA_FAMILY
            or options.shape_source == SHAPE_VANILLA_FAMILY) and not vfam \
            and F_STATS in fields:
        skipped.append(Skipped(f, F_STATS, "Choose a vanilla family first."))
        fields.remove(F_STATS)

    def vmember(stage: int) -> Optional[str]:
        if not vfam:
            return None
        s = _map_stage(stage, depth, vdepth)
        return vfam.get(s) or vfam[min(vfam, key=lambda k: abs(k - s))]

    def intentional(m, fld) -> bool:
        if config is not None and config.is_intentional(m, fld):
            skipped.append(Skipped(m, fld, "Marked as an intentional "
                                           "difference."))
            return True
        return False

    for m in others:
        name = view.name(m)
        groups = view.groups[m]
        stats = _stats(groups)
        for fld in fields:
            if intentional(m, fld):
                continue
            group, keys = FIELD_GROUPS[fld]
            if fld == F_STATS:
                if not fstats or not stats:
                    skipped.append(Skipped(
                        m, fld, "A base stat is not a plain number."))
                    continue
                s_m, s_f = view.stages[m], view.stages[f]
                why = []
                if options.bst_source == BST_KEEP:
                    target = sum(stats)
                    why.append(f"keeps its total of {target}")
                elif options.bst_source == BST_STAGE_RATIOS:
                    ratio = 1.0
                    lo, hi = sorted((s_m, s_f))
                    for i in range(lo, hi):
                        ratio *= _step_ratio(profiles, i, depth)
                    if s_m < s_f:
                        ratio = 1 / ratio
                    target = int(round(sum(fstats) * ratio))
                    why.append(
                        f"total {target} = {fname}'s {sum(fstats)} × "
                        f"{ratio:.2f} (vanilla median steps between "
                        f"{stage_text(s_f)} and {stage_text(s_m)})" if s_m != s_f else
                        f"total {target}, the same as {fname} (same stage)")
                else:
                    vm, vf = vmember(s_m), vmember(s_f)
                    vb_m, vb_f = ref.species[vm].bst, ref.species[vf].bst
                    target = int(round(sum(fstats) * vb_m / vb_f))
                    why.append(
                        f"total {target} = {fname}'s {sum(fstats)} × "
                        f"{vb_m}/{vb_f} ({ref.species[vm].name.title()} / "
                        f"{ref.species[vf].name.title()})")
                if options.shape_source == SHAPE_OWN:
                    shape = _shape(stats)
                    why.append("keeps its own stat proportions")
                elif options.shape_source == SHAPE_FOUNDATION:
                    shape = _shape(fstats)
                    why.append(f"uses {fname}'s stat proportions")
                elif options.shape_source == SHAPE_NEAREST:
                    own = _shape(stats)
                    pool = profiles.stage_members.get(view.keys[m]) or []
                    best = min(pool, key=lambda c: sum(
                        (a - b) ** 2 for a, b in
                        zip(own, _shape(ref.species[c].stats))),
                        default=None) if own else None
                    if best is None:
                        skipped.append(Skipped(m, fld, "No vanilla species "
                                                       "to compare with."))
                        continue
                    shape = _shape(ref.species[best].stats)
                    why.append(f"uses the proportions of "
                               f"{ref.species[best].name.title()}, the "
                               f"closest vanilla "
                               f"{stage_label(view.keys[m], False)} in "
                               f"shape")
                else:
                    vm = vmember(s_m)
                    shape = _shape(ref.species[vm].stats)
                    why.append(f"uses {ref.species[vm].name.title()}'s "
                               f"stat proportions")
                if shape is None:
                    skipped.append(Skipped(m, fld, "Its stats add up to 0."))
                    continue
                vals = _distribute(shape, target)
                new_stats[m] = vals
                if vals != stats:
                    out.append(Suggestion(
                        m, fld, dict(zip(STAT_FIELDS, stats)),
                        dict(zip(STAT_FIELDS, vals)),
                        f"{name}: " + "; ".join(why) + "."))
                continue
            if fld == F_CATCH:
                fv = _num(_get(view.groups[f], group, "catchRate"))
                cur = _get(groups, group, "catchRate")
                src = [ref.species[c].catch_rate for c in
                       profiles.stage_members.get(view.keys[f], [])]
                dst = [ref.species[c].catch_rate for c in
                       profiles.stage_members.get(view.keys[m], [])]
                if fv is None or _num(cur) is None or not src or not dst:
                    skipped.append(Skipped(m, fld, "A catch rate is not a "
                                                   "plain number."))
                    continue
                val = _quantile_map(fv, src, dst)
                if val != _num(cur):
                    out.append(Suggestion(
                        m, fld, {"catchRate": cur}, {"catchRate": val},
                        f"{name}: {fname}'s catch rate {fv} sits at the same "
                        f"place among vanilla {stage_label(view.keys[f])} as "
                        f"{val} does among vanilla "
                        f"{stage_label(view.keys[m])}."))
                continue
            if fld == F_EXP:
                fv = _num(_get(view.groups[f], group, "expYield"))
                cur = _get(groups, group, "expYield")
                mst = new_stats.get(m) or stats
                if fv is None or _num(cur) is None or not fstats or not mst:
                    skipped.append(Skipped(m, fld, "An EXP yield or base "
                                                   "stat is not a plain "
                                                   "number."))
                    continue
                r_f = _exp_per_bst(profiles, view.keys[f])
                r_m = _exp_per_bst(profiles, view.keys[m])
                anchor = fv / (sum(fstats) * r_f) if r_f else 1.0
                base = sum(mst) * r_m
                val = max(1, min(255, int(round(base * anchor))))
                if val != _num(cur):
                    out.append(Suggestion(
                        m, fld, {"expYield": cur}, {"expYield": val},
                        f"{name}: vanilla {stage_label(view.keys[m])} give "
                        f"about {r_m:.2f} EXP per BST point, {base:.0f} at "
                        f"BST {sum(mst)}; ×{anchor:.2f} keeps {fname}'s "
                        f"place for its own stage."))
                continue
            if fld == F_EV:
                mst = new_stats.get(m) or stats
                cur = _evs(groups)
                if not mst or cur is None:
                    skipped.append(Skipped(m, fld, "An EV yield or base "
                                                   "stat is not a plain "
                                                   "number."))
                    continue
                cat = ev_category(view.keys[m])
                sug = suggest_ev_yield(dict(zip(STAT_KEYS, mst)), cat,
                                       display_name=name)
                vals = [int(sug.evs.get(k, 0)) for k in STAT_KEYS]
                if vals != cur:
                    out.append(Suggestion(
                        m, fld, dict(zip(EV_FIELDS, cur)),
                        dict(zip(EV_FIELDS, vals)),
                        f"{name}: {sug.total} point(s) for a vanilla "
                        f"{cat} stage, on its strongest stats "
                        f"({ev_text(vals)}). Same model as the EV yield "
                        f"suggestion on the species page."))
                continue
            # Copied from the foundation.
            fvalue = view.groups[f].get(group)
            cur = groups.get(group)
            if fvalue is None and cur is None:
                continue              # the project has no such data
            if fvalue is None or cur is None:
                skipped.append(Skipped(m, fld, f"{fname} or {name} has no "
                                               f"{FIELD_LABELS[fld].lower()}"
                                               f" data."))
                continue
            if fvalue != cur:
                prop = {F_GROWTH: "growth_rate", F_BREEDING: "egg_groups",
                        F_ABILITIES: "abilities"}.get(fld)
                basis = ""
                if prop:
                    iv = profiles.invariants[prop]
                    basis = (f" (vanilla keeps "
                             f"{'it' if fld != F_BREEDING else 'egg groups'}"
                             f" in {iv.same} of {iv.total} evolutions)")
                out.append(Suggestion(
                    m, fld, copy.deepcopy(cur), copy.deepcopy(fvalue),
                    f"{name}: the same as {fname}{basis}."))
    return out, skipped


def _exp_per_bst(profiles, key: str) -> float:
    ref = profiles.ref
    vals = sorted(ref.species[c].exp_yield / ref.species[c].bst
                  for c in profiles.stage_members.get(key, [])
                  if ref.species[c].bst)
    if not vals:
        return 0.0
    n = len(vals)
    return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2


def build_document(export_doc: Dict, suggestions: Iterable[Suggestion]
                   ) -> Tuple[Dict, List[str], List[str]]:
    """Put *suggestions* into a copy of a species JSON export of the family
    (``species_json.export_species``). Returns ``(document, species,
    groups)`` for ``species_json.plan_import``; only the suggested keys of a
    group change, everything else keeps the exported value."""
    doc = copy.deepcopy(export_doc)
    recs = doc.get("species") or {}
    species: List[str] = []
    groups: List[str] = []
    for s in suggestions:
        rec = recs.get(s.species)
        if rec is None:
            raise ValueError(f"{s.species} is not in the exported data")
        group, keys = FIELD_GROUPS[s.field]
        if keys is None:
            rec[group] = copy.deepcopy(s.after)
        else:
            target = rec.get(group)
            if not isinstance(target, dict):
                raise ValueError(f"{s.species} has no {group} data")
            target.update(copy.deepcopy(s.after))
        if s.species not in species:
            species.append(s.species)
        if group not in groups:
            groups.append(group)
    return doc, species, groups


def value_text(fld: str, value) -> str:
    """A suggestion's before/after value as short text."""
    if fld == F_STATS and isinstance(value, dict):
        vals = [value.get(k) for k in STAT_FIELDS]
        total = sum(v for v in vals if isinstance(v, int))
        return " / ".join(str(v) for v in vals) + f"  (BST {total})"
    if fld == F_EV and isinstance(value, dict):
        vals = [_num(value.get(k)) for k in EV_FIELDS]
        return ev_text(None if None in vals else vals)
    if fld in (F_CATCH, F_EXP) and isinstance(value, dict):
        return str(next(iter(value.values()), ""))
    if fld in (F_ABILITIES, F_INNATES):
        return _list_text(value, "ABILITY_")
    if fld == F_GROWTH and isinstance(value, dict):
        return (f"{_short(value.get('growthRate', '—'), 'GROWTH_')}, "
                f"friendship {value.get('friendship', '—')}")
    if fld == F_BREEDING and isinstance(value, dict):
        return (f"{gender_text(value.get('genderRatio'))}; "
                f"{_list_text(value.get('eggGroups'), 'EGG_GROUP_')}; "
                f"{value.get('eggCycles', '—')} egg cycles")
    return str(value)


def move_name(move) -> str:
    return _short(move, "MOVE_")


def _learn_pairs(fld: str, value) -> List[Tuple[Any, str]]:
    out = []
    for o in value if isinstance(value, list) else []:
        if isinstance(o, dict):
            out.append((o.get("level") if fld == F_LEVEL_UP else None,
                        str(o.get("move"))))
    return out


def change_text(s: "Suggestion") -> str:
    """What a suggestion changes, as short text: values for the balance
    fields, added / removed / moved entries for learnsets."""
    if s.field not in LEARNSET_FIELDS:
        return f"{value_text(s.field, s.before)}\n→ {value_text(s.field, s.after)}"
    before = _learn_pairs(s.field, s.before)
    after = _learn_pairs(s.field, s.after)
    parts: List[str] = []
    if s.field == F_LEVEL_UP:
        old: Dict[str, List] = {}
        new: Dict[str, List] = {}
        for lvl, mv in before:
            old.setdefault(mv, []).append(lvl)
        for lvl, mv in after:
            new.setdefault(mv, []).append(lvl)
        for mv in dict.fromkeys([m for _l, m in after] + list(old)):
            a, b = old.get(mv), new.get(mv)
            if a is None:
                parts.append(f"+{move_name(mv)} {'/'.join(map(str, b))}")
            elif b is None:
                parts.append(f"−{move_name(mv)} {'/'.join(map(str, a))}")
            elif a != b:
                parts.append(f"{move_name(mv)} {'/'.join(map(str, a))}"
                             f"→{'/'.join(map(str, b))}")
        return ", ".join(parts) or "order only"
    old_m = [m for _l, m in before]
    new_m = [m for _l, m in after]
    parts = [f"+{move_name(m)}" for m in new_m if m not in old_m]
    parts += [f"−{move_name(m)}" for m in old_m if m not in new_m]
    return ", ".join(parts) or "order only"
