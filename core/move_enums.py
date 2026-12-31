"""Read what a project's OWN headers say about moves.

The Moves tab, the New Move and Rename dialogs and the save path need the
project's move-name length, move flags, targets, effects and (when the project
has them) damage categories. A project can lengthen names, add flags, or give
every move its own physical / special / status category, so none of these may be
a fixed vanilla list.

Everything is found by scanning ``include/**/*.h``; nothing here writes.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.item_enums import _read, find_include_headers

__all__ = ["MoveEnums", "MoveField", "read_move_enums", "parse_initializer",
           "render_initializer", "VANILLA_MOVE_NAME_LENGTH"]

VANILLA_MOVE_NAME_LENGTH = 12

_NAME_LEN = re.compile(r"^[ \t]*#define[ \t]+MOVE_NAME_LENGTH[ \t]+\(?(\d+)", re.M)
_LEARNSET_MASK = re.compile(
    r"^[ \t]*#define[ \t]+LEVEL_UP_MOVE_ID[ \t]+\(?(0x[0-9A-Fa-f]+|\d+)", re.M)
_FLAG = re.compile(r"^[ \t]*#define[ \t]+(FLAG_[A-Z0-9_]+)[ \t]+\(?[ \t]*1[ \t]*<<", re.M)
_TARGET = re.compile(r"^[ \t]*#define[ \t]+(MOVE_TARGET_[A-Z0-9_]+)[ \t]+\S", re.M)
_EFFECT = re.compile(r"^[ \t]*(?:#define[ \t]+)?(EFFECT_[A-Z0-9_]+)\b", re.M)
_CATEGORY = re.compile(
    r"^[ \t]*(?:#define[ \t]+)?((?:DAMAGE_)?CATEGORY_[A-Z0-9_]+)\b", re.M)
_STRUCT = r"struct\s+%s\s*\{(.*?)\n\s*\}[^;{}]*;"
_BATTLE_MOVE = re.compile(_STRUCT % "BattleMove", re.S)
_FIELD = re.compile(
    r"^\s*(?:/\*.*?\*/\s*)?(?P<type>(?:const\s+)?(?:struct\s+)?\w+(?:\s+\w+)*?)\s+(?P<name>\w+)"
    r"\s*(?:\[\s*(?P<count>\w+)\s*\])?\s*(?::\s*\d+\s*)?;\s*(?://\s*(?P<note>.*))?$")
# "BIT_* of the stats" in a comment says which constants a field takes.
_FAMILY = re.compile(r"\b([A-Z][A-Z0-9_]*_)\*")
_CONSTANT = re.compile(
    r"^[ \t]*(?:#define[ \t]+)?([A-Z][A-Z0-9_]*)\b(?!\()[ \t]*([^\n]*)", re.M)
_DEFINE_NOTE = re.compile(
    r"^[ \t]*#define[ \t]+([A-Z][A-Z0-9_]*)[ \t][^\n]*?//[ \t]*([^\n]*?)[ \t\r]*$", re.M)
#: Fields the Moves tab has its own controls for.
_OWN_CONTROLS = frozenset({
    "effect", "power", "type", "accuracy", "pp", "secondaryEffectChance",
    "target", "priority", "category", "flags"})
_CATEGORY_FIELD = re.compile(r"\bcategory\s*(?::\s*\d+\s*)?;")


@dataclass
class MoveField:
    """One field of ``struct BattleMove`` FireRed does not have."""
    name: str
    #: What the project's own comment says about it.
    note: str = ""
    #: Constants it takes, from the families the comment names (``TYPE_*``).
    choices: list[str] = field(default_factory=list)
    #: The ones among them that are bits, to be combined with ``|``.
    bits: list[str] = field(default_factory=list)
    #: The project's comment beside each choice that has one.
    choice_notes: dict[str, str] = field(default_factory=dict)
    #: How many structs it holds (0 = a plain value), and their fields.
    count: int = 0
    fields: list["MoveField"] = field(default_factory=list)


@dataclass
class MoveEnums:
    """What was found. An empty list means "not found": the caller keeps its
    own fallback."""
    name_length: int = VANILLA_MOVE_NAME_LENGTH
    flags: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)
    effects: list[str] = field(default_factory=list)
    #: Only filled when ``struct BattleMove`` has a ``category`` field.
    categories: list[str] = field(default_factory=list)
    #: Fields the project added to every move, in the order it declares them.
    extra_fields: list[MoveField] = field(default_factory=list)
    #: The comment beside each flag, target and effect that has one.
    notes: dict[str, str] = field(default_factory=dict)
    #: The highest move number a level-up list entry can hold, in a project that
    #: packs level and move into one value (FireRed: 511). None = no such limit.
    learnset_move_max: int | None = None


def _struct_fields(body: str) -> list[dict]:
    """The fields of a struct body, comments that go on over the next lines
    included. A line that is not a plain field is skipped."""
    out: list[dict] = []
    for line in body.splitlines():
        m = _FIELD.match(line)
        if m:
            out.append(dict(m.groupdict(), note=(m.group("note") or "").strip()))
        elif out and line.strip().startswith("//"):
            out[-1]["note"] = f"{out[-1]['note']} {line.strip().lstrip('/').strip()}".strip()
    return out


def _constants(texts: list[str], prefix: str) -> dict[str, bool]:
    """Every constant of the family *prefix*, with whether it is a bit (or
    several) that is meant to be combined with others."""
    out: dict[str, bool] = {}
    for text in texts:
        if prefix in text:
            for name, value in _CONSTANT.findall(text):
                if name.startswith(prefix):
                    value = value.split("//")[0]
                    out.setdefault(name, "<<" in value or "|" in value)
    return out


def _number(texts: list[str], value: str | None) -> int:
    """An array size, given as a number or as a ``#define``."""
    if not value:
        return 0
    if value.isdigit():
        return int(value)
    for text in texts:
        m = re.search(rf"^[ \t]*#define[ \t]+{re.escape(value)}[ \t]+\(?(\d+)", text, re.M)
        if m:
            return int(m.group(1))
    return 0


def _move_field(raw: dict, texts: list[str]) -> MoveField | None:
    out = MoveField(raw["name"], raw["note"])
    kind = raw["type"].split()
    if "struct" in kind:
        body = next((m for m in (re.search(_STRUCT % re.escape(kind[-1]), text, re.S)
                                 for text in texts) if m), None)
        out.count = _number(texts, raw["count"]) if raw["count"] else 1
        if body is None or not raw["count"] or not out.count:
            return None
        out.fields = [f for f in (_move_field(r, texts)
                                  for r in _struct_fields(body.group(1))) if f]
        # Structs inside structs are more than a row of boxes can show.
        return out if out.fields and not any(f.count for f in out.fields) else None
    if raw["count"]:
        return None
    for prefix in dict.fromkeys(_FAMILY.findall(raw["note"])):
        for name, bit in _constants(texts, prefix).items():
            if name not in out.choices:
                out.choices.append(name)
                if bit:
                    out.bits.append(name)
    if out.choices:
        for text in texts:
            for name, note in _DEFINE_NOTE.findall(text):
                if note and name in out.choices:
                    out.choice_notes.setdefault(name, note)
    return out


def _split_top(text: str) -> list[str]:
    """Split at the commas that are not inside brackets."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def parse_initializer(text: str, names: list[str]) -> list[dict[str, str]] | None:
    """Read ``{ {.a = 1, .b = X}, {...} }`` into one dict per struct.

    None when it is written in a way this does not follow (positional values,
    ``[1] =``, macros, fields not in *names*): the caller then leaves the text
    alone."""
    text = (text or "").strip()
    if text in ("", "0", "{0}", "{}"):
        return []
    if not (text.startswith("{") and text.endswith("}")) or "/*" in text or "//" in text:
        return None
    rows = []
    for part in _split_top(text[1:-1]):
        if not (part.startswith("{") and part.endswith("}")):
            return None
        row: dict[str, str] = {}
        inner = part[1:-1].strip()
        for item in ([] if inner == "0" else _split_top(inner)):
            m = re.match(r"\.(\w+)\s*=\s*(.+)$", item, re.S)
            if not m or m.group(1) not in names or "{" in m.group(2):
                return None
            row[m.group(1)] = " ".join(m.group(2).split())
        rows.append(row)
    return rows


def render_initializer(rows: list[dict[str, str]], names: list[str],
                       indent: str = "        ") -> str:
    """The C text for *rows*; empty rows at the end are left out."""
    rows = [{n: r[n] for n in names if r.get(n)} for r in rows]
    while rows and not rows[-1]:
        rows.pop()
    if not rows:
        return ""
    lines = [f"{indent}    {{{', '.join(f'.{n} = {v}' for n, v in r.items()) or '0'}}},"
             for r in rows]
    return "{\n" + "\n".join(lines) + f"\n{indent}}}"


def read_move_enums(root: str) -> MoveEnums:
    """Scan the project's headers once and return its move enums."""
    out = MoveEnums()
    categories: list[str] = []
    has_category = False
    struct_body = None
    texts = [_read(path) for path in find_include_headers(root)]
    for text in texts:
        m = _NAME_LEN.search(text)
        if m:
            out.name_length = int(m.group(1))
        m = _LEARNSET_MASK.search(text)
        if m:
            out.learnset_move_max = int(m.group(1), 0)
        # Event flags are FLAG_* too. The move flags are the ones declared next
        # to "makes contact", as single bits.
        if not out.flags and re.search(r"#define[ \t]+FLAG_MAKES_CONTACT\b", text):
            out.flags = list(dict.fromkeys(_FLAG.findall(text)))
        if not out.targets and "MOVE_TARGET_SELECTED" in text:
            out.targets = list(dict.fromkeys(_TARGET.findall(text)))
        if not out.effects and re.search(
                r"^[ \t]*(?:#define[ \t]+)?EFFECT_HIT\b", text, re.M):
            out.effects = list(dict.fromkeys(_EFFECT.findall(text)))
        body = _BATTLE_MOVE.search(text)
        if body and struct_body is None:
            struct_body = body.group(1)
            has_category = bool(_CATEGORY_FIELD.search(struct_body))
        if not categories and re.search(
                r"^[ \t]*(?:#define[ \t]+)?(?:DAMAGE_)?CATEGORY_PHYSICAL\b", text, re.M):
            categories = list(dict.fromkeys(_CATEGORY.findall(text)))
    if has_category:
        out.categories = categories
    for raw in _struct_fields(struct_body or ""):
        if raw["name"] not in _OWN_CONTROLS:
            extra = _move_field(raw, texts)
            if extra:
                out.extra_fields.append(extra)
    wanted = {*out.flags, *out.targets, *out.effects}
    for text in texts:
        if any(k in text for k in ("FLAG_MAKES_CONTACT", "MOVE_TARGET_SELECTED", "EFFECT_HIT")):
            for name, note in _DEFINE_NOTE.findall(text):
                if name in wanted and note:
                    out.notes.setdefault(name, note)
    return out
