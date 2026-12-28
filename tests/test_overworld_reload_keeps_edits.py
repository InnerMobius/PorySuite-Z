"""A reload the Overworld tab starts itself must not drop unsaved work.

Import Manually wrote the new picture, staged its palette, then reloaded the
tab, which threw the palette away (the picture was then drawn with the old
one) along with every rename waiting for Save. F5 still discards.
"""
from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QFileDialog, QMessageBox)

_APP = QApplication.instance() or QApplication([])

from core.overworld_palette_io import read_palette_pair  # noqa: E402
from core.overworld_rename import GFX, Rename  # noqa: E402

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
BRUNO, BROCK = GFX + 'BRUNO', GFX + 'BROCK'

pytestmark = pytest.mark.skipif(
    not os.path.isdir(os.path.join(REF, 'src', 'data', 'object_events')),
    reason='needs the read-only vanilla reference')


@pytest.fixture
def tab(tmp_path):
    root = tmp_path / 'game'
    for sub in ('src', 'include', 'data', 'graphics/object_events'):
        shutil.copytree(os.path.join(REF, sub), root / sub)
    for f in ('Makefile', 'spritesheet_rules.mk'):
        shutil.copyfile(os.path.join(REF, f), root / f)
    from core.sprite_palette_bus import get_bus
    from ui.overworld_graphics_tab import OverworldGraphicsTab
    get_bus().clear()
    t = OverworldGraphicsTab()
    t.load(str(root))
    yield t
    get_bus().clear()


NEW = [(112, 192, 160)] + [(i * 16, 248 - i * 16, 8 * i) for i in range(1, 16)]


def _import(tab, monkeypatch, gfx):
    """Import Manually a same-size picture with its own colours."""
    entry = tab._all_sprites[gfx]
    tab._on_sprite_clicked(entry)
    old = QImage(entry.png_path)
    img = QImage(old.width(), old.height(), QImage.Format.Format_Indexed8)
    img.setColorTable([0xFF000000 | r << 16 | g << 8 | b for r, g, b in NEW])
    for y in range(img.height()):
        for x in range(img.width()):
            img.setPixel(x, y, (x // 8 + y) % 16)
    import ui.dialogs.manual_palette_pick_dialog as dlg
    # Stock sprites share palettes; the import asks before changing one.
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(
        lambda *a, **k: (entry.png_path, '')))
    monkeypatch.setattr(dlg, 'import_image_manually_from_path',
                        lambda *a, **k: (list(NEW), img))
    reloads = []
    real = tab.load
    monkeypatch.setattr(tab, 'load',
                        lambda *a, **k: (reloads.append(1), real(*a, **k)))
    tab._import_palette_from_png_manual()
    monkeypatch.setattr(tab, 'load', real)
    assert reloads, 'the import no longer reloads; this test proves nothing'


def _gba(colors):
    """What the game sees: the palette writer keeps a file's own spelling of
    a colour that is the same GBA colour."""
    return [tuple(v >> 3 for v in c) for c in colors]


def _on_disk(tab, gfx):
    e = tab._all_sprites[gfx]
    pal = read_palette_pair(tab._gbapal_paths[e.palette_tag])
    ct = [((c >> 16) & 255, (c >> 8) & 255, c & 255)
          for c in QImage(e.png_path).colorTable()[:16]]
    return pal, ct


def test_an_imported_picture_keeps_its_palette(tab, monkeypatch):
    _import(tab, monkeypatch, BRUNO)
    # Picture and palette land together: closing without saving must not
    # leave the new picture on the old colours.
    pal, ct = _on_disk(tab, BRUNO)
    assert _gba(pal) == _gba(ct) == _gba(NEW)
    ok, errors = tab.flush_to_disk()
    assert ok and not errors and not tab.has_unsaved_changes()
    from core.sprite_palette_bus import get_bus
    get_bus().clear()                                   # what a refresh does
    tab.load(tab._project_root)
    assert _gba(tab._get_palette_for_sprite(
        tab._all_sprites[BRUNO])) == _gba(NEW)


def test_an_import_keeps_everything_else_that_is_unsaved(tab, monkeypatch):
    tab.restore_staged_renames(([Rename('BRUNO', 'KALO')], True))
    brock = tab._all_sprites[BROCK]
    mine = [(8 * i, 8 * i, 8 * i) for i in range(16)]
    tab._palettes[brock.palette_tag] = list(mine)
    tab._palette_dirty.add(brock.palette_tag)
    tab._sprite_imgs[BROCK] = QImage(brock.png_path).mirrored(True, False)
    tab._sprite_png_dirty.add(BROCK)
    brock.anim_table = 'sAnimTable_Inanimate'
    tab._anim_dirty.add(BROCK)
    tab._geometry_dirty.add(BROCK)
    tab._pending_geometry[BROCK] = (32, 32)
    tab._footprints[BROCK] = fp = object()
    tab._footprint_dirty.add(BROCK)
    tab._fe_tab._palette_dirty.add('effect')
    _import(tab, monkeypatch, BRUNO)
    assert tab.take_staged_renames() == ([Rename('BRUNO', 'KALO')], True)
    assert tab._palettes[brock.palette_tag] == mine
    assert brock.palette_tag in tab._palette_dirty
    assert BROCK in tab._sprite_png_dirty and BROCK in tab._sprite_imgs
    assert tab._all_sprites[BROCK].anim_table == 'sAnimTable_Inanimate'
    assert tab._anim_dirty == {BROCK}
    assert tab._pending_geometry == {BROCK: (32, 32)}
    assert tab._geometry_dirty == {BROCK}
    assert tab._footprints[BROCK] is fp and tab._footprint_dirty == {BROCK}
    assert 'effect' in tab._fe_tab._palette_dirty


def test_an_old_unsaved_picture_does_not_overwrite_the_import(
        tab, monkeypatch):
    entry = tab._all_sprites[BRUNO]
    tab._sprite_imgs[BRUNO] = QImage(entry.png_path)
    tab._sprite_png_dirty.add(BRUNO)
    _import(tab, monkeypatch, BRUNO)
    imported = open(entry.png_path, 'rb').read()
    tab.flush_to_disk()
    assert QImage(entry.png_path) == QImage.fromData(imported)


def test_edits_of_a_sprite_that_is_gone_are_dropped(tab):
    from core.overworld_sprite_creator import delete_overworld_sprite
    entry = tab._all_sprites[BRUNO]
    tab._palette_dirty.add('OBJ_EVENT_PAL_TAG_GONE')
    tab._palettes['OBJ_EVENT_PAL_TAG_GONE'] = list(NEW)
    tab._anim_dirty.add(BRUNO)
    tab.restore_staged_renames(
        ([Rename('BRUNO', 'KALO'), Rename('BROCK', 'PEWTER')], False))
    ok, _applied, errors = delete_overworld_sprite(
        tab._project_root, entry.info_name, delete_files=True)
    assert ok and not errors
    tab._reload_keeping_edits()
    assert tab.take_staged_renames()[0] == [Rename('BROCK', 'PEWTER')]
    assert not tab.has_unsaved_changes()


def test_f5_still_discards(tab):
    tab.restore_staged_renames(([Rename('BRUNO', 'KALO')], False))
    tab._palette_dirty.add(tab._all_sprites[BRUNO].palette_tag)
    tab.load(tab._project_root)
    assert not tab.has_unsaved_changes()
