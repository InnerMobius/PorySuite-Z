"""An item icon is shown in the palette the icon table gives the item.

Items can share one picture and differ only in the palette. The Items editor
used to look for a palette named like the picture, so all of them looked alike,
or had their background drawn when no such palette exists.
"""
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
for _m in [m for m in list(sys.modules) if m == "PyQt6" or m.startswith("PyQt6.")]:
    del sys.modules[_m]

from PyQt6.QtGui import QImage, qRgb  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

ITEMS = ("ITEM_RED_DISC", "ITEM_BLUE_DISC", "ITEM_POTION")


def _pal(path, color):
    rows = ["255 0 255"] + ["%d %d %d" % color] * 15
    path.write_text("JASC-PAL\r\n0100\r\n16\r\n" + "\r\n".join(rows) + "\r\n", encoding="ascii")


@pytest.fixture
def project(tmp_path):
    for d in ("graphics/items/icons", "graphics/items/icon_palettes", "src/data/graphics"):
        (tmp_path / d).mkdir(parents=True)
    img = QImage(24, 24, QImage.Format.Format_Indexed8)
    img.setColorTable([qRgb(255, 0, 255)] + [qRgb(9, 9, 9)] * 15)
    img.fill(0)
    for x in range(8, 16):
        for y in range(8, 16):
            img.setPixel(x, y, 1)
    for name in ("disc", "potion"):
        assert img.save(str(tmp_path / f"graphics/items/icons/{name}.png"))
    for name, color in (("red_disc", (248, 0, 0)), ("blue_disc", (0, 0, 248)), ("potion", (0, 248, 0))):
        _pal(tmp_path / f"graphics/items/icon_palettes/{name}.pal", color)
    (tmp_path / "src/data/graphics/items.h").write_text("".join(
        f'const u32 {sym}[] = INCBIN_U32("graphics/items/{path}.lz");\n' for sym, path in (
            ("gItemIcon_Disc", "icons/disc.4bpp"), ("gItemIcon_Potion", "icons/potion.4bpp"),
            ("gItemIconPalette_Red", "icon_palettes/red_disc.gbapal"),
            ("gItemIconPalette_Blue", "icon_palettes/blue_disc.gbapal"),
            ("gItemIconPalette_Potion", "icon_palettes/potion.gbapal"))), encoding="utf-8")
    (tmp_path / "src/data/item_icon_table.h").write_text(
        "const u32 *const t[][2] = {\n    [ITEM_RED_DISC] = {gItemIcon_Disc, gItemIconPalette_Red},\n"
        "    [ITEM_BLUE_DISC] = {gItemIcon_Disc, gItemIconPalette_Blue},\n"
        "    [ITEM_POTION] = {gItemIcon_Potion, gItemIconPalette_Potion},\n};\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def tab(project):
    app = QApplication.instance() or QApplication(sys.argv)
    from core.sprite_palette_bus import get_bus
    from ui.items_tab_widget import ItemsTabWidget
    get_bus().clear()
    w = ItemsTabWidget()
    w.load_items({c: {"itemId": c, "english": c[5:], "price": 0, "pocket": "POCKET_ITEMS"}
                  for c in ITEMS}, str(project))
    yield w
    get_bus().clear()
    w.deleteLater()
    app.processEvents()


def _middle(pixmap):
    img = pixmap.toImage()
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    return (c.red(), c.green(), c.blue()), img.pixelColor(0, 0).alpha()


def _show(tab, const):
    for row in range(tab._list.count()):
        tab._list.setCurrentRow(row)
        if tab._current == const:
            return
    raise AssertionError(const)


@pytest.mark.parametrize("const,color", list(zip(ITEMS, [(248, 0, 0), (0, 0, 248), (0, 248, 0)])))
def test_list_and_panel_use_the_items_own_palette(tab, const, color):
    assert _middle(tab._icon_for(const).pixmap(24, 24)) == (color, 0)
    _show(tab, const)
    assert _middle(tab._detail._icon_lbl.pixmap()) == (color, 0)


def test_an_unsaved_palette_edit_is_shown(tab):
    from core.sprite_palette_bus import get_bus
    get_bus().set_item_palette("blue_disc", [(255, 0, 255)] + [(8, 16, 24)] * 15)
    assert _middle(tab._icon_for("ITEM_BLUE_DISC").pixmap(24, 24))[0] == (8, 16, 24)
    assert _middle(tab._icon_for("ITEM_RED_DISC").pixmap(24, 24))[0] == (248, 0, 0)
