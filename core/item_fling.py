"""The power an item has when it is thrown with Fling.

Stock FireRed has no such thing. A project that adds the move usually keeps
one number per item in a C table::

    static const u8 sFlingPowers[ITEMS_COUNT] =
    {
        [ITEM_POTION] = 30,
    };

This module finds that table in whatever project is open (any array under
``src`` whose name contains "fling" and whose entries are ``[ITEM_X] = value``)
and changes single entries in place. No table means the project does not have
the feature, and nothing is offered or written.
"""

from __future__ import annotations

import os
import re

_ARRAY = re.compile(
    r"\bconst\s+(\w+)\s+(\w*fling\w*)\s*\[[^\]\n]*\]\s*=\s*\{", re.IGNORECASE)
_ENTRY = re.compile(r"\[\s*(ITEM_\w+)\s*\]\s*=\s*([^,}\n]*[^,}\s])")
_MAX = {"u8": 255, "s8": 127, "uint8_t": 255, "u16": 65535, "s16": 32767,
        "uint16_t": 65535}
_CODE = re.compile(
    r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)

# file -> ((mtime, size), mentions fling). Only spares re-reading files that
# did not change; the answer always comes from the file as it is now.
_seen: dict[str, tuple[tuple[int, int], bool]] = {}


def _read(path: str) -> str:
    # latin-1 maps every byte to one character and back, so a project's own
    # encoding and line endings survive the edit untouched.
    with open(path, "rb") as f:
        return f.read().decode("latin-1")


def _blank(text: str) -> str:
    """Comments and strings replaced by spaces, every offset kept."""
    return _CODE.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)


def _mentions_fling(entry: os.DirEntry) -> bool:
    st = entry.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    old = _seen.get(entry.path)
    if old is None or old[0] != stamp:
        with open(entry.path, "rb") as f:
            old = (stamp, b"fling" in f.read().lower())
        _seen[entry.path] = old
    return old[1]


class FlingTable:
    """One project's table. ``powers`` holds plain numbers; an item whose
    entry is something else (a macro, two entries under ``#if``) is listed in
    ``locked`` with its text and is never rewritten."""

    def __init__(self, path: str, name: str, maximum: int):
        self.path, self.name, self.maximum = path, name, maximum
        self.powers: dict[str, int] = {}
        self.locked: dict[str, str] = {}

    def _locate(self, text: str):
        """(start, end) of the table's body, and its entries."""
        code = _blank(text)
        for m in _ARRAY.finditer(code):
            if m[2] == self.name:
                end = code.find("}", m.end())
                if end >= 0:
                    return m.end(), end, list(
                        _ENTRY.finditer(code, m.end(), end))
        return None

    def reload(self) -> bool:
        found = self._locate(_read(self.path))
        self.powers, self.locked = {}, {}
        if not found or not found[2]:
            return False
        for e in found[2]:
            item, value = e[1], e[2]
            try:
                number = int(value, 0)
            except ValueError:
                number = None
            if item in self.powers or item in self.locked or number is None:
                self.powers.pop(item, None)
                self.locked[item] = value
            else:
                self.powers[item] = number
        return True

    def save(self, changes: dict[str, int]) -> None:
        """Write *changes* (item -> power). Only those entries change; a new
        one goes after the last. Raises, writing nothing, if any cannot be
        applied."""
        if not changes:
            return
        text = _read(self.path)
        found = self._locate(text)
        if not found or not found[2]:
            raise ValueError(f"{self.name} is no longer in "
                             f"{os.path.basename(self.path)}")
        entries = found[2]
        edits: list[tuple[int, int, str]] = []
        new: list[str] = []
        for item, power in changes.items():
            if not 0 <= power <= self.maximum:
                raise ValueError(f"{item}: {power} does not fit "
                                 f"(0 to {self.maximum})")
            mine = [e for e in entries if e[1] == item]
            if len(mine) > 1:
                raise ValueError(f"{item} has several entries in {self.name}")
            if mine:
                try:
                    int(mine[0][2], 0)
                except ValueError:
                    raise ValueError(f"{item} is written as "
                                     f"\"{mine[0][2]}\" in {self.name}") from None
                edits.append((mine[0].start(2), mine[0].end(2), str(power)))
            elif power:
                new.append(f"[{item}] = {power},")
        if new:
            code = _blank(text)
            last = entries[-1]
            line = text.rfind("\n", 0, last.start()) + 1
            indent = text[line:last.start()]
            if indent.strip():          # several entries on one line
                indent = re.match(r"\s*", indent)[0]
            comma = re.compile(r"\s*,").match(code, last.end())
            if not comma:
                edits.append((last.end(), last.end(), ","))
            stop = text.find("\n", comma.end() if comma else last.end())
            close = found[1]
            if stop < 0 or stop > close:    # "}" on the last entry's line
                edits.append((close, close, " " + " ".join(new) + " "))
            else:
                # After an "#endif" that wraps the last entry, never inside it.
                depth = 0
                for hit in re.finditer(r"(?m)^[ \t]*#[ \t]*(if|endif)\w*",
                                       code[found[0]:stop]):
                    depth += 1 if hit[1] == "if" else -1
                while depth > 0:
                    hit = re.compile(r"(?m)^[ \t]*#[ \t]*(if|endif)[^\n]*"
                                     ).search(code, stop, close)
                    if not hit:
                        raise ValueError(f"{self.name} has an #if with no end")
                    depth += 1 if hit[1] == "if" else -1
                    stop = hit.end()
                eol = "\r\n" if text[stop - 1:stop + 1] == "\r\n" else "\n"
                at = stop - 1 if eol == "\r\n" else stop
                edits.append((at, at, "".join(eol + indent + n for n in new)))
        # From the end back. Two edits at one place land in the order given.
        for start, end, put in reversed(sorted(edits, key=lambda e: e[0])):
            text = text[:start] + put + text[end:]
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(text.encode("latin-1"))
        os.replace(tmp, self.path)
        self.reload()


def find_fling_table(project_dir: str) -> FlingTable | None:
    """The open project's table, or None when it has none."""
    src = os.path.join(project_dir or "", "src")
    if not project_dir or not os.path.isdir(src):
        return None
    todo = [src]
    while todo:
        try:
            entries = sorted(os.scandir(todo.pop()), key=lambda e: e.name)
        except OSError:
            continue
        for e in entries:
            if e.is_dir():
                todo.append(e.path)
            elif e.name.endswith((".c", ".h")):
                try:
                    if not _mentions_fling(e):
                        continue
                    code = _blank(_read(e.path))
                except OSError:
                    continue
                for m in _ARRAY.finditer(code):
                    table = FlingTable(e.path, m[2], _MAX.get(m[1], 255))
                    if table.reload():
                        return table
    return None
