"""text.inc saves keep everything the editor does not edit, byte for byte.

``write_text_inc`` used to rebuild the whole file from the parsed
label -> text dict, so a save dropped comments and ``#ifdef BUGFIX``
branches, turned data-only blocks into ``.string ""`` and re-encoded every
untouched text (56 of 290 vanilla map text files changed with no edit).
These tests run on copies of the read-only reference's text files.
"""
import shutil
from pathlib import Path

import pytest

import _project_mirror as pm
from eventide.backend.eventide_utils import parse_text_inc, write_text_inc

pytestmark = pytest.mark.skipif(not pm.has_vanilla(),
                                reason='needs the vanilla FireRed reference')


def _copy(tmp_path, map_name):
    src = Path(pm.VANILLA) / 'data' / 'maps' / map_name / 'text.inc'
    dst = tmp_path / map_name / 'text.inc'
    dst.parent.mkdir(parents=True)
    shutil.copyfile(src, dst)
    return dst


def test_untouched_save_changes_no_vanilla_text_file(tmp_path):
    maps = Path(pm.VANILLA) / 'data' / 'maps'
    changed = []
    for src in sorted(maps.glob('*/text.inc')):
        dst = tmp_path / src.parent.name / 'text.inc'
        dst.parent.mkdir()
        shutil.copyfile(src, dst)
        before = dst.read_bytes()
        write_text_inc(parse_text_inc(dst), dst)
        if dst.read_bytes() != before:
            changed.append(src.parent.name)
    assert not changed, f'unedited save changed {len(changed)}: {changed[:10]}'


def test_one_edit_keeps_comments_and_other_labels(tmp_path):
    p = _copy(tmp_path, 'CeladonCity_House1')
    before = p.read_text(encoding='utf-8')
    texts = parse_text_inc(p)
    texts['CeladonCity_House1_Text_DontTouchGameCornerPoster'] = 'Hello there.'
    write_text_inc(texts, p)
    after = p.read_text(encoding='utf-8')
    for ln in before.splitlines():
        if ln.startswith('@') or ln.startswith('Text_ItsABuddhistAltar'):
            assert ln in after.splitlines(), f'lost: {ln}'
    assert '.string "Hello there."' in after
    assert "There's no secret switch behind it!$" not in after
    # Every other block is byte-identical.
    old_blocks = before.split('\n\n')
    new_blocks = after.split('\n\n')
    diff = [b for b in new_blocks if b not in old_blocks]
    assert len(diff) == 1 and 'Hello there.' in diff[0]


def test_ifdef_block_survives_edit_elsewhere_and_refuses_own_edit(tmp_path):
    p = _copy(tmp_path, 'PalletTown_RivalsHouse')
    raw = p.read_bytes()
    texts = parse_text_inc(p)
    other = next(k for k in texts
                 if k != 'PalletTown_RivalsHouse_Text_ThereYouGoAllDone')
    texts[other] = 'Changed.'
    write_text_inc(texts, p)
    after = p.read_text(encoding='utf-8')
    assert after.count('#ifdef BUGFIX') == 1 and '#else' in after
    assert '{FONT_FEMALE}DAISY: There you go! All done.' in after

    mid = p.read_bytes()
    texts = parse_text_inc(p)
    texts['PalletTown_RivalsHouse_Text_ThereYouGoAllDone'] = 'Lost branches'
    with pytest.raises(ValueError):
        write_text_inc(texts, p)
    assert p.read_bytes() == mid, 'a refused edit must write nothing'
    assert raw != mid


def test_new_label_is_appended_and_crlf_kept(tmp_path):
    p = tmp_path / 'text.inc'
    p.write_bytes(b'@ header comment\r\nA_Text::\r\n    .string "Hi$"\r\n\r\n'
                  b'A_Data::\r\n    .byte 1, 2\r\n')
    before = p.read_bytes()
    texts = parse_text_inc(p)
    texts['A_Text_New'] = 'New words$'
    write_text_inc(texts, p)
    after = p.read_bytes()
    assert after.startswith(before), 'existing bytes must be untouched'
    assert b'A_Text_New::\r\n    .string "New words$"\r\n' in after
    assert b'\n' not in after.replace(b'\r\n', b'')


def test_labels_missing_from_dict_are_kept(tmp_path):
    p = tmp_path / 'text.inc'
    p.write_bytes(b'A::\n    .string "a$"\n\nB::\n    .string "b$"\n')
    write_text_inc({'A': 'x$'}, p)
    assert b'B::\n    .string "b$"\n' in p.read_bytes()
