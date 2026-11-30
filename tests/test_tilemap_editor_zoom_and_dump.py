"""Tilemap Editor: zoom 1 means 1:1, Ctrl+wheel zooms, bare wheel never does,
and the tilemap can be dumped to a plain unindexed PNG.

THE BUG (reported 2026-11-29). Opening a tilemap and setting the Zoom box to 1
still showed the graphic enlarged. Every step of the render chain was already
exactly one-source-pixel-per-unit at zoom 1 -- ``render_tilemap`` builds a
width*8 x height*8 image, ``_update_size`` sized the widget ``image * zoom``,
and ``paintEvent`` drew the image into a rect of that same size with smoothing
off. The multiplier that was left is the one Qt applies invisibly: those are
LOGICAL pixels, and on a Windows display scaled past 100% (the normal case,
and doubly so over a remote desktop) Qt's device pixel ratio turns each
logical pixel into 1.25 or 1.5 real ones. "Zoom 1" therefore rendered at 1.25x
or 1.5x, and no amount of reading the zoom arithmetic showed it, because the
arithmetic was right in the wrong unit.

The fix moves the canvas's drawing into DEVICE pixels: the widget is sized
``image * zoom / dpr`` logical pixels and the painter is pre-scaled by
``1 / dpr`` so one painter unit is one real screen pixel. Zoom n is then
exactly n real pixels per source pixel for every n, at any device pixel ratio.

WHAT MUST NOT BREAK:

* ``TilemapCanvas._device_pixel_ratio()`` stays the ONE place the ratio is
  read. These tests patch it to stand in for a scaled display; a second
  reader would escape them.
* Zoom stays an integer multiple. Nearest-neighbour only -- these are
  pixel-art tiles and ``SmoothPixmapTransform`` must stay off.
* Bare wheel scrolls and changes nothing. Ctrl+wheel zooms. The toolbar's
  Zoom box and the canvas stay in step in both directions.
* The dump writes a 32-bit RGBA PNG (PNG colour type 6), never a paletted
  one, at 1:1 regardless of the zoom on screen.
"""
from __future__ import annotations

import os
import struct
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core'), os.path.join(_ROOT, 'ui')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets', reason='needs PyQt6')

from PyQt6.QtCore import QPoint, QPointF, Qt            # noqa: E402
from PyQt6.QtGui import QColor, QImage, QWheelEvent     # noqa: E402
from PyQt6.QtWidgets import (                           # noqa: E402
    QApplication, QFileDialog, QSpinBox,
)

# Module-level app: building widgets from an app created inside a test
# crashes this Qt build under pytest (same reason as test_scroll_guard_coverage).
_APP = QApplication.instance() or QApplication([])

from ui.tilemap_editor_tab import TilemapCanvas, TilemapEditorTab  # noqa: E402


# -- helpers ----------------------------------------------------------------

def _test_image(w: int = 64, h: int = 48) -> QImage:
    """A plain image standing in for a composed tilemap render."""
    img = QImage(w, h, QImage.Format.Format_ARGB32)
    img.fill(QColor(20, 80, 160).rgb())
    img.setPixelColor(0, 0, QColor(255, 0, 0))
    return img


def _canvas_at(dpr: float, w: int = 64, h: int = 48) -> TilemapCanvas:
    """A canvas holding a rendered image, pretending to sit on a display
    whose device pixel ratio is *dpr*."""
    c = TilemapCanvas()
    c._device_pixel_ratio = lambda: dpr          # type: ignore[assignment]
    c._rendered = _test_image(w, h)
    c.set_zoom(1)
    return c


def _wheel(widget, *, ctrl: bool, up: bool = True) -> QWheelEvent:
    d = 120 if up else -120
    mods = (Qt.KeyboardModifier.ControlModifier if ctrl
            else Qt.KeyboardModifier.NoModifier)
    return QWheelEvent(
        QPointF(widget.rect().center()),
        QPointF(widget.mapToGlobal(widget.rect().center())),
        QPoint(0, d), QPoint(0, d),
        Qt.MouseButton.NoButton, mods,
        Qt.ScrollPhase.NoScrollPhase, False)


def _render_real_pixels(c: TilemapCanvas, dpr: float) -> QImage:
    """Paint the canvas the way a display with ratio *dpr* would, and hand
    back the result in REAL pixels — which is the only unit the user's
    complaint is about."""
    target = QImage(max(1, round(c.width() * dpr)),
                    max(1, round(c.height() * dpr)),
                    QImage.Format.Format_ARGB32)
    target.setDevicePixelRatio(dpr)
    target.fill(QColor(0, 0, 0).rgb())
    c.render(target)
    return target


def _red_block(c: TilemapCanvas, dpr: float) -> int:
    """How many real pixels the one red source pixel ends up covering."""
    target = _render_real_pixels(c, dpr)
    red = QColor(255, 0, 0)
    return sum(1 for y in range(target.height())
               for x in range(target.width())
               if QColor(target.pixel(x, y)) == red)


def _png_header(path: str):
    """(width, height, bit_depth, colour_type) straight out of the IHDR."""
    with open(path, 'rb') as fh:
        blob = fh.read(33)
    assert blob[:8] == b'\x89PNG\r\n\x1a\n', 'not a PNG'
    assert blob[12:16] == b'IHDR', 'first chunk is not IHDR'
    w, h = struct.unpack('>II', blob[16:24])
    return w, h, blob[24], blob[25]


# -- 1. zoom 1 is one source pixel per real screen pixel --------------------

@pytest.mark.parametrize('dpr', [1.0, 1.25, 1.5, 2.0])
def test_zoom_1_is_one_source_pixel_per_screen_pixel(dpr):
    """The reported bug, exactly: on a scaled display, zoom 1 was not 1:1.

    Measured on the painted output rather than on the widget's size, because
    the widget rounds up to a whole logical pixel and the question is what
    lands on the glass.
    """
    c = _canvas_at(dpr, 8, 8)
    c.set_show_grid(False)
    covered = _red_block(c, dpr)
    assert covered == 1, (
        f'at device pixel ratio {dpr}, one source pixel at zoom 1 covers '
        f'{covered} real screen pixels; 1:1 means exactly 1')


@pytest.mark.parametrize('dpr', [1.0, 1.25, 1.5, 2.0])
@pytest.mark.parametrize('zoom', [1, 2, 3, 4, 5, 6, 7, 8])
def test_every_zoom_is_that_exact_multiple_of_1to1(dpr, zoom):
    c = _canvas_at(dpr, 8, 8)
    c.set_show_grid(False)
    c.set_zoom(zoom)
    covered = _red_block(c, dpr)
    assert covered == zoom * zoom, (
        f'zoom {zoom} at device pixel ratio {dpr} put one source pixel on '
        f'{covered} real pixels; {zoom}x of 1:1 is {zoom * zoom}')


@pytest.mark.parametrize('dpr', [1.0, 1.25, 1.5, 2.0])
@pytest.mark.parametrize('zoom', [1, 4, 8])
def test_the_canvas_is_sized_to_hold_the_whole_tilemap(dpr, zoom):
    """Sized up to the next whole logical pixel — never short, or the last
    column of the tilemap would be clipped off the right edge."""
    c = _canvas_at(dpr)
    c.set_zoom(zoom)
    for got, want, axis in ((c.width() * dpr, 64 * zoom, 'width'),
                            (c.height() * dpr, 48 * zoom, 'height')):
        assert got >= want, f'{axis} clips the tilemap: {got} < {want}'
        assert got - want < dpr + 0.5, (
            f'{axis} wastes {got - want:.2f} real pixels of empty space')


def test_zoom_is_clamped_to_the_editor_range():
    c = _canvas_at(1.0)
    c.set_zoom(0)
    assert c.zoom() == 1
    c.set_zoom(99)
    assert c.zoom() == 8


def test_smooth_scaling_stays_off_so_pixel_art_stays_sharp():
    """Nearest-neighbour only. Painting into an image with a scaled device
    pixel ratio must leave the one red source pixel a solid block of real
    pixels with no blended edge."""
    dpr = 2.0
    c = _canvas_at(dpr, 8, 8)
    c.set_zoom(2)
    c.set_show_grid(False)
    target = QImage(round(c.width() * dpr), round(c.height() * dpr),
                    QImage.Format.Format_ARGB32)
    target.setDevicePixelRatio(dpr)
    target.fill(QColor(0, 0, 0).rgb())
    c.render(target)
    reds = sum(1 for y in range(target.height())
               for x in range(target.width())
               if QColor(target.pixel(x, y)) == QColor(255, 0, 0))
    assert reds == 4, (
        'one source pixel at zoom 2 should be a 2x2 block of 4 real pixels, '
        f'got {reds} pure-red pixels (blending means smoothing is on)')


# -- 2. the wheel -----------------------------------------------------------

def test_bare_wheel_over_the_canvas_never_changes_zoom():
    c = _canvas_at(1.0)
    c.set_zoom(3)
    for _ in range(5):
        QApplication.sendEvent(c, _wheel(c, ctrl=False, up=True))
    assert c.zoom() == 3, 'scrolling the view changed the zoom'


def test_bare_wheel_is_left_for_the_scroll_area_to_handle():
    """The other half of the rule: a bare wheel must still SCROLL. The canvas
    sits in a QScrollArea, which only sees the event if the canvas declines
    it."""
    c = _canvas_at(1.0)
    ev = _wheel(c, ctrl=False, up=True)
    QApplication.sendEvent(c, ev)
    assert not ev.isAccepted(), (
        'the canvas swallowed a plain wheel event, so the view cannot scroll')


def test_ctrl_wheel_over_the_canvas_zooms():
    c = _canvas_at(1.0)
    c.set_zoom(3)
    QApplication.sendEvent(c, _wheel(c, ctrl=True, up=True))
    assert c.zoom() == 4
    QApplication.sendEvent(c, _wheel(c, ctrl=True, up=False))
    QApplication.sendEvent(c, _wheel(c, ctrl=True, up=False))
    assert c.zoom() == 2


def test_ctrl_wheel_stops_at_the_ends_of_the_range():
    c = _canvas_at(1.0)
    c.set_zoom(8)
    QApplication.sendEvent(c, _wheel(c, ctrl=True, up=True))
    assert c.zoom() == 8
    c.set_zoom(1)
    QApplication.sendEvent(c, _wheel(c, ctrl=True, up=False))
    assert c.zoom() == 1


# -- 3. the tab: spinner sync, and no spin box moves on the wheel -----------

@pytest.fixture
def tab():
    t = TilemapEditorTab()
    yield t
    t.deleteLater()


def test_ctrl_wheel_moves_the_toolbar_zoom_box_too(tab):
    tab._zoom_spin.setValue(3)
    assert tab._canvas.zoom() == 3
    QApplication.sendEvent(tab._canvas, _wheel(tab._canvas, ctrl=True, up=True))
    assert tab._canvas.zoom() == 4
    assert tab._zoom_spin.value() == 4, (
        'Ctrl+wheel zoomed the canvas but the Zoom box still reads '
        f'{tab._zoom_spin.value()}')


def test_the_zoom_box_still_drives_the_canvas(tab):
    tab._zoom_spin.setValue(6)
    assert tab._canvas.zoom() == 6


def test_no_spin_box_on_the_tab_changes_on_a_bare_wheel(tab):
    """The project rule: the wheel never commits a value. The Tilemap Editor
    relied entirely on the unified main window's sweep, so a tab built on its
    own -- or reached before that sweep ran -- was unprotected."""
    boxes = tab.findChildren(QSpinBox)
    assert boxes, 'expected the Tilemap Editor to have spin boxes'
    before = {id(b): b.value() for b in boxes}
    moved = []
    for b in boxes:
        for _ in range(3):
            QApplication.sendEvent(b, _wheel(b, ctrl=False, up=True))
        if b.value() != before[id(b)]:
            moved.append((b.objectName() or b.toolTip()[:40] or 'unnamed',
                          before[id(b)], b.value()))
    assert not moved, f'the wheel changed spin box values: {moved}'


# -- 4. dump the tilemap to a plain PNG -------------------------------------

def test_dump_writes_an_unindexed_png_at_1to1(tab, tmp_path, monkeypatch):
    out = tmp_path / 'dumped.png'
    tab._canvas._rendered = _test_image(96, 64)
    tab._canvas.set_zoom(5)          # on-screen zoom must not affect the dump
    monkeypatch.setattr(
        QFileDialog, 'getSaveFileName',
        staticmethod(lambda *a, **k: (str(out), 'PNG image (*.png)')))
    tab._on_dump_png()
    assert out.exists(), 'no PNG was written'
    w, h, depth, colour_type = _png_header(str(out))
    assert (w, h) == (96, 64), f'dump is {w}x{h}, expected the 1:1 96x64'
    assert colour_type != 3, 'the dump is a paletted PNG; it must be RGBA'
    assert colour_type == 6, (
        f'expected PNG colour type 6 (RGBA), got {colour_type}')
    assert depth == 8


def test_dump_default_filename_comes_from_the_tilemap(tab, tmp_path,
                                                      monkeypatch):
    class _Map:
        source_path = str(tmp_path / 'graphics' / 'some_screen.bin')
        width, height = 4, 4
    tab._tilemap = _Map()
    tab._canvas._rendered = _test_image(32, 32)
    seen = {}

    def _fake(parent, title, start, filt):
        seen['start'] = start
        return ('', '')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(_fake))
    tab._on_dump_png()
    assert os.path.basename(seen['start']) == 'some_screen.png', (
        f"default dump name was {seen['start']!r}")


def test_dump_never_defaults_into_the_game_source_tree(tab, tmp_path,
                                                       monkeypatch):
    """A dump is the user's file, not an edit to the project. The dialog must
    not open pointed at the game tree."""
    game = tmp_path / 'pokefirered'
    (game / 'graphics').mkdir(parents=True)
    tab._project_dir = str(game)

    class _Map:
        source_path = str(game / 'graphics' / 'thing.bin')
        width, height = 4, 4
    tab._tilemap = _Map()
    tab._canvas._rendered = _test_image(32, 32)
    seen = {}

    def _fake(parent, title, start, filt):
        seen['start'] = start
        return ('', '')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(_fake))
    tab._on_dump_png()
    assert not os.path.dirname(seen['start']).startswith(str(game)), (
        f"the dump dialog opened inside the project: {seen['start']!r}")


def test_dump_button_is_disabled_until_a_tilemap_is_open(tab):
    assert not tab._btn_dump_png.isEnabled()
