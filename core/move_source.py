"""Read move data straight from a project's C source (no cache, no Qt)."""
from __future__ import annotations

import re

from core.c_initializer import c_designated_entries, c_table_body, c_value_end

_QUOTED = r'"(?:[^\\"]|\\.)*"'
_TEXT = r"_\(\s*(" + _QUOTED + r"(?:\s*" + _QUOTED + r")*)\s*\)"


def _joined(chunk: str) -> str:
    """The quoted parts of *chunk* as one text. A line break stays the two
    characters backslash-n, which is what the editors work with."""
    raw = "".join(p[1:-1] for p in re.findall(_QUOTED, chunk, re.S))
    return raw.replace('\\"', '"').replace("\\\\", "\\")


def read_descriptions(text: str) -> dict[str, str]:
    """``{MOVE_X: text}`` from move_descriptions.c.

    The pointer table says which variable a move uses. A variable no pointer
    names is matched by its own name; a project may also write the text in
    the table itself."""
    texts = {m.group(1): _joined(m.group(2)) for m in re.finditer(
        r"\b(\w+)\s*\[\s*\]\s*=\s*" + _TEXT + r"\s*;", text, re.S)}
    out: dict[str, str] = {}
    used = set()
    for m in re.finditer(r"\[\s*(MOVE_\w+)\s*(?:-\s*1\s*)?\]\s*=\s*(?:"
                         + _TEXT + r"|(\w+))", text, re.S):
        const, inline, var = m.groups()
        if inline is not None:
            out[const] = _joined(inline)
        elif var in texts:
            out[const] = texts[var]
            used.add(var)
    for var, body in texts.items():
        m = re.fullmatch(r"gMoveDescription_(\w+)", var)
        if m and var not in used:
            out.setdefault(
                "MOVE" + re.sub(r"([A-Z])", r"_\1", m.group(1)).upper(), body)
    return out


def read_battle_moves(text: str) -> dict[str, dict[str, str]]:
    """``{MOVE_X: {field: C text}}`` from the gBattleMoves table, in file
    order. An entry without named fields (``{0}``) comes back empty."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    body = c_table_body(text, r"\bgBattleMoves\s*\[", allow_bare=True)
    out: dict[str, dict[str, str]] = {}
    for e in c_designated_entries(text, body) if body else ():
        if not re.fullmatch(r"MOVE_\w+", e["key"]):
            continue
        fields: dict[str, str] = {}
        i = text.index("]", e["start"])
        name = re.compile(r"\.\s*(\w+)\s*=\s*")
        while (m := name.search(text, i, e["end"])):
            i = min(c_value_end(text, m.end()), e["end"])
            value = " ".join(text[m.end():i].split())
            fields[m.group(1)] = re.sub(
                r",\s*\}", "}", value.removesuffix(",").rstrip())
        out[e["key"]] = fields
    return out
