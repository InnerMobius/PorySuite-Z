"""Removing a tile-animation frame must remove exactly that frame.

`remove_frame_from_anim` used to run two whole-file regex substitutions with
count=1: it deleted the frame's FIRST mention anywhere in tileset_anims.c
(not the animation's own list) and its INCBIN line even when the frame was
still listed -- vanilla CeladonGym_Flowers is {F0, F1, F2, F1}, so removing
F1 left a reference to a deleted symbol and the build broke. It also wrote
the file back with LF line endings whatever it had.

Uses a copy of the read-only vanilla reference's src/tileset_anims.c.
"""
from __future__ import annotations

import os
import shutil

import pytest

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
SRC = os.path.join(REF, 'src', 'tileset_anims.c')

pytestmark = pytest.mark.skipif(not os.path.isfile(SRC),
                                reason='needs the read-only vanilla reference')

F = 'sTilesetAnims_CeladonGym_Flowers_Frame'


@pytest.fixture()
def proj(tmp_path):
    (tmp_path / 'src').mkdir()
    shutil.copy2(SRC, tmp_path / 'src' / 'tileset_anims.c')
    return tmp_path


def _read(proj):
    with open(proj / 'src' / 'tileset_anims.c', encoding='utf-8', newline='') as fh:
        return fh.read()


def _anim(proj, anim_id):
    from core.tileset_anim_data import parse_tileset_anims
    return next(a for a in parse_tileset_anims(str(proj)) if a.anim_id == anim_id)


def test_removing_a_repeated_frame_removes_every_use_and_still_builds(proj):
    from core.tileset_anim_data import remove_frame_from_anim
    before = _read(proj)
    anim = _anim(proj, 'CeladonGym_Flowers')
    idx = next(i for i, f in enumerate(anim.frames) if f.var_name == F + '1')
    assert remove_frame_from_anim(str(proj), anim, idx)
    after = _read(proj)

    assert (f'static const u16 *const sTilesetAnims_CeladonGym_Flowers[] = {{\n'
            f'    {F}0,\n    {F}2\n}};') in after
    # no dangling reference: the INCBIN went with the last use
    assert F + '1' not in after
    # nothing else in the file changed
    rest_before = before.replace(
        f'static const u16 {F}1[] = INCBIN_U16('
        f'"data/tilesets/secondary/celadon_gym/anim/flowers/1.4bpp");\n', '')
    rest_before = rest_before.replace(f'    {F}1,\n', '').replace(
        f'    {F}2,\n    {F}1\n', f'    {F}2\n')
    assert after == rest_before


def test_a_frame_another_animation_uses_keeps_its_incbin(proj):
    from core.tileset_anim_data import remove_frame_from_anim
    path = proj / 'src' / 'tileset_anims.c'
    text = _read(proj).replace(
        'static void QueueAnimTiles_CeladonGym_Flowers',
        f'static const u16 *const sMyExtraList[] = {{ {F}1 }};\n\n'
        'static void QueueAnimTiles_CeladonGym_Flowers', 1)
    path.write_text(text, encoding='utf-8', newline='')
    anim = _anim(proj, 'CeladonGym_Flowers')
    idx = next(i for i, f in enumerate(anim.frames) if f.var_name == F + '1')
    assert remove_frame_from_anim(str(proj), anim, idx)
    after = _read(proj)
    assert f'static const u16 {F}1[] = INCBIN_U16(' in after
    assert f'sMyExtraList[] = {{ {F}1 }};' in after


def test_crlf_file_stays_crlf(proj):
    from core.tileset_anim_data import remove_frame_from_anim
    path = proj / 'src' / 'tileset_anims.c'
    path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
    anim = _anim(proj, 'CeladonGym_Flowers')
    idx = next(i for i, f in enumerate(anim.frames) if f.var_name == F + '1')
    assert remove_frame_from_anim(str(proj), anim, idx)
    data = path.read_bytes()
    assert data.count(b'\n') == data.count(b'\r\n')
