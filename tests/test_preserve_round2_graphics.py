"""Round 2 preserve audit — overworld frame tables, palette bakes on
non-indexed PNGs, and tile-animation palette edits.

G4-a  `normalize_pic_table` / `replace_sprite_sheet` rewrote a sprite's frame
      table as 0..N-1 whenever they ran, wiping hand-arranged tables: vanilla
      Jigglypuff's 3-picture sheet feeds a 9-slot repeating table that
      sAnimTable_Standard walks through (shrinking it to 3 made the animation
      read past the table); RedNormal borrows gObjectEventPic_RedSurfRun
      pictures. Now a hand-arranged table is kept, a change that would break
      it is refused before anything is written, and a rebuild happens only
      when the user chooses it.
G4-b  The overworld / field-effect palette bakes converted a non-indexed PNG
      with convertToFormat(Indexed8) — an invented colour table — and then
      stamped the palette on it, recolouring the art. Now the PNG is left
      alone, the palette is still saved to the .pal, and the user is told to
      index it with the Image Indexer.
G4-c  The tile-animation editor wrote every frame PNG and the tileset .pal on
      each swatch edit, so neither Save nor F5 could undo it. Now edits are
      staged, written on Save, and dropped by load() (F5).

Uses copies of the read-only vanilla reference; nothing is written outside
tmp_path.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage, qRgb  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
OE = os.path.join('src', 'data', 'object_events')
PICS = os.path.join('graphics', 'object_events', 'pics')

pytestmark = pytest.mark.skipif(
    not os.path.isdir(os.path.join(REF, OE)),
    reason='needs the read-only vanilla reference')


def _sha(path) -> str:
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _tree_hashes(root) -> dict:
    out = {}
    for dp, _dn, fns in os.walk(root):
        for fn in fns:
            p = os.path.join(dp, fn)
            out[os.path.relpath(p, root)] = _sha(p)
    return out


def _table(proj, name) -> str:
    text = (proj / OE / 'object_event_pic_tables.h').read_text(encoding='utf-8')
    m = re.search(re.escape(name) + r'\[\]\s*=\s*\{[^}]*\};', text)
    return m.group(0)


@pytest.fixture()
def ow_proj(tmp_path):
    shutil.copytree(os.path.join(REF, OE), tmp_path / OE)
    for sub in ('people', 'pokemon'):
        shutil.copytree(os.path.join(REF, PICS, sub), tmp_path / PICS / sub)
    return tmp_path


def _sheet(path, w, h, colours=3):
    """An indexed sheet of w x h (pixels cycle through `colours` slots)."""
    img = QImage(w, h, QImage.Format.Format_Indexed8)
    img.setColorTable([qRgb(i * 16, 255 - i * 16, i * 8) for i in range(16)])
    for y in range(h):
        for x in range(w):
            img.setPixel(x, y, (x + y) % colours)
    assert img.save(str(path), 'PNG')


# ── G4-a: frame tables ────────────────────────────────────────────────────

def test_same_size_reimport_keeps_jigglypuffs_repeating_table(ow_proj):
    """Old code rewrote sPicTable_Jigglypuff to 3 entries (0,1,2) while
    sAnimTable_Standard still reads slots 0-8."""
    from core.overworld_sprite_creator import normalize_pic_table
    before = (ow_proj / OE / 'object_event_pic_tables.h').read_bytes()
    ok, _applied, errors = normalize_pic_table(str(ow_proj), 'Jigglypuff')
    assert ok, errors
    assert (ow_proj / OE / 'object_event_pic_tables.h').read_bytes() == before


def test_walker_art_over_a_repeating_table_is_kept_unless_rebuild_chosen(ow_proj):
    """The OLD_MAN_2 case: a 10-picture walker over a repeating table with a
    borrowed OldWoman frame. Kept by default; rebuilt only on request."""
    from core.overworld_sprite_creator import normalize_pic_table
    _sheet(ow_proj / PICS / 'people' / 'old_man_2.png', 160, 32)
    before = _table(ow_proj, 'sPicTable_OldMan2')
    ok, _a, errors = normalize_pic_table(str(ow_proj), 'OldMan2')
    assert ok, errors
    assert _table(ow_proj, 'sPicTable_OldMan2') == before
    assert 'gObjectEventPic_OldWoman' in before

    ok, _a, errors = normalize_pic_table(
        str(ow_proj), 'OldMan2', old_frames=9, rebuild=True)
    assert ok, errors
    after = _table(ow_proj, 'sPicTable_OldMan2')
    assert after.count('overworld_frame(') == 10
    for i in range(10):
        assert f'overworld_frame(gObjectEventPic_OldMan2, 2, 4, {i}),' in after
    assert 'OldWoman' not in after


def test_resize_that_would_break_borrowed_frames_is_refused_untouched(ow_proj):
    """RedNormal's slots 9-13 show RedSurfRun pictures at 16x32. A 32x32
    resize used to rebuild the table 0..N-1 (dropping them). Now it is
    refused before ANY file is written."""
    from core.overworld_sprite_creator import replace_sprite_sheet
    new_png = ow_proj / 'new_red.png'
    _sheet(new_png, 288, 32)                       # 9 pictures of 32x32
    before = _tree_hashes(ow_proj / OE)
    png_before = _sha(ow_proj / PICS / 'people' / 'red_normal.png')
    ok, _applied, errors = replace_sprite_sheet(
        str(ow_proj), 'RedNormal', str(new_png), 32, 32)
    assert not ok
    assert any('RedSurfRun' in e for e in errors), errors
    assert _tree_hashes(ow_proj / OE) == before
    assert _sha(ow_proj / PICS / 'people' / 'red_normal.png') == png_before


def test_shrinking_below_the_animation_is_refused(ow_proj):
    """sPicTable_Boy is plain (0..9) and sAnimTable_Standard reads more than
    3 slots. A 3-picture sheet used to cut the table to 3 entries."""
    from core.overworld_sprite_creator import replace_sprite_sheet
    new_png = ow_proj / 'three.png'
    _sheet(new_png, 48, 32)
    before = _tree_hashes(ow_proj / OE)
    ok, _applied, errors = replace_sprite_sheet(
        str(ow_proj), 'Boy', str(new_png), 16, 32)
    assert not ok
    assert any('sAnimTable_Standard' in e and 'uses frame slots 0-' in e
               for e in errors), errors
    assert _tree_hashes(ow_proj / OE) == before


def test_resize_of_a_repeating_table_only_changes_its_tile_size(ow_proj):
    """Jigglypuff 16x16 -> 16x32 with a 3-picture sheet: the repeats survive;
    only the own entries' tile size changes, in place, and no other table."""
    from core.overworld_sprite_creator import replace_sprite_sheet
    path = ow_proj / OE / 'object_event_pic_tables.h'
    old_text = path.read_text(encoding='utf-8')
    old_block = _table(ow_proj, 'sPicTable_Jigglypuff')
    new_png = ow_proj / 'tall.png'
    _sheet(new_png, 48, 32)
    ok, _applied, errors = replace_sprite_sheet(
        str(ow_proj), 'Jigglypuff', str(new_png), 16, 32)
    assert ok, errors
    expect = old_text.replace(
        old_block, old_block.replace('gObjectEventPic_Jigglypuff, 2, 2,',
                                     'gObjectEventPic_Jigglypuff, 2, 4,'))
    assert path.read_text(encoding='utf-8') == expect


def test_plain_table_still_follows_a_new_sheet(ow_proj):
    """Non-destructive part of the old rule kept: a plain 0..N-1 table is
    rebuilt when the picture count grows (Boy: 10 -> 12 pictures)."""
    from core.overworld_sprite_creator import normalize_pic_table
    _sheet(ow_proj / PICS / 'people' / 'boy.png', 192, 32)
    ok, _a, errors = normalize_pic_table(str(ow_proj), 'Boy')
    assert ok, errors
    after = _table(ow_proj, 'sPicTable_Boy')
    assert after.count('overworld_frame(') == 12


# ── G4-b: palette bake on a non-indexed PNG ───────────────────────────────

def _rgb_png(path):
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    for y in range(8):
        for x in range(8):
            img.setPixel(x, y, [qRgb(255, 0, 0), qRgb(0, 255, 0),
                                qRgb(0, 0, 255)][(x + y) % 3])
    assert img.save(str(path), 'PNG')


def test_overworld_save_keeps_a_non_indexed_png_and_saves_the_palette(tmp_path):
    from ui.overworld_graphics_tab import OverworldGraphicsTab, SpriteEntry
    from ui.palette_utils import read_jasc_pal
    png = tmp_path / 'sprite.png'
    _rgb_png(png)
    png_before = _sha(png)
    pal, gbapal = tmp_path / 'npc.pal', tmp_path / 'npc.gbapal'
    colours = [(8 * i, 8 * i, 8 * i) for i in range(16)]
    tab = OverworldGraphicsTab()
    tab._project_root = str(tmp_path)
    tab._palette_dirty = {'TAG'}
    tab._pal_paths = {'TAG': str(pal)}
    tab._gbapal_paths = {'TAG': str(gbapal)}
    tab._palettes = {'TAG': colours}
    tab._all_sprites = {'OBJ_EVENT_GFX_X': SpriteEntry(
        gfx_const='OBJ_EVENT_GFX_X', info_name='X', png_path=str(png),
        category='people', palette_tag='TAG', width=8, height=8,
        inanimate=False, anim_table='')}
    _ok, errors = tab.flush_to_disk()
    assert _sha(png) == png_before
    assert read_jasc_pal(str(pal)) == colours
    assert any('not an indexed' in e and 'Image Indexer' in e for e in errors), errors


def test_field_effect_save_keeps_a_non_indexed_png_and_saves_the_palette(tmp_path):
    from ui.overworld_graphics_tab import FieldEffectSpritesTab, FieldEffectEntry
    from ui.palette_utils import read_jasc_pal
    png, pal = tmp_path / 'fx.png', tmp_path / 'fx.pal'
    _rgb_png(png)
    png_before = _sha(png)
    colours = [(8 * i, 0, 8 * i) for i in range(16)]
    tab = FieldEffectSpritesTab()
    tab._project_root = str(tmp_path)
    entry = FieldEffectEntry('fx', str(png), str(pal), 'field_effects')
    tab._entries = [entry]
    key = tab._bus_key(entry)
    tab._palette_dirty = {key}
    tab._palettes = {key: colours}
    _ok, errors = tab.flush_to_disk()
    assert _sha(png) == png_before
    assert read_jasc_pal(str(pal)) == colours
    assert key not in tab._palette_dirty        # the edit is saved in the .pal
    assert any('not an indexed' in e and 'Image Indexer' in e for e in errors), errors


# ── G4-c: tile-animation palette edits are staged ─────────────────────────

@pytest.fixture()
def anim_proj(tmp_path):
    (tmp_path / 'src').mkdir()
    shutil.copy2(os.path.join(REF, 'src', 'tileset_anims.c'),
                 tmp_path / 'src' / 'tileset_anims.c')
    shutil.copytree(os.path.join(REF, 'src', 'data', 'tilesets'),
                    tmp_path / 'src' / 'data' / 'tilesets')
    shutil.copytree(os.path.join(REF, 'data', 'tilesets', 'primary', 'general'),
                    tmp_path / 'data' / 'tilesets' / 'primary' / 'general')
    return tmp_path


def _viewer(proj):
    from ui.tile_anim_viewer import TileAnimEditorWidget
    w = TileAnimEditorWidget()
    w.set_project(str(proj))
    assert w._current_anim is not None
    assert w._current_anim.tileset_name.lower() == 'general'
    return w


def _edit_swatch(w, slot, colour):
    cols = list(w._pal_row.colors())
    cols[slot] = colour
    w._loading = True
    w._pal_row.set_colors(cols)
    w._loading = False
    w._on_palette_changed()
    return cols


def test_tile_anim_swatch_edit_writes_nothing_and_f5_undoes_it(anim_proj):
    w = _viewer(anim_proj)
    tiles = anim_proj / 'data' / 'tilesets' / 'primary' / 'general'
    before = _tree_hashes(tiles)
    disk_colours = list(w._pal_row.colors())
    _edit_swatch(w, 3, (248, 0, 248))
    assert _tree_hashes(tiles) == before          # nothing written yet
    assert w.has_unsaved_changes()
    assert w._pal_group.styleSheet()               # amber frame lit

    w.load()                                       # F5
    assert not w.has_unsaved_changes()
    assert w._pal_group.styleSheet() == ''
    assert list(w._pal_row.colors()) == disk_colours
    assert _tree_hashes(tiles) == before


def test_tile_anim_save_writes_the_staged_palette_and_keeps_table_length(anim_proj):
    from ui.palette_utils import read_jasc_pal
    w = _viewer(anim_proj)
    anim = w._current_anim
    slot = w._palette_slot_combo.currentIndex()
    pal_path = str(anim_proj / 'data' / 'tilesets' / anim.tileset_type /
                   anim.tileset_name / 'palettes' / f'{slot:02d}.pal')
    frame_lens = {f.png_path: len(QImage(f.png_path).colorTable())
                  for f in anim.frames}
    cols = _edit_swatch(w, 3, (248, 0, 248))
    ok, errors = w.flush_to_disk()
    assert not errors and ok >= 1
    assert not w.has_unsaved_changes()
    assert read_jasc_pal(pal_path)[3] == (248, 0, 248)
    for f in anim.frames:
        img = QImage(f.png_path)
        ct = img.colorTable()
        assert len(ct) == frame_lens[f.png_path]   # never cut or padded
        if img.format() == QImage.Format.Format_Indexed8 and len(ct) > 3:
            assert (ct[3] & 0xFFFFFF) == ((248 << 16) | 248)
    assert w._all_palettes[slot][3] == cols[3]


def _ow_tab(proj, info, png_name, w, h):
    from ui.overworld_graphics_tab import OverworldGraphicsTab, SpriteEntry
    tab = OverworldGraphicsTab()
    tab._project_root = str(proj)
    tab._current_sprite = SpriteEntry(
        gfx_const='OBJ_EVENT_GFX_' + info.upper(), info_name=info,
        png_path=str(proj / PICS / 'people' / png_name), category='people',
        palette_tag='TAG', width=w, height=h, inanimate=False,
        anim_table='sAnimTable_Standard')
    return tab


def test_import_asks_before_replacing_a_hand_arranged_table(ow_proj, monkeypatch):
    """Import Manually over OLD_MAN_2's repeating table: the user is asked,
    and the default answer keeps the table."""
    asked = []

    def _question(*args, **_kw):
        asked.append(args[2])
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(_question))
    tab = _ow_tab(ow_proj, 'OldMan2', 'old_man_2.png', 16, 32)
    got = tab._confirm_frame_table_for_import(
        'OldMan2', 'sAnimTable_Standard', 16, 32, 160, 32)
    assert got == (9, False)
    assert asked and 'hand-arranged' in asked[0]


def test_import_that_would_break_the_animation_is_cancelled(ow_proj, monkeypatch):
    """A 3-picture sheet over Boy (whose animation reads more slots): refused
    before anything is written, with the reason shown."""
    warned = []
    monkeypatch.setattr(QMessageBox, 'warning', staticmethod(
        lambda *a, **_k: warned.append(a[2])))
    before = _tree_hashes(ow_proj)
    tab = _ow_tab(ow_proj, 'Boy', 'boy.png', 16, 32)
    got = tab._confirm_frame_table_for_import(
        'Boy', 'sAnimTable_Standard', 16, 32, 48, 32)
    assert got is None
    assert warned and 'nothing was changed' in warned[0]
    assert _tree_hashes(ow_proj) == before
