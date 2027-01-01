"""TM/HM and move tutor data of ANY pokefirered project: one reader, one writer.

Which machines and tutor moves exist, what each one teaches and which species
can learn it are stored differently from project to project. Nothing here
assumes a number of machines or tutor moves; all of it is read from the open
project:

  machines, as a list   ``#define FOREACH_TM(F) F(FOCUS_PUNCH) ...`` in a header
                        (and FOREACH_HM), the machine number being the position
  machines, vanilla     ``sTMHMMoves[]`` beside the ``ITEM_TM01`` ... constants
                        (``ITEM_TM06_TOXIC`` alone when there is no such table)
  tutor moves           ``FOREACH_TUTOR_MOVE(F)`` or vanilla's ``sTutorMoves[]``
  who can learn them    one row per species, either packed by macros
                        (``TMHM_LEARNSET(TMHM(TM06_TOXIC) | ...)``,
                        ``TUTOR(MOVE_MIMIC) | ...``) or one field per move
                        (``{ .learnset = { .TOXIC = TRUE, ... } }``)

Rows are changed one species at a time; the rest of the file keeps its bytes.
A row written some other way is left alone and reported, never guessed at.
No UI, no project-specific names.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

__all__ = ["Machine", "TeachingData", "LearnsetTable", "load_teaching",
           "machine_sort_key", "blank_comments", "read_source",
           "write_source", "rename_move_names", "species_entries", "merge_from_sources"]

MACROS = "macros"      # TMHM(...) | TMHM(...),  TUTOR(...) | TUTOR(...)
FIELDS = "fields"      # { .learnset = { .TOXIC = TRUE } }

_FOLDERS = (("src", "data", "pokemon"), ("src", "data"),
            ("data", "pokemon"), ("data",))
_ON = re.compile(r"(?:TRUE|1)\Z")
_MACHINE = re.compile(r"(TM|HM)(\d+)\Z")


def machine_sort_key(code) -> tuple:
    """TMs by number, then HMs by number, then anything else."""
    m = _MACHINE.match(str(code or "").upper())
    return ((0 if m.group(1) == "TM" else 1, int(m.group(2)), "")
            if m else (2, 0, str(code or "")))


def read_source(path: str) -> str:
    """A source file exactly as stored ('' when it is not there). Bytes that
    are not UTF-8 and CRLF line ends survive a write with the same settings."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape",
                  newline="") as f:
            return f.read()
    except OSError:
        return ""


def write_source(path: str, text: str) -> bool:
    """Write what ``read_source`` read; False when nothing differs. The file
    is replaced in one step, so a failed write leaves the old one whole."""
    data = text.encode("utf-8", "surrogateescape")
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    except OSError:
        pass
    temp = path + ".tmp"
    try:
        with open(temp, "wb") as f:
            f.write(data)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return True


def blank_comments(text: str) -> str:
    """*text* with comments replaced by spaces: same length, same lines."""
    return re.sub(r"//[^\n]*|/\*.*?\*/",
                  lambda m: re.sub(r"[^\r\n]", " ", m.group(0)), text,
                  flags=re.S)


def _closing(code: str, at: int) -> int:
    """Position of the bracket closing the one at *at* (-1: none)."""
    pairs, depth = {"(": ")", "{": "}", "[": "]"}, 0
    opened, closed = code[at], pairs[code[at]]
    for i in range(at, len(code)):
        if code[i] == opened:
            depth += 1
        elif code[i] == closed:
            depth -= 1
            if not depth:
                return i
    return -1


def _foreach(headers: Mapping[str, str], name: str
             ) -> Optional[Tuple[str, List[str], int, int]]:
    """(path, names, start, end) of ``#define NAME(F) F(A) F(B) ...``."""
    for path, text in headers.items():
        if name not in text:
            continue
        code = blank_comments(text)
        m = re.search(rf"^[ \t]*#[ \t]*define[ \t]+{name}\((\w+)\)"
                      rf"((?:[^\n]*\\\r?\n)*[^\n]*)", code, re.M)
        if m:
            body = m.group(2)
            names = re.findall(rf"\b{m.group(1)}\(\s*(\w+)\s*\)", body)
            left = re.sub(rf"\b{m.group(1)}\(\s*\w+\s*\)|[\\\s]", "", body)
            # A list built from other lists is not one this can change.
            if names and not left:
                return path, names, m.start(2), m.end(2)
    return None


@dataclass(frozen=True)
class Machine:
    """One TM or HM."""
    code: str               # "TM06"
    move: str               # the move it really teaches
    label: str = ""         # "TM06_TOXIC", the name the TMHM() macro takes
    item: str = ""          # "ITEM_TM06", the constant holding the number
    item_id: Optional[int] = None


@dataclass
class _Row:
    species: str
    start: int              # of the value, after "= "
    end: int                # of the value, before the comma
    keys: List[str]         # what the row holds, in the order written
    locked: str = ""        # why it cannot be rewritten


@dataclass
class LearnsetTable:
    """The rows of one "who can learn it" table."""
    path: str = ""
    name: str = ""
    style: str = ""
    rows: Dict[str, _Row] = field(default_factory=dict)
    #: One entry per writable name, in table order (the key as written).
    order: List[str] = field(default_factory=list)
    #: The bits a packed row has, when that could be read (None: no limit).
    capacity: Optional[int] = None
    close: int = -1         # of the table's closing brace
    growable: bool = False  # a species without a row can be given one
    _text: str = ""

    def __bool__(self) -> bool:
        return bool(self.style)

    def writable_species(self) -> Optional[Set[str]]:
        """The species whose row can be written; None when that is every
        species there is."""
        locked = any(r.locked for r in self.rows.values())
        if self.growable and not locked:
            return None
        return {sp for sp, r in self.rows.items() if not r.locked}

    def value_text(self, species: str) -> str:
        """The row's value as written, or what an empty row looks like."""
        row = self.rows.get(species)
        return (self._text[row.start:row.end] if row
                else self._value(species, (), "\n"))

    # ── writing ─────────────────────────────────────────────────────────
    def _value(self, species: str, keys: Sequence[str], eol: str) -> str:
        if self.style == FIELDS:
            if not keys:
                return "{}"
            return ("{ .learnset = {" + eol
                    + "".join(f"        .{k} = TRUE,{eol}" for k in keys)
                    + "    } }")
        macro = "TMHM" if "TMHM" in self.name else "TUTOR"
        terms = [f"{macro}({k})" for k in keys]
        if macro == "TMHM":
            return ("TMHM_LEARNSET("
                    + f"{eol}                                        | ".join(
                        terms or ["0"]) + ")")
        # Aligned under the first term, as the table is written.
        pad = " " * (len(species) + 7)
        return f"{eol}{pad}| ".join(terms) or "0"

    def rewrite(self, changes: Mapping[str, Iterable[str]]
                ) -> Tuple[str, List[str], List[str]]:
        """(new text, species written, species refused) for
        {species: keys as written in the table}. Only those rows change."""
        text, done, refused = self._text, [], []
        eol = "\r\n" if "\r\n" in text else "\n"
        rank = {k: i for i, k in enumerate(self.order)}
        edits: List[Tuple[int, int, str]] = []
        added = ""
        for sp, want in changes.items():
            keys = sorted(dict.fromkeys(want),
                          key=lambda k: (rank.get(k, len(rank)), k))
            row = self.rows.get(sp)
            if row is None:
                if not keys:
                    continue
                if not self.growable:
                    refused.append(sp)
                    continue
                added += f"    [{sp}] = {self._value(sp, keys, eol)},{eol}"
            elif set(row.keys) == set(keys):
                continue
            elif row.locked:
                refused.append(sp)
                continue
            else:
                edits.append((row.start, row.end, self._value(sp, keys, eol)))
            done.append(sp)
        if added:
            at = text.rfind("\n", 0, self.close) + 1
            code = blank_comments(text[:at]).rstrip()
            edits.append((at, at, added))
            if code[-1] not in ",{":
                edits.append((len(code), len(code), ","))
        for start, end, new in sorted(edits, reverse=True):
            text = text[:start] + new + text[end:]
        return text, done, refused


def _table_block(code: str, name_pat: str):
    m = re.search(rf"\b({name_pat})\s*((?:\[[^\]]*\]\s*)+)=\s*\{{", code)
    if not m:
        return None
    end = _closing(code, m.end() - 1)
    return (m, end) if end > 0 else None


def _split_keys(name: str, value: str) -> Tuple[List[str], str, str]:
    """(keys, style, why it cannot be rewritten) of one row's value."""
    v = value.strip()
    if v.startswith("{"):
        keys, left = [], re.sub(r"[{}\s]|\.learnset\s*=|\b0\b", " ", v)
        for part in left.split(","):
            if not part.strip():
                continue
            m = re.fullmatch(r"\.(\w+)\s*=\s*(\w+)", part.strip())
            if m is None:
                return keys, FIELDS, "it holds more than move names"
            if _ON.match(m.group(2)):
                keys.append(m.group(1))
            elif m.group(2) not in ("FALSE", "0"):
                return keys, FIELDS, "it holds more than move names"
        return keys, FIELDS, ""
    machine = "TMHM" in name
    if machine:
        m = re.fullmatch(r"TMHM_LEARNSET\s*\((.*)\)", v, re.S)
        if not m:
            return [], MACROS, "it is not a TMHM_LEARNSET(...)"
        v = m.group(1)
    term = re.compile(r"TMHM\s*\(\s*(\w+)\s*\)" if machine
                      else r"TUTOR\s*\(\s*(\w+)\s*\)")
    keys, why = [], ""
    for part in v.replace("\\", " ").split("|"):
        part = part.strip()
        while part.startswith("(") and not machine:       # (TUTOR(A) | ...)
            part = part[1:].strip()
        m = term.match(part)
        rest = part[m.end():].strip() if m else part
        if m:
            keys.append(m.group(1))
        if rest.strip(")").strip() and rest not in ("0", "0)"):
            why = "it holds terms other than the ones the editor writes"
    return keys, MACROS, why


def _read_table(path: str, name_pat: str) -> LearnsetTable:
    text = read_source(path)
    code = blank_comments(text)
    found = _table_block(code, name_pat)
    if not found:
        return LearnsetTable(path=path)
    head, end = found
    out = LearnsetTable(path=path, name=head.group(1), close=end, _text=text)
    dims = re.findall(r"\[([^\]]*)\]", head.group(2))
    body_at = head.end()
    conditional = re.search(r"^[ \t]*#", code[body_at:end], re.M) is not None
    depth_if, i = [], body_at
    for m in re.finditer(r"^[ \t]*#[ \t]*(if\w*|endif)", code[body_at:end],
                         re.M):
        if m.group(1) == "endif":
            if depth_if and depth_if[-1][1] is None:
                depth_if[-1] = (depth_if[-1][0], body_at + m.end())
        else:
            depth_if.append((body_at + m.start(), None))
    styles: Set[str] = set()
    for m in re.finditer(r"\[\s*(SPECIES_\w+)\s*\]\s*=\s*",
                         code[body_at:end]):
        start = body_at + m.end()
        if start < i:
            continue
        at = start
        while at < end and code[at] != ",":
            if code[at] in "({[":
                close = _closing(code, at)
                if close < 0:
                    break
                at = close
            at += 1
        i = at
        stop = start + len(code[start:at].rstrip())
        keys, style, why = _split_keys(out.name, code[start:stop])
        # A bare 0 or {} fits either style, and a row this cannot read says
        # nothing; the other rows decide.
        if not why and (keys or style == FIELDS or "TMHM" in out.name):
            styles.add(style)
        sp = m.group(1)
        if code[start:stop] != text[start:stop]:
            why = "it has comments inside"
        if any(a <= start and (b is None or start <= b) for a, b in depth_if):
            why = "it is inside an #if"
        if re.search(r"^[ \t]*#", code[start:stop], re.M):
            why = "it has an #if inside"
        if sp in out.rows:
            why = "it is listed more than once"
        out.rows[sp] = _Row(sp, start, stop, keys, why)
    if len(styles) > 1:
        return LearnsetTable(path=path)
    out.style = styles.pop() if styles else MACROS
    if out.style == MACROS and "TMHM" in out.name:
        out.capacity = (32 * int(dims[1]) if len(dims) > 1 and
                        dims[1].strip().isdigit() else None)
    elif out.style == MACROS:
        width = re.search(r"\bu(8|16|32|64)\s+" + out.name, code)
        out.capacity = int(width.group(1)) if width else None
    # "[]" grows with its rows; a table that names its size has one already.
    out.growable = bool(out.rows) and not conditional and (
        not dims[0].strip() or "SPECIES" in dims[0])
    return out


@dataclass
class TeachingData:
    """What one project's machines and tutors are."""
    root: str
    machines: List[Machine] = field(default_factory=list)
    tutor_moves: List[str] = field(default_factory=list)
    machine_table: LearnsetTable = field(default_factory=LearnsetTable)
    tutor_table: LearnsetTable = field(default_factory=LearnsetTable)
    #: Where the machine moves are stored: (path, start, end) of the
    #: ``FOREACH_TM`` body, or of the ``sTMHMMoves[]`` body.
    machine_list: Optional[Tuple[str, int, int]] = None
    machine_list_style: str = ""        # "foreach", "array" or ""
    tutor_readable: bool = False
    #: The number of machines the bag has room for (BAG_TMHM_COUNT).
    bag_capacity: Optional[int] = None

    @property
    def move_of(self) -> Dict[str, str]:
        return {m.code: m.move for m in self.machines}

    def machine(self, code: str) -> Optional[Machine]:
        code = str(code or "").upper()
        return next((m for m in self.machines if m.code == code), None)

    def machine_for_move(self, move: str) -> Optional[Machine]:
        return next((m for m in self.machines if m.move == move), None)

    # ── reading ─────────────────────────────────────────────────────────
    def _machine_key(self, m: Machine) -> str:
        return (m.move[5:] if self.machine_table.style == FIELDS else m.label)

    def _machines_by_key(self) -> Dict[str, Machine]:
        out: Dict[str, Machine] = {}
        fields_ = self.machine_table.style == FIELDS
        for m in self.machines:
            # A field may also be named after the item (".CUT" of HM01_CUT).
            if fields_ and "_" in m.label:
                out.setdefault(m.label.split("_", 1)[1], m)
        for m in self.machines:
            out[self._machine_key(m)] = m
            if not fields_:
                out.setdefault(m.code, m)
        return out

    def machine_entries(self, species: str) -> List[dict]:
        """The species' TM/HM learnset entries, in machine order."""
        row = self.machine_table.rows.get(species)
        by_key, out = self._machines_by_key() if row else {}, []
        for key in row.keys if row else ():
            m = by_key.get(key)
            if m is None:
                # A machine the lists do not explain: as its name says.
                hit = re.match(r"([TH]M\d+)_(\w+)\Z", key)
                if not hit:
                    continue
                m = Machine(hit.group(1), "MOVE_" + hit.group(2))
            out.append({"move": m.move, "method": m.code[:2], "value": m.code})
        out.sort(key=lambda e: machine_sort_key(e["value"]))
        return out

    def tutor_entries(self, species: str) -> List[dict]:
        row = self.tutor_table.rows.get(species)
        moves = [k if k.startswith("MOVE_") else "MOVE_" + k
                 for k in (row.keys if row else ())]
        return [{"move": mv, "method": "TUTOR", "value": ""} for mv in moves]

    def _has_bit(self, m: Machine) -> bool:
        """Whether a packed row has room for this machine."""
        cap, first = self.machine_table.capacity, self.machine("TM01")
        if cap is None or m.item_id is None or not first \
                or first.item_id is None:
            return True
        return 0 <= m.item_id - first.item_id < cap

    # ── writing ─────────────────────────────────────────────────────────
    def rewrite_machines(self, changes: Mapping[str, Sequence[dict]]
                         ) -> Tuple[str, List[str], List[str]]:
        """``LearnsetTable.rewrite`` for {species: its learnset entries}.
        A machine this project does not have makes the species refused."""
        keys: Dict[str, List[str]] = {}
        bad: List[str] = []
        known = {k: m for k, m in self._machines_by_key().items()}
        for sp, entries in changes.items():
            row = self.machine_table.rows.get(sp)
            spelled = {known[k].code: k for k in (row.keys if row else ())
                       if k in known}
            mine: List[str] = []
            for e in entries:
                if str(e.get("method") or "").upper() not in ("TM", "HM"):
                    continue
                code = str(e.get("value") or "").strip().upper()
                m = self.machine(code)
                named = f"{code}_{str(e.get('move') or '')[5:]}"
                if code in spelled:
                    mine.append(spelled[code])
                elif m is not None and self._has_bit(m):
                    mine.append(self._machine_key(m))
                elif row is not None and named in row.keys:
                    mine.append(named)
                else:
                    bad.append(sp)
                    break
            else:
                keys[sp] = mine
        table = self.machine_table
        table.order = [self._machine_key(m) for m in self.machines]
        text, done, refused = table.rewrite(keys)
        return text, done, bad + refused

    def rewrite_tutors(self, changes: Mapping[str, Sequence[dict]]
                       ) -> Tuple[str, List[str], List[str]]:
        """The same for tutor moves. A move in the species' row already stays
        even when the tutor list lacks it; only a NEW unlisted move is left
        out (the game has no way to build it)."""
        table, keys, bad = self.tutor_table, {}, []
        cut = 5 if table.style == FIELDS else 0
        listed = set(self.tutor_moves)
        for sp, entries in changes.items():
            row = table.rows.get(sp)
            have = set(row.keys) if row else set()
            keys[sp] = [mv[cut:] for mv in
                        (str(e.get("move") or "") for e in entries
                         if str(e.get("method") or "").upper() == "TUTOR")
                        if mv.startswith("MOVE_")
                        and (not listed or mv in listed or mv[cut:] in have)]
        table.order = [m[cut:] for m in self.tutor_moves]
        if table.capacity is not None:
            # A packed row has one bit per tutor move and no more.
            over = set(table.order[table.capacity:])
            for sp in [s for s, k in keys.items() if over & set(k)]:
                del keys[sp]
                bad.append(sp)
        text, done, refused = table.rewrite(keys)
        return text, done, bad + refused


def _item_machines(items_h: str) -> List[Tuple[str, str, str, Optional[int]]]:
    """(code, label, item constant, number) from ``ITEM_TMnn[_NAME]``."""
    code = blank_comments(items_h)
    defs = re.findall(r"^[ \t]*#[ \t]*define[ \t]+(ITEM_\w+)[ \t]+(\w+)",
                      code, re.M)
    values = dict(defs)

    def number(name, hops=8):
        while hops and name in values:
            name, hops = values[name], hops - 1
        return int(name, 0) if re.fullmatch(r"\d+|0x[0-9A-Fa-f]+", name) \
            else None

    plain: Dict[str, str] = {}
    label: Dict[str, str] = {}
    for name, _v in defs:
        m = re.fullmatch(r"ITEM_([TH]M\d+)(_\w+)?", name)
        if m and m.group(2):
            label.setdefault(m.group(1), name[5:])
        elif m:
            plain.setdefault(m.group(1), name)
    out = []
    for c in sorted(set(plain) | set(label), key=machine_sort_key):
        const = plain.get(c) or "ITEM_" + label[c]
        # ITEM_TM51 may itself stand for another item constant.
        n = number(const)
        holder = const
        while values.get(holder) in values:
            holder = values[holder]
        out.append((c, label.get(c, c), holder, n))
    return out


def _array_moves(root: str) -> Optional[Tuple[str, List[str], int, int]]:
    """The ``sTMHMMoves[]`` table: (path, moves, start, end of its body)."""
    folders = (os.path.join(root, "src", "data"), os.path.join(root, "src"))
    for folder in folders:
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        # party_menu first: that is where FireRed keeps it.
        names.sort(key=lambda n: not n.startswith("party_menu"))
        for n in names:
            if not n.endswith((".h", ".c")):
                continue
            path = os.path.join(folder, n)
            text = read_source(path)
            if "TMHMMoves" not in text:
                continue
            code = blank_comments(text)
            hit = _table_block(code, r"[sg]TMHMMoves")
            if not hit:
                continue
            m, end = hit
            body = code[m.end():end]
            parts = [p.strip() for p in body.split(",") if p.strip()]
            if parts and all(re.fullmatch(r"MOVE_\w+", p) for p in parts):
                return path, parts, m.end(), end
    return None


def _find(root: str, name: str) -> str:
    for parts in _FOLDERS:
        path = os.path.join(root, *parts, name)
        if os.path.isfile(path):
            return path
    return ""


def load_teaching(root: str) -> TeachingData:
    """Read *root*'s machines, tutor moves and compatibility tables. Anything
    that is not there simply stays empty."""
    from core.item_enums import find_include_headers
    out = TeachingData(root=root)
    headers = {}
    for path in find_include_headers(root):
        text = read_source(path)
        if "FOREACH_TM(" in text or "FOREACH_TUTOR_MOVE(" in text \
                or "BAG_TMHM_COUNT" in text:
            headers[path] = text
    items = _item_machines(read_source(
        os.path.join(root, "include", "constants", "items.h")))
    by_code = {c: (label, const, n) for c, label, const, n in items}

    listed = _foreach(headers, "FOREACH_TM")
    if listed:
        path, names, start, end = listed
        out.machine_list = (path, start, end)
        out.machine_list_style = "foreach"
        groups = [("TM", names)]
        hms = _foreach(headers, "FOREACH_HM")
        if hms:
            groups.append(("HM", hms[1]))
        for kind, moves in groups:
            for i, name in enumerate(moves, 1):
                c = f"{kind}{i:02d}"
                label, const, n = by_code.get(c, (c, "", None))
                out.machines.append(
                    Machine(c, "MOVE_" + name, label, const, n))
    else:
        array = _array_moves(root)
        moves: Dict[str, str] = {}
        first = next((n for c, _l, _i, n in items if c == "TM01"), None)
        if array and first is not None:
            out.machine_list = (array[0], array[2], array[3])
            out.machine_list_style = "array"
            for c, _l, _i, n in items:
                if n is not None and 0 <= n - first < len(array[1]):
                    moves[c] = array[1][n - first]
        for c, label, const, n in items:
            mv = moves.get(c) or ("MOVE_" + label.split("_", 1)[1]
                                  if "_" in label else "")
            if mv:
                out.machines.append(Machine(c, mv, label, const, n))

    for text in headers.values():
        m = re.search(r"^[ \t]*#[ \t]*define[ \t]+BAG_TMHM_COUNT[ \t]+(\d+)",
                      text, re.M)
        if m:
            out.bag_capacity = int(m.group(1))

    path = _find(root, "tmhm_learnsets.h")
    if path:
        out.machine_table = _read_table(path, r"[sg]TMHMLearnsets")
        _drop_second_names(out)
    path = _find(root, "tutor_learnsets.h")
    tutor_text = read_source(path) if path else ""
    if path:
        out.tutor_table = _read_table(path, r"[sg]TutorLearnsets")
    listed = _foreach(headers, "FOREACH_TUTOR_MOVE")
    if listed:
        out.tutor_moves = ["MOVE_" + n for n in dict.fromkeys(listed[1])]
        out.tutor_readable = True
    else:
        code = blank_comments(tutor_text)
        hit = _table_block(code, r"[sg]TutorMoves")
        if hit:
            out.tutor_readable = True
            out.tutor_moves = list(dict.fromkeys(re.findall(
                r"=\s*(MOVE_\w+)", code[hit[0].end():hit[1]])))
    return out


def _drop_second_names(data: TeachingData) -> None:
    """One machine can have two names (``ITEM_TM51`` standing for
    ``ITEM_HM01``): keep the one the compatibility table writes."""
    used = {k.split("_")[0] for row in data.machine_table.rows.values()
            for k in row.keys} if data.machine_table.style == MACROS else set()
    by_id: Dict[int, List[Machine]] = {}
    for m in data.machines:
        if m.item_id is not None:
            by_id.setdefault(m.item_id, []).append(m)
    drop = set()
    for same in by_id.values():
        if len(same) > 1:
            keep = (next((m for m in same if m.code in used), None)
                    or next((m for m in same if "_" in m.label), same[0]))
            drop |= {m.code for m in same if m is not keep}
    data.machines = [m for m in data.machines if m.code not in drop]


# ── the app's learnset entries ───────────────────────────────────────────

def species_entries(teaching: TeachingData, species: str) -> List[dict]:
    """A species' machine and tutor entries as the game has them."""
    return (teaching.machine_entries(species)
            + teaching.tutor_entries(species))


def merge_from_sources(species_moves: Dict[str, list],
                       teaching: TeachingData) -> bool:
    """Make the machine and tutor entries of *species_moves* (the moves.json
    cache) say what the game's tables say; True when something changed.

    The cache is only a copy: after a git pull, a hand edit or a machine
    given another move it can be out of date, and showing it would put back
    compatibility the project no longer has. Extra keys on an entry that is
    still true are kept, and so is a tutor move the tutor list does not have
    (the tables cannot hold it, so their silence says nothing about it).
    """
    def method(e):
        return str(e.get("method") or "").upper() if isinstance(e, dict) else ""

    changed = False
    tutors = set(teaching.tutor_moves)
    kinds = []
    if teaching.machine_table and teaching.machines:
        kinds.append((("TM", "HM"), teaching.machine_table,
                      teaching.machine_entries))
    if teaching.tutor_table and tutors:
        kinds.append((("TUTOR",), teaching.tutor_table,
                      teaching.tutor_entries))
    for methods, table, read in kinds:
        for sp in list(dict.fromkeys([*species_moves, *table.rows])):
            old = species_moves.get(sp)
            if old is not None and not isinstance(old, list):
                continue
            old = old or []
            row = table.rows.get(sp)
            if row is not None and row.locked and not row.keys:
                continue            # nothing of it could be read
            now = {(e["move"], e["value"]): e for e in read(sp)}
            stored = [e for e in old if method(e) in methods]
            kept = [e for e in stored
                    if (e.get("move"), str(e.get("value") or "")) in now
                    or (methods == ("TUTOR",) and e.get("move") not in tutors)]
            have = {(e.get("move"), str(e.get("value") or "")) for e in kept}
            fresh = [e for k, e in now.items() if k not in have]
            if len(kept) == len(stored) and not fresh:
                continue
            first = next((i for i, e in enumerate(old)
                          if method(e) in methods), None)
            others = [e for e in old if method(e) not in methods]
            if first is None:       # after the kinds listed before it
                first = sum(method(e) in (("LEVEL",) if "TM" in methods
                                          else ("LEVEL", "TM", "HM"))
                            for e in others)
            else:
                first = sum(method(e) not in methods for e in old[:first])
            mine = kept + fresh
            if "TM" in methods:
                mine.sort(key=lambda e: machine_sort_key(e.get("value")))
            species_moves[sp] = others[:first] + mine + others[first:]
            changed = True
    return changed


def rename_move_names(root: str, old: str, new: str) -> List[str]:
    """After MOVE_*old* became MOVE_*new*: follow it in the places that name
    a move without its ``MOVE_`` (the ``FOREACH_*`` lists and the
    ``.TOXIC = TRUE`` rows). Returns the files it changed."""
    from core.item_enums import find_include_headers
    a, b = old[5:], new[5:]
    if not a or not b or a == b:
        return []
    changed = []
    headers = {p: read_source(p) for p in find_include_headers(root)}
    texts: Dict[str, str] = {}
    for name in ("FOREACH_TM", "FOREACH_HM", "FOREACH_TUTOR_MOVE"):
        hit = _foreach({**{p: t for p, t in headers.items()
                           if "FOREACH_" in t}, **texts}, name)
        if hit and a in hit[1] and b not in hit[1]:
            path, _names, start, end = hit
            text = texts.get(path, headers[path])
            texts[path] = (text[:start]
                           + re.sub(rf"(\(\s*){a}(\s*\))", rf"\g<1>{b}\g<2>",
                                    text[start:end]) + text[end:])
    for name, pat in (("tmhm_learnsets.h", r"[sg]TMHMLearnsets"),
                      ("tutor_learnsets.h", r"[sg]TutorLearnsets")):
        path = _find(root, name)
        table = _read_table(path, pat) if path else LearnsetTable()
        if table.style == FIELDS:
            text = re.sub(rf"(?<![\w.])\.{a}(\s*=)", rf".{b}\g<1>",
                          table._text)
            if text != table._text:
                texts[path] = text
    for path, text in texts.items():
        if write_source(path, text):
            changed.append(path)
    return changed
