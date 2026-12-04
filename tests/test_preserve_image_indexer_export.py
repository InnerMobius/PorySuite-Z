"""The Image Indexer's "save both" export must not silently replace files.

`_export_both` asks only for a FOLDER (no overwrite warning), defaults to the
source image's own folder, and writes ``<name>.pal`` there -- which is where
a sprite's own palette lives (``boy.png`` next to ``boy.pal``). It replaced
that palette without asking, cut to 16 colours.
"""
from __future__ import annotations

import os
import types

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def _fake_tab(src):
    img = QImage(8, 8, QImage.Format.Format_Indexed8)
    img.setColorTable([0xFF000000 | (i * 0x101010) for i in range(16)])
    img.fill(1)
    status = types.SimpleNamespace(text=None)
    status.setText = lambda t: setattr(status, 'text', t)
    return types.SimpleNamespace(
        _indexed_img=img, _palette=[(i * 16, i * 16, i * 16) for i in range(16)],
        _source_path=str(src), _pal_status=status)


def test_existing_palette_is_not_replaced_without_asking(qapp, tmp_path, monkeypatch):
    from ui.image_indexer_tab import ImageIndexerWidget
    src = tmp_path / 'boy.png'
    src.write_bytes(b'not read')
    pal = tmp_path / 'boy.pal'
    original = b'JASC-PAL\r\n0100\r\n2\r\n255 255 255\r\n1 2 3\r\n'
    pal.write_bytes(original)
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory',
                        staticmethod(lambda *a, **k: str(tmp_path)))
    asked = []
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: (asked.append(a), QMessageBox.StandardButton.No)[1]))

    ImageIndexerWidget._export_both(_fake_tab(src))

    assert asked, 'it did not ask before replacing boy.pal'
    assert pal.read_bytes() == original
    assert not (tmp_path / 'boy_indexed.png').exists()


def test_a_fresh_folder_is_written_without_a_question(qapp, tmp_path, monkeypatch):
    from ui.image_indexer_tab import ImageIndexerWidget
    src = tmp_path / 'art' / 'tree.png'
    out = tmp_path / 'out'
    out.mkdir()
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory',
                        staticmethod(lambda *a, **k: str(out)))
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: pytest.fail('asked with nothing to replace')))
    ImageIndexerWidget._export_both(_fake_tab(src))
    assert (out / 'tree.pal').is_file() and (out / 'tree_indexed.png').is_file()


def test_trainer_back_bake_leaves_a_non_indexed_png_alone(qapp, tmp_path):
    """The trainer back-pic palette save used to convertToFormat(Indexed8) a
    full-colour PNG -- quantising it into an unrelated colour table -- and
    then stamp the palette on, recolouring the art (the rule the Graphics tab
    follows since BUGS.md 2026-10-29: report it, leave the file alone)."""
    from ui.trainer_back_sprite_tab import TrainerBackSpriteTab
    png = tmp_path / 'custom_back_pic.png'
    img = QImage(16, 16, QImage.Format.Format_RGB32)
    img.fill(0xFF3060A0)
    assert img.save(str(png), 'PNG')
    before = png.read_bytes()
    pal = tmp_path / 'custom_back_pic.pal'
    fake = types.SimpleNamespace(
        _palette_dirty={'TRAINER_BACK_PIC_CUSTOM'}, _sprite_png_dirty=set(),
        _by_const={'TRAINER_BACK_PIC_CUSTOM': types.SimpleNamespace(
            pal_path=str(pal), png_path=str(png))},
        _palettes={'TRAINER_BACK_PIC_CUSTOM': [(8 * i, 0, 0) for i in range(16)]},
        _sprite_imgs={}, _cards={}, _current=None,
        _dirty_dot=types.SimpleNamespace(hide=lambda: None))
    ok, errors = TrainerBackSpriteTab.flush_to_disk(fake)
    assert png.read_bytes() == before
    assert any('not an indexed PNG' in e for e in errors)
