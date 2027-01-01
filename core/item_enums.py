"""Parse a project's item-category enums (bag pockets + item types) from its
OWN source headers.

The Items editor's Pocket / Item-Type dropdowns must reflect the constants the
loaded project actually defines — never a hardcoded vanilla list. A project can
rename pockets (POCKET_TM_CASE vs POCKET_TM_HM), add its own (POCKET_EQUIPMENT),
or reorder the item-type enum, and the editor has to follow the source, because
the user's hack is not Kanto.

Locations are DISCOVERED, not assumed: every ``include/**/*.h`` is scanned, so a
project that keeps these constants in a non-standard file still resolves.

Returns are plain ``[(const_name, value)]`` lists in engine order; the caller
decides how to display and which form (name vs numeric) to store back.
"""
import os
import re
from dataclasses import dataclass, field

__all__ = [
    "parse_pockets", "parse_item_types", "parse_item_name_length",
    "find_include_headers", "HoldEffect", "parse_hold_effects",
]

_POCKET_DEFINE = re.compile(r"^[ \t]*#define[ \t]+(POCKET_[A-Z0-9_]+)[ \t]+(\d+)", re.M)
_NAME_LEN_DEFINE = re.compile(r"#define\s+ITEM_NAME_LENGTH\s+(\d+)")
# An (optionally named) C enum block. DOTALL so the body can span lines.
_ENUM_BLOCK = re.compile(r"enum\b[^{};]*\{(.*?)\}", re.S)
_LINE_COMMENT = re.compile(r"//[^\n]*")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
# Excluded sentinels that aren't real, selectable categories.
_POCKET_SKIP = ("POCKET_COUNT", "POCKETS_COUNT", "POCKET_NONE_2")


def find_include_headers(root: str) -> list[str]:
    """Every ``.h`` under ``<root>/include`` (recursively). Empty if missing."""
    inc = os.path.join(root, "include")
    if not os.path.isdir(inc):
        return []
    out = []
    for dirpath, _dirs, files in os.walk(inc):
        for fn in files:
            if fn.endswith(".h"):
                out.append(os.path.join(dirpath, fn))
    return out


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


def parse_pockets(root: str) -> list[tuple[str, int]]:
    """Return ``[(POCKET_*, value)]`` for every pocket ``#define`` in the
    project's headers, sorted by value, de-duplicated, count-sentinels removed.
    Empty list if the project defines none (caller falls back)."""
    found: dict[str, int] = {}
    for path in find_include_headers(root):
        for name, val in _POCKET_DEFINE.findall(_read(path)):
            if name in _POCKET_SKIP or name.endswith("_COUNT"):
                continue
            found.setdefault(name, int(val))
    return sorted(found.items(), key=lambda kv: kv[1])


def parse_item_name_length(root: str, default: int = 14) -> int:
    """Return the project's ``ITEM_NAME_LENGTH`` — the size of the
    ``gItems[].name`` buffer — or *default* (vanilla 14) if not found.

    The maximum DISPLAYABLE name is one less than this: the buffer's last byte
    holds the string terminator, so a name of the full length has no room for
    it and overflows the menu at render time. Callers cap input at
    ``parse_item_name_length(root) - 1``.
    """
    for path in find_include_headers(root):
        m = _NAME_LEN_DEFINE.search(_read(path))
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
    return default


def _strip_comments(text: str) -> str:
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", text))


def parse_item_types(root: str) -> list[tuple[str, int]]:
    """Return ``[(ITEM_TYPE_*, index)]`` from the enum that declares the
    ``ITEM_TYPE_*`` members, in declaration order (honouring explicit ``= N``).
    Empty list if not found (caller falls back)."""
    for path in find_include_headers(root):
        text = _read(path)
        if "ITEM_TYPE_" not in text:
            continue
        for body in _ENUM_BLOCK.findall(text):
            if "ITEM_TYPE_" not in body:
                continue
            members: list[tuple[str, int]] = []
            idx = 0
            for raw in _strip_comments(body).split(","):
                tok = raw.strip()
                if not tok:
                    continue
                m = re.match(r"(ITEM_TYPE_[A-Z0-9_]+)\s*(?:=\s*(\d+))?$", tok)
                if not m:
                    # An unrelated member in the same enum — still advances index.
                    eq = re.search(r"=\s*(\d+)", tok)
                    if eq:
                        idx = int(eq.group(1)) + 1
                    else:
                        idx += 1
                    continue
                if m.group(2) is not None:
                    idx = int(m.group(2))
                members.append((m.group(1), idx))
                idx += 1
            if members:
                return members
    return []


@dataclass
class HoldEffect:
    """One ``HOLD_EFFECT_*`` constant and what its comment says about it.

    A comment such as ``// param = TYPE_*, secondaryId = STAT_*`` tells which
    numbers the item fields hold. *values* has those of every field the comment
    names by a family of constants: ``{"param": [("TYPE_NORMAL", 0), ...]}``.
    """
    name: str
    note: str = ""
    values: dict[str, list[tuple[str, int]]] = field(default_factory=dict)


_HOLD_EFFECT_DEFINE = re.compile(
    r"^[ \t]*#define[ \t]+(HOLD_EFFECT_[A-Z0-9_]+)[ \t]+\(?(?:0x[0-9A-Fa-f]+|\d+)\)?"
    r"[ \t]*(?://[ \t]*([^\n]*?))?[ \t\r]*$", re.M)
_HOLD_EFFECT_MEMBER = re.compile(
    r"^[ \t]*(HOLD_EFFECT_[A-Z0-9_]+)[ \t]*(?:=[^,\n]*)?,?[ \t]*"
    r"(?://[ \t]*([^\n]*?))?[ \t\r]*$", re.M)
# "secondaryId = STAT_*" in such a comment
_NOTE_FAMILY = re.compile(r"\b(\w+)\s*=\s*([A-Z][A-Z0-9_]*_)\*")
_HOLD_EFFECT_SKIP = ("HOLD_EFFECT_COUNT", "HOLD_EFFECTS_COUNT")


def _numbered_constants(texts: list[str], prefix: str) -> list[tuple[str, int]]:
    """Every ``#define PREFIX_X <number>`` of the header that counts them
    the furthest without a gap, by number. Others only happen to begin alike
    (``TYPE_MUL_NORMAL`` beside ``TYPE_NORMAL``). The first of several names
    for one number is kept."""
    pattern = re.compile(
        rf"^[ \t]*#define[ \t]+({re.escape(prefix)}[A-Z0-9_]+)[ \t]+\(?(0x[0-9A-Fa-f]+|\d+)\)?"
        r"[ \t]*(?://[^\n]*|/\*[^\n]*)?[ \t\r]*$", re.M)
    found: dict[int, str] = {}
    best = (-1, 0)
    for text in texts:
        if prefix not in text:
            continue
        here: dict[int, str] = {}
        for name, value in pattern.findall(text):
            here.setdefault(int(value, 0), name)
        run = 0
        while run in here or (run == 0 and 1 in here):    # a family may begin at 1
            run += 1
        if here and (run, len(here)) > best:
            best, found = (run, len(here)), here
    return sorted(((n, v) for v, n in found.items()), key=lambda nv: nv[1])


def parse_hold_effects(root: str) -> list[HoldEffect]:
    """Every ``HOLD_EFFECT_*`` the project declares, as ``#define`` or in an
    enum, in the order it declares them. Empty if it declares none (the caller
    falls back)."""
    texts = [t for t in map(_read, find_include_headers(root)) if t]
    found: dict[str, HoldEffect] = {}
    for text in texts:
        if "HOLD_EFFECT_" not in text:
            continue
        entries = _HOLD_EFFECT_DEFINE.findall(text)
        for body in _ENUM_BLOCK.findall(text):
            if "HOLD_EFFECT_" in body:
                entries += _HOLD_EFFECT_MEMBER.findall(body)
        for name, note in entries:
            if name not in _HOLD_EFFECT_SKIP:
                found.setdefault(name, HoldEffect(name, note))
    families: dict[str, list[tuple[str, int]]] = {}
    for effect in found.values():
        for item_field, prefix in _NOTE_FAMILY.findall(effect.note):
            if prefix not in families:
                families[prefix] = _numbered_constants(texts, prefix)
            if families[prefix]:
                effect.values[item_field] = families[prefix]
    return list(found.values())
