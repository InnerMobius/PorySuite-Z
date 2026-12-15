"""The Castform normalizer writes code the original compiler accepts, and changes nothing else in battle_util.c.

Found 2026-12-11: the normalizer put its early-return guard ABOVE `u8 formChange = 0;` in CastformDataTypeChange.
Modern GCC accepts a declaration after a statement; agbcc (the plain `make` build) does not, so the plain build
stopped with "syntax error before `formChange'". It also read the file dropping undecodable bytes and wrote it
back with every line ending turned into LF.

Now the guard goes after the declaration, a guard written the old way is moved below it (whatever the species
constant was renamed to since), and the write is byte-exact apart from the function's opening lines.
Runs on copies of the read-only vanilla reference.
"""
from __future__ import annotations

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import normalize_forms_patch as nfp  # noqa: E402

_REF = os.environ.get("PORYSUITE_READONLY_REFERENCE", r"C:\GBA\READONLYREFERENCE\pokefirered")
_VANILLA_BU = os.path.join(_REF, "src", "battle_util.c")

pytestmark = pytest.mark.skipif(not os.path.isfile(_VANILLA_BU), reason="vanilla reference not available")

_OPEN = b"u8 CastformDataTypeChange(u8 battler)\n{\n"


def _vanilla() -> bytes:
    with open(_VANILLA_BU, "rb") as f:
        return f.read()


def _function_head(data: bytes, nl: bytes = b"\n") -> list:
    start = data.index(_OPEN.replace(b"\n", nl))
    return data[start:].split(nl)[2:6]


def _without_guard(data: bytes, nl: bytes = b"\n") -> bytes:
    return data.replace(nfp._CASTFORM_GUARD.replace(b"\n", nl), b"", 1)


def test_guard_goes_after_the_declaration():
    before = _vanilla()
    after = nfp._castform_guard_fix(before)
    head = _function_head(after)
    assert head[0] == b"    u8 formChange = 0;"
    assert head[1].startswith(b"    // Normalized by PorySuite")
    assert _without_guard(after) == before          # nothing else changed


def test_crlf_and_undecodable_bytes_are_kept():
    before = _vanilla().replace(b"\n", b"\r\n") + b"// \xff\xfe stray bytes\r\n"
    after = nfp._castform_guard_fix(before)
    assert _function_head(after, b"\r\n")[0] == b"    u8 formChange = 0;"
    assert b"\r\n" in nfp._CASTFORM_GUARD.replace(b"\n", b"\r\n")
    assert _without_guard(after, b"\r\n") == before
    assert after.count(b"\n") == after.count(b"\r\n")   # no lone LF introduced


def test_old_guard_above_the_declaration_is_moved_below_it():
    vanilla = _vanilla()
    decl = b"    u8 formChange = 0;\n"
    old_guard = (b"    // Normalized by PorySuite: Mazzal no longer weather-forms \xe2\x80\x94 it stays\n"
                 b"    // on its Normal form (frame 0) so it renders as a single sprite.\n"
                 b"    if (gBattleMons[battler].species == SPECIES_MAZZAL)\n"
                 b"        return CASTFORM_NO_CHANGE;\n")
    broken = vanilla.replace(_OPEN + decl, _OPEN + old_guard + decl, 1)
    assert broken != vanilla
    fixed = nfp._castform_guard_fix(broken)
    assert fixed == vanilla.replace(_OPEN + decl, _OPEN + decl + old_guard, 1)
    assert nfp._castform_guard_fix(fixed) == fixed   # a second run changes nothing


def test_normalize_castform_writes_once_then_leaves_the_file_alone(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "graphics" / "pokemon" / "castform").mkdir(parents=True)
    bu = root / "src" / "battle_util.c"
    bu.write_bytes(_vanilla())
    assert "SPECIES_CASTFORM" in nfp.normalizable_species(str(root))

    res = nfp.normalize_castform(str(root))
    assert res["ok"] and res["changed"]
    first = bu.read_bytes()
    assert _function_head(first)[0] == b"    u8 formChange = 0;"
    assert _without_guard(first) == _vanilla()

    nfp.normalize_castform(str(root))
    assert bu.read_bytes() == first                  # untouched second run
