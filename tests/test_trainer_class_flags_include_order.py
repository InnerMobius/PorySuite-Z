"""The trainer-class-flags patcher keeps the plain `make` (agbcc) build compiling.

Found 2026-12-11: the patcher included the full `gTrainerClassFlags` table into src/pokemon.c right after "data.h",
BEFORE "battle.h", which then declares the table again without a size. agbcc crashes on that order
("stor-layout.c:203: Internal compiler error"); modern GCC accepts it, so only the plain Make button showed it.

Now the include goes after "battle.h", and a project patched the old way has the include moved there. Nothing else
in pokemon.c changes. Runs on copies of the read-only vanilla reference.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import trainer_class_flags_patch as tcf  # noqa: E402

_REF = os.environ.get("PORYSUITE_READONLY_REFERENCE", r"C:\GBA\READONLYREFERENCE\pokefirered")
_FILES = ("src/pokemon.c", "include/battle.h", "include/constants/trainers.h")

pytestmark = pytest.mark.skipif(not all(os.path.isfile(os.path.join(_REF, f)) for f in _FILES),
                                reason="vanilla reference not available")

_INC = b'#include "data/trainer_class_flags.h" // PORYSUITE-GEN trainer-class-flags'


def _project(tmp_path):
    root = tmp_path / "proj"
    for f in _FILES:
        dst = root / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(_REF, f), dst)
    return root


def _lines(path):
    return path.read_bytes().replace(b"\r\n", b"\n").split(b"\n")


def test_fresh_install_puts_the_table_after_battle_h(tmp_path):
    root = _project(tmp_path)
    tcf.ensure_constants(str(root))
    lines = _lines(root / "src" / "pokemon.c")
    assert lines.index(_INC) == lines.index(b'#include "battle.h"') + 1


def test_old_order_is_moved_below_battle_h_and_nothing_else_changes(tmp_path):
    root = _project(tmp_path)
    pc = root / "src" / "pokemon.c"
    vanilla = pc.read_bytes()
    nl = b"\r\n" if b"\r\n" in vanilla else b"\n"
    old = vanilla.replace(b'#include "data.h"' + nl, b'#include "data.h"' + nl + _INC + nl, 1)
    assert old != vanilla
    pc.write_bytes(old)
    tcf.ensure_constants(str(root))
    moved = pc.read_bytes()
    assert moved == vanilla.replace(b'#include "battle.h"' + nl, b'#include "battle.h"' + nl + _INC + nl, 1)
    tcf.ensure_constants(str(root))
    assert pc.read_bytes() == moved                  # a second run changes nothing
