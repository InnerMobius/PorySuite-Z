"""A typed straight quote reaches every game text file as a curly one.

The stock charmap has curly quotes and no ``"``, so a straight one stops the
game build. Every writer of descriptions and dialogue goes through
``core.gba_quotes.game_quotes``. Works on files in ``tmp_path``.
"""
import os
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import text_index as ti  # noqa: E402
from core.gba_quotes import curl_quotes, game_quotes  # noqa: E402
from eventide.backend.eventide_utils import (  # noqa: E402
    parse_text_inc, patch_text_in_file, write_text_inc)
from test_preserve_moves import _moves, _project, _read  # noqa: E402

STOCK = "'A' = BB\n'\u201c' = B1\n'\u201d' = B2\n'\\'' = B4\n"
TYPED = 'He said:\n"Go home!"\n\n"Now."'
CURLY = "He said:\n\u201cGo home!\u201d\n\n\u201cNow.\u201d"
OLD = ('A_Text::\n    .string "Old \\"words\\".$"\n\n'
       'B_Text::   @ mine\n    .string "Leave \\"me\\" be.$"\n')


@pytest.fixture
def text_inc(tmp_path):
    (tmp_path / "charmap.txt").write_text(STOCK, encoding="utf-8")
    path = tmp_path / "data" / "maps" / "Route1" / "text.inc"
    path.parent.mkdir(parents=True)
    path.write_bytes(OLD.encode())
    return path


def test_which_way_each_quote_faces():
    assert curl_quotes('"A" ("B") {COLOR RED}"C"{COLOR BLUE} {PLAYER}"') == (
        "\u201cA\u201d (\u201cB\u201d) {COLOR RED}\u201cC\u201d{COLOR BLUE}"
        " {PLAYER}\u201d")


def test_eventide_dialogue(text_inc):
    texts = dict(parse_text_inc(text_inc))
    texts["A_Text"] = TYPED + "$"
    texts["New_Text"] = '"Hi!"$'
    write_text_inc(texts, text_inc)
    after = parse_text_inc(text_inc)
    assert after["A_Text"].rstrip("$") == CURLY
    assert after["New_Text"].rstrip("$") == "\u201cHi!\u201d"
    # The text nobody edited keeps every byte.
    saved = text_inc.read_bytes()
    assert OLD[OLD.index("B_Text"):].encode() in saved
    # The editor still holds straight quotes; saving again changes nothing.
    write_text_inc(texts, text_inc)
    assert text_inc.read_bytes() == saved


def test_dialogue_shared_with_another_map(text_inc):
    assert patch_text_in_file(text_inc, "A_Text", TYPED + "$")
    assert parse_text_inc(text_inc)["A_Text"].rstrip("$") == CURLY


def test_braille_and_a_game_with_its_own_straight_quote_are_left_alone(
        text_inc, tmp_path):
    write_text_inc({"C_Text": '__BRAILLE__"A"$'}, text_inc)
    assert '.braille "\\"A\\"$"' in text_inc.read_text(encoding="utf-8")
    (tmp_path / "charmap.txt").write_text(STOCK + "'\"' = B7\n", encoding="utf-8")
    assert game_quotes(TYPED, text_inc) == TYPED
    assert game_quotes(TYPED, tmp_path.parent / "elsewhere.inc") == TYPED


@pytest.mark.parametrize("fmt, before, after", [
    ("asm_string", 'T::\n    .string "Old$"\n',
     'T::\n    .string "\u201cNew\u201d$"\n'),
    ("c_string", 'const u8 T[] = _("Old");\n',
     'const u8 T[] = _("\u201cNew\u201d");\n'),
])
def test_text_editor_tab(text_inc, fmt, before, after):
    text_inc.write_bytes(before.encode())
    entry = ti.TextEntry(
        label="T", content='"New"', original="Old", file_path=str(text_inc),
        file_rel="x", line_number=1, category="c", subcategory="s",
        char_limit=36, max_lines=2, is_multiline=True, format=fmt,
        owning_tab="", display_label="T")
    assert ti.save_dirty_entries([entry]) == []
    assert text_inc.read_bytes().decode("utf-8") == after


def test_edited_move_description(tmp_path):
    root = _project(tmp_path)
    (tmp_path / "proj" / "charmap.txt").write_text(STOCK, encoding="utf-8")
    moves = _moves(root)
    moves.data["move_descriptions"]["MOVE_POUND"] = 'Says "pow".'
    moves.save()
    moves.parse_to_c_code()
    assert ('gMoveDescription_CustomPoundText[] = _("Says \u201cpow\u201d.");'
            in _read(os.path.join(root, "src", "move_descriptions.c")))


def test_new_move_description(tmp_path):
    from types import SimpleNamespace
    from ui.mainwindow import MainWindow
    root = _project(tmp_path)
    (tmp_path / "proj" / "charmap.txt").write_text(STOCK, encoding="utf-8")
    window = SimpleNamespace(project_info={"dir": root})
    assert MainWindow._write_new_move_descriptions(
        window, {"MOVE_SHOUT": {"id": 400}},
        {"MOVE_SHOUT": 'Yells "Hey!"\nloudly.'}) == 1
    out = _read(os.path.join(root, "src", "move_descriptions.c"))
    assert ('gMoveDescription_Shout[] = _("Yells \u201cHey!\u201d\\nloudly.");'
            in out)
