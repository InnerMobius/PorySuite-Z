"""Saving a move edit patches battle_moves.h / move_descriptions.c in place.

``PokemonMoves.parse_to_c_code`` used to regenerate the whole of
battle_moves.h whenever moves.json changed: comments, ``#if`` blocks and fields
PorySuite does not model were lost, a move whose constant is not a plain
``#define MOVE_X <number>`` got no slot and was dropped, and ``[MOVE_NONE]``
was collapsed to ``{0}``. A description edit looked its variable up by a name
GUESSED from the constant, so a project whose variable is named differently
got a second variable and a duplicate pointer entry.

Works on copies of the read-only vanilla reference in ``tmp_path``.
"""
import os
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.pokemon_data import PokemonMoves  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
_FILES = (
    "src/data/battle_moves.h",
    "include/constants/moves.h",
    "src/move_descriptions.c",
    "src/data/text/move_names.h",
)

_CUSTOM_BLOCK = (
    "    // CUSTOM_TABLE comment\n"
    "#if CUSTOM_FLAG\n"
    "    [MOVE_CUSTOM_EXPR] =\n"
    "    {\n"
    "        .effect = EFFECT_HIT,\n"
    "        .power = 10,\n"
    "        .customField = 3,\n"
    "    },\n"
    "#endif\n\n"
)


def _read(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(p, t):
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(t)


def _project(tmp_path):
    root = str(tmp_path / "proj")
    for rel in _FILES:
        dst = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    os.makedirs(os.path.join(root, "src", "data"), exist_ok=True)
    bm = os.path.join(root, "src/data/battle_moves.h")
    t = _read(bm)
    t = t.replace("    [MOVE_POUND] =\n", _CUSTOM_BLOCK + "    [MOVE_POUND] =\n", 1)
    t = t.replace("        .power = 40,\n        .type = TYPE_NORMAL,\n        .accuracy = 100,\n        .pp = 35,",
                  "        .power = 40,\n        .type = TYPE_NORMAL, // CUSTOM_IN_BLOCK\n        .accuracy = 100,\n        .pp = 35,", 1)
    _write(bm, t)
    mh = os.path.join(root, "include/constants/moves.h")
    _write(mh, _read(mh).replace(
        "#define MOVE_POUND 1\n",
        "#define MOVE_POUND 1\n#define MOVE_CUSTOM_EXPR (MOVE_POUND + 1000)\n", 1))
    md = os.path.join(root, "src/move_descriptions.c")
    _write(md, _read(md).replace("gMoveDescription_Pound", "gMoveDescription_CustomPoundText"))
    return root


def _moves(root):
    return PokemonMoves({"dir": root, "project_name": "proj", "source_prefix": ""})


def test_untouched_save_changes_nothing(tmp_path):
    root = _project(tmp_path)
    before = {rel: _read(os.path.join(root, rel)) for rel in _FILES}
    m = _moves(root)
    m.parse_to_c_code()
    for rel, text in before.items():
        assert _read(os.path.join(root, rel)) == text, rel


def test_one_edit_changes_one_line_and_keeps_custom_content(tmp_path):
    root = _project(tmp_path)
    bm = os.path.join(root, "src/data/battle_moves.h")
    before = _read(bm)
    m = _moves(root)
    m.data["moves"]["MOVE_POUND"]["power"] = 45
    m.save()
    m.parse_to_c_code()
    after = _read(bm)
    for marker in ("CUSTOM_TABLE", "#if CUSTOM_FLAG", ".customField = 3",
                   "[MOVE_CUSTOM_EXPR]", "CUSTOM_IN_BLOCK", "[MOVE_NONE] =\n    {"):
        assert marker in after, marker
    b, a = before.splitlines(), after.splitlines()
    assert len(a) == len(b)
    diff = [(x, y) for x, y in zip(b, a) if x != y]
    assert diff == [("        .power = 40,", "        .power = 45,")]


_LIST = ("        .extras = {   // CUSTOM_LIST\n"
         "            {.a = A_ONE, .b = 30}, // CUSTOM_FIRST\n"
         "            // CUSTOM_BETWEEN\n"
         "            {.a = A_TWO, /* CUSTOM_INSIDE */ .b = 5},\n"
         "        },\n"
         "        .last = 7,\n")


@pytest.mark.parametrize("nl", ["\n", "\r\n"])
def test_a_list_field_is_read_whole_and_edited_in_place(tmp_path, nl):
    """Its first inner comma used to end the field, and its closing brace the
    move: every field after it was lost."""
    root = _project(tmp_path)
    bm = os.path.join(root, "src/data/battle_moves.h")
    t = _read(bm).replace("        .pp = 35,\n", "        .pp = 35,\n" + _LIST, 1)
    _write(bm, t.replace("\n", nl))
    before = _read(bm)
    m = _moves(root)
    pound = m.data["moves"]["MOVE_POUND"]
    assert " ".join(pound["extras"].split()) == "{ {.a = A_ONE, .b = 30}, {.a = A_TWO, .b = 5}}"
    assert pound["last"] == "7" and "flags" in pound

    def save(value):
        pound["extras"] = value
        m.save()
        m.parse_to_c_code()
        return _read(bm)
    assert save("{\n            {.a = A_ONE, .b = 30},\n            {.a = A_TWO, .b = 6},\n"
                "            {.b = 1},\n        }") == before.replace(
        ".b = 5},", ".b = 6}," + nl + "            {.b = 1},")
    assert save("{\n            {.a = A_ONE, .b = 31},\n        }") == before.replace(
        ".b = 30}", ".b = 31}").replace(
        "            {.a = A_TWO, /* CUSTOM_INSIDE */ .b = 5}," + nl, "")
    # Emptied, then filled in again.
    assert ".extras" not in save("")
    after = save("{\n            {.a = A_ONE},\n        }")
    assert "        .extras = {%s            {.a = A_ONE},%s        },%s" % (nl, nl, nl) in after
    assert nl == "\n" or "\n" not in after.replace("\r\n", "")


def test_description_edit_uses_the_existing_variable(tmp_path):
    root = _project(tmp_path)
    md = os.path.join(root, "src/move_descriptions.c")
    before = _read(md)
    m = _moves(root)
    m.data["move_descriptions"]["MOVE_POUND"] = "CUSTOM new text"
    m.save()
    m.parse_to_c_code()
    after = _read(md)
    assert 'gMoveDescription_CustomPoundText[] = _("CUSTOM new text");' in after
    assert "gMoveDescription_Pound[" not in after
    assert after.count("[MOVE_POUND ") + after.count("[MOVE_POUND-") == before.count("[MOVE_POUND ") + before.count("[MOVE_POUND-")
    assert len(after.splitlines()) == len(before.splitlines())


def test_a_description_in_several_parts_is_edited_or_refused_aloud(tmp_path):
    """Both used to be skipped without a word."""
    root = _project(tmp_path)
    md = os.path.join(root, "src/move_descriptions.c")
    t = _read(md)
    one, two = [ln for ln in t.splitlines(True)
                if ln.startswith("const u8 gMoveDescription_")][1:3]
    name = lambda ln: ln.split("[")[0].split()[-1]
    t = t.replace(one, "const u8 %s[] = _(\n    \"AAA \"\n    \"BBB\");\n" % name(one), 1)
    odd = "const u8 %s[] = _(\"AAA\" /* why */ \"BBB\");\n" % name(two)
    t = t.replace(two, odd, 1)
    _write(md, t)
    m = _moves(root)
    m.data["move_descriptions"]["MOVE_KARATE_CHOP"] = "New text"
    m.data["move_descriptions"]["MOVE_DOUBLE_SLAP"] = "Other text"
    m.save()
    for _ in range(2):              # still pending, so still reported
        with pytest.raises(ValueError, match="MOVE_DOUBLE_SLAP"):
            m.parse_to_c_code()
    after = _read(md)
    assert "%s[] = _(\n    \"New text\");" % name(one) in after
    assert odd in after and "Other text" not in after
