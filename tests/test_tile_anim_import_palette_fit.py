"""Add Frame / Replace Frame match an RGB image onto a palette that holds
its colours, not onto whichever palette happens to be on screen.

A ported water animation (plain RGB .bmp frames, water colours) was added
while the editor showed the tileset's palette 0. Every pixel was snapped to
the nearest palette-0 colour: grey-green water became flat grass green and
the light-blue ripples faint dots, so the frames looked blank. The first
frame, added another way, was right — and was then SHOWN in palette 0 too,
because an animation with no palette hint always opened in slot 0.

Uses a copy of the read-only vanilla reference; nothing is written outside
tmp_path.
"""
from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage, qRgb  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'

pytestmark = pytest.mark.skipif(
    not os.path.isdir(os.path.join(REF, 'data', 'tilesets', 'primary',
                                   'general')),
    reason='needs the read-only vanilla reference')


@pytest.fixture()
def viewer(tmp_path):
    (tmp_path / 'src').mkdir()
    shutil.copy2(os.path.join(REF, 'src', 'tileset_anims.c'),
                 tmp_path / 'src' / 'tileset_anims.c')
    shutil.copytree(os.path.join(REF, 'src', 'data', 'tilesets'),
                    tmp_path / 'src' / 'data' / 'tilesets')
    shutil.copytree(os.path.join(REF, 'data', 'tilesets', 'primary', 'general'),
                    tmp_path / 'data' / 'tilesets' / 'primary' / 'general')
    from ui.tile_anim_viewer import TileAnimEditorWidget
    w = TileAnimEditorWidget()
    w.set_project(str(tmp_path))
    assert w._current_anim is not None
    return w


def _q(c):
    return tuple(v & 0xF8 for v in c)


def _other_slot(w):
    """A tileset palette with colours the palette on screen lacks."""
    shown = {_q(c) for c in w._palette_colors}
    for i, pal in enumerate(w._all_palettes):
        extra = [c for c in pal[1:] if _q(c) not in shown and c != (0, 0, 0)]
        if len(extra) >= 2:
            return i, extra[:2]
    pytest.skip('vanilla general has no such palette')


def _rgb_image(path, a, b):
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    for y in range(8):
        for x in range(8):
            c = b if (x + y) % 3 == 0 else a
            img.setPixel(x, y, qRgb(*c))
    assert img.save(str(path))
    return img


def _rendered(dest, pal):
    out = QImage(str(dest))
    assert out.format() == QImage.Format.Format_Indexed8
    return {_q(pal[out.pixelIndex(x, y)])
            for y in range(8) for x in range(8)}


def test_colours_from_another_tileset_palette_keep_their_colours(viewer,
                                                                 tmp_path):
    slot, (a, b) = _other_slot(viewer)
    src = tmp_path / 'frame.bmp'
    _rgb_image(src, a, b)
    dest = tmp_path / 'out.png'
    assert viewer._write_frame_from_source(str(src), str(dest)) is True
    assert _rendered(dest, viewer._all_palettes[slot]) == {_q(a), _q(b)}


def test_a_pal_file_beside_the_image_is_used(viewer, tmp_path):
    a, b = (8, 8, 248), (248, 248, 8)    # in no vanilla general palette
    pal = [(248, 0, 248)] + [(0, 0, 0)] * 15
    pal[3], pal[9] = a, b
    src = tmp_path / 'frame.bmp'
    _rgb_image(src, a, b)
    (tmp_path / 'frame.pal').write_bytes(
        b''.join(bytes((r, g, bl, 0)) for (r, g, bl) in pal))
    dest = tmp_path / 'out.png'
    assert viewer._write_frame_from_source(str(src), str(dest)) is True
    assert _rendered(dest, pal) == {_q(a), _q(b)}


def test_no_fitting_palette_asks_before_approximating(viewer, tmp_path,
                                                      monkeypatch):
    src = tmp_path / 'frame.bmp'
    _rgb_image(src, (8, 8, 248), (248, 248, 8))
    dest = tmp_path / 'out.png'
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: asked.append(1) or QMessageBox.StandardButton.No))
    assert viewer._write_frame_from_source(str(src), str(dest)) is None
    assert asked and not dest.exists()
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    assert viewer._write_frame_from_source(str(src), str(dest)) is True
    assert dest.exists()


def test_an_animation_opens_in_the_palette_its_frames_were_drawn_with(
        viewer):
    slot, _ = _other_slot(viewer)
    img = QImage(8, 8, QImage.Format.Format_Indexed8)
    img.setColorTable([qRgb(*c) for c in viewer._all_palettes[slot]])
    img.fill(1)
    viewer._frame_images = [img]
    assert viewer._slot_matching_frames() == slot
    viewer._frame_images = []
    assert viewer._slot_matching_frames() == 0
