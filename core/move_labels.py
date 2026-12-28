"""Short, colour-coded notes that describe a move, judged by vanilla FireRed.

Shown beside the moves of the Pokemon page's Level-Up and Egg Moves lists and
inside their dropdowns. Four separate facts, never mixed into one score:

  learning level   when species normally learn it, with the typical range
  strength         its power; a status move is called Status, not weak
  rarity           how many species learn it by level-up
  source           TM, HM, tutor or egg move, and whether that is the only way

The facts come from core/vanilla_move_facts.json (the original game), NOT
from the open project: a project whose move lists are half redesigned or
still placeholders would otherwise judge moves by its own unfinished edits.
The open project only supplies what the move itself is: the type and PP
notes in front of the labels, and the details' power, accuracy and
description, because that is what its players get.

Level 1 needs care. An unevolved species that knows a move from level 1
STARTS with it. An evolved species that lists one at level 1 is repeating an
earlier move or offering it through the move reminder. Neither says when the
move is normally learned, and neither do moves given at the moment of
evolving, so all of these are kept out of the typical level and are counted
separately in the details. See core/vanilla_move_facts.py for the exact split.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from statistics import median, quantiles

from core import vanilla_move_facts

#: Median learning level up to which a move is Basic / from which Advanced.
BASIC_MAX_LEVEL = 15
ADVANCED_MIN_LEVEL = 36
#: Power up to which a move is Weak / from which it is Strong.
WEAK_MAX_POWER = 50
STRONG_MIN_POWER = 80
#: Species learning it by level-up: up to this is Rare / from this Common.
RARE_MAX = 4
COMMON_MIN = 16
#: "Usually TM": that many times more get it that way than by level-up.
USUALLY_FACTOR = 3


@dataclass(frozen=True)
class Tag:
    """One coloured note. ``kind`` picks the colour, ``text`` the words."""
    kind: str
    text: str


@dataclass(frozen=True)
class MoveLabel:
    tags: tuple

    @property
    def text(self) -> str:
        return " \u00b7 ".join(t.text for t in self.tags)


def type_name(const) -> str:
    return str(const).replace("TYPE_", "").replace("_", " ").title()


def stat_tags(info) -> tuple:
    """The type and PP notes from the open project's entry for a move."""
    if not isinstance(info, dict):
        return ()
    tags = []
    if info.get("type"):
        tags.append(Tag(str(info["type"]), type_name(info["type"])))
    if info.get("pp") is not None:
        tags.append(Tag("pp", f"PP {info['pp']}"))
    return tuple(tags)


def _span(low, high) -> str:
    low, high = f"{low:g}", f"{high:g}"
    return f"Lv {low}" if low == high else f"Lv {low}\u2013{high}"


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def typical_range(levels: list) -> tuple:
    """The middle half of *levels*; all of them when there are under four."""
    if len(levels) < 4:
        return min(levels), max(levels)
    low, _mid, high = quantiles(levels, n=4, method="inclusive")
    return round(low), round(high)


def level_learners(f: dict) -> int:
    return (len(f["levels"]) + f["start"] + f["repeat"] + f["reminder"]
            + len(f["evolve"]))


def _level_tag(f: dict):
    levels = f["levels"]
    if levels and len(levels) >= f["start"]:
        middle = median(levels)
        kind, word = (("basic", "Basic") if middle <= BASIC_MAX_LEVEL else
                      ("advanced", "Advanced") if middle >= ADVANCED_MIN_LEVEL else
                      ("mid", "Mid"))
        return Tag(kind, f"{word} {_span(*typical_range(levels))}")
    if f["start"]:
        return Tag("start", "Start Lv 1")
    if f["evolve"]:
        return Tag("evolve", f"Evolving {_span(min(f['evolve']), max(f['evolve']))}")
    if f["reminder"]:
        return Tag("start", "Reminder")
    return None


def strength(power: int) -> tuple:
    """(kind, word) for a power value."""
    if power == 0:
        return "status", "Status"
    if power == 1:              # the game works the damage out in code
        return "varies", "Varies"
    if power <= WEAK_MAX_POWER:
        return "weak", "Weak"
    return ("strong", "Strong") if power >= STRONG_MIN_POWER else ("medium", "Medium")


def _sources(f: dict) -> list:
    """[(short name, how many get it, on what scale level-up is counted)].

    Egg moves are listed per evolution family, so they are weighed against
    the families that learn the move by level-up, not against species."""
    learners = level_learners(f)
    out = []
    if f["machine"]:
        out.append((f["machine"][:2], f["machine_species"], learners))
    if f["tutor"]:
        out.append(("Tutor", f["tutor"], learners))
    if f["egg"]:
        out.append(("Egg", f["egg"], f["families"]))
    return out


class MoveLabels:
    """The labels of every move in *facts*; each is worked out once."""

    def __init__(self, facts: dict):
        self._facts = facts["moves"]
        self._species = facts["species"]
        self._cache: dict = {}

    def label(self, move):
        """The MoveLabel of a move constant, or None for no move at all."""
        if not move or not isinstance(move, str) or move == "MOVE_NONE":
            return None
        if move not in self._cache:
            self._cache[move] = self._build(move)
        return self._cache[move]

    def _build(self, move: str) -> MoveLabel:
        f = self._facts.get(move)
        if f is None:
            return MoveLabel((Tag("none", "Not in vanilla"),))
        tags = [_level_tag(f), Tag(*strength(f["power"]))]
        learners, sources = level_learners(f), _sources(f)
        if learners:
            tags.append(Tag("rare", "Rare") if learners <= RARE_MAX else
                        Tag("common", "Common") if learners >= COMMON_MIN else
                        Tag("uncommon", "Uncommon"))
            usual = max((s for s in sources if s[1] >= USUALLY_FACTOR * s[2]),
                        key=lambda s: s[1] / s[2], default=None)
            if usual:
                tags.append(Tag("source", f"Usually {usual[0]}"))
                sources.remove(usual)
            if sources:
                tags.append(Tag("also", "also " + ", ".join(s[0] for s in sources)))
        elif sources:
            tags.append(Tag("source", " + ".join(s[0] for s in sources) + " only"))
        else:
            tags.append(Tag("none", "Not learnable"))
        return MoveLabel(tuple(t for t in tags if t))

    # ── words ────────────────────────────────────────────────────────────

    def detail(self, move: str, info=None, category: str = "",
               description: str = "") -> tuple:
        """(the move as the project has it, when vanilla's species learn it,
        how vanilla hands it out): the three texts of the details panel.

        *info* is the open project's entry for the move, *category* its
        Physical / Special / Status word, both as far as they are known.
        """
        f = self._facts.get(move)
        here = self._move_lines(info or {}, category, description, f)
        if f is None:
            return here, ("This move is not in vanilla FireRed, so there is "
                          "nothing to compare it with."), ""
        return here, self._level_lines(f), self._source_lines(f)

    @staticmethod
    def _move_lines(info: dict, category: str, description: str, f) -> str:
        head = [type_name(info["type"]) if info.get("type") else "", category]
        for key, name in (("power", "Power"), ("accuracy", "Accuracy"), ("pp", "PP")):
            value = info.get(key)
            if value is None:
                continue
            text = {("power", "0"): "No power", ("power", "1"): "Power varies",
                    ("accuracy", "0"): "Never misses"}.get(
                        (key, str(value)), f"{name} {value}")
            if f and str(value) != str(f[key]):
                text += f" (vanilla {f[key]})"
            head.append(text)
        words = " ".join(description.replace("\\n", " ").split())
        return "\n".join(filter(None, [" \u00b7 ".join(filter(None, head[:2])),
                                       " \u00b7 ".join(head[2:]), words]))

    @staticmethod
    def _level_lines(f: dict) -> str:
        levels = f["levels"]
        if not levels:
            return "No species learns it while levelling up."
        return "\n".join((
            f"Halfway point (median): Lv {median(levels):g}",
            f"Middle half: {_span(*typical_range(levels))}",
            f"Earliest to latest: {_span(levels[0], levels[-1])}"))

    def _source_lines(self, f: dict) -> str:
        evolve, learners = f["evolve"], level_learners(f)
        lines = []
        if learners:
            lines.append(
                f"Level-up: {learners} of {self._species} species, in "
                f"{_count(f['families'], 'evolution family', 'evolution families')}")
            ways = [(n, what) for n, what in (
                (len(f["levels"]), "while levelling up"),
                (f["start"], "from the start, at Lv 1"),
                (len(evolve), "at the moment they evolve, at "
                 + _span(evolve[0], evolve[-1]) if evolve else ""),
                (f["repeat"], "evolved forms that list it again at Lv 1"),
                (f["reminder"], "evolved forms, only from the move reminder")) if n]
            if ways != [(learners, "while levelling up")]:
                lines += [f"    {n} {what}" for n, what in ways]
        else:
            lines.append("Level-up: no species")
        if f["machine"]:
            lines.append(f"{f['machine']}: {f['machine_species']} species")
        if f["tutor"]:
            lines.append(f"Move tutor: {f['tutor']} species")
        if f["egg"]:
            lines.append("Egg move: "
                         f"{_count(f['egg'], 'evolution family', 'evolution families')}")
        return "\n".join(lines)

    #: What a reader of the notes has to know before the list of words.
    LEGEND_INTRO = (
        "The type and PP come from your project. Every other note describes the "
        "move in vanilla FireRed, whatever your own move lists say.")

    @staticmethod
    def legend() -> tuple:
        """What every note means: (heading, ((colour kind, notes, meaning), ...)).

        *notes* are the exact words the lists show, so whatever a reader
        sees can be found here; several with one meaning stand together.
        tests/test_move_labels.py fails when a note is missing."""
        return (
            ("When species learn it", (
                ("basic", ("Basic",), f"at least half learn it by Lv {BASIC_MAX_LEVEL}"),
                ("mid", ("Mid",), "the halfway point is between "
                                  f"Lv {BASIC_MAX_LEVEL + 1} and {ADVANCED_MIN_LEVEL - 1}"),
                ("advanced", ("Advanced",),
                 f"at least half learn it at Lv {ADVANCED_MIN_LEVEL} or later"),
                ("mid", ("Lv 16\u201325",), "(example) the middle half learn it at these "
                                        "levels, the rest earlier or later"),
                ("start", ("Start",), "most already know it at Lv 1"),
                ("evolve", ("Evolving",), "only learned at the moment of evolving"),
                ("start", ("Reminder",), "only taught by the move reminder"))),
            ("How hard it hits", (
                ("weak", ("Weak",), f"power {WEAK_MAX_POWER} or less"),
                ("medium", ("Medium",),
                 f"power {WEAK_MAX_POWER + 1} to {STRONG_MIN_POWER - 1}"),
                ("strong", ("Strong",), f"power {STRONG_MIN_POWER} or more"),
                ("status", ("Status",), "not an attack; it has an effect instead, "
                                        "like Growl or Sleep Powder"),
                ("varies", ("Varies",), "an attack with no set power, like Dragon "
                                        "Rage or Low Kick"))),
            ("How many species learn it by levelling up", (
                ("rare", ("Rare",), f"only 1 to {RARE_MAX} species"),
                ("uncommon", ("Uncommon",), f"{RARE_MAX + 1} to {COMMON_MIN - 1} species"),
                ("common", ("Common",), f"{COMMON_MIN} species or more"))),
            ("Other ways to get it", (
                ("also", ("also Egg",), "some can also hatch from an egg knowing it"),
                ("also", ("also TM", "also Tutor"), "some can also be taught it that way"),
                ("source", ("Usually Egg", "Usually TM", "Usually HM", "Usually Tutor"),
                 f"at least {USUALLY_FACTOR} times as many get it that way as by "
                 "levelling up"),
                ("source", ("TM only", "HM only", "Tutor only"),
                 "no species learns it by levelling up"),
                ("none", ("Not learnable",), "no species can get it in vanilla"),
                ("none", ("Not in vanilla",), "a move the original game does not have"))),
        )


@lru_cache(maxsize=1)
def vanilla_labels() -> MoveLabels:
    """The one shared set of labels; the data file is read once."""
    return MoveLabels(vanilla_move_facts.load())
