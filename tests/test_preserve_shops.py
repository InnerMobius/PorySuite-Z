"""Saving a shop rewrites only that shop's item lines.

``save_shop`` replaced the whole ``.2byte`` block it had parsed. The parser
stopped at the first comment line, so items after a comment were outside the
block: the save then wrote a new terminator BEFORE the comment, stranding those
items after it. Trailing ``@`` comments on item lines were dropped, and the file
was read with ``errors="replace"``, so any non-UTF-8 byte became U+FFFD.

Works on a copy of one vanilla map script in ``tmp_path``.
"""
import os
import shutil
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import shop_data  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
REL = os.path.join("data", "maps", "ViridianCity_Mart", "scripts.inc")


def _project(tmp_path):
    root = tmp_path / "proj"
    dst = root / REL
    dst.parent.mkdir(parents=True)
    shutil.copyfile(os.path.join(REF, REL), dst)
    raw = dst.read_bytes()
    raw = raw.replace(
        b"\t.2byte ITEM_POTION\n",
        b"\t.2byte ITEM_POTION @ CUSTOM trail \xe9\n\t@ CUSTOM interior comment\n", 1)
    dst.write_bytes(raw)
    return str(root), dst


def _shop(root):
    return next(s for s in shop_data.load_shops(root)
                if s.label == "ViridianCity_Mart_Items")


def test_items_after_a_comment_belong_to_the_shop(tmp_path):
    root, _ = _project(tmp_path)
    assert _shop(root).items == ["ITEM_POKE_BALL", "ITEM_POTION",
                                 "ITEM_ANTIDOTE", "ITEM_PARALYZE_HEAL"]


def test_unchanged_save_writes_nothing(tmp_path):
    root, path = _project(tmp_path)
    before = path.read_bytes()
    shop_data.save_shop(root, _shop(root))
    assert path.read_bytes() == before


def test_edit_keeps_comments_and_bytes(tmp_path):
    root, path = _project(tmp_path)
    before = path.read_bytes()
    shop = _shop(root)
    shop.items = ["ITEM_POKE_BALL", "ITEM_POTION", "ITEM_ANTIDOTE",
                  "ITEM_ESCAPE_ROPE", "ITEM_REPEL"]
    shop_data.save_shop(root, shop)
    after = path.read_bytes()
    assert b"\t.2byte ITEM_POTION @ CUSTOM trail \xe9\n\t@ CUSTOM interior comment\n" in after
    assert after.count(b".2byte ITEM_NONE") == before.count(b".2byte ITEM_NONE")
    assert b"\t.2byte ITEM_ESCAPE_ROPE\n\t.2byte ITEM_REPEL\n\t.2byte ITEM_NONE\n\trelease" in after
    assert b"ITEM_PARALYZE_HEAL" not in after
    assert _shop(root).items == shop.items
