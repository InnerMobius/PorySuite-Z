"""Where a project's own code uses an ability.

An ability can exist as a constant, have a name and a description, and still
do nothing. The only evidence that it works is code that asks for it, so the
Abilities tab shows that evidence: which routines mention the ability, in
battle, in the opponent's decisions and in the field.

Everything is read from the open project; nothing here knows any particular
game. Reading is cached per file by its size and time.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple

BATTLE, AI, FIELD = "battle", "ai", "field"


@dataclass(frozen=True)
class AbilityUse:
    file: str       # path inside the project, with forward slashes
    line: int
    routine: str    # function or script label ("" when it is a table's)
    area: str       # BATTLE, AI or FIELD


_TOKEN = re.compile(r"\bABILITY_\w+")
_C_HEAD = re.compile(r"^(?!\s)(?!#)[^;={}\n]*?\b(\w+)\s*\([^;{}]*$")
_LABEL = re.compile(r"^(\w+)::?")
_COMMENT = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
_cache: Dict[str, Tuple[Tuple[int, int], Dict[str, List[AbilityUse]]]] = {}


def _area(rel: str) -> str:
    name = os.path.basename(rel)
    if "_ai_" in name or name.startswith("battle_ai") \
            or os.path.splitext(name)[0].endswith("_ai"):
        return AI
    if name.startswith("battle") or name == "pokemon.c":
        return BATTLE
    return FIELD


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def _strip(text: str) -> str:
    def gap(m):
        s = m.group(0)
        return "\n" * s.count("\n") if s[0] == "/" else s
    return _COMMENT.sub(gap, text)


def _uses_in(path: str, rel: str) -> Dict[str, List[AbilityUse]]:
    text = _read(path)
    out: Dict[str, List[AbilityUse]] = {}
    if "ABILITY_" not in text:
        return out
    script = path.endswith((".s", ".inc"))
    area, routine, depth = _area(rel), "", 0
    for no, line in enumerate(_strip(text).split("\n"), 1):
        if script:
            m = _LABEL.match(line)
            routine = m.group(1) if m else routine
        elif depth == 0:
            m = _C_HEAD.match(line)
            if m:
                routine = m.group(1)
            elif "=" in line:
                routine = ""        # a table, not a routine
        for const in dict.fromkeys(_TOKEN.findall(line)):
            # noting which ability was seen is not using it
            if re.search(r"(?<![=!<>])=\s*" + const + r"\s*;", line) \
                    or re.match(r"\s*Record\w*\(", line):
                continue
            out.setdefault(const, []).append(
                AbilityUse(rel, no, routine, area))
        depth += line.count("{") - line.count("}")
    return out


def _files(root: str) -> List[str]:
    found = []
    src = os.path.join(root, "src")
    try:
        found += [os.path.join(src, n) for n in sorted(os.listdir(src))
                  if n.endswith(".c")]
    except OSError:
        pass
    data = os.path.join(root, "data")
    try:
        found += [os.path.join(data, n) for n in sorted(os.listdir(data))
                  if n.endswith(".s") and n.startswith("battle")]
    except OSError:
        pass
    return found


def ability_uses(root: str, ability_const: str) -> List[AbilityUse]:
    """Every place in the project's code that asks for the ability."""
    out: List[AbilityUse] = []
    if not root:
        return out
    for path in _files(root):
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = (st.st_mtime_ns, st.st_size)
        hit = _cache.get(path)
        if hit is None or hit[0] != key:
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            hit = (key, _uses_in(path, rel))
            _cache[path] = hit
        out += hit[1].get(ability_const, [])
    return out


def describe_uses(uses: List[AbilityUse], area: str, limit: int = 6) -> str:
    """The routines of one area as a short readable list ("" when none)."""
    names: List[str] = []
    for u in uses:
        if u.area != area:
            continue
        name = f"{u.routine or 'a table'} ({u.file})"
        if name not in names:
            names.append(name)
    if not names:
        return ""
    more = len(names) - limit
    text = "\n".join("  " + n for n in names[:limit])
    return text + (f"\n  and {more} more" if more > 0 else "")
