"""How much of a level-up list a project's game reads is taken from its own
code, not assumed (core/learnset_limits.py)."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import learnset_limits as ll  # noqa: E402
from core.species_json import ProjectFacts  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
FILES = ("src/pokemon.c", "src/learn_move.c", "include/constants/pokemon.h",
         "include/constants/daycare.h", "include/constants/global.h",
         "include/pokemon.h", "include/pokedex.h")


@pytest.fixture
def root(tmp_path):
    if not os.path.isdir(REF):
        pytest.skip("no stock project")
    for rel in FILES:
        with open(os.path.join(REF, rel), encoding="utf-8") as f:
            text = f.read()
        out = tmp_path / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")
    return tmp_path


def _edit(root, rel, pattern, new, count=1):
    p = root / rel
    text, n = re.subn(pattern, new, p.read_text(encoding="utf-8"), count=count,
                      flags=re.S)
    assert n
    p.write_text(text, encoding="utf-8", newline="\n")


def _moves(n):
    return [f"MOVE_{i}" for i in range(n)]


def test_stock_project(root):
    lim = ll.read_limits(str(root))
    assert lim == ll.ReaderLimits(20, ll.ROWS, 24, 20)
    assert ll.notes(_moves(20), lim) == []
    relearn, breed = ll.notes(_moves(23), lim)
    assert "stops after 20 rows" in relearn and "last 3" in relearn
    assert "first 20 rows" in breed


def test_raised_number_with_a_menu_left_small(root):
    _edit(root, "include/constants/pokemon.h",
          r"(#define MAX_LEVEL_UP_MOVES\s+)20", r"\g<1>40")
    lim = ll.read_limits(str(root))
    assert (lim.relearner, lim.relearner_room, lim.breeding) == (40, 24, 40)
    only, = ll.notes(_moves(30), lim)
    assert "memory for 24 moves" in only


def test_project_that_reads_the_whole_list(root):
    """Counts different moves in the relearner, no stop in breeding."""
    _edit(root, "src/pokemon.c",
          r"(u8 GetMoveRelearnerMoves\(.*?)"
          r"for \(i = 0; i < MAX_LEVEL_UP_MOVES; i\+\+\)",
          r"\1for (i = 0; gLevelUpLearnsets[species][i] != LEVEL_UP_END && "
          r"numMoves < MAX_LEVEL_UP_MOVES; i++)")
    _edit(root, "src/pokemon.c", r"\bGetLevelUpMovesBySpecies\b",
          "TheirOwnReader", count=0)
    lim = ll.read_limits(str(root))
    assert (lim.relearner, lim.relearner_counts, lim.breeding) == \
        (20, ll.MOVES, None)
    assert ll.notes(_moves(20) * 3, lim) == []
    only, = ll.notes(_moves(22), lim)
    assert "20 different moves" in only


def test_sizes_that_cannot_be_worked_out_are_not_guessed(root):
    _edit(root, "src/learn_move.c", r"learnableMoves\[25\]",
          "learnableMoves[A > B ? A : B]")
    _edit(root, "src/learn_move.c", r"listMenuItems\[25\]",
          "listMenuItems[SOMETHING]")
    assert ll.read_limits(str(root)).relearner_room is None


def test_missing_sources_say_nothing(tmp_path):
    lim = ll.read_limits(str(tmp_path))
    assert lim == ll.ReaderLimits() and ll.notes(_moves(500), lim) == []


def test_the_import_and_the_tab_use_the_same_reading(root):
    assert ProjectFacts(str(root)).level_up_readers == ll.read_limits(str(root))
