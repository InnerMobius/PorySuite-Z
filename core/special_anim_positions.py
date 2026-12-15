"""Per-species positions for the special item-use animation scene.

pokefirered plays a dedicated full-screen scene when the player uses a TM/HM
or an ordinary item (Rare Candy, potions, evolution stones...) on a party
monster from the bag. The monster is drawn on the scene's own background and
the item sprite is placed over it at a per-species point.

Stock FireRed stores that point in ``src/menu2.c``::

    static const u8 sMonPosAttributes[][PSA_MON_ATTR_COUNT] = {
                                      // TMHM_X, TMHM_Y, Y_OFFSET, ITEM_X, ITEM_Y
        [SPECIES_BULBASAUR - 1] = {22, 27, 48, 22, 41},
        ...

with the column order given by the ``PSA_MON_ATTR_*`` enum in
``include/constants/menu.h`` and read through ``Menu2_GetMonPosAttribute``,
which answers a stored ``0xFF`` with a default (32 in stock). The scene code
(``src/pokemon_special_anim_scene.c``) turns those numbers into sprite
positions.

This module has three jobs, all free of Qt widgets so they can be tested on
copies of a project:

* :class:`PosAttrTable` - find and parse the table in the OPEN project
  (table name, column order, index style and default are read from the
  project, not assumed), and produce an edited text that changes ONLY the
  number tokens that were edited. Everything else - comments, spacing,
  unknown columns, expressions, line endings, non-UTF-8 bytes - keeps its
  bytes. A field that is not a plain number is never rewritten.
* :class:`SpecialAnimPositions` - the staging cache the Pokemon editor holds
  until File > Save (load / get / set / revert / save).
* :class:`SceneGeometry` - the engine's own integer maths for where the
  monster and the item end up on the 240x160 screen at each of the scene's
  four zoom levels ("closeness"), with the constants parsed from the
  project's scene code where they can be found.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

_log = logging.getLogger("PorySuite.ItemAnimPositions")

# ── Stock FireRed facts, used only when the project does not say otherwise ──

STOCK_COLUMNS = ["TMHM_X_POS", "TMHM_Y_POS", "Y_OFFSET",
                 "ITEM_X_POS", "ITEM_Y_POS"]
ROLE_TMHM_X = "TMHM_X_POS"
ROLE_TMHM_Y = "TMHM_Y_POS"
ROLE_Y_OFFSET = "Y_OFFSET"
ROLE_ITEM_X = "ITEM_X_POS"
ROLE_ITEM_Y = "ITEM_Y_POS"
KNOWN_ROLES = (ROLE_TMHM_X, ROLE_TMHM_Y, ROLE_Y_OFFSET,
               ROLE_ITEM_X, ROLE_ITEM_Y)

STOCK_TABLE_NAME = "sMonPosAttributes"
STOCK_TABLE_REL = os.path.join("src", "menu2.c")
STOCK_ENUM_REL = os.path.join("include", "constants", "menu.h")
STOCK_SCENE_REL = os.path.join("src", "pokemon_special_anim_scene.c")
STOCK_DEFAULT_VALUE = 32      # Menu2_GetMonPosAttribute's answer to 0xFF
SPECIAL_VALUE = 0xFF          # "use the default" marker in the table

ENC = "utf-8"
ENC_ERRORS = "surrogateescape"   # round-trips any byte exactly


def _read_bytes(path: str) -> Optional[bytes]:
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _decode(raw: bytes) -> str:
    return raw.decode(ENC, ENC_ERRORS)


def _encode(text: str) -> bytes:
    return text.encode(ENC, ENC_ERRORS)


# ═════════════════════════════════════════════════════════════════════════════
# C scanning helpers (comment / string aware)
# ═════════════════════════════════════════════════════════════════════════════

def _match_brace(text: str, open_idx: int) -> int:
    """Index of the ``}`` closing the ``{`` at *open_idx*, skipping comments,
    strings and char literals. -1 when unbalanced."""
    depth = 0
    i, n = open_idx, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            i = n if nl < 0 else nl
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _mask_comments(text: str) -> str:
    """Same length as *text*, with comments replaced by spaces (newlines
    kept), so regexes never match inside a comment and offsets stay valid."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            end = n if nl < 0 else nl
            for k in range(i, end):
                out[k] = " "
            i = end
            continue
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            for k in range(i, end):
                if out[k] != "\n":
                    out[k] = " "
            i = end
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        i += 1
    return "".join(out)


_INT_RE = re.compile(r"^(0[xX][0-9a-fA-F]+|\d+)[uU]?$")


def parse_int_literal(token: str) -> Optional[int]:
    """Value of a plain C integer literal, or None (expression, macro...)."""
    m = _INT_RE.match(token.strip())
    if not m:
        return None
    return int(m.group(1), 0)


def _function_body(text: str, name: str) -> Optional[Tuple[int, int]]:
    """(open, close) brace offsets of the definition of function *name*."""
    masked = _mask_comments(text)
    for m in re.finditer(r"\b" + re.escape(name) + r"\s*\([^;{)]*\)\s*\{",
                         masked):
        open_idx = m.end() - 1
        close = _match_brace(text, open_idx)
        if close > 0:
            return open_idx, close
    return None


# ═════════════════════════════════════════════════════════════════════════════
# Where the table is and how it is shaped
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class TableLayout:
    """What the project's own code says about the table."""
    table_name: str = STOCK_TABLE_NAME
    columns: List[str] = field(default_factory=lambda: list(STOCK_COLUMNS))
    default_value: int = STOCK_DEFAULT_VALUE
    index_minus: int = 1          # rows are [SPECIES_X - 1]
    columns_from_project: bool = False
    accessor_found: bool = False
    game_version: Optional[str] = None   # FIRERED / LEAFGREEN, from config.mk


# The macros pokefirered's Makefile defines for the game version
# (``-D$(GAME_VERSION)``). Version blocks in the table test these.
VERSION_MACROS = ("FIRERED", "LEAFGREEN")

_MK_COND_OPEN = re.compile(r"^\s*(ifeq|ifneq|ifdef|ifndef)\b")
_MK_COND_CLOSE = re.compile(r"^\s*endif\b")
_MK_ASSIGN = re.compile(
    r"^(?:override\s+)?GAME_VERSION\s*(\?=|:=|::=|=)\s*([A-Za-z0-9_]*)")


def read_game_version(project_root: str) -> Optional[str]:
    """The GAME_VERSION a plain ``make`` builds, read from config.mk the way
    make does: top-level assignments only, the last ``=`` / ``:=`` wins, and
    ``?=`` applies only when nothing set it before. None when it cannot be
    told or is not a version this module knows."""
    raw = _read_bytes(os.path.join(project_root, "config.mk"))
    if raw is None:
        return None
    value: Optional[str] = None
    depth = 0
    for line in _decode(raw).splitlines():
        line = line.split("#", 1)[0]
        if _MK_COND_OPEN.match(line):
            depth += 1
            continue
        if _MK_COND_CLOSE.match(line):
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        m = _MK_ASSIGN.match(line)
        if not m:
            continue
        op, val = m.group(1), m.group(2)
        if op == "?=":
            if value is None:
                value = val
        else:
            value = val
    return value if value in VERSION_MACROS else None


def read_columns(project_root: str) -> Tuple[List[str], bool]:
    """Column order from the ``PSA_MON_ATTR_*`` enum. (columns, found)."""
    raw = _read_bytes(os.path.join(project_root, STOCK_ENUM_REL))
    if raw is None:
        return list(STOCK_COLUMNS), False
    text = _mask_comments(_decode(raw))
    for m in re.finditer(r"\benum\b[^{;]*\{", text):
        close = _match_brace(text, m.end() - 1)
        if close < 0:
            continue
        body = text[m.end():close]
        if "PSA_MON_ATTR_" not in body:
            continue
        cols: List[str] = []
        for part in body.split(","):
            name = part.split("=")[0].strip()
            if not name.startswith("PSA_MON_ATTR_"):
                continue
            short = name[len("PSA_MON_ATTR_"):]
            if short == "COUNT":
                break
            cols.append(short)
        if cols:
            return cols, True
    return list(STOCK_COLUMNS), False


def _candidate_sources(project_root: str) -> List[str]:
    src = os.path.join(project_root, "src")
    out = [os.path.join(project_root, STOCK_TABLE_REL)]
    try:
        for fn in sorted(os.listdir(src)):
            p = os.path.join(src, fn)
            if fn.endswith(".c") and p not in out:
                out.append(p)
    except OSError:
        pass
    return [p for p in out if os.path.isfile(p)]


def find_table_file(project_root: str) -> Tuple[Optional[str], TableLayout]:
    """Locate the C file holding the table, reading the accessor function
    ``Menu2_GetMonPosAttribute`` for the table's name, index base and
    default value when it is present."""
    layout = TableLayout()
    layout.columns, layout.columns_from_project = read_columns(project_root)
    layout.game_version = read_game_version(project_root)
    files = _candidate_sources(project_root)
    # 1. The accessor names the table, its default and whether it subtracts 1.
    for path in files:
        raw = _read_bytes(path)
        if raw is None or b"Menu2_GetMonPosAttribute" not in raw:
            continue
        text = _decode(raw)
        span = _function_body(text, "Menu2_GetMonPosAttribute")
        if not span:
            continue
        body = _mask_comments(text[span[0]:span[1] + 1])
        m = re.search(r"\b(\w+)\s*\[\s*species\s*\]\s*\[\s*attributeId\s*\]",
                      body)
        if not m:
            continue
        layout.table_name = m.group(1)
        layout.accessor_found = True
        layout.index_minus = 1 if re.search(r"\bspecies\s*--|--\s*species\b"
                                            r"|species\s*-=\s*1", body) else 0
        rets = re.findall(r"\breturn\s+(0[xX][0-9a-fA-F]+|\d+)\s*;", body)
        if rets:
            layout.default_value = int(rets[-1], 0)
        break
    # 2. The file that defines that table.
    pat = re.compile(r"\b" + re.escape(layout.table_name) +
                     r"\s*\[[^\]]*\]\s*\[[^\]]*\]\s*=\s*\{")
    for path in files:
        raw = _read_bytes(path)
        if raw is None or layout.table_name.encode() not in raw:
            continue
        if pat.search(_mask_comments(_decode(raw))):
            return path, layout
    return None, layout


# ═════════════════════════════════════════════════════════════════════════════
# The table itself
# ═════════════════════════════════════════════════════════════════════════════

@dataclass
class Field:
    start: int            # offset of the value token in the file text
    end: int
    text: str             # exactly as written
    value: Optional[int]  # None when not a plain integer literal


@dataclass
class Row:
    species: str
    start: int            # offset of the '[' that opens the row
    end: int              # offset just past the closing '}'
    fields: Dict[int, Field] = field(default_factory=dict)   # column -> field
    extra: List[Field] = field(default_factory=list)          # past the columns
    problem: str = ""     # non-empty = row cannot be edited (why)


def _eval_version_name(name: str, version: Optional[str]) -> Optional[bool]:
    name = name.strip()
    if version is None or name not in VERSION_MACROS:
        return None
    return name == version


def _eval_version_cond(expr: str, version: Optional[str]) -> Optional[bool]:
    """Evaluate a simple #if/#elif condition about the game version:
    ``defined(X)``, ``defined X``, ``!defined(X)`` or a bare ``X``."""
    expr = expr.strip()
    neg = False
    if expr.startswith("!"):
        neg, expr = True, expr[1:].strip()
    m = re.fullmatch(r"defined\s*\(\s*(\w+)\s*\)|defined\s+(\w+)|(\w+)",
                     expr)
    if not m:
        return None
    v = _eval_version_name(m.group(1) or m.group(2) or m.group(3), version)
    if v is None:
        return None
    return (not v) if neg else v


_ROW_RE = re.compile(
    r"\[\s*(?P<sp>SPECIES_\w+)\s*(?:-\s*(?P<minus>\d+)\s*)?\]\s*=\s*\{")


class PosAttrTable:
    """A parsed copy of the table, tied to the exact text it came from."""

    def __init__(self, path: str, text: str, layout: TableLayout):
        self.path = path
        self.text = text
        self.layout = layout
        self.columns = list(layout.columns)
        self.rows: Dict[str, Row] = {}
        self.all_rows: Dict[str, List[Row]] = {}
        self.duplicates: Dict[str, int] = {}
        self.notes: Dict[str, str] = {}     # species -> which build's row
        self.body_open = -1
        self.body_close = -1
        self.error = ""
        self._parse()

    # -- parsing ------------------------------------------------------------
    @classmethod
    def load(cls, project_root: str) -> "PosAttrTable":
        path, layout = find_table_file(project_root)
        if not path:
            t = cls("", "", layout)
            t.error = (f"No '{layout.table_name}' table was found in this "
                       "project's src/ folder.")
            return t
        raw = _read_bytes(path)
        if raw is None:
            t = cls(path, "", layout)
            t.error = f"Could not read {path}."
            return t
        text = _decode(raw)
        if _encode(text) != raw:     # never true with surrogateescape
            t = cls(path, "", layout)
            t.error = f"{path} cannot be read back byte-for-byte."
            return t
        return cls(path, text, layout)

    def _parse(self) -> None:
        if not self.text:
            return
        masked = _mask_comments(self.text)
        m = re.search(r"\b" + re.escape(self.layout.table_name) +
                      r"\s*\[[^\]]*\]\s*\[[^\]]*\]\s*=\s*\{", masked)
        if not m:
            self.error = f"'{self.layout.table_name}' is not defined here."
            return
        self.body_open = m.end() - 1
        self.body_close = _match_brace(self.text, self.body_open)
        if self.body_close < 0:
            self.error = "The table's braces do not balance."
            return
        body_masked = masked[:self.body_close]
        seen: Dict[str, int] = {}
        pos = self.body_open + 1
        while True:
            rm = _ROW_RE.search(body_masked, pos)
            if not rm:
                break
            sp = rm.group("sp")
            open_idx = rm.end() - 1
            close = _match_brace(self.text, open_idx)
            if close < 0 or close > self.body_close:
                break
            row = Row(sp, rm.start(), close + 1)
            minus = int(rm.group("minus") or 0)
            if minus != self.layout.index_minus:
                row.problem = (f"its index is '{sp} - {minus}' but the "
                               f"accessor expects '- {self.layout.index_minus}'")
            self._parse_fields(row, open_idx + 1, close, masked)
            seen[sp] = seen.get(sp, 0) + 1
            self.all_rows.setdefault(sp, []).append(row)
            pos = close + 1
        for sp, n in seen.items():
            if n > 1:
                self.duplicates[sp] = n
        # Rows inside #if blocks: the row the project's own build compiles is
        # the one to show and edit. Only game-version blocks (FIRERED /
        # LEAFGREEN, set by config.mk) can be decided; anything else stays
        # read-only. The other build's row is never touched.
        ver = self.layout.game_version
        for sp, rows in self.all_rows.items():
            active = [self._branch_active(r.start, ver) for r in rows]
            in_block = [self._inside_conditional(r.start) for r in rows]
            live = [r for r, a in zip(rows, active) if a is True]
            # Shown when the row cannot be edited: the first build's copy,
            # or the last plain one (C keeps the last initializer).
            self.rows[sp] = live[-1] if live else (
                rows[0] if any(in_block) else rows[-1])
            if None in active:
                why = ("its #if block tests something other than the game "
                       "version" if ver else
                       "it sits inside an #if block and the game version "
                       "could not be read from config.mk")
                self.rows[sp].problem = self.rows[sp].problem or why
            elif len(live) > 1:
                self.rows[sp].problem = self.rows[sp].problem or (
                    f"it has {len(live)} rows that all build, so the game "
                    "uses the last one; edit the file by hand to merge them")
            elif not live:
                self.rows[sp].problem = self.rows[sp].problem or (
                    f"its only row is for a different game version than "
                    f"this project builds ({ver})")
            elif any(in_block):
                others = len(rows) - 1
                self.notes[sp] = (
                    f"this row is inside a game-version block; the "
                    f"{ver} row is the one this project builds (config.mk)"
                    + (f", and the other version's row is left as it is"
                       if others else ""))

    def _branch_active(self, offset: int, version: Optional[str]
                       ) -> Optional[bool]:
        """Whether the row at *offset* is compiled when the game version
        macro *version* is defined: True / False, or None when an enclosing
        #if cannot be decided (not a game-version test, or no version)."""
        masked = _mask_comments(self.text[self.body_open:offset])
        stack: List[List[Optional[bool]]] = []    # [active, any_taken]
        for line in masked.splitlines():
            st = line.strip()
            m = re.match(r"#\s*(ifdef|ifndef|if|elif|else|endif)\b(.*)", st)
            if not m:
                continue
            kind, rest = m.group(1), m.group(2).strip()
            if kind in ("if", "ifdef", "ifndef"):
                if kind == "if":
                    v = _eval_version_cond(rest, version)
                else:
                    v = _eval_version_name(rest, version)
                    if kind == "ifndef" and v is not None:
                        v = not v
                stack.append([v, v])
            elif kind == "elif" and stack:
                top = stack[-1]
                if top[1] is True:
                    top[0] = False
                elif top[1] is None:
                    top[0] = None
                else:
                    v = _eval_version_cond(rest, version)
                    top[0], top[1] = v, v
            elif kind == "else" and stack:
                top = stack[-1]
                top[0] = None if top[1] is None else (not top[1])
                top[1] = True if top[1] is not None else None
            elif kind == "endif" and stack:
                stack.pop()
        if any(a is False for a, _ in stack):
            return False
        if any(a is None for a, _ in stack):
            return None
        return True

    def merge_block(self, species: str
                    ) -> Tuple[Optional[Tuple[int, int, str]], str]:
        """Plan replacing a species' game-version block with its one row.

        Returns ``((start, end, new_text), "")`` or ``(None, reason)``. The
        block - from its ``#if`` line to its ``#endif`` line - becomes the
        line holding the row this project builds, exactly as written. Only
        a block that holds nothing but this species' rows (plus blank and
        comment lines) is merged; anything else is refused, never guessed."""
        if not self.ok:
            return None, self.error
        rows = self.all_rows.get(species, [])
        if len(rows) < 2 or species not in self.notes:
            return None, (f"{species} does not have one row per game "
                          "version to merge")
        live = self.rows[species]
        if live.problem:
            return None, live.problem
        text, masked = self.text, _mask_comments(self.text)

        def line_start(off: int) -> int:
            return text.rfind("\n", 0, off) + 1

        def line_end(off: int) -> int:        # just past the line's newline
            nl = text.find("\n", off)
            return len(text) if nl < 0 else nl + 1

        first, last = rows[0], rows[-1]
        # the opener: nearest preprocessor line above the first row
        pos = line_start(first.start)
        opener = -1
        while pos > self.body_open:
            prev = line_start(pos - 1)
            st = masked[prev:pos].strip()
            if st.startswith("#"):
                if re.match(r"#\s*(if|ifdef|ifndef)\b", st):
                    opener = prev
                break
            if st:
                break
            pos = prev
        if opener < 0:
            return None, ("the #if line above its first row could not be "
                          "found")
        # the closer: next #endif after the last row
        pos = line_end(last.end)
        closer_end = -1
        while pos < self.body_close:
            nxt = line_end(pos)
            st = masked[pos:nxt].strip()
            if st.startswith("#"):
                if re.match(r"#\s*endif\b", st):
                    closer_end = nxt
                break
            if st:
                break
            pos = nxt
        if closer_end < 0:
            return None, "the #endif after its last row could not be found"
        # everything between must be this species' rows or #elif/#else
        row_lines = {line_start(r.start) for r in rows}
        pos = line_end(opener)
        closer = line_start(closer_end - 1)
        while pos < closer:
            nxt = line_end(pos)
            st = masked[pos:nxt].strip()
            if pos in row_lines:
                r = next(r for r in rows if line_start(r.start) == pos)
                rest = masked[r.end:nxt].strip().lstrip(",").strip()
                if masked[pos:r.start].strip() or rest:
                    return None, ("a row line in its block holds something "
                                  "else too")
            elif st and not re.match(r"#\s*(elif|else)\b", st):
                return None, ("its #if block holds other lines too, so it "
                              "is left as it is")
            pos = nxt
        keep_start = line_start(live.start)
        keep = text[keep_start:line_end(live.end)]
        if not keep.endswith("\n"):
            keep += self._eol()
        return (opener, closer_end, keep), ""

    def _inside_conditional(self, offset: int) -> bool:
        masked = _mask_comments(self.text[self.body_open:offset])
        depth = 0
        for line in masked.splitlines():
            s = line.strip()
            if re.match(r"#\s*(if|ifdef|ifndef)\b", s):
                depth += 1
            elif re.match(r"#\s*endif\b", s):
                depth = max(0, depth - 1)
        return depth > 0

    def _parse_fields(self, row: Row, start: int, end: int,
                      masked: str) -> None:
        parts: List[Tuple[int, int]] = []
        depth, seg = 0, start
        for i in range(start, end):
            c = masked[i]
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth -= 1
            elif c == "," and depth == 0:
                parts.append((seg, i))
                seg = i + 1
        parts.append((seg, end))
        col = 0
        for a, b in parts:
            seg_m = masked[a:b]
            if not seg_m.strip():
                continue                      # trailing comma
            # designated element: [PSA_MON_ATTR_X] = value
            dm = re.match(r"\s*\[\s*(?:PSA_MON_ATTR_)?(\w+)\s*\]\s*=\s*",
                          seg_m)
            vs = a + (dm.end() if dm else 0)
            lead = len(masked[vs:b]) - len(masked[vs:b].lstrip())
            trail = len(masked[vs:b]) - len(masked[vs:b].rstrip())
            fs, fe = vs + lead, b - trail
            tok = self.text[fs:fe]
            f = Field(fs, fe, tok, parse_int_literal(tok))
            if dm:
                name = dm.group(1)
                if name in self.columns:
                    col = self.columns.index(name)
                elif name.isdigit():
                    col = int(name)
                else:
                    row.problem = row.problem or (
                        f"it names an unknown column '{name}'")
                    row.extra.append(f)
                    continue
            if col < len(self.columns):
                row.fields[col] = f
            else:
                row.extra.append(f)
            col += 1

    # -- queries ------------------------------------------------------------
    @property
    def ok(self) -> bool:
        return not self.error

    def column_of(self, role: str) -> int:
        return self.columns.index(role) if role in self.columns else -1

    def roles(self) -> List[str]:
        return [r for r in KNOWN_ROLES if r in self.columns]

    def raw_value(self, species: str, role: str) -> Tuple[Optional[int], str]:
        """(stored number, how it is written). A missing row or field reads
        as 0 - the table is zero-filled by C - and is reported as ''."""
        col = self.column_of(role)
        if col < 0:
            return None, ""
        row = self.rows.get(species)
        if row is None:
            return 0, ""
        f = row.fields.get(col)
        if f is None:
            return 0, ""
        return f.value, f.text

    def resolved(self, stored: Optional[int]) -> Optional[int]:
        """What Menu2_GetMonPosAttribute returns for a stored number."""
        if stored is None:
            return None
        if (stored & 0xFF) == SPECIAL_VALUE:
            return self.layout.default_value & 0xFF
        return stored & 0xFF

    # -- editing ------------------------------------------------------------
    def check_edit(self, species: str, role: str) -> str:
        """'' when *role* of *species* can be rewritten, else the reason."""
        if not self.ok:
            return self.error
        col = self.column_of(role)
        if col < 0:
            return f"this project's table has no {role} column"
        row = self.rows.get(species)
        if row is None:
            return ""                       # a new row will be added
        if row.problem:
            return f"{species}'s row cannot be edited: {row.problem}"
        f = row.fields.get(col)
        if f is None:
            return (f"{species}'s row has no {role} value to change "
                    "(it is shorter than the column list)")
        if f.value is None:
            return (f"{species}'s {role} is written as '{f.text}', not a "
                    "plain number, so it is left exactly as it is")
        return ""

    def apply(self, edits: Dict[str, Dict[str, int]],
              known_species: Optional[set] = None
              ) -> Tuple[str, Dict[str, str]]:
        """Return (new_text, refused) for *edits* ({species: {role: value}}).

        Only the edited number tokens change. A species without a row gets
        ONE new row (unedited columns 0, which is what the game reads for a
        missing row). Nothing is applied for a species that has any refused
        field, so a species is never half-saved."""
        refused: Dict[str, str] = {}
        replacements: List[Tuple[int, int, str]] = []
        new_rows: List[str] = []
        for sp in sorted(edits):
            fields = edits[sp]
            reasons = [self.check_edit(sp, role) for role in fields]
            reasons = [r for r in reasons if r]
            for role, val in fields.items():
                if not (0 <= int(val) <= 255):
                    reasons.append(f"{role} = {val} is outside 0-255")
            row = self.rows.get(sp)
            if row is None and known_species is not None \
                    and sp not in known_species:
                reasons.append(f"{sp} is not a species constant this "
                               "project defines, so no row can be added")
            if reasons:
                refused[sp] = "; ".join(reasons)
                continue
            if row is None:
                new_rows.append(self._format_new_row(sp, fields))
                continue
            for role, val in fields.items():
                f = row.fields[self.column_of(role)]
                if f.value == int(val):
                    continue
                replacements.append((f.start, f.end, str(int(val))))
        text = self.text
        if new_rows:
            replacements.extend(self._new_row_replacements(new_rows))
        for s, e, new in sorted(replacements, key=lambda t: t[0],
                                reverse=True):
            text = text[:s] + new + text[e:]
        return text, refused

    def _eol(self) -> str:
        return "\r\n" if "\r\n" in self.text else "\n"

    def _new_row_replacements(self, rows: List[str]
                              ) -> List[Tuple[int, int, str]]:
        """Insertions that add *rows* to the table.

        New rows go on their own lines just before the line holding the
        table's closing brace - so never inside an #if block that ends the
        table - with the indentation and line endings of the existing rows.
        A previous row written without a trailing comma gets one."""
        eol = self._eol()
        indent = "    "
        if self.rows:
            last = max(self.rows.values(), key=lambda r: r.end)
            line_start = self.text.rfind("\n", 0, last.start) + 1
            indent = re.match(r"[ \t]*", self.text[line_start:]).group(0)
        block = "".join(indent + r + eol for r in rows)
        close_line = self.text.rfind("\n", 0, self.body_close) + 1
        reps: List[Tuple[int, int, str]] = []
        if (close_line > self.body_open
                and not self.text[close_line:self.body_close].strip()):
            reps.append((close_line, close_line, block))
        else:
            reps.append((self.body_close, self.body_close, eol + block))
        masked = _mask_comments(self.text)
        k = min(close_line, self.body_close) - 1
        while k > self.body_open and masked[k].isspace():
            k -= 1
        if masked[k] == "}":
            reps.append((k + 1, k + 1, ","))
        return reps

    def _format_new_row(self, sp: str, fields: Dict[str, int]) -> str:
        vals = []
        for i, col in enumerate(self.columns):
            vals.append(str(int(fields.get(col, 0))))
        idx = f"{sp} - {self.layout.index_minus}" \
            if self.layout.index_minus else sp
        return f"[{idx}] = {{{', '.join(vals)}}},"


# ═════════════════════════════════════════════════════════════════════════════
# Species numbers (only to tell "no row" from "past the end of the table")
# ═════════════════════════════════════════════════════════════════════════════

def species_numbers(project_root: str) -> Dict[str, int]:
    """{SPECIES_X: number} for defines this module can evaluate."""
    raw = _read_bytes(os.path.join(project_root, "include", "constants",
                                   "species.h"))
    if raw is None:
        return {}
    text = _mask_comments(_decode(raw))
    defs: Dict[str, str] = {}
    for m in re.finditer(r"^\s*#\s*define\s+(\w+)\s+(.+?)\s*$", text, re.M):
        defs[m.group(1)] = m.group(2)
    out: Dict[str, int] = {}

    def ev(name: str, depth: int = 0) -> Optional[int]:
        if name in out:
            return out[name]
        if depth > 20 or name not in defs:
            return None
        expr = defs[name].strip()
        while expr.startswith("(") and expr.endswith(")"):
            expr = expr[1:-1].strip()
        v = parse_int_literal(expr)
        if v is None:
            m = re.fullmatch(r"(\w+)\s*([+-])\s*(\w+)", expr)
            if m:
                a = parse_int_literal(m.group(1))
                a = ev(m.group(1), depth + 1) if a is None else a
                b = parse_int_literal(m.group(3))
                b = ev(m.group(3), depth + 1) if b is None else b
                if a is not None and b is not None:
                    v = a + b if m.group(2) == "+" else a - b
            elif re.fullmatch(r"\w+", expr):
                v = ev(expr, depth + 1)
        if v is not None:
            out[name] = v
        return v

    for name in defs:
        if name.startswith("SPECIES_") or name == "NUM_SPECIES":
            ev(name)
    return {k: v for k, v in out.items() if k.startswith("SPECIES_")}


# ═════════════════════════════════════════════════════════════════════════════
# Staging cache (what the Pokemon editor holds until Save)
# ═════════════════════════════════════════════════════════════════════════════

class SpecialAnimPositions:
    """Load / stage / save. Opening or reading never changes anything."""

    def __init__(self, project_root: str):
        self.root = project_root
        self.table: Optional[PosAttrTable] = None
        self.species_ids: Dict[str, int] = {}
        # {species: {role: value}} - only values that differ from the file.
        self._pending: Dict[str, Dict[str, int]] = {}
        # species whose game-version rows are to be merged into one on save
        self._merges: set = set()
        # Viewing preference of the Item Animation Positions window: how
        # opaque the ordinary item is drawn. RAM only, never saved - it lives
        # as long as this project's loaded data, so a fresh open starts at 50%.
        self.view_item_opacity = 0.5

    def load(self) -> None:
        self.table = PosAttrTable.load(self.root) if self.root else None
        self.species_ids = species_numbers(self.root) if self.root else {}
        self._pending.clear()
        self._merges.clear()
        if self.table is not None and not self.table.ok:
            _log.info("special-anim table not available: %s",
                      self.table.error)

    # -- reading ------------------------------------------------------------
    @property
    def available(self) -> bool:
        return self.table is not None and self.table.ok

    def roles(self) -> List[str]:
        return self.table.roles() if self.available else []

    def saved_value(self, species: str, role: str) -> Optional[int]:
        if not self.available:
            return None
        return self.table.raw_value(species, role)[0]

    def value(self, species: str, role: str) -> Optional[int]:
        """Staged value if any, else what the file holds."""
        pend = self._pending.get(species, {})
        if role in pend:
            return pend[role]
        return self.saved_value(species, role)

    def written_as(self, species: str, role: str) -> str:
        if not self.available:
            return ""
        return self.table.raw_value(species, role)[1]

    def has_row(self, species: str) -> bool:
        return self.available and species in self.table.rows

    def row_problem(self, species: str) -> str:
        if not self.available:
            return self.table.error if self.table else "no project"
        row = self.table.rows.get(species)
        return row.problem if row else ""

    def row_note(self, species: str) -> str:
        """Which build's row is being edited, when that needs saying."""
        if not self.available:
            return ""
        return self.table.notes.get(species, "")

    def past_table_end(self, species: str) -> Optional[bool]:
        """True when a species WITHOUT a row is numbered past the table's
        last row, so the game reads memory after the table. None = unknown."""
        if not self.available or species in self.table.rows:
            return False
        sid = self.species_ids.get(species)
        if sid is None:
            return None
        idx = sid - self.table.layout.index_minus
        last = [self.species_ids.get(s) for s in self.table.rows]
        last = [v - self.table.layout.index_minus for v in last
                if v is not None]
        if not last:
            return None
        return idx > max(last)

    def extra_fields(self, species: str) -> List[str]:
        if not self.available:
            return []
        row = self.table.rows.get(species)
        return [f.text for f in row.extra] if row else []

    def check_edit(self, species: str, role: str) -> str:
        if not self.available:
            return self.table.error if self.table else "no project loaded"
        reason = self.table.check_edit(species, role)
        if not reason and species not in self.table.rows \
                and self.species_ids and species not in self.species_ids:
            reason = (f"{species} is not a species constant defined in "
                      "include/constants/species.h, so no row can be added")
        return reason

    # -- staging ------------------------------------------------------------
    def set(self, species: str, role: str, value: int) -> bool:
        """Stage a value. Returns True when the pending state changed.
        Setting a value back to what the file holds drops the edit."""
        if self.check_edit(species, role):
            return False
        value = int(value)
        saved = self.saved_value(species, role)
        pend = self._pending.setdefault(species, {})
        before = dict(pend)
        if value == saved and species in self.table.rows:
            pend.pop(role, None)
        else:
            pend[role] = value
        if not pend:
            self._pending.pop(species, None)
        return before != self._pending.get(species, {})

    def revert(self, species: str) -> None:
        self._pending.pop(species, None)
        self._merges.discard(species)

    # -- merging game-version rows -----------------------------------------
    def can_merge(self, species: str) -> str:
        """'' when the species' game-version rows can be merged, else why."""
        if not self.available:
            return self.table.error if self.table else "no project loaded"
        return self.table.merge_block(species)[1]

    def stage_merge(self, species: str) -> bool:
        """Stage merging the species' version rows into the one this project
        builds. Returns True when the pending state changed."""
        if species in self._merges or self.can_merge(species):
            return False
        self._merges.add(species)
        return True

    def merge_pending(self, species: str) -> bool:
        return species in self._merges

    def pending(self) -> Dict[str, Dict[str, int]]:
        return {sp: dict(v) for sp, v in self._pending.items()}

    def pending_species(self) -> List[str]:
        return sorted(set(self._pending) | self._merges)

    def has_pending_changes(self) -> bool:
        return bool(self._pending or self._merges)

    # -- saving -------------------------------------------------------------
    def save(self) -> Tuple[int, List[str]]:
        """Write pending edits. Returns (files_written, errors).

        Re-reads the file from disk first, so a change made by anything else
        since the project was opened is kept. Species whose edits are refused
        stay pending (and are reported), so the user can fix the cause and
        save again; the file is written once, or not at all."""
        if not self._pending and not self._merges:
            return 0, []
        fresh = PosAttrTable.load(self.root)
        if not fresh.ok:
            return 0, [f"Item animation positions not saved: {fresh.error} "
                       "Your edits are still unsaved."]
        original = fresh.text
        # 1. merges first: each version block becomes its one row
        merge_refused: Dict[str, str] = {}
        if self._merges:
            plans = []
            for sp in sorted(self._merges):
                plan, why = fresh.merge_block(sp)
                if plan is None:
                    merge_refused[sp] = why
                else:
                    plans.append(plan)
            text = fresh.text
            for a, b, new in sorted(plans, key=lambda t: t[0], reverse=True):
                text = text[:a] + new + text[b:]
            if text != fresh.text:
                fresh = PosAttrTable(fresh.path, text, fresh.layout)
                if not fresh.ok:
                    return 0, [f"Item animation positions not saved: merging "
                               f"left the table unreadable ({fresh.error}). "
                               "Your edits are still unsaved."]
        # 2. value edits on the (merged) text
        known = set(self.species_ids) if self.species_ids else None
        new_text, refused = fresh.apply(self._pending, known)
        errors = [f"Item animation positions for {sp} not saved: {why}. "
                  "That edit is still unsaved." for sp, why in refused.items()]
        errors += [f"Item animation rows for {sp} not merged: {why}. "
                   "The merge is still pending." for sp, why
                   in merge_refused.items()]
        written = 0
        if new_text != original:
            try:
                _atomic_write(fresh.path, _encode(new_text))
                written = 1
            except OSError as e:
                return 0, [f"Item animation positions not saved: could not "
                           f"write {fresh.path} ({e}). Your edits are still "
                           "unsaved."]
        saved = [sp for sp in self._pending if sp not in refused]
        for sp in saved:
            self._pending.pop(sp, None)
        self._merges = {sp for sp in self._merges if sp in merge_refused}
        # Re-read so later reads (and a second save) see the new file.
        pending, merges = self._pending, self._merges
        self.table = PosAttrTable.load(self.root)
        self._pending, self._merges = pending, merges
        _log.info("special-anim positions saved for %s; refused: %s",
                  saved, list(refused))
        return written, errors


def _atomic_write(path: str, data: bytes) -> None:
    tmp = path + ".porysuite-tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


# ═════════════════════════════════════════════════════════════════════════════
# The scene's geometry - the engine's integer maths, reproduced
# ═════════════════════════════════════════════════════════════════════════════

STOCK_SCALES = [0x100, 0x155, 0x1AA, 0x200]

SCREEN_W, SCREEN_H = 240, 160
MON_PIC = 64          # 64x64 OAM, affine double size -> 128x128 box
ITEM_OAM = 32         # 32x32 OAM (24x24 icon in its top-left), double -> 64


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def _u16(v: int) -> int:
    return v & 0xFFFF


@dataclass
class SceneGeometry:
    """Constants of the scene, as read from the project's scene source."""
    mon_x: int = 120          # CreateSprite(&sSpriteTemplate_MonSprite, X, ..)
    y1: int = 72              # monSpriteY1
    y2_add: int = 48          # monSpriteY2 = yOffset + 48
    y2_special: int = 96      # monSpriteY2 when the offset reads 0xFF
    item_x: int = 120         # sprite->x = 120 in InitItemIconSpriteState
    item_x_add: int = 4       # sprite->x += 4
    scales: List[int] = field(default_factory=lambda: list(STOCK_SCALES))
    tmhm_closeness: int = 3   # CreateItemIconSpriteAtMaxCloseness
    source_path: str = ""
    not_found: List[str] = field(default_factory=list)

    @classmethod
    def from_project(cls, project_root: str) -> "SceneGeometry":
        g = cls()
        path = os.path.join(project_root, STOCK_SCENE_REL)
        raw = _read_bytes(path)
        if raw is None or b"PSA_CreateMonSpriteAtCloseness" not in raw:
            path = ""
            for p in _candidate_sources(project_root):
                r = _read_bytes(p)
                if r and b"PSA_CreateMonSpriteAtCloseness" in r \
                        and b"InitItemIconSpriteState" in r:
                    path, raw = p, r
                    break
        if not path or raw is None:
            g.not_found.append("the special-animation scene source")
            return g
        g.source_path = path
        text = _mask_comments(_decode(raw))

        def grab(pattern: str, what: str, attr: str, group: int = 1,
                 nth: int = 0):
            ms = list(re.finditer(pattern, text))
            if len(ms) > nth:
                setattr(g, attr, int(ms[nth].group(group), 0))
            else:
                g.not_found.append(what)

        grab(r"CreateSprite\s*\(\s*&sSpriteTemplate_MonSprite\s*,\s*"
             r"(\d+)", "the monster's X position", "mon_x")
        grab(r"monSpriteY1\s*=\s*(\d+)\s*;", "monSpriteY1", "y1")
        grab(r"monSpriteY2\s*=\s*yOffset\s*\+\s*(\d+)\s*;",
             "monSpriteY2 = yOffset + N", "y2_add")
        grab(r"monSpriteY2\s*=\s*(\d+)\s*;", "monSpriteY2 fallback",
             "y2_special")
        span = _function_body(_decode(raw), "InitItemIconSpriteState")
        if span:
            body = text[span[0]:span[1]]
            m = re.search(r"sprite->x\s*=\s*(\d+)\s*;", body)
            if m:
                g.item_x = int(m.group(1))
            else:
                g.not_found.append("the item's base X")
            m = re.search(r"sprite->x\s*\+=\s*(\d+)\s*;", body)
            if m:
                g.item_x_add = int(m.group(1))
            else:
                g.not_found.append("the item's X adjustment")
        else:
            g.not_found.append("InitItemIconSpriteState")
        m = re.search(r"sAffineScales\s*\[\s*\]\s*=\s*\{([^}]*)\}", text)
        vals = [parse_int_literal(v) for v in m.group(1).split(",")
                if v.strip()] if m else []
        if len(vals) >= 4 and all(v for v in vals):
            g.scales = [int(v) for v in vals]
        else:
            g.not_found.append("sAffineScales")
        if g.not_found:
            _log.info("scene geometry: stock values used for %s", g.not_found)
        return g

    # -- the engine's functions --------------------------------------------
    @property
    def zoom_levels(self) -> int:
        return len(self.scales)

    def scale(self, closeness: int) -> int:
        closeness = max(0, min(int(closeness), len(self.scales) - 1))
        return self.scales[closeness]

    @staticmethod
    def matrix_pa(scale: int) -> int:
        """sprite.c ConvertScaleParam: 0x10000 / scale (C division)."""
        return int(0x10000 / scale) if scale else 0

    def mon_y_pair(self, y_offset: int) -> Tuple[int, int]:
        """(monSpriteY1, monSpriteY2) from the resolved Y offset (u8)."""
        y_offset &= 0xFF
        if y_offset != 0xFF:
            return self.y1, _u16(y_offset + self.y2_add)
        return self.y1, self.y2_special

    @staticmethod
    def y_pos_by_scale(y1: int, y2: int, pos: int) -> int:
        """GetYPosByScale, integer for integer (u16 return, s16 sprite->y)."""
        d = (y2 - y1) * 256          # ((Y2 - Y1) << 16) >> 8
        q = int(d / 256)             # C division truncates toward zero
        v = (q * (pos - 256))
        v = ((v << 8) & 0xFFFFFFFF)  # << 8 in a 32-bit int
        if v & 0x80000000:
            v -= 0x100000000
        v >>= 16                     # arithmetic shift
        return _s16(_u16(v + y1))

    @staticmethod
    def offset_by_scale(pos: int, scale: int) -> int:
        """GetSpriteOffsetByScale: (s16 pos * scale) >> 8."""
        return _s16((_s16(pos) * scale) >> 8)

    def mon_center(self, closeness: int, y_offset: int) -> Tuple[int, int]:
        y1, y2 = self.mon_y_pair(y_offset)
        return self.mon_x, self.y_pos_by_scale(y1, y2, self.scale(closeness))

    def item_center(self, closeness: int, y_offset: int,
                    x: int, y: int) -> Tuple[int, int]:
        """Centre of the item sprite (x + x2, y + y2), from the RESOLVED
        values (Menu2_GetMonPosAttribute already applied)."""
        s = self.scale(closeness)
        y1, y2 = self.mon_y_pair(y_offset)
        sx = self.item_x + self.item_x_add
        sy = self.y_pos_by_scale(y1, y2, s)
        return (_s16(sx + self.offset_by_scale(_s16(x) - 32, s)),
                _s16(sy + self.offset_by_scale(_s16(y) - 32, s)))

    @staticmethod
    def oam_corner(cx: int, cy: int, oam_size: int) -> Tuple[int, int]:
        """Top-left of the double-size box exactly as the OAM stores it
        (9-bit X, 8-bit Y). The hardware wraps: a box at X also shows at
        X - 512 and a box at Y also shows at Y - 256, so a renderer draws
        it at both (see :meth:`screen_copies`)."""
        half = oam_size          # double size: box = 2 * oam, corner = -oam
        return (cx - half) & 0x1FF, (cy - half) & 0xFF

    @staticmethod
    def screen_copies(ox: int, oy: int) -> List[Tuple[int, int]]:
        return [(x, y) for x in (ox, ox - 512) for y in (oy, oy - 256)]

    def value_from_drag(self, start_value: int, delta_px: float,
                        closeness: int) -> int:
        """Table value after dragging the item *delta_px* screen pixels.
        Clamped to 0..254 (255 means "use the default")."""
        s = self.scale(closeness)
        v = int(round(start_value + delta_px * 256.0 / s))
        return max(0, min(254, v))
