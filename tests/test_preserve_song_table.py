"""Renaming or deleting a song must not regenerate songs.h, song_table.inc
or midi.cfg.

They used to be rebuilt from the parsed song model on every rename / delete:
songs.h lost all 348 trailing ``// ...`` notes, its section comments, any
other ``#define`` and ``#if`` block, hex values were written as decimal and
two names on one number kept only the last; song_table.inc lost comments,
directives and ``.if`` blocks, music-player NAMES were written as numbers
and names the project does not define became 0; midi.cfg was re-formatted
line by line and converted from CRLF to LF.

Now each file is patched in place: only the renamed name, the deleted row
and the renumbered values change. Built on copies of the read-only vanilla
reference, with custom content added.
"""
from __future__ import annotations

import difflib
import os
import shutil

import pytest

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
FILES = ('sound/song_table.inc', 'include/constants/songs.h',
         'sound/songs/midi/midi.cfg', 'sound/music_player_table.inc')

pytestmark = pytest.mark.skipif(
    not all(os.path.isfile(os.path.join(REF, f)) for f in FILES),
    reason='needs the read-only vanilla reference')


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    for rel in FILES:
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(os.path.join(REF, rel), dst)
    import core.sound.midi_cfg_freshness as mf
    monkeypatch.setattr(mf, 'settle_for_cfg_path', lambda p: None)
    return tmp_path


def _read(root, rel):
    with open(os.path.join(root, rel), encoding='utf-8', newline='') as fh:
        return fh.read()


def _changed(before, after):
    """(removed lines, added lines) between two texts, endings kept."""
    sm = difflib.SequenceMatcher(None, before.splitlines(True),
                                 after.splitlines(True), autojunk=False)
    rem, add = [], []
    for op, a1, a2, b1, b2 in sm.get_opcodes():
        if op != 'equal':
            rem += before.splitlines(True)[a1:a2]
            add += after.splitlines(True)[b1:b2]
    return rem, add


def _add_custom(root):
    """Custom content: an alias, a hex value, an #if block, a comment row and
    a symbolic music-player name in the song table."""
    h = os.path.join(root, 'include', 'constants', 'songs.h')
    text = _read(root, 'include/constants/songs.h')
    text = text.replace(
        '#define SE_PC_ON                  4   // SE_PC_ON',
        '#define SE_PC_POWER               4   // alias\n'
        '#define SE_PC_ON                  0x4 // SE_PC_ON\n'
        '#if MYGAME_EXTRA_SOUNDS\n#define MYGAME_SOUND_FLAG 1\n#endif')
    with open(h, 'w', encoding='utf-8', newline='') as fh:
        fh.write(text)
    t = os.path.join(root, 'sound', 'song_table.inc')
    text = _read(root, 'sound/song_table.inc')
    text = text.replace('\tsong se_pc_on, 1, 1\n',
                        '\t@ the PC sounds\n\tsong se_pc_on, MUSIC_PLAYER_SE1, 1\n', 1)
    with open(t, 'w', encoding='utf-8', newline='') as fh:
        fh.write(text)


def test_rename_changes_only_the_renamed_name(proj):
    from core.sound.song_table_manager import rename_song
    _add_custom(proj)
    before = {f: _read(proj, f) for f in FILES[:3]}
    rename_song(str(proj), 'SE_PC_ON', 'SE_PC_BOOT')

    rem, add = _changed(before['include/constants/songs.h'],
                        _read(proj, 'include/constants/songs.h'))
    assert rem == ['#define SE_PC_ON                  0x4 // SE_PC_ON\n']
    assert add == ['#define SE_PC_BOOT                0x4 // SE_PC_ON\n']

    rem, add = _changed(before['sound/song_table.inc'],
                        _read(proj, 'sound/song_table.inc'))
    assert rem == ['\tsong se_pc_on, MUSIC_PLAYER_SE1, 1\n']
    assert add == ['\tsong se_pc_boot, MUSIC_PLAYER_SE1, 1\n']

    rem, add = _changed(before['sound/songs/midi/midi.cfg'],
                        _read(proj, 'sound/songs/midi/midi.cfg'))
    assert len(rem) == 1 and rem[0].startswith('se_pc_on.mid:')
    assert len(add) == 1 and add[0].startswith('se_pc_boot.mid:')
    assert add[0].endswith('\r\n'), 'midi.cfg is CRLF and must stay so'


def test_delete_removes_one_row_and_renumbers_the_rest_in_place(proj):
    from core.sound.song_table_manager import delete_song, load_song_table
    _add_custom(proj)
    before_h = _read(proj, 'include/constants/songs.h')
    before_t = _read(proj, 'sound/song_table.inc')
    before_cfg = _read(proj, 'sound/songs/midi/midi.cfg')
    n = len(load_song_table(str(proj)).entries)
    delete_song(str(proj), 'SE_PC_LOGIN')            # row 2

    after_h = _read(proj, 'include/constants/songs.h')
    # every comment and the #if block survive; the hex value stays hex
    assert after_h.count('//') == before_h.count('//') - 1
    assert '#if MYGAME_EXTRA_SOUNDS\n#define MYGAME_SOUND_FLAG 1\n#endif' in after_h
    assert '#define SE_PC_ON                  0x3 // SE_PC_ON\n' in after_h
    assert '#define SE_PC_POWER               3   // alias\n' in after_h
    assert '#define SE_PC_LOGIN' not in after_h
    assert '#define MUS_NONE                    0xFFFF\n' in after_h
    assert '#define MUS_TEACHY_TV_MENU        345 // MUS_TVNOIZE\n' in after_h

    rem, add = _changed(before_t, _read(proj, 'sound/song_table.inc'))
    assert rem == ['\tsong se_pc_login, 1, 1\n'] and add == []
    assert len(load_song_table(str(proj)).entries) == n - 1

    rem, add = _changed(before_cfg, _read(proj, 'sound/songs/midi/midi.cfg'))
    assert len(rem) == 1 and rem[0].startswith('se_pc_login.mid:') and add == []


def test_an_untouched_write_changes_no_bytes(proj):
    from core.sound.song_table_manager import (
        load_song_table, write_song_table, write_songs_h, write_midi_cfg)
    _add_custom(proj)
    before = {f: _read(proj, f) for f in FILES[:3]}
    data = load_song_table(str(proj))
    write_song_table(str(proj), data)
    write_songs_h(str(proj), data)
    write_midi_cfg(str(proj), data)
    for f in FILES[:3]:
        assert _read(proj, f) == before[f], f
