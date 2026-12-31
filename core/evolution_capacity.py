"""core/evolution_capacity.py — how many evolutions each species can have
(``EVOS_PER_MON``), read from the open project, audited and changed.

pokefirered keeps every species' evolutions in one fixed-size table,
``gEvolutionTable[NUM_TOTAL_SPECIES][EVOS_PER_MON]`` (ROM data). Vanilla has
room for 5 per species. Raising it costs ROM (one empty entry per species per
extra slot) and nothing in RAM or the save file, as long as the code that
reads the table uses the constant rather than a written-out number.

* ``read_capacity`` — the project's value (None when it has none).
* ``most_used`` — the most evolutions any species has in the project.
* ``audit`` — every place in the engine source that reads the table or the
  constant, with anything that would not follow a new value (a loop over the
  table with a written-out bound, a fixed index past the new size, a
  declaration with its own number, a small loop counter, the constant inside
  saved data).
* ``rom_cost`` — the extra ROM bytes a new value costs.
* ``set_capacity`` — rewrite the number in the ``#define`` line, and nothing
  else; refused (nothing written) when it would drop an existing evolution
  or the audit finds a blocking problem.

Generic: everything is read from the project. Pure logic, no Qt.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

CONSTANT = "EVOS_PER_MON"
HEADER = os.path.join("include", "constants", "pokemon.h")
TABLE_FILE = os.path.join("src", "data", "pokemon", "evolution.h")
VANILLA_CAPACITY = 5
#: Loops over the table use ``u8`` counters in vanilla.
MAX_CAPACITY = 255

_DEFINE = re.compile(r"^(?P<lead>[ \t]*#[ \t]*define[ \t]+" + CONSTANT
                     + r"[ \t]+)(?P<num>\d+)(?P<tail>[^\r\n]*)", re.M)


class CapacityError(RuntimeError):
    """A refused change; the message is user-facing. Nothing was written."""


def _read(path: str) -> str:
    with open(path, "rb") as fh:
        return fh.read().decode("utf-8", errors="surrogateescape")


def read_capacity(root: str) -> Optional[int]:
    path = os.path.join(root, HEADER)
    if not os.path.isfile(path):
        return None
    m = _DEFINE.search(_read(path))
    return int(m.group("num")) if m else None


def evolution_counts(root: str) -> Dict[str, int]:
    """species constant -> number of evolution entries in the table file."""
    path = os.path.join(root, TABLE_FILE)
    if not os.path.isfile(path):
        return {}
    text = _strip_comments(_read(path))
    out: Dict[str, int] = {}
    for m in re.finditer(r"^[ \t]*\[\s*(\w+)\s*\]\s*=\s*\{", text, re.M):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body = text[m.end():i - 1]
        out[m.group(1)] = len(re.findall(r"\{", body))
    return out


def most_used(root: str) -> Tuple[int, List[str]]:
    counts = evolution_counts(root)
    if not counts:
        return 0, []
    top = max(counts.values())
    return top, sorted(k for k, v in counts.items() if v == top)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)),
                  text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


# ── audit ──────────────────────────────────────────────────────────────────

SEV_OK = "ok"
SEV_BLOCK = "block"


@dataclass
class Finding:
    path: str            # relative to the project
    line: int
    text: str
    severity: str
    note: str


@dataclass
class Audit:
    capacity: Optional[int]
    findings: List[Finding] = field(default_factory=list)

    @property
    def blocking(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == SEV_BLOCK]


def _source_files(root: str):
    for top in ("src", "include"):
        base = os.path.join(root, top)
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith((".c", ".h")):
                    yield os.path.join(dirpath, f)


def _functions(text: str):
    """(name, start offset, end offset) of each top-level function body."""
    for m in re.finditer(r"^[A-Za-z_][\w \t\*]*?\b(\w+)\s*\([^;{]*\)\s*\{",
                         text, re.M):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        yield m.group(1), m.start(), i


def audit(root: str, new_capacity: Optional[int] = None) -> Audit:
    """Every engine reader of the evolution table or the constant. A
    *new_capacity* is checked against fixed indexes and loop counters."""
    cap = read_capacity(root)
    target = new_capacity if new_capacity is not None else cap
    out = Audit(cap)
    for path in _source_files(root):
        raw = _read(path)
        if CONSTANT not in raw and "gEvolutionTable" not in raw:
            continue
        rel = os.path.relpath(path, root).replace("\\", "/")
        text = _strip_comments(raw)
        lines = text.split("\n")

        def add(off: int, sev: str, note: str) -> None:
            n = text.count("\n", 0, off)
            out.findings.append(Finding(rel, n + 1, lines[n].strip(), sev,
                                        note))

        for m in re.finditer(r"gEvolutionTable\s*\[[^\]]*\]\s*\[\s*(\d+)\s*\]",
                             text):
            idx = int(m.group(1))
            line_start = text.rfind("\n", 0, m.start()) + 1
            decl = re.match(r"\s*(extern|const|static|struct)", text[
                line_start:m.start()]) is not None
            if decl:
                add(m.start(), SEV_BLOCK,
                    f"Declared with its own size {idx} instead of "
                    f"{CONSTANT}: it would no longer match the table.")
            elif target is not None and idx >= target:
                add(m.start(), SEV_BLOCK,
                    f"Reads entry {idx + 1} of a species' evolutions, past "
                    f"the {target} there would be room for.")
            else:
                add(m.start(), SEV_OK,
                    f"Reads entry {idx + 1} directly (a fixed position, "
                    "unaffected by the size).")
        for m in re.finditer(r"\b" + CONSTANT + r"\b", text):
            line_start = text.rfind("\n", 0, m.start()) + 1
            line = text[line_start:text.find("\n", m.start())]
            if re.match(r"\s*#\s*define\s+" + CONSTANT, line):
                add(m.start(), SEV_OK, "The definition.")
            else:
                add(m.start(), SEV_OK, f"Uses {CONSTANT}, so it follows the "
                    "new value.")
        if rel.startswith("include/") and re.search(
                r"struct\s+\w*Save\w*|SaveBlock", text) and \
                re.search(r"\[\s*" + CONSTANT + r"\s*\]", text):
            out.findings.append(Finding(
                rel, 1, "", SEV_BLOCK, f"{CONSTANT} sizes something in this "
                "file next to save-data structures; check it is not saved."))
        for name, start, end in _functions(text):
            body = text[start:end]
            if "gEvolutionTable" not in body:
                continue
            for m in re.finditer(r"\b(u8|s8|u16|s16|u32|s32|int)\s+(\w+)\s*"
                                 r"[;=,]", body):
                var = m.group(2)
                if re.search(r"for\s*\(\s*" + var + r"\s*=.*?" + var
                             + r"\s*<\s*" + CONSTANT, body) and \
                        m.group(1) in ("u8", "s8") and target is not None \
                        and target > (127 if m.group(1) == "s8" else 255):
                    add(start + m.start(), SEV_BLOCK,
                        f"{name}: the loop counter '{var}' is "
                        f"{m.group(1)}, too small for {target}.")
            # A loop whose counter indexes the table but whose bound is a
            # written-out number does not follow a new value.
            for m in re.finditer(r"for\s*\([^;]*;\s*(\w+)\s*(<=?)\s*(\d+)",
                                 body):
                var, n = m.group(1), int(m.group(3))
                if re.search(r"gEvolutionTable\s*\[[^\]]*\]\s*\[\s*"
                             + re.escape(var) + r"\s*\]", body):
                    add(start + m.start(), SEV_BLOCK,
                        f"{name} loops over a species' evolutions up to the "
                        f"written-out number {n} instead of {CONSTANT}: it "
                        "would not see the new entries.")
    out.findings.sort(key=lambda f: ({SEV_BLOCK: 0}.get(f.severity, 1), f.path, f.line))
    return out


# ── cost ───────────────────────────────────────────────────────────────────

_TYPE_SIZE = {"u8": 1, "s8": 1, "bool8": 1, "u16": 2, "s16": 2, "bool16": 2,
              "u32": 4, "s32": 4, "bool32": 4}


def entry_size(root: str) -> Optional[int]:
    """sizeof(struct Evolution) in the ROM, from the project's header. Both
    GBA toolchains (agbcc, and arm-none-eabi with -mabi=apcs-gnu) round a
    struct's size up to 4 bytes, so three u16 take 8 (measured: a stock
    build's gEvolutionTable is NUM_TOTAL_SPECIES × EVOS_PER_MON × 8)."""
    path = os.path.join(root, "include", "pokemon.h")
    if not os.path.isfile(path):
        return None
    m = re.search(r"struct\s+Evolution\s*\{(.*?)\}", _strip_comments(
        _read(path)), re.S)
    if not m:
        return None
    size = align = 0
    for t in re.findall(r"\b(\w+)\s+\w+\s*;", m.group(1)):
        s = _TYPE_SIZE.get(t)
        if s is None:
            return None
        size = (size + s - 1) // s * s + s
        align = max(align, s)
    return (size + 3) // 4 * 4 if align else None


def table_rows(root: str) -> Optional[int]:
    """NUM_TOTAL_SPECIES (or NUM_SPECIES), from the project's headers."""
    path = os.path.join(root, "include", "constants", "species.h")
    if not os.path.isfile(path):
        return None
    defs: Dict[str, str] = {}
    for name, val in re.findall(r"^\s*#\s*define\s+(\w+)\s+(.+?)\s*$",
                                _strip_comments(_read(path)), re.M):
        defs[name] = val

    def value(expr: str, depth: int = 0) -> Optional[int]:
        if depth > 20:
            return None
        expr = expr.strip()
        while expr.startswith("(") and expr.endswith(")"):
            expr = expr[1:-1].strip()
        if re.fullmatch(r"\d+", expr):
            return int(expr)
        m = re.fullmatch(r"(\w+)\s*([+-])\s*(\d+)", expr)
        if m:
            base = value(m.group(1), depth + 1)
            if base is None:
                return None
            return base + int(m.group(3)) * (1 if m.group(2) == "+" else -1)
        if expr in defs:
            return value(defs[expr], depth + 1)
        return None

    table = _read(os.path.join(root, TABLE_FILE)) if os.path.isfile(
        os.path.join(root, TABLE_FILE)) else ""
    m = re.search(r"gEvolutionTable\s*\[\s*(\w+)\s*\]", table)
    return value(m.group(1) if m else "NUM_SPECIES")


def rom_cost(root: str, new_capacity: int,
             old_capacity: Optional[int] = None) -> Optional[int]:
    """Extra ROM bytes (negative when shrinking); None when unknown."""
    old = read_capacity(root) if old_capacity is None else old_capacity
    size, rows = entry_size(root), table_rows(root)
    if None in (old, size, rows):
        return None
    return (new_capacity - old) * size * rows


# ── change ─────────────────────────────────────────────────────────────────

def set_capacity(root: str, new_capacity: int) -> str:
    """Change the number in the ``#define`` line only. Returns a summary.
    Raises ``CapacityError`` (nothing written) when the project has no such
    constant, the value would drop an evolution, or the audit blocks it."""
    path = os.path.join(root, HEADER)
    cap = read_capacity(root)
    if cap is None:
        raise CapacityError(f"This project has no {CONSTANT} in {HEADER}. "
                            "Nothing was changed.")
    if not 1 <= new_capacity <= MAX_CAPACITY:
        raise CapacityError(f"Choose a number from 1 to {MAX_CAPACITY}. "
                            "Nothing was changed.")
    top, who = most_used(root)
    if new_capacity < top:
        raise CapacityError(
            f"{', '.join(who[:5])} {'has' if len(who) == 1 else 'have'} "
            f"{top} evolutions; room for {new_capacity} would drop some. "
            "Nothing was changed.")
    if new_capacity == cap:
        return f"{CONSTANT} is already {cap} — nothing to do."
    found = audit(root, new_capacity)
    if found.blocking:
        raise CapacityError(
            "The engine has code that would not follow the new value:\n"
            + "\n".join(f"• {f.path}:{f.line} — {f.note}"
                        for f in found.blocking[:10])
            + "\nNothing was changed.")
    raw = open(path, "rb").read()
    text = raw.decode("utf-8", errors="surrogateescape")
    m = _DEFINE.search(text)
    new = text[:m.start("num")] + str(new_capacity) + text[m.end("num"):]
    data = new.encode("utf-8", errors="surrogateescape")
    tmp = path + ".porysuite-tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
    if open(path, "rb").read() != data:
        raise CapacityError(f"{HEADER} could not be written as intended.")
    cost = rom_cost(root, new_capacity, cap)
    return (f"{CONSTANT} is now {new_capacity} (was {cap}). Every species "
            f"has room for {new_capacity} evolutions."
            + (f" The ROM grows by about {cost:,} bytes." if cost else "")
            + " RAM and save files are unaffected (the table is ROM data). "
            "Rebuild the game to use it.")

