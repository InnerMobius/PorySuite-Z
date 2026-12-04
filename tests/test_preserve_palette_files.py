"""Saving a palette must not change what the edit did not touch.

Three writers used to regenerate palette files from the editor's 16 colours:

* the Battle Animations tab (`write_palette_pair`) cut a palette to 16 --
  vanilla music_notes_2.pal has 80, so one swatch edit lost 64 colours;
* the Palette Editor (`_write_palette_file` -> `write_jasc_pal`) padded a
  5-colour palette to 16 (easy_chat/text.pal: 11 extra colours then load over
  the next palette at runtime) and turned 48/80-colour ones into 256;
* `write_jasc_pal` (every graphics tab) wrote LF and rounded every channel
  down to a multiple of 8, so saving one swatch of a vanilla CRLF .pal
  (255 255 255 -> 248 248 248) changed every line of it, and the Graphics tab
  rewrote shiny.pal when only normal.pal was edited.

Copies of read-only vanilla reference palettes are used.
"""
from __future__ import annotations

import os
import shutil

import pytest

REF = r'C:\GBA\READONLYREFERENCE\pokefirered\graphics'
NOTES = os.path.join(REF, 'battle_anims', 'sprites', 'music_notes_2.pal')
TEXT = os.path.join(REF, 'easy_chat', 'text.pal')
BULBA = os.path.join(REF, 'pokemon', 'bulbasaur')

pytestmark = pytest.mark.skipif(
    not all(os.path.isfile(p) for p in (NOTES, TEXT, os.path.join(BULBA, 'normal.pal'))),
    reason='needs the read-only vanilla reference')


def _copy(src, tmp_path):
    dst = tmp_path / os.path.basename(src)
    shutil.copy2(src, dst)
    return str(dst)


def _lines(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return fh.read().splitlines(True)


def _diff(a, b):
    return [(x, y) for x, y in zip(a, b) if x != y]


def test_battle_anim_palette_keeps_colours_past_16(tmp_path):
    """What the Battle Animations tab's flush_to_disk calls, with the 16
    colours it holds (read_jasc_pal(path, 16)) and one swatch changed."""
    from core.overworld_palette_io import write_palette_pair
    from ui.palette_utils import read_jasc_pal
    pal = _copy(NOTES, tmp_path)
    gbapal = pal[:-4] + '.gbapal'
    before = _lines(pal)
    colors = read_jasc_pal(pal, 16)
    colors[3] = (8, 16, 24)
    ok_gba, ok_pal = write_palette_pair(gbapal, pal, colors)
    assert ok_gba and ok_pal
    after = _lines(pal)
    assert len(after) == len(before) and after[2] == before[2]       # still 80
    assert _diff(before, after) == [(before[6], '8 16 24' + before[6][len(before[6].rstrip()):])]
    # the .gbapal is the build's to make from the .pal; none was invented
    assert not os.path.exists(gbapal)


def test_battle_anim_gbapal_that_exists_keeps_its_length(tmp_path):
    from core.overworld_palette_io import write_palette_pair, encode_gbapal
    pal = _copy(NOTES, tmp_path)
    gbapal = pal[:-4] + '.gbapal'
    old = encode_gbapal([(8 * i, 0, 0) for i in range(16)]) * 5      # 80 colours
    with open(gbapal, 'wb') as fh:
        fh.write(old)
    colors = [(8 * i, 0, 0) for i in range(16)]
    colors[1] = (0, 248, 0)
    write_palette_pair(gbapal, pal, colors)
    new = open(gbapal, 'rb').read()
    assert len(new) == len(old)
    assert new[:2] == old[:2] and new[4:] == old[4:]


def test_palette_editor_keeps_a_5_colour_palette_at_5(tmp_path):
    from ui.palette_baker_tab import PaletteBakerTab
    pal = _copy(TEXT, tmp_path)
    before = _lines(pal)
    colors = PaletteBakerTab._read_palette_file(pal)        # padded to 16
    colors[1] = (248, 0, 0)
    ok, err = PaletteBakerTab._write_palette_file(pal, colors)
    assert ok, err
    after = _lines(pal)
    assert len(after) == len(before) and after[2].strip() == '5'
    assert len(_diff(before, after)) == 1


def test_one_swatch_edit_changes_one_line_of_a_vanilla_pal(tmp_path):
    from ui.palette_utils import read_jasc_pal, write_jasc_pal
    pal = _copy(os.path.join(BULBA, 'normal.pal'), tmp_path)
    raw_before = open(pal, 'rb').read()
    colors = read_jasc_pal(pal)
    assert write_jasc_pal(pal, colors)
    assert open(pal, 'rb').read() == raw_before, 'an unchanged save changed bytes'
    colors[5] = (16, 32, 64)
    assert write_jasc_pal(pal, colors)
    before = raw_before.decode().splitlines(True)
    after = _lines(pal)
    assert _diff(before, after) == [(before[8], '16 32 64\r\n')]


def test_graphics_tab_does_not_rewrite_an_unedited_shiny_pal(tmp_path):
    """flush_to_disk writes shiny.pal alongside an edited normal.pal; with its
    colours unchanged the file must keep its bytes and its timestamp."""
    from ui.palette_utils import read_jasc_pal, write_jasc_pal
    shiny = _copy(os.path.join(BULBA, 'shiny.pal'), tmp_path)
    os.utime(shiny, (1_000_000_000, 1_000_000_000))
    raw = open(shiny, 'rb').read()
    assert write_jasc_pal(shiny, read_jasc_pal(shiny))
    assert open(shiny, 'rb').read() == raw
    assert int(os.path.getmtime(shiny)) == 1_000_000_000
