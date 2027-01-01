"""How much of a level-up list the open project's game really reads.

Levelling up and a new monster's first moves read a level-up list to its end
marker. Two other readers may stop earlier, and how they stop differs between
projects: the move relearner (``GetMoveRelearnerMoves``) and breeding, which
passes on a move both parents know (``GetLevelUpMovesBySpecies``). Stock
pokefirered has both stop after ``MAX_LEVEL_UP_MOVES`` rows; a project may have
raised that number, count different moves instead of rows, or read everything.
So the loops themselves are read here. Nothing is written.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

ROWS = "rows"      # stops after that many lines of the list
MOVES = "moves"    # stops after that many different moves


@dataclass(frozen=True)
class ReaderLimits:
    """``None`` as a number: no limit was found."""
    relearner: Optional[int] = None
    relearner_counts: str = ROWS
    relearner_room: Optional[int] = None   # moves its menu has memory for
    breeding: Optional[int] = None


def stock_limits(cap: Optional[int]) -> ReaderLimits:
    """The stock readers, for a project whose loops could not be read."""
    return ReaderLimits(relearner=cap, breeding=cap)


def _body(text: str, name: str) -> str:
    m = re.search(r"\b" + name + r"\s*\([^;{)]*\)\s*\{", text)
    if not m:
        return ""
    depth = 0
    for i in range(m.end() - 1, len(text)):
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            return text[m.end():i]
    return ""


def _loop_limit(body: str, value) -> Tuple[Optional[int], str]:
    """Where the loop over the level-up list stops, besides its end marker."""
    at = body.find("LEVEL_UP_END")
    if at < 0:
        return None, ROWS
    heads = [m for m in re.finditer(r"\bfor\s*\(([^;]*);([^;]*);([^;{]*)\)",
                                    body) if m.start() <= at]
    if not heads:
        return None, ROWS
    counter = re.match(r"\s*(\w+)\s*=", heads[-1].group(1))
    for part in heads[-1].group(2).split("&&"):
        m = re.fullmatch(r"\s*(\w+)\s*<\s*(.+?)\s*", part, re.S)
        if m:
            rows = bool(counter) and m.group(1) == counter.group(1)
            return value(m.group(2)), ROWS if rows else MOVES
    return None, ROWS


def read_limits(project_root: str,
                defines: Optional[dict] = None) -> ReaderLimits:
    """The readers' limits in the project at *project_root*. *defines* holds
    its numeric constants, when the caller has read them already."""
    from core.species_json import (_eval_c_expr, _read_defines, _read_text,
                                   _strip_comments)

    if defines is None:
        defines = _read_defines(*(
            _read_text(os.path.join(project_root, "include", *rel)) or ""
            for rel in (("constants", "pokemon.h"), ("constants", "global.h"),
                        ("constants", "daycare.h"), ("pokemon.h",))))

    def value(expr):
        return _eval_c_expr(expr, defines)

    source = _strip_comments(_read_text(
        os.path.join(project_root, "src", "pokemon.c")) or "")
    relearn = _body(source, "GetMoveRelearnerMoves")
    breed = _body(source, "GetLevelUpMovesBySpecies")
    if not relearn:
        return stock_limits(defines.get("MAX_LEVEL_UP_MOVES"))
    cap, counts = _loop_limit(relearn, value)
    menu = _strip_comments(_read_text(
        os.path.join(project_root, "src", "learn_move.c")) or "")
    rooms = []
    # The list also holds a Cancel line, the array of moves does not.
    for name, extra in (("learnableMoves", 0), ("listMenuItems", 1)):
        m = re.search(r"\b" + name + r"\s*\[([^\]]+)\]\s*;", menu)
        n = value(m.group(1)) if m else None
        if n is not None:
            rooms.append(n - extra)
    return ReaderLimits(relearner=cap, relearner_counts=counts,
                        relearner_room=min(rooms) if rooms else None,
                        breeding=_loop_limit(breed, value)[0])


def notes(moves: Sequence[str], limits: ReaderLimits) -> List[str]:
    """What the game would not read of a level-up list holding *moves*, one
    sentence each. An empty list: everything is read everywhere."""
    out: List[str] = []
    rows, different = len(moves), len(set(moves))
    cap = limits.relearner
    count = different if limits.relearner_counts == MOVES else rows
    offered = count
    if cap is not None and count > cap:
        offered = cap
        out.append(
            f"The Move Relearner stops after {cap} "
            + ("different moves" if limits.relearner_counts == MOVES
               else "rows of the list")
            + f", so the last {count - cap} are never offered.")
    room = limits.relearner_room
    if room is not None and min(offered, different) > room:
        out.append(
            f"The Move Relearner's menu has memory for {room} moves only. "
            f"A longer list can crash the game there.")
    if limits.breeding is not None and rows > limits.breeding:
        out.append(
            f"Breeding looks at the first {limits.breeding} rows when both "
            f"parents know a move, so the last {rows - limits.breeding} are "
            f"not passed on that way.")
    return out
