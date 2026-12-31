"""Family Balance Assistant phase 5: advanced analysis and the Balance Report.

Everything here is read-only advice. Nothing writes to the project.

How the analysis stays honest on any pokefirered-based project:

* **Engine rules are read from the open project.** The physical/special split
  (a per-move category field, or the Generation 3 rule ``type <
  TYPE_MYSTERY`` found in ``include/battle.h``), which abilities have a
  mechanic in the battle code and what it is, how an egg's species is found
  (``GetEggSpecies``) and how a hatched egg gets its moves
  (``BuildEggMoveset``). A rule that cannot be read is not guessed: the checks
  that need it are skipped and :attr:`EngineRules.notes` says why.
* **Thresholds come from vanilla FireRed** (the bundled reference), never from
  a number picked by hand. A measurement is flagged when it lies outside
  everything vanilla does ("worth a look") or outside its usual range ("for
  information"). Each check is also run over vanilla itself: when vanilla
  does the same thing often, the finding is only "for information", so the
  report does not drown real problems in vanilla-normal ones.
* **Moves a species can really have** include those it keeps by transforming
  from another species: through evolution, a devolution link or a link to
  another family (``FamilyNetwork.inheritance_sources``).
* Anything a user marked as an intentional difference (family settings) is
  not reported for that species and data.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from core import family_balance as fb
from core.family_profiles import (
    Distribution, RefSpecies, VanillaReference,
    load_vanilla_reference, vanilla_profiles,
)

_log = logging.getLogger("PorySuite.FamilyAnalysis")

# ── Finding vocabulary ──────────────────────────────────────────────────────

SEV_ISSUE = "issue"      # breaks an engine rule: data the game can never use
SEV_ADVICE = "advice"    # outside everything vanilla does
SEV_NOTE = "note"        # outside vanilla's usual range, or vanilla-common
SEVERITIES = (SEV_ISSUE, SEV_ADVICE, SEV_NOTE)
SEVERITY_LABELS = {SEV_ISSUE: "Problem", SEV_ADVICE: "Worth a look",
                   SEV_NOTE: "For information"}

CAT_STAB = "stab"
CAT_FIT = "fit"
CAT_POWER = "power"
CAT_LEARNSET = "learnset"
CAT_FAMILY = "family"
CAT_ABILITY = "ability"
CAT_INHERIT = "inherit"
CAT_BREEDING = "breeding"
CAT_DATA = "data"
CATEGORY_LABELS = {
    CAT_STAB: "STAB attacks",
    CAT_FIT: "Attack fit",
    CAT_POWER: "Early power",
    CAT_LEARNSET: "Learnset shape",
    CAT_FAMILY: "Family consistency",
    CAT_ABILITY: "Ability synergy",
    CAT_INHERIT: "Moves kept by transforming",
    CAT_BREEDING: "Breeding",
    CAT_DATA: "Data checks",
}

#: What a run of the same finding on several Pokémon is called when the
#: list groups them (codes not listed use their category's label).
CODE_GROUP_LABELS = {
    "stab_none_any": "No attack of its own type from any source",
    "stab_none_level_up": "No attack of its own type by level-up",
    "stab_late": "First attack of its own type very late",
    "stab_late_usual": "First attack of its own type late",
    "fit_mismatch": "Attacks of the weaker category",
    "early_power": "Strong moves very early",
    "gap_long": "Very long gaps between new moves",
    "gap_long_usual": "Long gaps between new moves",
    "redundant": "Weaker copies of moves it already has",
    "inherit_stronger_stab": "Keeps a stronger attack by transforming",
    "inherit_extra": "Keeps extra moves by transforming",
    "tmhm_not_kept": "TM/HM moves not kept from the previous stage",
    "tutor_not_kept": "Tutor moves not kept from the previous stage",
    "level_up_not_kept": "Level-up moves not kept from the previous stage",
    "bst_drop": "Lower base stat total than the previous stage",
    "egg_hatches_elsewhere": "Eggs hatch as another species",
    "egg_moves_unused": "Egg moves no egg can get",
    "egg_table_missing": "No Egg Species entry on a later stage",
    "egg_table_choice": "Egg Species set to a later stage or another family",
    "egg_table_gone": "Egg Species names a species that no longer exists",
}


def group_label(code: str, category: str = "") -> str:
    if code.startswith("ability_"):
        return "Abilities with nothing to boost"
    return CODE_GROUP_LABELS.get(code) or CATEGORY_LABELS.get(category, code)


def _list_some(names: Sequence[str], limit: int = 3) -> str:
    """``A, B and C`` / ``A, B, C and 4 more``."""
    names = list(names)
    if len(names) <= limit:
        return (", ".join(names[:-1]) + " and " + names[-1]
                if len(names) > 1 else "".join(names))
    return ", ".join(names[:limit]) + f" and {len(names) - limit} more"


# A finding vanilla itself shows in more than this share of the species it
# could apply to is only "for information".
VANILLA_COMMON_SHARE = 0.03
# Attack and Sp. Atk differing by at least this much count as a clear lean
# (the gap used by the phase 1 research, where 137 vanilla species have one).
STAT_LEAN_GAP = 30


@dataclass(frozen=True)
class Finding:
    species: str
    category: str
    severity: str
    code: str
    title: str
    detail: str = ""
    basis: str = ""
    field: str = ""          # family_balance F_* this concerns, if any
    moves: Tuple[str, ...] = ()   # the moves the finding is about
    path: Tuple[str, ...] = ()    # species in order (a transformation or
    #                               the egg walk), when it matters

    @property
    def key(self) -> str:
        return f"{self.species}|{self.code}|{self.title}"

    def as_dict(self) -> Dict:
        return asdict(self)


# ── Moves ───────────────────────────────────────────────────────────────────

PHYSICAL = "physical"
SPECIAL = "special"
STATUS = "status"


@dataclass(frozen=True)
class Move:
    type: str
    power: int
    effect: str = ""
    chance: int = 0
    accuracy: int = 0
    category: Optional[str] = None     # None: the project's split is unknown
    flags: Optional[str] = None        # None: the move data has no flags

    @property
    def damaging(self) -> bool:
        # Power 1 marks a variable-damage move (Seismic Toss, Low Kick, ...),
        # the same convention as the vanilla reference.
        return self.power > 1


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


# ── Engine rules ────────────────────────────────────────────────────────────

ABILITY_TYPE = "type"            # boosts moves of one type
ABILITY_PHYSICAL = "physical"    # boosts the attacking stat of physical moves
ABILITY_SPECIAL = "special"
ABILITY_WEATHER = "weather"      # works in a weather
ABILITY_CHANCE = "chance"        # raises secondary-effect chances
ABILITY_ACCURACY = "accuracy"    # raises accuracy
ABILITY_FLAG = "flag"            # boosts moves carrying a move flag
ABILITY_EFFECT = "effect"        # boosts moves with certain effects
ABILITY_LOW_POWER = "low_power"  # boosts moves up to a base power

_SPLIT_FIELDS = ("category", "split")
_TYPE_EQ = re.compile(r"\b(?:type|moveType)\s*==\s*(TYPE_\w+)")
_WEATHER = re.compile(r"gBattleWeather\s*&\s*B_WEATHER_([A-Z]+)")
_FLAG = re.compile(r"flags\s*&\s*\(?\s*(FLAG_\w+)")
_EFFECT_EQ = re.compile(r"effect\s*==\s*(EFFECT_\w+)")
_LOW_POWER = re.compile(r"\.\s*power\s*<=?\s*(\d+)")
# A battler expression is the attacker's when it is named that way in the
# decompilation's own words (gBattlerAttacker, battlerIdAtk, battlerAtk,
# attacker); the target's when named for the defender or target.
_ATTACKER_WORD = re.compile(r"(?i)attack|atk")
_DEFENDER_WORD = re.compile(r"(?i)def|target|tgt")


@dataclass(frozen=True)
class AbilityRule:
    ability: str
    kind: str
    value: str = ""          # a TYPE_*, a weather word, FLAG_*, EFFECT_*s or
    #                          a power, depending on the kind
    source: str = ""         # the file the mechanic was found in

    def text(self) -> str:
        if self.kind == ABILITY_TYPE:
            return f"boosts {_short(self.value)} moves"
        if self.kind == ABILITY_PHYSICAL:
            return "boosts the stat physical moves use"
        if self.kind == ABILITY_SPECIAL:
            return "boosts the stat special moves use"
        if self.kind == ABILITY_WEATHER:
            return f"works in {self.value.lower()} weather"
        if self.kind == ABILITY_CHANCE:
            return "raises the chance of moves' added effects"
        if self.kind == ABILITY_FLAG:
            return f"boosts moves marked {_flag_words(self.value)}"
        if self.kind == ABILITY_EFFECT:
            return ("boosts moves with the effect "
                    + " or ".join(_effect_words(e)
                                  for e in self.value.split(",")))
        if self.kind == ABILITY_LOW_POWER:
            return f"boosts moves of power {self.value} or less"
        return "raises accuracy"


def _flag_words(flag: str) -> str:
    """``FLAG_PUNCHING_MOVE`` -> ``punching``."""
    t = flag[len("FLAG_"):] if flag.startswith("FLAG_") else flag
    t = re.sub(r"_?MOVE$", "", t)
    return t.replace("_", " ").lower()


def _effect_words(effect: str) -> str:
    t = effect[len("EFFECT_"):] if effect.startswith("EFFECT_") else effect
    return t.replace("_", " ").lower()


def _short(const) -> str:
    """``TYPE_FIRE`` -> ``Fire``, ``ABILITY_SWIFT_SWIM`` -> ``Swift Swim``."""
    t = str(const)
    for prefix in ("TYPE_", "ABILITY_", "MOVE_"):
        if t.startswith(prefix):
            t = t[len(prefix):]
            break
    return t.replace("_", " ").title()


def short_name(const) -> str:
    """Public name for :func:`_short`, for the UI."""
    return _short(const)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _matching(text: str, i: int, open_: str, close: str) -> int:
    """Index just past the bracket that closes the one at ``text[i]``, or
    -1 when it is never closed."""
    depth = 0
    for k in range(i, len(text)):
        c = text[k]
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return k + 1
    return -1


def _top_level_split(cond: str, sep: str = "||") -> List[str]:
    """*cond* split at *sep* outside brackets."""
    out, depth, last, i = [], 0, 0, 0
    while i < len(cond):
        c = cond[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and cond.startswith(sep, i):
            out.append(cond[last:i])
            i += len(sep)
            last = i
            continue
        i += 1
    out.append(cond[last:])
    return out


_DNF_CAP = 64


def _unwrap(expr: str) -> str:
    e = expr.strip()
    while e.startswith("(") and _matching(e, 0, "(", ")") == len(e):
        e = e[1:-1].strip()
    return e


def _dnf(expr: str) -> List[List[str]]:
    """*expr* as alternatives, each a list of conditions that must all hold
    (``A && (B || C)`` -> ``[[A, B], [A, C]]``), so a test only pairs with
    the tests on its own branch. Past :data:`_DNF_CAP` branches the
    top-level ``||`` split is used instead."""
    e = _unwrap(expr)
    ors = _top_level_split(e, "||")
    if len(ors) > 1:
        out: List[List[str]] = []
        for part in ors:
            out += _dnf(part)
        return out
    ands = _top_level_split(e, "&&")
    if len(ands) == 1:
        return [[e]]
    out = [[]]
    for part in ands:
        alts = _dnf(part)
        out = [a + b for a in out for b in alts]
        if len(out) > _DNF_CAP:
            return [[x] for x in _top_level_split(_unwrap(expr), "||")]
    return out


def ability_helpers(sources: Mapping[str, str]) -> Tuple[set, set]:
    """Functions and macros of the project that test a battler's ability,
    recognised by what their own definition does, never by their name:

    * testers, called as ``F(battler, ABILITY_X)``: a definition with two
      or more parameters whose body reads an ``ability`` value and uses its
      last parameter (``BattlerHasAbility`` in projects with innates). One
      with more parameters is about its first, the others only narrow it
      (``F(battler, otherBattler, ABILITY_X)``);
    * getters, compared as ``F(battler) == ABILITY_X``: a one-parameter
      definition whose body returns an ``ability`` value.

    A helper whose definition is not in *sources* is not recognised (no
    advice is the safe direction)."""
    testers, getters = set(), set()
    head = re.compile(r"^[ \t]*(?:static\s+|inline\s+)*[\w\s\*]*?\b(\w+)\s*"
                      r"\(([^;{}()]*)\)\s*\{", re.M)
    for raw in sources.values():
        text = _strip_comments(raw)
        for m in head.finditer(text):
            name, params = m.group(1), m.group(2)
            if name in ("if", "while", "for", "switch"):
                continue
            end = _matching(text, m.end() - 1, "{", "}")
            body = text[m.end():end if end > 0 else len(text)]
            if not re.search(r"\bability\b|\.ability|->ability", body):
                continue
            plist = [p.strip() for p in params.split(",") if p.strip()
                     and p.strip() != "void"]
            if len(plist) >= 2:
                last = re.findall(r"\w+", plist[-1])[-1:]
                if last and re.search(r"\b" + last[0] + r"\b", body):
                    testers.add(name)
            elif len(plist) == 1 and re.search(r"\breturn\b[^;]*ability",
                                               body):
                getters.add(name)
        for m in re.finditer(r"#define\s+(\w+)\s*\(([^)]*)\)([^\n]*)", text):
            name, params, body = m.groups()
            plist = [p.strip() for p in params.split(",") if p.strip()]
            if "ability" in body and len(plist) >= 2 and plist[-1] in body:
                testers.add(name)
    return testers, getters


def _ability_tests(clause: str, testers: set, getters: set
                   ) -> List[Tuple[str, str]]:
    """(ability, battler expression) for every POSITIVE ability test in
    *clause*; negated tests and ``!=`` are left out."""
    out = []
    for m in re.finditer(r"([\w\[\]\.\->\s]+?)\s*(?:\.|->)\s*ability\s*"
                         r"==\s*(ABILITY_\w+)", clause):
        before = clause[:m.start()].rstrip()
        if not before.endswith("!"):
            out.append((m.group(2), m.group(1)))
    if testers:
        alt = "|".join(re.escape(t) for t in sorted(testers))
        arg = r"[^,()]+(?:\([^()]*\))?"
        for m in re.finditer(r"(!\s*)?\b(?:" + alt + r")\s*\(\s*(" + arg
                             + r")\s*,(?:\s*" + arg + r"\s*,)*\s*"
                             r"(ABILITY_\w+)\s*\)", clause):
            if not m.group(1):
                out.append((m.group(3), m.group(2)))
    if getters:
        alt = "|".join(re.escape(g) for g in sorted(getters))
        for m in re.finditer(r"\b(?:" + alt + r")\s*\(\s*([^()]*)\)\s*==\s*"
                             r"(ABILITY_\w+)", clause):
            out.append((m.group(2), m.group(1)))
    return out


def _who(expr: str) -> str:
    if _DEFENDER_WORD.search(expr):
        return "defender"
    if _ATTACKER_WORD.search(expr):
        return "attacker"
    return "any"


def _if_statements(text: str) -> Iterable[Tuple[str, str]]:
    """(condition, body) for every ``if`` in *text*; the body is the single
    statement or the braced block that follows."""
    for m in re.finditer(r"\bif\s*\(", text):
        start = m.end() - 1
        end = _matching(text, start, "(", ")")
        if end < 0:
            continue
        cond = text[start + 1:end - 1]
        rest = text[end:].lstrip()
        if rest.startswith("{"):
            close = _matching(rest, 0, "{", "}")
            body = rest[1:close - 1] if close > 0 else rest[1:]
        else:
            semi = rest.find(";")
            body = rest[:semi + 1] if semi >= 0 else rest
        yield cond, body


def _boost(body: str, names: str) -> Optional[str]:
    """The variable of *names* (a regex alternation) that *body* raises:
    ``x *= N`` with N >= 2, ``x = (N * x) / 100`` with N > 100, or
    ``x = (x * N) / M`` with N > M."""
    m = re.search(r"\b(" + names + r")\s*\*=\s*(\d+)", body)
    if m and _int(m.group(2)) >= 2:
        return m.group(1)
    m = re.search(r"\b(" + names + r")\s*=\s*\(?\s*(\d+)\s*\*\s*\1\b", body)
    if m and _int(m.group(2)) > 100:
        return m.group(1)
    m = re.search(r"\b(" + names + r")\s*=\s*\(\s*\1\s*\*\s*(\d+)\s*\)"
                  r"\s*/\s*(\d+)", body)
    if m and _int(m.group(2)) > _int(m.group(3)):
        return m.group(1)
    return None


_CONVERTER_TABLE = re.compile(
    r"\b(\w+)\s*\[\s*\w*\s*\]\s*=\s*\{((?:\s*\{\s*ABILITY_\w+\s*,\s*"
    r"TYPE_\w+\s*\}\s*,?)+)\s*\}\s*;")


def _converted_types(text: str, testers: set) -> Iterable[Tuple[str, str]]:
    """(ability, type of the moves it changes) for abilities listed in an
    ``{ABILITY_X, TYPE_Y}`` table of which each row is tested and turns the
    moves of one type (``if (type == TYPE_Z) ... type = table[i].type``)
    into another."""
    if not testers:
        return
    alt = "|".join(re.escape(t) for t in sorted(testers))
    for table in _CONVERTER_TABLE.finditer(text):
        row = re.escape(table.group(1)) + r"\s*\[\s*\w+\s*\]"
        for cond, body in _if_statements(text):
            types = _TYPE_EQ.findall(cond)
            if types and "||" not in cond \
                    and re.search(r"\b(?:" + alt + r")\s*\([^;{}]*,\s*" + row,
                                  body) \
                    and re.search(r"\b(?:type|moveType)\s*=\s*" + row, body):
                for ab in re.findall(r"ABILITY_\w+", table.group(2)):
                    yield ab, types[0]


def scan_ability_rules(sources: Mapping[str, str]
                       ) -> Dict[str, List[AbilityRule]]:
    """Ability mechanics found in battle code (*sources*: file name → text).

    Every ``if`` is read whole (its condition may span lines), split at its
    top-level ``||`` into clauses, and an ability tested positively in a
    clause gets a rule from what the condition and the body do:

    * attacking stat raised → physical / special boost (attacker only);
    * move power raised → a type boost (``type == TYPE_X``), a move-flag
      boost (``flags & FLAG_X``), an effect boost (``effect == EFFECT_X``)
      or a low-power boost (``power <= N``); an unconditional power boost
      helps every attack and gets no rule;
    * ``secondaryEffectChance * N`` → added-effect chance (attacker);
    * accuracy ``calc = (calc * N) / 100`` with N > 100 → accuracy;
    * any test paired with ``gBattleWeather & B_WEATHER_X`` → weather;
    * a table of abilities that turn one type's moves into another → a type
      boost for the type they change (see :func:`_converted_types`).

    Abilities are tested the way the project itself does: ``.ability ==``
    and any helper :func:`ability_helpers` recognises from its definition.
    An ability whose mechanic is written some other way simply has no rule
    (no advice), which is the safe direction."""
    rules: Dict[str, List[AbilityRule]] = {}
    testers, getters = ability_helpers(sources)

    def add(rule: AbilityRule) -> None:
        lst = rules.setdefault(rule.ability, [])
        if rule not in lst:
            lst.append(rule)

    for name, raw in sources.items():
        if not name.endswith(".c"):
            continue
        text = _strip_comments(raw)
        for ab, changed in _converted_types(text, testers):
            add(AbilityRule(ab, ABILITY_TYPE, changed, name))
        for cond, body in _if_statements(text):
            if "ABILITY_" not in cond:
                continue
            stat = _boost(body, "spAttack|attack")
            power = _boost(body, r"gBattleMovePower|power")
            chance = bool(re.search(r"secondaryEffectChance\s*\*\s*[2-9]",
                                    body))
            acc = re.search(r"\bcalc\s*=\s*\(\s*calc\s*\*\s*(\d+)\s*\)", body)
            acc_up = bool(acc and _int(acc.group(1)) > 100)
            for terms in _dnf(cond):
                # A negated group says nothing about the abilities inside.
                clause = " && ".join(t for t in terms
                                     if not t.lstrip().startswith("!("))
                tests = _ability_tests(clause, testers, getters)
                if not tests:
                    continue
                weather = _WEATHER.findall(clause)
                for ab, expr in tests:
                    who = _who(expr)
                    for w in weather:
                        add(AbilityRule(ab, ABILITY_WEATHER, w, name))
                    if who != "attacker":
                        continue
                    if stat:
                        add(AbilityRule(ab, ABILITY_SPECIAL if stat ==
                                        "spAttack" else ABILITY_PHYSICAL,
                                        "", name))
                    if power:
                        types = _TYPE_EQ.findall(clause)
                        flags = _FLAG.findall(clause)
                        effects = _EFFECT_EQ.findall(cond)  # any branch
                        low = _LOW_POWER.findall(clause)
                        if types:
                            for t in types:
                                add(AbilityRule(ab, ABILITY_TYPE, t, name))
                        elif flags:
                            add(AbilityRule(ab, ABILITY_FLAG, flags[0], name))
                        elif effects:
                            add(AbilityRule(ab, ABILITY_EFFECT,
                                            ",".join(dict.fromkeys(effects)),
                                            name))
                        elif low:
                            add(AbilityRule(ab, ABILITY_LOW_POWER, low[0],
                                            name))
                    if chance:
                        add(AbilityRule(ab, ABILITY_CHANCE, "", name))
                    if acc_up:
                        add(AbilityRule(ab, ABILITY_ACCURACY, "", name))
    return rules


def _function_body(text: str, name: str) -> str:
    m = re.search(r"\b" + name + r"\s*\([^;{)]*\)\s*\{", text)
    if not m:
        return ""
    depth, i = 1, m.end()
    while i < len(text) and depth:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        i += 1
    return text[m.end():i]


@dataclass
class EngineRules:
    type_ids: Dict[str, int] = field(default_factory=dict)
    split_field: Optional[str] = None       # move key holding the category
    physical_below: Optional[str] = None    # the type rule's boundary
    abilities: Dict[str, List[AbilityRule]] = field(default_factory=dict)
    egg_walk: bool = False                  # GetEggSpecies understood
    #: the project's Egg Species table ({species: egg species}) when its
    #: GetEggSpecies reads one (core/egg_species.py); None otherwise
    egg_table: Optional[Dict[str, str]] = None
    evos_per_mon: Optional[int] = None
    species_ids: Dict[str, int] = field(default_factory=dict)
    num_species: Optional[int] = None
    egg_rules: Dict[str, bool] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def split_known(self) -> bool:
        return bool(self.split_field or self.physical_below)

    def category_of(self, info: Mapping) -> Optional[str]:
        if _int(info.get("power")) <= 1:
            return STATUS if _int(info.get("power")) == 0 else None
        if self.split_field:
            val = str(info.get(self.split_field) or "").upper()
            if "PHYSICAL" in val:
                return PHYSICAL
            if "SPECIAL" in val:
                return SPECIAL
            if "STATUS" in val:
                return STATUS
            return None
        if self.physical_below:
            t = self.type_ids.get(str(info.get("type") or ""))
            b = self.type_ids.get(self.physical_below)
            if t is None or b is None:
                return None
            return PHYSICAL if t < b else SPECIAL
        return None

    def move(self, info: Mapping) -> Move:
        return Move(str(info.get("type") or ""), _int(info.get("power")),
                    str(info.get("effect") or ""),
                    _int(info.get("secondaryEffectChance",
                                  info.get("secondary_chance"))),
                    _int(info.get("accuracy")), self.category_of(info),
                    None if info.get("flags") is None
                    else str(info.get("flags")))


def read_engine_rules(root: str, facts, moves: Mapping[str, Mapping]
                      ) -> EngineRules:
    """Read every rule the analysis depends on from the open project."""
    j = lambda *p: os.path.join(root or "", *p)  # noqa: E731
    defines = getattr(facts, "defines", {}) or {}
    r = EngineRules()
    r.type_ids = {k: v for k, v in defines.items()
                  if k.startswith("TYPE_") and isinstance(v, int)}
    r.evos_per_mon = getattr(facts, "evos_per_mon", None)
    r.species_ids = dict(getattr(facts, "species_ids", {}) or {})
    r.num_species = r.species_ids.get("NUM_SPECIES")

    for key in _SPLIT_FIELDS:
        if any(isinstance(m, Mapping) and m.get(key) not in (None, "")
               for m in moves.values()):
            r.split_field = key
            r.notes.append(f"Physical or special: each move's “{key}” field.")
            break
    if not r.split_field:
        battle_h = _strip_comments(_read(j("include", "battle.h")))
        m = re.search(r"#define\s+IS_TYPE_PHYSICAL\s*\(\s*(\w+)\s*\)\s*\(*"
                      r"\s*\1\s*\)*\s*<\s*(TYPE_\w+)", battle_h)
        if m and m.group(2) in r.type_ids:
            r.physical_below = m.group(2)
            r.notes.append("Physical or special: by type (types numbered "
                           f"below {_short(m.group(2))} are physical).")
        else:
            r.notes.append("Physical or special could not be read from this "
                           "project, so attack-fit checks are skipped.")

    r.abilities = scan_ability_rules(_battle_sources(root))
    r.notes.append(f"Ability mechanics recognised in the battle code: "
                   f"{len(r.abilities)} abilities. Abilities without a "
                   f"recognised mechanic are not checked for synergy (that "
                   f"is not the same as having no problem).")

    daycare = _strip_comments(_read(j("src", "daycare.c")))
    walk = _function_body(daycare, "GetEggSpecies")
    from core import egg_species as es
    egg_status = es.status(root)
    if egg_status.active:
        table = es.EggTable.load(root)
        if table is not None and not table.problem:
            r.egg_table = table.mapping()
    r.egg_walk = bool(r.egg_table is None and walk
                      and "gEvolutionTable" in walk
                      and "targetSpecies" in walk and r.evos_per_mon
                      and r.num_species)
    if r.egg_table is not None:
        r.notes.append("Eggs: the species is set per species in this "
                       "project's Egg Species table (a species with no "
                       "entry hatches as itself).")
    elif not r.egg_walk:
        r.notes.append("How an egg's species is found could not be read, so "
                       "hatching checks are skipped.")
    build = _function_body(daycare, "BuildEggMoveset")
    r.egg_rules = {
        "egg_moves": "GetEggMoves" in build,
        "tm_hm": "CanMonLearnTMHM" in build,
        "shared_level_up": "MotherMoves" in build and "LevelUpMoves" in build,
    }
    if r.egg_walk or r.egg_table is not None:
        got = [label for key, label in (
            ("egg_moves", "the father's moves in its egg-move list"),
            ("tm_hm", "the father's TM/HM moves it can learn"),
            ("shared_level_up", "level-up moves both parents know"))
            if r.egg_rules[key]]
        if r.egg_walk:
            r.notes.append(
                f"Eggs: the species is found by stepping back through the "
                f"evolution table (up to {r.evos_per_mon} steps).")
        if got:
            r.notes.append(f"A hatched egg gets {', '.join(got)}.")
    return r


def _battle_sources(root: str) -> Dict[str, str]:
    """The project's battle code: ``pokemon.c``, every ``src/battle*.c``
    except the opponent's decisions, any other ``src`` file named for
    abilities (projects that move the mechanics into one), and, for helper DEFINITIONS only, every ``include`` header (a header is never
    scanned for mechanics: see :func:`scan_ability_rules`)."""
    out: Dict[str, str] = {}
    src = os.path.join(root or "", "src")
    try:
        names = sorted(os.listdir(src))
    except OSError:
        names = []
    for n in names:
        stem = n.lower()[:-2]
        if n.endswith(".c") and "_ai_" not in stem \
                and not stem.endswith("_ai") \
                and (n == "pokemon.c" or stem.startswith("battle")
                     or "abilit" in stem):
            t = _read(os.path.join(src, n))
            if t:
                out[n] = t
    inc = os.path.join(root or "", "include")
    for dirpath, _dirs, files in os.walk(inc):
        for n in files:
            if n.endswith(".h"):
                t = _read(os.path.join(dirpath, n))
                if "ability" in t:
                    out[os.path.relpath(os.path.join(dirpath, n),
                                        root or "")] = t
    return out


def egg_walk(species: str, network, rules: EngineRules
             ) -> Optional[List[Tuple[str, Mapping]]]:
    """The steps ``GetEggSpecies`` takes from *species*: up to
    ``EVOS_PER_MON`` times it steps back to the LOWEST-numbered species
    below ``NUM_SPECIES`` with ANY evolution row targeting the current one
    (the method is not looked at, so a devolution row counts too). Each step
    is ``(species stepped to, the row that pointed at the current one)``;
    the last species is what the egg hatches as. None when the rule could
    not be read."""
    if not rules.egg_walk:
        return None
    ids = rules.species_ids
    cap = rules.evos_per_mon or 0
    order = sorted((ids[s], s) for s in network.evolution_rows
                   if s in ids and 1 <= ids[s] < (rules.num_species or 0))
    into: Dict[str, Tuple[str, Mapping]] = {}
    for _id, s in order:
        for row in network.evolution_rows[s][:cap]:
            tgt = (row or {}).get("targetSpecies")
            if isinstance(tgt, str) and tgt not in into:
                into[tgt] = (s, row)
    steps: List[Tuple[str, Mapping]] = []
    cur = species
    for _ in range(cap):
        hit = into.get(cur)
        if hit is None:
            break
        steps.append(hit)
        cur = hit[0]
    return steps


def egg_species(species: str, network, rules: EngineRules) -> Optional[str]:
    """What an egg from *species* hatches into: its Egg Species table entry
    when the project has the table, otherwise :func:`egg_walk`'s end."""
    if rules.egg_table is not None:
        return rules.egg_table.get(species) or species
    steps = egg_walk(species, network, rules)
    if steps is None:
        return None
    return steps[-1][0] if steps else species


# ── Species in one shape (the project's or vanilla's) ───────────────────────

def species_from_groups(sp: str, groups: Mapping, name: str = ""
                        ) -> RefSpecies:
    """The project's species as a ``RefSpecies``, so every check runs the
    same way on the project and on the vanilla reference."""
    stats = groups.get(fb.F_STATS) or {}
    keys = ("baseHP", "baseAttack", "baseDefense", "baseSpAttack",
            "baseSpDefense", "baseSpeed")
    abilities = [a for a in (groups.get(fb.F_ABILITIES) or [])
                 if isinstance(a, str)]
    abilities += [a for a in (groups.get(fb.F_INNATES) or [])
                  if isinstance(a, str)]

    def moves_of(g: str) -> frozenset:
        return frozenset(o.get("move") for o in (groups.get(g) or [])
                         if isinstance(o, Mapping)
                         and isinstance(o.get("move"), str))

    level_up = tuple((_int(o.get("level")), o.get("move"))
                     for o in (groups.get(fb.F_LEVEL_UP) or [])
                     if isinstance(o, Mapping)
                     and isinstance(o.get("move"), str))
    return RefSpecies(
        sp, name, None, tuple(_int(stats.get(k)) for k in keys),
        tuple(t for t in (groups.get(fb.F_TYPES) or []) if isinstance(t, str)),
        tuple(abilities), 0, 0, (0,) * 6, 0, 0, 0, "", (),
        level_up, moves_of(fb.F_TMHM), moves_of(fb.F_TUTOR),
        moves_of(fb.F_EGG), ())


def _innates(groups: Mapping) -> set:
    return {a for a in (groups.get(fb.F_INNATES) or []) if isinstance(a, str)}


# ── Vanilla benchmarks ──────────────────────────────────────────────────────

@dataclass
class Benchmarks:
    first_stab: Distribution
    gap_by_stage: Dict[str, Distribution]
    power_ceiling: Dict[int, int]          # level -> strongest vanilla move
    tmhm_superset: Tuple[int, int]
    tutor_superset: Tuple[int, int]
    level_up_kept: Tuple[int, int]         # edges keeping every parent move
    bst_kept: Tuple[int, int]              # edges where BST does not drop
    egg_on_evolved: Tuple[int, int]
    invariants: Dict[str, Tuple[int, int]]
    shares: Dict[str, Tuple[int, int]] = field(default_factory=dict)

    def common(self, code: str) -> bool:
        hit, total = self.shares.get(code, (0, 0))
        return bool(total) and hit / total > VANILLA_COMMON_SHARE

    def share_text(self, code: str) -> str:
        hit, total = self.shares.get(code, (0, 0))
        if not total:
            return ""
        if not hit:
            return f"No vanilla species does this (0 of {total})."
        return f"Vanilla: {hit} of {total} species do this."


def _vanilla_rules(ref: VanillaReference) -> EngineRules:
    r = EngineRules()
    r.type_ids = dict(ref.types)
    r.physical_below = ref.physical_below
    return r


def _ref_moves(ref: VanillaReference, rules: EngineRules) -> Dict[str, Move]:
    return {k: rules.move(v) for k, v in ref.moves.items()}


@lru_cache(maxsize=8)
def _benchmarks_cached(rule_key: Tuple) -> Benchmarks:
    ref = load_vanilla_reference()
    prof = vanilla_profiles()
    sp = ref.species
    power_at: Dict[int, int] = {}
    for s in sp.values():
        for lvl, mv in s.level_up:
            m = ref.moves.get(mv)
            if not m or not ref.is_damaging(mv) or lvl <= 1:
                continue
            power_at[lvl] = max(power_at.get(lvl, 0), _int(m.get("power")))
    # Level-1 entries are starting moves (and, on an evolved species, only
    # reachable through the Move Relearner), so the ceiling and the check
    # both start at level 2.
    ceiling, run = {}, 0
    for lvl in range(2, 256):
        run = max(run, power_at.get(lvl, 0))
        ceiling[lvl] = run
    kept = sum(1 for e in ref.edges
               if set(m for _l, m in sp[e.parent].level_up)
               <= set(m for _l, m in sp[e.child].level_up))
    bst = sum(1 for e in ref.edges if sp[e.child].bst >= sp[e.parent].bst)
    holders = [c for c, s in sp.items() if s.egg_moves]
    bm = Benchmarks(
        prof.first_stab_level, dict(prof.gap_by_stage), ceiling,
        prof.tmhm_superset, prof.tutor_superset, (kept, len(ref.edges)),
        (bst, len(ref.edges)),
        (len(prof.egg_moves_on_evolved), len(holders)),
        {k: (v.same, v.total) for k, v in prof.invariants.items()})
    # How often vanilla itself shows each per-species finding.
    rules = _vanilla_rules(ref)
    rules.abilities = {ab: [AbilityRule(*x) for x in lst]
                       for ab, lst in rule_key}
    moves = _ref_moves(ref, rules)
    hits: Counter = Counter()
    totals: Counter = Counter()
    for c, s in sp.items():
        reach, kept = _reach_vanilla(ref, c)
        for code, applies in _species_codes(
                s, moves, rules, bm, ref.stage_key(c), reach,
                evolved=ref.stage(c) > 0, pool=_pool(s, reach) | kept):
            totals[code] += 1
            hits[code] += applies
    bm.shares = {k: (hits[k], totals[k]) for k in totals}
    return bm


def benchmarks(rules: Optional[EngineRules] = None) -> Benchmarks:
    """Vanilla benchmarks, with each check's vanilla share computed using the
    open project's ability mechanics (keyed by ability constant)."""
    key = tuple(sorted(
        (ab, tuple((r.ability, r.kind, r.value, r.source) for r in lst))
        for ab, lst in ((rules.abilities if rules else {}) or {}).items()))
    return _benchmarks_cached(key)


def _reach_vanilla(ref: VanillaReference, c: str
                   ) -> Tuple[Dict[str, int], set]:
    """Vanilla's equivalent of ``Analyzer.reach``: level-up moves of every
    earlier stage at their level, and their other moves."""
    out: Dict[str, int] = {}
    kept: set = set()
    seen, queue = {c}, [c]
    while queue:
        cur = queue.pop(0)
        for p in ref.parents.get(cur, []):
            if p in seen:
                continue
            seen.add(p)
            queue.append(p)
            s = ref.species[p]
            for lvl, mv in s.level_up:
                out[mv] = min(out.get(mv, lvl), lvl)
            kept |= s.tmhm | s.tutor | s.egg_moves
    return out, kept


# ── Per-species checks ──────────────────────────────────────────────────────

def _pool(s: RefSpecies, reach: Mapping[str, int]) -> set:
    return (set(m for _l, m in s.level_up) | set(s.tmhm) | set(s.tutor)
            | set(s.egg_moves) | set(reach))


def _first_stab(s: RefSpecies, moves: Mapping[str, Move],
                reach: Mapping[str, int]) -> Optional[int]:
    types = s.type_set
    levels = [lvl for lvl, mv in s.level_up
              if mv in moves and moves[mv].damaging
              and moves[mv].type in types]
    levels += [lvl for mv, lvl in reach.items()
               if mv in moves and moves[mv].damaging
               and moves[mv].type in types]
    return min(levels) if levels else None


def _lean(s: RefSpecies) -> Optional[str]:
    atk, spa = s.stats[1], s.stats[3]
    if atk - spa >= STAT_LEAN_GAP:
        return PHYSICAL
    if spa - atk >= STAT_LEAN_GAP:
        return SPECIAL
    return None


def _fit(s: RefSpecies, moves: Mapping[str, Move]) -> Tuple[int, int]:
    """(moves of the species' weaker category, all categorised damaging
    level-up moves)."""
    lean = _lean(s)
    cats = [moves[mv].category for _l, mv in s.level_up
            if mv in moves and moves[mv].damaging
            and moves[mv].category in (PHYSICAL, SPECIAL)]
    return (sum(1 for c in cats if c != lean), len(cats))


def _species_codes(s: RefSpecies, moves: Mapping[str, Move],
                   rules: EngineRules, bm: Benchmarks, stage_key: str,
                   reach: Mapping[str, int], evolved: bool,
                   pool: Optional[set] = None
                   ) -> Iterable[Tuple[str, bool]]:
    """(check code, whether it fires) for each check that APPLIES to *s* —
    the raw material for both the findings and the vanilla shares. *reach*:
    level-up moves kept from earlier species, at their level; *pool*: every
    move the species can have (defaults to its own plus *reach*)."""
    first = _first_stab(s, moves, reach)
    if pool is None:
        pool = _pool(s, reach)
    yield "stab_none_level_up", first is None
    if first is None:
        yield "stab_none_any", not any(
            mv in moves and moves[mv].damaging and moves[mv].type in s.type_set
            for mv in pool)
    else:
        yield "stab_late", first > bm.first_stab.maximum
        yield "stab_late_usual", bm.first_stab.p90 < first \
            <= bm.first_stab.maximum
    lean = _lean(s)
    if lean and rules.split_known:
        wrong, total = _fit(s, moves)
        if total >= 3:
            yield "fit_mismatch", wrong * 2 > total
    for lvl, mv in s.level_up:
        m = moves.get(mv)
        if m and m.damaging and lvl > 1:
            yield "early_power", m.power > bm.power_ceiling.get(lvl, 999)
    levels = sorted(set(lvl for lvl, _m in s.level_up if lvl > 1))
    gaps = [b - a for a, b in zip(levels, levels[1:])]
    dist = bm.gap_by_stage.get(stage_key)
    if gaps and dist:
        g = max(gaps)
        yield "gap_long", g > dist.maximum
        yield "gap_long_usual", dist.p90 < g <= dist.maximum
    best: Dict[Tuple[str, Optional[str], str], int] = {}
    redundant = False
    for lvl, mv in sorted(s.level_up):
        m = moves.get(mv)
        if not m or not m.damaging:
            continue
        k = (m.type, m.category, m.effect)
        if best.get(k, 0) > m.power and lvl > 1:
            redundant = True
        best[k] = max(best.get(k, 0), m.power)
    yield "redundant", redundant
    for ab in dict.fromkeys(s.abilities):
        for rule in rules.abilities.get(ab, []):
            yield (f"ability_{rule.kind}",
                   not _ability_used(rule, s, pool, moves))


def _ability_used(rule: AbilityRule, s: RefSpecies, pool: set,
                  moves: Mapping[str, Move]) -> bool:
    ms = [moves[mv] for mv in pool if mv in moves]
    if rule.kind == ABILITY_TYPE:
        return any(m.damaging and m.type == rule.value for m in ms)
    if rule.kind in (ABILITY_PHYSICAL, ABILITY_SPECIAL):
        want = PHYSICAL if rule.kind == ABILITY_PHYSICAL else SPECIAL
        if not any(m.category is not None for m in ms):
            return True                       # split unknown: no advice
        return any(m.damaging and m.category == want for m in ms)
    if rule.kind == ABILITY_WEATHER:
        word = rule.value.upper()
        return any(re.search(r"EFFECT_\w*" + word, m.effect) for m in ms)
    if rule.kind == ABILITY_CHANCE:
        return any(m.damaging and m.chance > 0 for m in ms)
    if rule.kind == ABILITY_FLAG:
        if not any(m.flags is not None for m in ms):
            return True                       # no flag data: no advice
        return any(m.damaging and m.flags is not None
                   and re.search(r"\b" + rule.value + r"\b", m.flags)
                   for m in ms)
    if rule.kind == ABILITY_EFFECT:
        wanted = set(rule.value.split(","))
        return any(m.effect in wanted for m in ms)
    if rule.kind == ABILITY_LOW_POWER:
        return any(m.damaging and m.power <= _int(rule.value) for m in ms)
    return any(0 < m.accuracy < 100 for m in ms)


# ── Analysis of a project ───────────────────────────────────────────────────

class GroupCache:
    """Species JSON groups read on first use, so an analysis of one family
    only reads the species it actually reaches. *loader(species list)*
    returns ``{species: groups}`` (``species_json.current_groups``)."""

    def __init__(self, loader):
        self._loader = loader
        self._data: Dict[str, Optional[Mapping]] = {}

    def preload(self, species: Iterable[str]) -> None:
        want = [s for s in species if s not in self._data]
        if want:
            got = self._loader(want) or {}
            for s in want:
                self._data[s] = got.get(s)

    def get(self, species: str, default=None):
        if species not in self._data:
            self.preload([species])
        v = self._data.get(species)
        return default if v is None else v


class Analyzer:
    """Runs the checks on the open project. Build it once per report; it
    reads groups lazily through *groups_of* (species → species JSON groups,
    unsaved edits included)."""

    def __init__(self, network, groups: Mapping[str, Mapping],
                 moves: Mapping[str, Mapping], rules: EngineRules,
                 config=None, limits=None):
        self.net = network
        self.groups = groups
        self.rules = rules
        self.config = config
        self.limits = limits
        self.moves = {k: rules.move(v) for k, v in moves.items()
                      if isinstance(v, Mapping)}
        self.move_names = {k: str(v.get("name") or "") for k, v in
                           moves.items() if isinstance(v, Mapping)}
        self.bm = benchmarks(rules)
        self._species: Dict[str, RefSpecies] = {}
        self._egg_issue_cache: Optional[Dict[str, object]] = None

    # helpers
    def name(self, sp: str) -> str:
        n = self.net.display(sp)
        return n.title() if n.isupper() else n

    def mname(self, mv: str) -> str:
        n = self.move_names.get(mv)
        return n.title() if n and n.isupper() else (n or fb.move_name(mv))

    def species(self, sp: str) -> Optional[RefSpecies]:
        if sp not in self._species:
            g = self.groups.get(sp)
            if g is None:
                return None
            self._species[sp] = species_from_groups(sp, g, self.name(sp))
        return self._species[sp]

    def _intentional(self, sp: str, field_name: str) -> bool:
        return bool(self.config and field_name and
                    self.config.is_intentional(sp, field_name))

    def reach(self, sp: str) -> Dict[str, Tuple[Optional[int], str]]:
        """Moves *sp* can keep by transforming from another species (any
        chain of links; a species keeps every move it knows when it
        transforms): move → (level-up level, or None for a TM/HM, tutor or
        egg move; the species it comes from, closest first)."""
        out: Dict[str, Tuple[Optional[int], str]] = {}
        for src in self.net.inheritance_sources(sp):
            s = self.species(src)
            if not s:
                continue
            for lvl, mv in s.level_up:
                old = out.get(mv)
                if old is None or (old[0] is not None and lvl < old[0]):
                    out[mv] = (lvl, src)
            for mv in s.tmhm | s.tutor | s.egg_moves:
                out.setdefault(mv, (None, src))
        return out

    def _finding(self, out: List[Finding], sp: str, cat: str, code: str,
                 title: str, detail: str = "", basis: str = "",
                 field_name: str = "", severity: Optional[str] = None,
                 moves: Sequence[str] = (), path: Sequence[str] = ()
                 ) -> None:
        if self._intentional(sp, field_name):
            return
        if severity is None:
            severity = SEV_NOTE if self.bm.common(code) else SEV_ADVICE
        share = self.bm.share_text(code)
        basis = " ".join(x for x in (basis, share) if x)
        out.append(Finding(sp, cat, severity, code, title, detail, basis,
                           field_name, tuple(moves), tuple(path)))

    def mlist(self, moves: Sequence[str], limit: int = 3) -> str:
        return _list_some([self.mname(m) for m in moves], limit)

    def link_path(self, src: str, dst: str) -> List[Tuple[str, str]]:
        """The shortest chain of links from *src* to *dst*: ``[(species,
        kind of the link that reached it)]``, *src* first with kind ""."""
        nxt: Dict[str, List[Tuple[str, str]]] = {}
        for ln in self.net.links:
            nxt.setdefault(ln.parent, []).append((ln.child, ln.kind))
        prev: Dict[str, Tuple[str, str]] = {src: ("", "")}
        queue = [src]
        while queue:
            cur = queue.pop(0)
            if cur == dst:
                break
            for child, kind in nxt.get(cur, []):
                if child not in prev:
                    prev[child] = (cur, kind)
                    queue.append(child)
        if dst not in prev:
            return []
        out, cur = [], dst
        while cur:
            p, kind = prev[cur]
            out.append((cur, kind))
            cur = p
        return list(reversed(out))

    def path_text(self, chain: Sequence[Tuple[str, str]]) -> str:
        from core.family_config import KIND_LABELS
        parts = [self.name(chain[0][0])] if chain else []
        for sp, kind in chain[1:]:
            label = KIND_LABELS.get(kind, kind).lower()
            parts.append(f"{self.name(sp)} ({label})")
        return " → ".join(parts)

    def ability_coverage(self, species: Iterable[str]
                         ) -> Tuple[List[str], List[str]]:
        """(abilities of *species* the analysis can check, abilities it
        cannot because no mechanic was recognised for them)."""
        checked, unchecked = [], []
        for sp in species:
            s = self.species(sp)
            for ab in (s.abilities if s else ()):
                if ab == "ABILITY_NONE" or ab in checked or ab in unchecked:
                    continue
                (checked if self.rules.abilities.get(ab)
                 else unchecked).append(ab)
        return checked, unchecked

    # the checks
    def species_findings(self, sp: str) -> List[Finding]:
        s = self.species(sp)
        if s is None:
            return []
        fam = self.net.family_of(sp)
        stage_key = "1/1"
        evolved = False
        if fam:
            depth = max(fam.stages.values()) if fam.stages else 0
            stage_key = fb.vanilla_stage_key(fam.stages.get(sp, 0), depth,
                                             len(fam.members))
            evolved = fam.stages.get(sp, 0) > 0
        reach_full = self.reach(sp)
        # Level-up moves of the species it can come from, at the level they
        # are learned (TM/HM, tutor and egg moves count for "can it have it"
        # but not for "how early").
        reach = {mv: lvl for mv, (lvl, _src) in reach_full.items()
                 if lvl is not None}
        pool = _pool(s, reach) | set(reach_full)
        codes = dict(_species_codes(s, self.moves, self.rules, self.bm,
                                    stage_key, reach, evolved, pool))
        out: List[Finding] = []
        bm = self.bm
        types = "/".join(_short(t) for t in sorted(s.type_set)) or "none"
        if codes.get("stab_none_any"):
            self._finding(out, sp, CAT_STAB, "stab_none_any",
                          "No attack of its own type from any source",
                          f"Types {types}: no damaging move of either type by "
                          "level-up, TM/HM, tutor, egg or transforming.",
                          field_name=fb.F_LEVEL_UP)
        elif codes.get("stab_none_level_up"):
            self._finding(out, sp, CAT_STAB, "stab_none_level_up",
                          "No attack of its own type by level-up",
                          f"Types {types}: it only gets one from TM/HM, "
                          "tutor or egg moves.", field_name=fb.F_LEVEL_UP)
        first = _first_stab(s, self.moves, reach)
        if first is not None and (codes.get("stab_late")
                                  or codes.get("stab_late_usual")):
            late = codes.get("stab_late")
            self._finding(
                out, sp, CAT_STAB, "stab_late" if late else "stab_late_usual",
                f"First attack of its own type at level {first}",
                f"Types {types}.",
                f"Vanilla's latest is level {int(bm.first_stab.maximum)}; "
                f"90% have one by level {int(bm.first_stab.p90)}.",
                fb.F_LEVEL_UP, None if late else SEV_NOTE)
        if codes.get("fit_mismatch"):
            lean = _lean(s)
            wrong, total = _fit(s, self.moves)
            other = SPECIAL if lean == PHYSICAL else PHYSICAL
            self._finding(
                out, sp, CAT_FIT, "fit_mismatch",
                f"Mostly {other} attacks on a {lean} attacker",
                f"Attack {s.stats[1]}, Sp. Atk {s.stats[3]}; {wrong} of its "
                f"{total} damaging level-up moves are {other}.",
                f"A gap of {STAT_LEAN_GAP}+ between Attack and Sp. Atk "
                "counts as a lean.", fb.F_LEVEL_UP)
        for lvl, mv in sorted(s.level_up):
            m = self.moves.get(mv)
            if not m or not m.damaging or lvl <= 1:
                continue
            ceiling = bm.power_ceiling.get(lvl, 999)
            if m.power > ceiling:
                self._finding(
                    out, sp, CAT_POWER, "early_power",
                    f"{self.mname(mv)} (power {m.power}) at level {lvl}",
                    "", f"The strongest move any vanilla species learns by "
                    f"level {lvl} has power {ceiling}.", fb.F_LEVEL_UP,
                    moves=(mv,))
        levels = sorted(set(lvl for lvl, _m in s.level_up if lvl > 1))
        gaps = [(b - a, a, b) for a, b in zip(levels, levels[1:])]
        dist = bm.gap_by_stage.get(stage_key)
        if gaps and dist and (codes.get("gap_long")
                              or codes.get("gap_long_usual")):
            g, a, b = max(gaps)
            far = codes.get("gap_long")
            self._finding(
                out, sp, CAT_LEARNSET, "gap_long" if far else "gap_long_usual",
                f"Nothing new between levels {a} and {b} ({g} levels)", "",
                f"Vanilla {fb.stage_label(stage_key, False)}: the longest "
                f"gap is {int(dist.maximum)}, 90% stay within "
                f"{int(dist.p90)}.", fb.F_LEVEL_UP,
                None if far else SEV_NOTE)
        if codes.get("redundant"):
            pairs = self._redundant_pairs(s)
            weak, strong = pairs[0] if pairs else ("", "")
            self._finding(out, sp, CAT_LEARNSET, "redundant",
                          f"Learns {self.mname(weak)} after the stronger "
                          f"{self.mname(strong)}" if pairs else
                          "Learns a weaker copy of a move it already has",
                          self._redundant_text(s),
                          "Same type, category and effect, lower power.",
                          fb.F_LEVEL_UP,
                          moves=tuple(dict.fromkeys(
                              m for p in pairs for m in p)))
        innate = _innates(self.groups.get(sp) or {})
        for ab in dict.fromkeys(s.abilities):
            for rule in self.rules.abilities.get(ab, []):
                if _ability_used(rule, s, pool, self.moves):
                    continue
                kind = "innate" if ab in innate else "ability"
                self._finding(
                    out, sp, CAT_ABILITY, f"ability_{rule.kind}",
                    f"{_short(ab)} ({kind}) {rule.text()}, but nothing it "
                    "can learn benefits",
                    self._ability_text(rule),
                    f"The mechanic was read from this project's "
                    f"{rule.source}. Moves from level-up, TM/HM, tutor, egg "
                    f"moves and transforming all count.",
                    fb.F_INNATES if kind == "innate" else fb.F_ABILITIES)
        out += self._inherit_findings(sp, s, reach_full)
        out += self._data_findings(sp, s)
        return out

    def _machine_order(self, mv: str):
        mach = (getattr(self.limits, "machines", None) or {})
        for k, v in mach.items():
            if v == mv:
                return (0, k)
        return (1, self.mname(mv))

    def _machine_list(self, moves: Sequence[str], limit: int = 3) -> str:
        mach = {v: k for k, v in
                (getattr(self.limits, "machines", None) or {}).items()}
        return _list_some([f"{mach[m]} {self.mname(m)}" if m in mach
                           else self.mname(m) for m in moves], limit)

    @staticmethod
    def _stat_change_text(before: RefSpecies, after: RefSpecies) -> str:
        names = ("HP", "Attack", "Defense", "Sp. Atk", "Sp. Def", "Speed")
        parts = [f"{n} {a}→{b}" for n, a, b in
                 zip(names, before.stats, after.stats) if a != b]
        return "Changes: " + ", ".join(parts) + "." if parts else ""

    @staticmethod
    def _row_text(row) -> str:
        """An evolution row's condition in words: ``level 16``,
        ``item Time Shard``."""
        how = str((row or {}).get("method") or "")
        how = how[4:] if how.startswith("EVO_") else how
        param = (row or {}).get("param")
        p = str(param) if param not in (None, "") else ""
        for prefix in ("ITEM_", "SPECIES_", "MOVE_", "MAPSEC_"):
            if p.startswith(prefix):
                p = p[len(prefix):].replace("_", " ").title()
                break
        words = how.replace("_", " ").lower()
        return f"{words} {p}".strip() if p not in ("0",) else words

    def _egg_walk_text(self, start: str, steps) -> str:
        """The walk in words: each step names the row that caused it; a walk
        that goes back and forth is told once, with where it stops."""
        from core.family_config import KIND_DEVOLUTION
        kinds = {(ln.parent, ln.child): ln.kind for ln in self.net.links}
        lines, seen = [], []
        cur = start
        for sp, row in steps:
            key = (cur, sp)
            if key in seen:
                break
            seen.append(key)
            dev = kinds.get((sp, cur)) == KIND_DEVOLUTION
            lines.append(f"{self.name(cur)} → {self.name(sp)}, because "
                         f"{self.name(sp)} has a row ({self._row_text(row)})"
                         f" that turns it into {self.name(cur)}"
                         + (" — a devolution" if dev else ""))
            cur = sp
        text = "Steps: " + "; ".join(lines) + "."
        if len(seen) < len(steps):
            text += (f" These repeat until the walk's {len(steps)} steps "
                     f"(EVOS_PER_MON) run out, so it stops on "
                     f"{self.name(steps[-1][0])}.")
        return text

    def _redundant_pairs(self, s: RefSpecies) -> List[Tuple[str, str]]:
        """(weaker move, the stronger one learned before it)."""
        best: Dict[Tuple, Tuple[int, str]] = {}
        out = []
        for lvl, mv in sorted(s.level_up):
            m = self.moves.get(mv)
            if not m or not m.damaging:
                continue
            k = (m.type, m.category, m.effect)
            if k in best and best[k][0] > m.power and lvl > 1:
                out.append((mv, best[k][1]))
            if m.power > best.get(k, (0, ""))[0]:
                best[k] = (m.power, mv)
        return out

    def _redundant_text(self, s: RefSpecies) -> str:
        best: Dict[Tuple, Tuple[int, str]] = {}
        parts = []
        for lvl, mv in sorted(s.level_up):
            m = self.moves.get(mv)
            if not m or not m.damaging:
                continue
            k = (m.type, m.category, m.effect)
            if k in best and best[k][0] > m.power and lvl > 1:
                parts.append(f"{self.mname(mv)} (lv {lvl}, power {m.power}) "
                             f"after {self.mname(best[k][1])} "
                             f"(power {best[k][0]})")
            if m.power > best.get(k, (0, ""))[0]:
                best[k] = (m.power, mv)
        return "; ".join(parts)

    def _ability_text(self, rule: AbilityRule) -> str:
        if rule.kind == ABILITY_TYPE:
            return (f"It has no damaging {_short(rule.value)} move from "
                    "any source.")
        if rule.kind in (ABILITY_PHYSICAL, ABILITY_SPECIAL):
            return f"It has no damaging {rule.kind} move from any source."
        if rule.kind == ABILITY_WEATHER:
            return (f"It has no move that starts {rule.value.lower()} "
                    "weather; it relies on a partner.")
        if rule.kind == ABILITY_CHANCE:
            return "None of its damaging moves has an added effect chance."
        if rule.kind == ABILITY_FLAG:
            return (f"It has no damaging move marked "
                    f"{_flag_words(rule.value)} from any source.")
        if rule.kind == ABILITY_EFFECT:
            return ("It has no move with the effect "
                    + " or ".join(_effect_words(e)
                                  for e in rule.value.split(","))
                    + " from any source.")
        if rule.kind == ABILITY_LOW_POWER:
            return (f"It has no damaging move of power {rule.value} or "
                    f"less from any source.")
        return "All of its moves already have perfect accuracy."

    def _inherit_findings(self, sp: str, s: RefSpecies,
                          reach: Mapping[str, Tuple[int, str]]
                          ) -> List[Finding]:
        """Moves it can only have by transforming through a devolution link
        or from another family. Ordinary pre-evolution moves are normal and
        not reported."""
        fam = self.net.family_of(sp)
        members = set(fam.members) if fam else {sp}
        my_stage = fam.stages.get(sp, 0) if fam else 0
        own = _pool(s, {})
        out: List[Finding] = []
        by_src: Dict[str, List[str]] = {}
        for mv, (_lvl, src) in reach.items():
            if mv in own:
                continue
            outside = src not in members
            later = (not outside and fam
                     and fam.stages.get(src, 0) >= my_stage)
            if outside or later:
                by_src.setdefault(src, []).append(mv)
        my_best = max((self.moves[mv].power for mv in own
                       if mv in self.moves and self.moves[mv].damaging
                       and self.moves[mv].type in s.type_set), default=0)
        for src, mvs in by_src.items():
            chain = self.link_path(src, sp)
            route = self.path_text(chain) or self.name(src)
            how = ("from another family" if src not in members
                   else "through a devolution link")
            order = sorted(mvs, key=lambda m: (reach[m][0] is None,
                                               reach[m][0] or 0,
                                               self.mname(m)))
            strong = sorted((mv for mv in mvs if mv in self.moves
                             and self.moves[mv].damaging
                             and self.moves[mv].type in s.type_set
                             and self.moves[mv].power > my_best),
                            key=lambda m: -self.moves[m].power)
            path = tuple(x for x, _k in chain)
            design = ("Moves are kept when a species transforms. "
                      "Transformations are a design choice; this is listed "
                      "for information, not as a problem.")
            if strong:
                top = strong[0]
                self._finding(
                    out, sp, CAT_INHERIT, "inherit_stronger_stab",
                    f"Keeps {self.mname(top)} (power "
                    f"{self.moves[top].power}) from {self.name(src)} by "
                    f"transforming ({how})",
                    f"Path: {route}. Stronger than any attack of its own "
                    f"type it learns itself (its best: power {my_best}): "
                    f"{self.mlist(strong, 6)}. Every move it can keep this "
                    f"way: {self.mlist(order, 12)}.",
                    design, fb.F_LEVEL_UP, SEV_NOTE, moves=order, path=path)
            else:
                self._finding(
                    out, sp, CAT_INHERIT, "inherit_extra",
                    f"Keeps {self.mlist(order)} from {self.name(src)} by "
                    f"transforming ({how})",
                    f"Path: {route}. All {len(order)}: "
                    f"{self.mlist(order, 12)}.", design,
                    fb.F_LEVEL_UP, SEV_NOTE, moves=order, path=path)
        return out

    def _data_findings(self, sp: str, s: RefSpecies) -> List[Finding]:
        out: List[Finding] = []
        g = self.groups.get(sp) or {}
        lu = g.get(fb.F_LEVEL_UP)
        if isinstance(lu, list) and not lu:
            self._finding(out, sp, CAT_DATA, "data_no_level_up",
                          "Has no level-up moves at all",
                          "It would know no moves when met in the wild.",
                          field_name=fb.F_LEVEL_UP, severity=SEV_ISSUE)
        levels = [lvl for lvl, _m in s.level_up]
        if levels != sorted(levels):
            self._finding(out, sp, CAT_DATA, "data_unsorted",
                          "Level-up moves are out of level order",
                          "The engine reads the list in order while levelling,"
                          " so moves listed after a higher level are skipped.",
                          field_name=fb.F_LEVEL_UP, severity=SEV_ISSUE)
        dup = [mv for (lvl, mv), n in Counter(s.level_up).items() if n > 1]
        if dup:
            self._finding(out, sp, CAT_DATA, "data_duplicate",
                          "The same move twice at the same level",
                          ", ".join(self.mname(m) for m in dup),
                          field_name=fb.F_LEVEL_UP, severity=SEV_NOTE)
        unknown = sorted({mv for mv in _pool(s, {}) if mv not in self.moves
                          and mv != "MOVE_NONE"})
        if unknown and self.moves:
            self._finding(out, sp, CAT_DATA, "data_unknown_move",
                          "Learns moves the move table does not have",
                          ", ".join(unknown), severity=SEV_ISSUE)
        if s.stats and 0 in s.stats and any(s.stats):
            self._finding(out, sp, CAT_DATA, "data_zero_stat",
                          "A base stat is 0", "", field_name=fb.F_STATS,
                          severity=SEV_ADVICE)
        if s.abilities and s.abilities[0] == "ABILITY_NONE" \
                and any(a != "ABILITY_NONE" for a in s.abilities[1:]):
            self._finding(out, sp, CAT_DATA, "data_ability_slot",
                          "First ability slot is empty but a later one isn't",
                          "", field_name=fb.F_ABILITIES, severity=SEV_ADVICE)
        return out

    # family-level checks
    def family_findings(self, family) -> List[Finding]:
        out: List[Finding] = []
        members = [m for m in family.members if self.species(m)]
        stages = family.stages
        parents = {m: [p for p in members
                       if m in self.net.balance_forward.get(p, [])
                       and stages.get(p, 0) < stages.get(m, 0)]
                   for m in members}
        bm = self.bm
        design = (" Differences between stages are often a design choice "
                  "(specialisation); listed for information.")
        for c in members:
            cs = self.species(c)
            for p in parents[c]:
                ps = self.species(p)
                pn, cn = self.name(p), self.name(c)
                miss = sorted(ps.tmhm - cs.tmhm, key=self._machine_order)
                if miss:
                    self._finding(
                        out, c, CAT_FAMILY, "tmhm_not_kept",
                        f"Can't learn {self._machine_list(miss)} "
                        f"(TM/HM moves {pn} can learn)",
                        f"All {len(miss)}: {self._machine_list(miss, 40)}.",
                        f"Vanilla: every evolution keeps its previous stage's"
                        f" TM/HMs ({bm.tmhm_superset[0]} of "
                        f"{bm.tmhm_superset[1]})." + design, fb.F_TMHM,
                        SEV_NOTE, moves=miss, path=(p, c))
                miss = sorted(ps.tutor - cs.tutor, key=self.mname)
                if miss:
                    self._finding(
                        out, c, CAT_FAMILY, "tutor_not_kept",
                        f"Can't learn {self.mlist(miss)} (tutor moves {pn} "
                        f"can learn)",
                        f"All {len(miss)}: {self.mlist(miss, 40)}.",
                        f"Vanilla: {bm.tutor_superset[0]} of "
                        f"{bm.tutor_superset[1]} evolutions keep them all."
                        + design, fb.F_TUTOR, SEV_NOTE, moves=miss,
                        path=(p, c))
                lost = sorted(set(m for _l, m in ps.level_up)
                              - set(m for _l, m in cs.level_up),
                              key=self.mname)
                if lost:
                    kept, total = bm.level_up_kept
                    self._finding(
                        out, c, CAT_FAMILY, "level_up_not_kept",
                        f"No longer learns {self.mlist(lost)} by level-up "
                        f"(learned by {pn})",
                        f"All {len(lost)}: {self.mlist(lost, 40)}. {cn} "
                        f"still knows them if it learned them before "
                        f"evolving; the Move Relearner only offers its own "
                        f"list.",
                        f"Vanilla: {total - kept} of {total} evolutions drop "
                        "at least one.", fb.F_LEVEL_UP,
                        SEV_NOTE if (total - kept) / max(total, 1)
                        > VANILLA_COMMON_SHARE else SEV_ADVICE,
                        moves=lost, path=(p, c))
                if sum(cs.stats) < sum(ps.stats):
                    kept, total = bm.bst_kept
                    self._finding(
                        out, c, CAT_FAMILY, "bst_drop",
                        f"Base stat total {sum(cs.stats)}, lower than "
                        f"{pn}'s {sum(ps.stats)}",
                        self._stat_change_text(ps, cs),
                        f"Vanilla: {total - kept} of {total} evolutions do "
                        "this." + design, fb.F_STATS, SEV_NOTE, path=(p, c))
        out += self._breeding_findings(family, members)
        return out

    def _breeding_findings(self, family, members: List[str]
                           ) -> List[Finding]:
        out: List[Finding] = []
        rules = self.rules
        if rules.egg_table is not None:
            return self._egg_table_findings(family, members)
        if not rules.egg_walk:
            return out
        firsts = {m for m in members if family.stages.get(m, 0) == 0}
        hatch: Dict[str, str] = {}
        for m in members:
            steps = egg_walk(m, self.net, rules)
            e = steps[-1][0] if steps else m
            hatch[m] = e
            if e and e != m and e not in firsts:
                where = ("another family" if e not in family.members
                         else f"{fb.stage_text(family.stages.get(e, 0))} of "
                              "this family")
                self._finding(
                    out, m, CAT_BREEDING, "egg_hatches_elsewhere",
                    f"Its eggs hatch as {self.name(e)} ({where})",
                    self._egg_walk_text(m, steps),
                    "Read from this project's GetEggSpecies: it does not "
                    "look at the evolution method, so a devolution or "
                    "transformation row counts like an evolution. An Egg "
                    "Species table (set up from the Breeding box of the "
                    "species page) replaces that walk with one chosen "
                    "species per Pokémon.",
                    fb.F_BREEDING, SEV_ISSUE,
                    path=tuple([m] + [x for x, _r in steps]))
        out += self._unused_egg_moves(members, hatch)
        return out

    def _egg_table_findings(self, family, members: List[str]
                            ) -> List[Finding]:
        """Breeding findings for a project with an Egg Species table: where
        the table and the family disagree (``core.egg_species.egg_issues``,
        the same check that warns when an evolution, family or stage edit is
        made). Entries the user chose to keep as they are, in that exact
        situation, are not listed."""
        from core import egg_species as es
        out: List[Finding] = []
        table = self.rules.egg_table or {}
        hatch = {m: table.get(m) or m for m in members}
        issues = self._egg_issues_by_species()
        basis = ("Read from this project's Egg Species table: GetEggSpecies "
                 "returns the table's entry for the egg's deciding parent "
                 "(the mother, or the parent that is not the Ditto-like "
                 "species); a species with no entry hatches as itself. "
                 "Entries never change on their own when evolutions or "
                 "families change.")
        keep = (" If this is on purpose, leave it: a warning at the edit "
                "offers \"Keep as they are\", which stops it being listed.")
        for m in members:
            it = issues.get(m)
            if it is None:
                continue
            e, sug = it.current, it.suggested
            stage = fb.stage_text(family.stages.get(m, 0))
            firsts = ", ".join(self.name(f) for f in it.firsts)
            fix = ("" if sug is None else
                   f" Suggested: {self.name(sug)}"
                   + (" (remove the entry)." if sug == m else "."))
            if it.kind in (es.ISSUE_NO_ENTRY, es.ISSUE_NEEDS_CHOICE):
                more = (f" This family has more than one first stage "
                        f"({firsts}): pick the one its eggs should hatch as."
                        if sug is None else
                        f" The family's first stage is {self.name(sug)}.")
                self._finding(
                    out, m, CAT_BREEDING, "egg_table_missing",
                    f"Its eggs hatch as itself ({stage}) — no Egg Species "
                    "entry",
                    "It has no entry in the Egg Species table, so an egg it "
                    "decides hatches as itself." + more, basis,
                    fb.F_BREEDING, SEV_ADVICE)
            elif it.kind == es.ISSUE_TARGET_GONE:
                self._finding(
                    out, m, CAT_BREEDING, "egg_table_gone",
                    f"Its eggs hatch as {e}, which this project does not "
                    "have",
                    "Its Egg Species entry names a species that no longer "
                    "exists, so the game will not build. Choose another in "
                    "the Egg species dropdown." + fix, basis,
                    fb.F_BREEDING, SEV_ISSUE, path=(m,))
            else:
                where = ("another family" if e not in family.members
                         else f"{fb.stage_text(family.stages.get(e, 0))} of "
                              "this family")
                self._finding(
                    out, m, CAT_BREEDING, "egg_table_choice",
                    f"Its eggs hatch as {self.name(e)} ({where})",
                    f"Set in the Egg Species table. The family's first "
                    f"stage{'s are' if len(it.firsts) > 1 else ' is'} "
                    f"{firsts}." + fix + keep, basis,
                    fb.F_BREEDING, SEV_ADVICE, path=(m, e))
        out += self._unused_egg_moves(members, hatch)
        return out

    def _egg_issues_by_species(self) -> Dict[str, object]:
        """``core.egg_species.egg_issues`` for the whole project, read once
        per report."""
        cached = self._egg_issue_cache
        if cached is None:
            from core import egg_species as es
            kept = self.config.egg_kept() if self.config is not None and \
                hasattr(self.config, "egg_kept") else {}
            cached = {i.species: i for i in es.egg_issues(
                self.net, self.rules.egg_table or {}, kept)}
            self._egg_issue_cache = cached
        return cached

    def _unused_egg_moves(self, members: List[str], hatch: Dict[str, str]
                          ) -> List[Finding]:
        out: List[Finding] = []
        egg_targets = set(hatch.values())
        bm = self.bm
        for m in members:
            s = self.species(m)
            if s.egg_moves and m not in egg_targets:
                hatchers = sorted({hatch[x] for x in members if hatch.get(x)})
                eggs = sorted(s.egg_moves, key=self.mname)
                self._finding(
                    out, m, CAT_BREEDING, "egg_moves_unused",
                    f"Egg moves {self.mlist(eggs)} — no egg hatches as "
                    f"{self.name(m)}",
                    f"All {len(eggs)}: {self.mlist(eggs, 40)}. Eggs in this "
                    "family hatch as "
                    + (", ".join(self.name(h) for h in hatchers) or "nothing")
                    + "; a hatched egg only uses its own species' egg moves.",
                    f"Vanilla: {bm.egg_on_evolved[0]} of "
                    f"{bm.egg_on_evolved[1]} species with egg moves are not "
                    "a first stage.", fb.F_EGG, SEV_ADVICE, moves=eggs)
        return out

    def analyse_family(self, family) -> List[Finding]:
        out: List[Finding] = []
        for m in family.members:
            out += self.species_findings(m)
        out += self.family_findings(family)
        return sort_findings(out, family.members)

    def analyse_all(self, species: Optional[Sequence[str]] = None
                    ) -> List[Finding]:
        wanted = list(species if species is not None else self.net.species)
        seen = set()
        out: List[Finding] = []
        for sp in wanted:
            fam = self.net.family_of(sp)
            if fam is None:
                out += self.species_findings(sp)
                continue
            if fam.key in seen:
                continue
            seen.add(fam.key)
            out += self.analyse_family(fam)
        return sort_findings(out, wanted)


def sort_findings(findings: Iterable[Finding], order: Sequence[str]
                  ) -> List[Finding]:
    pos = {s: i for i, s in enumerate(order)}
    sev = {s: i for i, s in enumerate(SEVERITIES)}
    cats = {c: i for i, c in enumerate(CATEGORY_LABELS)}
    uniq = {f.key: f for f in findings}
    return sorted(uniq.values(), key=lambda f: (
        pos.get(f.species, len(pos)), sev.get(f.severity, 9),
        cats.get(f.category, 99), f.title))


def filter_findings(findings: Iterable[Finding], *,
                    severities: Optional[Iterable[str]] = None,
                    categories: Optional[Iterable[str]] = None,
                    text: str = "", names: Optional[Mapping[str, str]] = None
                    ) -> List[Finding]:
    sev = set(severities) if severities is not None else None
    cat = set(categories) if categories is not None else None
    needle = text.strip().lower()
    out = []
    for f in findings:
        if sev is not None and f.severity not in sev:
            continue
        if cat is not None and f.category not in cat:
            continue
        if needle:
            hay = " ".join((f.species, (names or {}).get(f.species, ""),
                            f.title, f.detail)).lower()
            if needle not in hay:
                continue
        out.append(f)
    return out


# ── The dex-wide Balance Report ─────────────────────────────────────────────

def dex_summary(analyzer: Analyzer, findings: Sequence[Finding],
                species: Optional[Sequence[str]] = None) -> Dict:
    """Dex-wide numbers, each beside vanilla's: move distribution and
    rarity, type representation, base stat totals by stage, and the
    findings by category."""
    ref = load_vanilla_reference()
    prof = vanilla_profiles()
    wanted = [s for s in (species or analyzer.net.species)
              if analyzer.species(s)]
    sp = {s: analyzer.species(s) for s in wanted}
    counts: Counter = Counter()
    anywhere: set = set()
    for s in sp.values():
        counts.update(set(m for _l, m in s.level_up))
        anywhere |= _pool(s, {})
    known = [m for m in analyzer.moves if m != "MOVE_NONE"]
    never = sorted(m for m in known if m not in anywhere)
    unique = sorted(m for m, n in counts.items() if n == 1)
    vanilla_unique = sum(1 for n in prof.level_up_move_counts.values()
                         if n == 1)
    types: Counter = Counter()
    for s in sp.values():
        types.update(s.type_set)
    vtypes: Counter = Counter()
    for s in ref.species.values():
        vtypes.update(s.type_set)
    dmg_types = Counter(analyzer.moves[m].type for m in counts
                        if m in analyzer.moves
                        and analyzer.moves[m].damaging)
    bst: Dict[str, List[int]] = {}
    for s in wanted:
        fam = analyzer.net.family_of(s)
        if not fam:
            continue
        depth = max(fam.stages.values()) if fam.stages else 0
        key = fb.vanilla_stage_key(fam.stages.get(s, 0), depth,
                                   len(fam.members))
        bst.setdefault(key, []).append(sum(sp[s].stats))
    by_cat = Counter(f.category for f in findings)
    by_sev = Counter(f.severity for f in findings)
    checked, unchecked = analyzer.ability_coverage(wanted)
    return {
        "species": len(wanted),
        "abilities": {
            "mechanics_recognised": len(analyzer.rules.abilities),
            "checked": [_short(a) for a in sorted(checked)],
            "not_checkable": [_short(a) for a in sorted(unchecked)],
        },
        "moves": {
            "learned_by_level_up": len(counts),
            "vanilla_learned_by_level_up": len(prof.level_up_move_counts),
            "never_learned_anywhere": [analyzer.mname(m) for m in never],
            "learned_by_one_species": len(unique),
            "vanilla_learned_by_one_species": vanilla_unique,
            "most_common": [(analyzer.mname(m), n)
                            for m, n in counts.most_common(10)],
            "vanilla_most_common": [
                (fb.move_name(m), n)
                for m, n in prof.level_up_move_counts.most_common(10)],
            "damaging_level_up_by_type": {
                _short(t): (dmg_types.get(t, 0),
                               prof.damaging_level_up_by_type.get(t, 0))
                for t in sorted(set(dmg_types) | set(
                    prof.damaging_level_up_by_type))},
        },
        "types": {_short(t): (types.get(t, 0), vtypes.get(t, 0))
                  for t in sorted(set(types) | set(vtypes))},
        "bst_by_stage": {
            k: {"project": (Distribution.of(v).as_dict() if v else None),
                "vanilla": (prof.bst_by_stage[k].as_dict()
                            if prof.bst_by_stage.get(k) else None)}
            for k, v in sorted(bst.items())},
        "findings": {
            "by_category": {CATEGORY_LABELS[c]: by_cat.get(c, 0)
                            for c in CATEGORY_LABELS},
            "by_severity": {SEVERITY_LABELS[s]: by_sev.get(s, 0)
                            for s in SEVERITIES},
        },
        "engine_rules": list(analyzer.rules.notes),
    }


def report_json(analyzer: Analyzer, findings: Sequence[Finding],
                summary: Mapping) -> str:
    doc = {
        "format": "porysuite-balance-report",
        "format_version": 1,
        "summary": summary,
        "findings": [dict(f.as_dict(), name=analyzer.name(f.species),
                          severity_label=SEVERITY_LABELS[f.severity],
                          category_label=CATEGORY_LABELS[f.category])
                     for f in findings],
    }
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def _md(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def report_markdown(analyzer: Analyzer, findings: Sequence[Finding],
                    summary: Mapping, title: str = "Balance Report") -> str:
    m = summary.get("moves", {})
    lines = [f"# {title}", "",
             f"{summary.get('species', 0)} species analysed. Vanilla FireRed "
             "figures are shown beside the project's for comparison.", "",
             "## Engine rules read from the project", ""]
    lines += [f"- {n}" for n in summary.get("engine_rules", [])]
    ab = summary.get("abilities") or {}
    if ab:
        lines += ["", "## Ability synergy coverage", "",
                  f"- Checked ({len(ab.get('checked', []))}): "
                  + (", ".join(ab.get("checked", [])) or "none"),
                  f"- Not checkable — no mechanic recognised in the battle "
                  f"code, so no synergy advice either way "
                  f"({len(ab.get('not_checkable', []))}): "
                  + (", ".join(ab.get("not_checkable", [])) or "none")]
    lines += ["", "## Findings", "",
              "| Severity | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in
              summary.get("findings", {}).get("by_severity", {}).items()]
    lines += ["", "| Category | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in
              summary.get("findings", {}).get("by_category", {}).items()]
    lines += ["", "## Moves", "",
              f"- Learned by level-up: {m.get('learned_by_level_up')} "
              f"(vanilla {m.get('vanilla_learned_by_level_up')})",
              f"- Learned by level-up by only one species: "
              f"{m.get('learned_by_one_species')} "
              f"(vanilla {m.get('vanilla_learned_by_one_species')})",
              f"- Never learned by any species from any source: "
              f"{len(m.get('never_learned_anywhere', []))}"]
    if m.get("never_learned_anywhere"):
        lines.append("  - " + ", ".join(m["never_learned_anywhere"]))
    lines += ["", "| Most common level-up moves | Species | Vanilla | "
              "Species |", "|---|---|---|---|"]
    ours, theirs = m.get("most_common", []), m.get("vanilla_most_common", [])
    for i in range(max(len(ours), len(theirs))):
        a = ours[i] if i < len(ours) else ("", "")
        b = theirs[i] if i < len(theirs) else ("", "")
        lines.append(f"| {_md(a[0])} | {a[1]} | {_md(b[0])} | {b[1]} |")
    lines += ["", "| Type | Species | Vanilla | Damaging level-up moves | "
              "Vanilla |", "|---|---|---|---|---|"]
    dmg = m.get("damaging_level_up_by_type", {})
    for t, (n, v) in summary.get("types", {}).items():
        d = dmg.get(t, (0, 0))
        lines.append(f"| {t} | {n} | {v} | {d[0]} | {d[1]} |")
    lines += ["", "| Stage | Species | BST median (vanilla) | "
              "BST range (vanilla) |", "|---|---|---|---|"]
    for k, v in summary.get("bst_by_stage", {}).items():
        p, van = v.get("project") or {}, v.get("vanilla") or {}
        lines.append(
            f"| {fb.stage_label(k, True)} | {p.get('n', 0)} | "
            f"{p.get('median', '–')} ({van.get('median', '–')}) | "
            f"{p.get('min', '–')}–{p.get('max', '–')} "
            f"({van.get('min', '–')}–{van.get('max', '–')}) |")
    lines += ["", "## All findings", "",
              "| Pokémon | Severity | Category | Finding | Details | Basis |",
              "|---|---|---|---|---|---|"]
    for f in findings:
        lines.append(
            f"| {_md(analyzer.name(f.species))} | "
            f"{SEVERITY_LABELS[f.severity]} | "
            f"{CATEGORY_LABELS[f.category]} | {_md(f.title)} | "
            f"{_md(f.detail)} | {_md(f.basis)} |")
    return "\n".join(lines) + "\n"
