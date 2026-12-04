"""Toggling a sample's loop must change only the loop.

The Instruments tab's Loop toggle used to REBUILD both files from the parsed
sample: the .bin header was written with type 0 and ``rate << 10`` (a
fractional pitch such as vanilla sc88pro_accordion's 6688.5 Hz became 6688),
and the source .wav was regenerated as fmt + data + smpl only, dropping the
``agbp`` (exact pitch) and ``agbl`` (exact loop end) chunks wav2agb reads, and
anything else in it. It did so immediately, on the toggle.

Uses a copy of vanilla sc88pro_accordion.wav from the read-only reference.
"""
from __future__ import annotations

import os
import shutil
import struct
import types

import pytest

REF_WAV = (r'C:\GBA\READONLYREFERENCE\pokefirered\sound\direct_sound_samples'
           r'\sc88pro_accordion.wav')

pytestmark = pytest.mark.skipif(not os.path.isfile(REF_WAV),
                                reason='needs the read-only vanilla reference')


def _chunks(data: bytes):
    out, i = [], 12
    while i + 8 <= len(data):
        cid = data[i:i + 4]
        size = struct.unpack_from('<I', data, i + 4)[0]
        out.append((cid, data[i + 8:i + 8 + size]))
        i += 8 + size + (size & 1)
    return out


@pytest.fixture()
def sample(tmp_path):
    """A .wav copied from vanilla and the .bin the build makes from it
    (header: type 0, status with loop, pitch 6849024 = 6688.5 Hz << 10)."""
    wav = tmp_path / 'sc88pro_accordion.wav'
    shutil.copy2(REF_WAV, wav)
    chunks = dict(_chunks(wav.read_bytes()))
    pcm = bytes((b - 128) & 0xFF for b in chunks[b'data'])
    agbp = struct.unpack('<I', chunks[b'agbp'])[0]
    agbl = struct.unpack('<I', chunks[b'agbl'])[0]
    smpl_start = struct.unpack_from('<I', chunks[b'smpl'], 36 + 8)[0]
    binp = tmp_path / 'sc88pro_accordion.bin'
    binp.write_bytes(struct.pack('<HHIII', 0, 0x4000, agbp, smpl_start, agbl) + pcm)
    from core.sound.sample_loader import DirectSoundSample, read_bin_sample
    header, data = read_bin_sample(str(binp))
    return DirectSoundSample(label='DirectSoundWaveData_sc88pro_accordion',
                             file_path=str(binp), header=header, pcm_data=data)


def _toggle(sample, loop_on, loop_start):
    """Call the tab's own method; `self` is only used to show an error."""
    from ui.instruments_tab import InstrumentsTab
    InstrumentsTab._write_loop_to_bin(types.SimpleNamespace(), sample,
                                      loop_on, loop_start)


def test_loop_change_keeps_pitch_type_and_every_wav_chunk(sample):
    binp = sample.file_path
    wavp = os.path.splitext(binp)[0] + '.wav'
    bin_before = open(binp, 'rb').read()
    wav_before = open(wavp, 'rb').read()

    _toggle(sample, True, 1000)

    bin_after = open(binp, 'rb').read()
    # only status (2 bytes) and loop start (4 bytes) may differ
    assert bin_after[:2] == bin_before[:2]
    assert bin_after[4:8] == bin_before[4:8], 'the exact pitch was rewritten'
    assert bin_after[12:] == bin_before[12:]
    assert struct.unpack_from('<I', bin_after, 8)[0] == 1000

    before = _chunks(wav_before)
    after = _chunks(open(wavp, 'rb').read())
    assert [c for c, _ in after] == [c for c, _ in before], 'chunks lost or moved'
    for (cid, a), (_, b) in zip(before, after):
        if cid != b'smpl':
            assert a == b, cid
    smpl_b = dict(before)[b'smpl']
    smpl_a = dict(after)[b'smpl']
    assert struct.unpack_from('<I', smpl_a, 36 + 8)[0] == 1000
    assert smpl_a[:44] == smpl_b[:44] and smpl_a[48:] == smpl_b[48:]


def test_loop_off_then_on_keeps_the_rest_of_smpl(sample):
    wavp = os.path.splitext(sample.file_path)[0] + '.wav'
    before = dict(_chunks(open(wavp, 'rb').read()))
    _toggle(sample, False, 0)
    off = dict(_chunks(open(wavp, 'rb').read()))
    assert struct.unpack_from('<I', off[b'smpl'], 28)[0] == 0
    assert off[b'smpl'][:28] == before[b'smpl'][:28]
    assert off[b'agbp'] == before[b'agbp'] and off[b'agbl'] == before[b'agbl']
    assert off[b'data'] == before[b'data']
