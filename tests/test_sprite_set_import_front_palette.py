"""The set import's palette is the FRONT NORMAL sprite's, and nothing else.

THE BUG (reported 2026-12-25): the palette was built from front AND back together,
so back-only colours took slots and colours past the 15th were dropped. The rule:
the front normal decides the palette and every other picture is forced onto it.
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

pytest.importorskip("PyQt6.QtGui")
from PyQt6.QtGui import QImage, qRgba  # noqa: E402

from core.gba_image_utils import export_indexed_png  # noqa: E402
from core.sprite_set_import import build_sprite_set  # noqa: E402

FRONT = [(8, 16, 8), (200, 40, 40), (40, 200, 40), (40, 40, 200)]
SHINY = [(16, 8, 8), (200, 40, 200), (200, 200, 40), (40, 200, 200)]


def _img(colours, bg=(248, 0, 248), size=64):
    """Each colour is an 8x4 block well inside the frame; the rest is bg."""
    im = QImage(size, size, QImage.Format.Format_RGB32)
    im.fill(qRgba(*bg, 255))
    for n, c in enumerate(colours):
        for y in range(4):
            for x in range(8):
                im.setPixel(8 + (n % 6) * 8 + x, 8 + (n // 6) * 4 + y,
                            qRgba(*c, 255))
    return im


def _slot(im, n):
    return im.pixelIndex(8 + (n % 6) * 8, 8 + (n // 6) * 4)


def _slots(im):
    return {im.pixelIndex(x, y) for y in range(im.height())
            for x in range(im.width())}


def test_back_only_colours_never_enter_the_palette():
    back = [(0, 0, 0), (208, 48, 40), (240, 240, 0)]
    res = build_sprite_set(_img(FRONT), None, _img(back), None)
    alone = build_sprite_set(_img(FRONT), None, None, None)
    assert res["normal"] == alone["normal"]
    assert _slot(res["back"], 0) == 1       # pure black -> the front's outline
    assert _slot(res["back"], 1) == 2
    assert _slots(res["back"]) <= {0, 1, 2, 3, 4}   # never a padding slot
    assert res["warnings"] == []


def test_a_17_colour_back_is_forced_into_the_front_palette(tmp_path):
    front = [(8 + 8 * i, 16 * (i % 8), 240 - 16 * i) for i in range(15)]
    back = [(0, 0, 0)] + front               # outline is the extra colour
    res = build_sprite_set(_img(front), None, _img(back), None)
    assert max(_slots(res["back"])) <= 15
    assert _slot(res["back"], 0) != 0        # outline is not see-through
    for i in range(15):
        assert _slot(res["back"], i + 1) == _slot(res["front"], i)
    out = tmp_path / "back.png"
    assert export_indexed_png(res["back"], res["normal"], str(out))
    saved = QImage(str(out))
    assert max(_slots(saved)) <= 15 and _slot(saved, 0) != 0


def test_the_front_shiny_decides_the_shiny_palette():
    other = [(1, 1, 1), (2, 2, 2), (3, 3, 3), (4, 4, 4)]
    res = build_sprite_set(_img(FRONT), _img(SHINY), _img(FRONT), _img(other))
    assert res["shiny"][1:5] == SHINY


def test_the_back_shiny_is_used_when_there_is_no_front_shiny():
    res = build_sprite_set(_img(FRONT), None, _img(FRONT), _img(SHINY))
    assert res["shiny"][1:5] == SHINY


def test_an_imported_shiny_is_used_and_leaves_the_normal_alone():
    res = build_sprite_set(_img(FRONT), _img(SHINY), _img(FRONT), _img(SHINY))
    assert res["normal"][1:5] == FRONT
    assert res["shiny"][1:5] == SHINY


def test_with_no_shiny_supplied_the_shiny_palette_is_the_normal_one():
    res = build_sprite_set(_img(FRONT), None, _img(FRONT), None)
    assert res["shiny"] == res["normal"]
