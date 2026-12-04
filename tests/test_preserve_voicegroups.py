"""Saving voicegroups must not lose what the editor does not understand.

The Voicegroups tab used to regenerate the whole of sound/voice_groups.inc
from its parsed model on every save. Anything the parser skipped or could not
represent was lost: comments, labels that are not ``voicegroupNNN`` (their
instruments were merged into the voicegroup above), voice macros it does not
know and ``.byte`` lines (later slots shifted, so songs played the wrong
instruments), symbolic arguments (written as 0), the block order
(re-sorted, voicegroup1000 before voicegroup101 -- keysplit overflow reads
the next block in memory) and out-of-range envelopes on slots nobody edited.

The save now patches the file in place: only edited voicegroups, only the
slot lines whose values changed, only the changed arguments.

Built on a copy of the read-only vanilla reference with custom content added.
"""
from __future__ import annotations

import os
import shutil
import sys
import types

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication  # noqa: E402

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
REF = r'C:\GBA\READONLYREFERENCE\pokefirered'

pytestmark = pytest.mark.skipif(
    not os.path.isfile(os.path.join(REF, 'sound', 'voice_groups.inc')),
    reason='needs the read-only vanilla reference')

# Custom content a project might hold. CRLF on purpose.
CUSTOM = (
    "@ ---- custom banks ----\r\n"
    "\t.align 2\r\n"
    "voicegroup1000::\r\n"
    "\tvoice_directsound 60, 0, DirectSoundWaveData_sc88pro_flute, 255, 0, 255, 0 @ lead\r\n"
    "\tvoice_square_1 60, CUSTOM_PAN, 0, 2, 255, 0, 15, 0\r\n"
    "\tvoice_custom_macro 1, 2, 3\r\n"
    "\t.byte 1, 2, 3, 4\r\n"
    "\tvoice_square_2 60, 0, 2, 0, 0, 15, 0\r\n"
    "gMyExtraVoices::\r\n"
    "\tvoice_noise 60, 0, 0, 0, 0, 15, 0\r\n"
    "\t.align 2\r\n"
    "voicegroup101::\r\n"
    "\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n"
)


def _read(path):
    with open(path, encoding='utf-8', newline='') as fh:
        return fh.read()


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def editor(qapp, tmp_path):
    real_sd = sys.modules.get('sounddevice')
    sys.modules['sounddevice'] = types.SimpleNamespace(OutputStream=None)
    root = str(tmp_path / 'game')
    shutil.copytree(os.path.join(REF, 'sound'), os.path.join(root, 'sound'))
    os.makedirs(os.path.join(root, 'include', 'constants'))
    shutil.copy2(os.path.join(REF, 'include', 'constants', 'songs.h'),
                 os.path.join(root, 'include', 'constants'))
    path = os.path.join(root, 'sound', 'voice_groups.inc')
    with open(path, 'a', encoding='utf-8', newline='') as fh:
        fh.write(CUSTOM)
    from ui.sound_editor_tab import SoundEditorTab
    se = SoundEditorTab()
    se.load_project(root)
    qapp.processEvents()
    se.test_root = root
    se.vg_path = path
    yield se
    se.deleteLater()
    qapp.processEvents()
    if real_sd is not None:
        sys.modules['sounddevice'] = real_sd
    else:
        sys.modules.pop('sounddevice', None)
    from core.app_info import get_cache_dir
    shutil.rmtree(get_cache_dir(root), ignore_errors=True)


def test_parser_does_not_merge_another_label_into_the_voicegroup_above(editor):
    vgs = editor._voicegroups_tab._voicegroup_data.voicegroups
    # flute, square_1, square_2 -- not the noise under gMyExtraVoices
    assert [i.voice_type for i in vgs['voicegroup1000'].instruments] == [
        'voice_directsound', 'voice_square_1', 'voice_square_2']


def test_untouched_save_changes_no_bytes(editor):
    tab = editor._voicegroups_tab
    before = _read(editor.vg_path)
    tab.mark_voicegroups_dirty(list(tab._voicegroup_data.voicegroups))
    tab.save_to_disk()
    assert _read(editor.vg_path) == before


def test_one_edit_changes_one_argument_and_nothing_else(editor):
    tab = editor._voicegroups_tab
    before = _read(editor.vg_path)
    vg = tab._voicegroup_data.voicegroups['voicegroup1000']
    vg.instruments[2].pan = 5            # the square_2 after the unknown lines
    tab.mark_voicegroups_dirty(['voicegroup1000'])
    tab.save_to_disk()
    after = _read(editor.vg_path)
    expect = before.replace("\tvoice_square_2 60, 0, 2, 0, 0, 15, 0\r\n",
                            "\tvoice_square_2 60, 5, 2, 0, 0, 15, 0\r\n")
    assert expect != before
    assert after == expect


def test_editing_a_slot_keeps_its_symbol_and_comment(editor):
    tab = editor._voicegroups_tab
    before = _read(editor.vg_path)
    vg = tab._voicegroup_data.voicegroups['voicegroup1000']
    vg.instruments[0].base_midi_key = 61      # flute, has a comment
    vg.instruments[1].duty_cycle = 1          # square_1, has CUSTOM_PAN + attack 255
    tab.mark_voicegroups_dirty(['voicegroup1000'])
    tab.save_to_disk()
    after = _read(editor.vg_path)
    assert ("\tvoice_directsound 61, 0, DirectSoundWaveData_sc88pro_flute, "
            "255, 0, 255, 0 @ lead\r\n") in after
    # edited PSG slot: symbol kept, the out-of-range attack clamped as before
    assert "\tvoice_square_1 60, CUSTOM_PAN, 0, 1, 0, 0, 15, 0\r\n" in after
    assert after.count('\n') == before.count('\n')


def test_new_and_deleted_voicegroups_touch_only_their_own_lines(editor):
    import copy
    tab = editor._voicegroups_tab
    data = tab._voicegroup_data
    before = _read(editor.vg_path)
    new = copy.deepcopy(data.voicegroups['voicegroup101'])
    new.name, new.number = 'voicegroup250', 250
    data.voicegroups['voicegroup250'] = new
    del data.voicegroups['voicegroup101']
    tab.mark_voicegroups_dirty(['voicegroup250', 'voicegroup101'])
    tab.save_to_disk()
    after = _read(editor.vg_path)
    gone = ("\t.align 2\r\nvoicegroup101::\r\n"
            "\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n")
    assert after.startswith(before.replace(gone, ''))
    assert after.endswith("voicegroup250::\r\n"
                          "\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n")
    # the cry table include between vanilla blocks is still there, once
    assert after.count('.include "sound/cry_tables.inc"') == 1


def test_an_edit_that_cannot_be_written_back_saves_nothing(tmp_path):
    from core.sound.voicegroup_parser import parse_voice_groups
    from core.sound.voicegroup_writer import (
        patch_voice_groups_text, VoicegroupWriteRefused)
    p = tmp_path / 'vg.inc'
    p.write_text("voicegroup005::\n\tvoice_square_2 60, 0, 2, 0, 0, 15, 0, 9\n",
                 encoding='utf-8')
    vgs = parse_voice_groups(str(p))
    vgs['voicegroup005'].instruments[0].pan = 3
    with pytest.raises(VoicegroupWriteRefused):
        patch_voice_groups_text(p.read_text(encoding='utf-8'), vgs,
                                ['voicegroup005'])


def test_vanilla_reference_round_trips_byte_identical(tmp_path):
    from core.sound.voicegroup_parser import parse_voice_groups
    from core.sound.voicegroup_writer import patch_voice_groups_text
    src = os.path.join(REF, 'sound', 'voice_groups.inc')
    text = _read(src)
    vgs = parse_voice_groups(src)
    assert patch_voice_groups_text(text, vgs, list(vgs)) == text


# ── Clean Up Files: removing an orphaned voicegroup block ──────────────────

def test_cleanup_removing_a_voicegroup_keeps_the_include_after_it(tmp_path):
    """Vanilla includes sound/cry_tables.inc between voicegroup128 and
    voicegroup129; removing 128's block used to take the include with it."""
    from core.sound.sound_cleanup import _remove_voicegroup_block
    p = tmp_path / 'voice_groups.inc'
    shutil.copy2(os.path.join(REF, 'sound', 'voice_groups.inc'), p)
    before = _read(str(p))
    _remove_voicegroup_block(str(p), 'voicegroup128')
    after = _read(str(p))
    assert after.count('.include "sound/cry_tables.inc"') == 1
    start = before.index('\t.align 2\nvoicegroup128::\n')
    end = before.index('\n\n.include "sound/cry_tables.inc"')
    assert after == before[:start] + before[end + 1:]


def test_cleanup_keeps_crlf(tmp_path):
    from core.sound.sound_cleanup import _remove_voicegroup_block
    p = tmp_path / 'voice_groups.inc'
    p.write_bytes(b'\t.align 2\r\nvoicegroup001::\r\n\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n'
                  b'\t.align 2\r\nvoicegroup002::\r\n\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n')
    _remove_voicegroup_block(str(p), 'voicegroup001')
    assert p.read_bytes() == (b'\t.align 2\r\nvoicegroup002::\r\n'
                              b'\tvoice_square_1 60, 0, 0, 2, 0, 0, 15, 0\r\n')


# ── Sorting a voicegroup re-renders its songs from their .mid ──────────────

def _sort_setup(tmp_path, monkeypatch):
    from core.sound import voicegroup_sort as vs
    from core.sound.voicegroup_parser import Instrument, Voicegroup
    midi = tmp_path / 'sound' / 'songs' / 'midi'
    midi.mkdir(parents=True)
    (midi / 'mus_custom.mid').write_bytes(b'MThd')
    (midi / 'mus_custom.s').write_text('\t.equ mus_custom_grp, voicegroup013\n',
                                       encoding='utf-8')
    monkeypatch.setattr(vs, 'keysplits_into', lambda root, name: [])
    monkeypatch.setattr('core.sound.song_compiler.find_mid2agb', lambda root: 'mid2agb')
    vg = Voicegroup(name='voicegroup013', number=13, instruments=[
        Instrument(slot_index=0, voice_type='voice_directsound', type_byte=0,
                   sample_label='DirectSoundWaveData_zz'),
        Instrument(slot_index=1, voice_type='voice_directsound', type_byte=0,
                   sample_label='DirectSoundWaveData_aa')])
    return vs, vg


def test_sort_refuses_a_song_whose_s_is_its_only_source(tmp_path, monkeypatch):
    vs, vg = _sort_setup(tmp_path, monkeypatch)
    monkeypatch.setattr('core.sound.safe_song_save.is_midi_sourced',
                        lambda root, label: False)
    with pytest.raises(vs.VoicegroupSortRefused) as err:
        vs.prepare(str(tmp_path), vg)
    assert 'mus_custom' in str(err.value) and 'Nothing was changed' in str(err.value)


def test_sort_refuses_a_song_whose_s_was_edited_after_its_build(tmp_path, monkeypatch):
    vs, vg = _sort_setup(tmp_path, monkeypatch)
    monkeypatch.setattr('core.sound.safe_song_save.is_midi_sourced',
                        lambda root, label: True)
    monkeypatch.setattr('core.sound.safe_song_save.render_s_with_mid2agb',
                        lambda root, label, mid, flags=None: '\t.equ mus_custom_grp, voicegroup013\n\t.byte 1\n')
    monkeypatch.setattr('core.sound.safe_song_save.mid2agb_flags',
                        lambda root, label: [])
    with pytest.raises(vs.VoicegroupSortRefused) as err:
        vs.prepare(str(tmp_path), vg)
    assert 'no longer matches' in str(err.value)
