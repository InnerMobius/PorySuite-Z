"""Characters whose whole sheet is two frames, 32x32 ones included.

The Frame Size check used to read the animation saved on disk, so a sprite
just switched to a two-frame loop was still told its old walk animation needed
more frames; Import Manually cancelled for the same reason.
"""
from __future__ import annotations

import os
import re

from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from core.overworld_rename import GFX
from tests.test_overworld_reload_keeps_edits import NEW, pytestmark, tab  # noqa: F401

LOOP2 = 'sAnimTable_Loop2Sequential'
D = 'src/data/object_events/'


def _sheet(w, h):
    img = QImage(w, h, QImage.Format.Format_Indexed8)
    img.setColorTable([0xFF000000 | r << 16 | g << 8 | b for r, g, b in NEW])
    for y in range(h):
        for x in range(w):
            img.setPixel(x, y, (x // 8 + y) % 16)
    return img


def _read(tab, name):
    with open(os.path.join(tab._project_root, name), encoding='utf-8') as f:
        return f.read()


def _block(text, name):
    return re.search(re.escape(name) + r'(?!\w)[^;]*?\};', text, re.S).group(0)


def _frames(tab, info):
    t = _block(_read(tab, D + 'object_event_pic_tables.h'), 'sPicTable_' + info)
    return [tuple(map(int, m)) for m in
            re.findall(r'\w+, (\d+), (\d+), (\d+)\)', t)]


def _info(tab, info):
    return _block(_read(tab, D + 'object_event_graphics_info.h'),
                  'gObjectEventGraphicsInfo_' + info + ' =')


def _pick_anim(tab, table):
    i = tab._detail_anim_combo.findData(table)
    assert i >= 0, 'the Animation box does not offer it'
    tab._detail_anim_combo.setCurrentIndex(i)


def _answer(monkeypatch, button, log=None):
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: (log.append(a[2]) if log is not None else None,
                         button)[1]))


def _puff(tab):
    """A two-frame 32x32 sheet on a sprite with a hand-arranged 16x16 table."""
    e = tab._all_sprites[GFX + 'JIGGLYPUFF']
    assert _sheet(64, 32).save(e.png_path)
    tab._on_sprite_clicked(e)
    return e


def test_the_hint_names_the_animation_to_pick(tab):
    _puff(tab)
    tab._frame_w_spin.setValue(32)
    tab._frame_h_spin.setValue(32)
    assert 'Pick "Generic Loop · 2 frames"' in tab._frame_hint_lbl.text()
    _pick_anim(tab, LOOP2)
    assert 'Save will ask' in tab._frame_hint_lbl.text()


def test_two_frame_32x32_saves(tab, monkeypatch):
    e = _puff(tab)
    before = _read(tab, D + 'object_event_pic_tables.h')
    old = _block(before, 'sPicTable_Jigglypuff')
    _pick_anim(tab, LOOP2)
    tab._frame_w_spin.setValue(32)
    tab._frame_h_spin.setValue(32)
    asked = []
    _answer(monkeypatch, QMessageBox.StandardButton.Yes, asked)
    ok, errors = tab.flush_to_disk()
    assert ok and not errors and not tab.has_unsaved_changes()
    assert len(asked) == 1
    assert _frames(tab, 'Jigglypuff') == [(4, 4, 0), (4, 4, 1)]
    info = _info(tab, 'Jigglypuff')
    for want in ('.size = 512', '.width = 32', '.height = 32',
                 'gObjectEventBaseOam_32x32', '.anims = ' + LOOP2):
        assert want in info
    assert '-mwidth 4 -mheight 4' in _read(
        tab, 'spritesheet_rules.mk').split('/jigglypuff.4bpp', 1)[1][:90]
    # Nobody else's frame order moved.
    after = _read(tab, D + 'object_event_pic_tables.h')
    assert after.replace(_block(after, 'sPicTable_Jigglypuff'), old) == before
    tab.load(tab._project_root)
    e = tab._all_sprites[GFX + 'JIGGLYPUFF']
    assert (e.width, e.height, e.anim_table) == (32, 32, LOOP2)


def test_answering_no_keeps_the_old_frame_order(tab, monkeypatch):
    _puff(tab)
    before = _read(tab, D + 'object_event_pic_tables.h')
    _pick_anim(tab, LOOP2)
    tab._frame_w_spin.setValue(32)
    tab._frame_h_spin.setValue(32)
    _answer(monkeypatch, QMessageBox.StandardButton.No)
    _ok, errors = tab.flush_to_disk()
    assert errors and tab._pending_geometry[GFX + 'JIGGLYPUFF'] == (32, 32)
    assert _read(tab, D + 'object_event_pic_tables.h') == before


def _import(tab, monkeypatch, img):
    import ui.dialogs.manual_palette_pick_dialog as dlg
    path = tab._current_sprite.png_path
    _answer(monkeypatch, QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(
        lambda *a, **k: (path, '')))
    monkeypatch.setattr(dlg, 'import_image_manually_from_path',
                        lambda *a, **k: (list(NEW), img))
    tab._import_palette_from_png_manual()


def test_importing_two_frames_over_a_walker(tab, monkeypatch):
    warned = []
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(
        lambda *a, **k: warned.append(a[2])))
    tab._on_sprite_clicked(tab._all_sprites[GFX + 'BOY'])
    walk = _info(tab, 'Boy')
    _import(tab, monkeypatch, _sheet(32, 32))
    assert warned and _info(tab, 'Boy') == walk      # still a walker: refused

    warned.clear()
    _pick_anim(tab, LOOP2)
    _import(tab, monkeypatch, _sheet(64, 32))
    assert not warned
    # Picture, size, frame table and animation are on disk together.
    assert _frames(tab, 'Boy') == [(4, 4, 0), (4, 4, 1)]
    info = _info(tab, 'Boy')
    assert '.width = 32' in info and '.anims = ' + LOOP2 in info
    assert GFX + 'BOY' not in tab._anim_dirty


def test_a_saved_loop_does_not_resize_the_next_import(tab):
    tab._on_sprite_clicked(tab._all_sprites[GFX + 'BOY'])
    assert tab._picked_loop_frames(GFX + 'BOY', LOOP2) == 0
    assert tab._resize_target_for_dims(64, 32, 16, 32) == (16, 32)
    assert tab._resize_target_for_dims(64, 32, 16, 32, 2) == (32, 32)
