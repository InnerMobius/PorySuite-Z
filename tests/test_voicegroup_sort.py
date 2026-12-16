"""Sorting a voicegroup alphabetically must not change what any song plays.

The slot number IS the instrument: a song picks its instrument with
``VOICE , 24``, and that number is a program change in the song's ``.mid``,
which the build turns back into the ``.s``. So putting the slots in a new
order is a renumbering of every song on the voicegroup, not a cosmetic sort.

WHAT MUST NOT BREAK:

* Every song keeps the SAME INSTRUMENT it had. The slot numbers change; the
  sound does not.
* A keysplit reaching into the voicegroup stops the sort outright. Keysplits
  pick slots by number from raw bytes in `keysplit_tables.inc`, which this
  does not rewrite, so a drum kit would be silently repointed.
* Nothing is written when the sort is refused. Every reason to stop is found
  while planning, before the first file is touched.
* The ``.mid`` is renumbered too. Rewriting only the ``.s`` would last until
  the next build regenerated it from the MIDI.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, 'core'),
           os.path.dirname(os.path.abspath(__file__))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _music_fixtures as MF  # noqa: E402

GAME = os.path.join(ROOT_DIR, 'pokefirered')

from core.sound.voicegroup_sort import (  # noqa: E402
    VoicegroupSortRefused, keysplits_into, plan_sort, prepare, songs_using,
    sort_key)


class I:
    """A stand-in for one instrument slot."""

    def __init__(self, name, slot_index=0, filler=False):
        self.friendly_name = name
        self.slot_index = slot_index
        self.is_filler = filler


class VG:
    def __init__(self, name, instruments):
        self.name = name
        self.instruments = instruments


# ── The order ───────────────────────────────────────────────────────────────

def test_named_instruments_come_out_alphabetically():
    vg = VG('voicegroup001', [I('Trumpet'), I('Banjo'), I('Flute')])
    plan = plan_sort(vg)
    assert [vg.instruments[old].friendly_name for old in plan.order] == [
        'Banjo', 'Flute', 'Trumpet']


def test_capitals_do_not_decide_the_order():
    vg = VG('voicegroup001', [I('banjo'), I('Apple'), I('BANANA')])
    plan = plan_sort(vg)
    assert [vg.instruments[old].friendly_name for old in plan.order] == [
        'Apple', 'BANANA', 'banjo']


def test_placeholder_slots_go_to_the_end():
    """They are all the same empty square wave, so they order nothing."""
    vg = VG('voicegroup001',
            [I('Square 1 (50%)', filler=True), I('Trumpet'), I('Banjo')])
    plan = plan_sort(vg)
    names = [vg.instruments[old].friendly_name for old in plan.order]
    assert names == ['Banjo', 'Trumpet', 'Square 1 (50%)']


def test_two_slots_with_the_same_name_keep_their_order():
    vg = VG('voicegroup001', [I('Harp'), I('Banjo'), I('Harp')])
    plan = plan_sort(vg)
    assert plan.order == [1, 0, 2]


def test_an_already_sorted_voicegroup_is_a_no_op():
    vg = VG('voicegroup001', [I('Apple'), I('Banjo'), I('Cello')])
    plan = plan_sort(vg)
    assert plan.is_noop and plan.moved == 0


def test_an_empty_slot_sorts_like_a_placeholder():
    vg = VG('voicegroup001', [None, I('Banjo')])
    plan = plan_sort(vg)
    assert plan.order == [1, 0]


def test_the_remap_is_a_complete_renumbering():
    vg = VG('voicegroup001', [I('Trumpet'), I('Banjo'), I('Flute')])
    plan = plan_sort(vg)
    assert sorted(plan.remap) == [0, 1, 2]
    assert sorted(plan.remap.values()) == [0, 1, 2]


def test_sort_key_survives_an_instrument_it_cannot_read():
    class Odd:
        friendly_name = 'Odd'

        @property
        def is_filler(self):
            raise RuntimeError('no')

    assert sort_key(Odd(), 3)[0] == 0


# ── Against the real project ────────────────────────────────────────────────

REAL = pytest.mark.skipif(
    not os.path.isfile(os.path.join(GAME, 'sound', 'voice_groups.inc')),
    reason='needs the pokefirered sound folder')


@pytest.fixture(scope='module')
def game_copy(tmp_path_factory):
    root = str(tmp_path_factory.mktemp('vg_sort') / 'game')
    shutil.copytree(os.path.join(GAME, 'sound'), os.path.join(root, 'sound'))
    tools = os.path.join(GAME, 'tools', 'mid2agb')
    if os.path.isdir(tools):
        shutil.copytree(tools, os.path.join(root, 'tools', 'mid2agb'))
    yield root
    from core.app_info import get_cache_dir
    shutil.rmtree(get_cache_dir(root), ignore_errors=True)


@REAL
def test_the_songs_on_a_voicegroup_are_found(game_copy):
    labels = songs_using(game_copy, 'voicegroup013')
    assert labels, 'voicegroup013 is used by songs in this project'
    assert all(os.path.isfile(
        os.path.join(game_copy, 'sound', 'songs', 'midi', l + '.s'))
        for l in labels)


@REAL
def test_a_keysplit_into_the_voicegroup_stops_the_sort(game_copy, monkeypatch):
    from core.sound import voicegroup_sort as vs
    monkeypatch.setattr(vs, 'keysplits_into',
                        lambda root, name: ['voicegroup099'])
    vg = VG('voicegroup013', [I('Trumpet'), I('Banjo')])
    with pytest.raises(VoicegroupSortRefused) as err:
        vs.prepare(game_copy, vg)
    said = str(err.value).lower()
    assert 'keysplit' in said and 'nothing was changed' in said


@REAL
def test_a_song_with_no_midi_stops_the_sort(game_copy, monkeypatch):
    from core.sound import voicegroup_sort as vs
    monkeypatch.setattr(vs, 'keysplits_into', lambda root, name: [])
    monkeypatch.setattr(vs, 'songs_using', lambda root, name: ['not_a_song'])
    vg = VG('voicegroup013', [I('Trumpet'), I('Banjo')])
    with pytest.raises(VoicegroupSortRefused) as err:
        vs.prepare(game_copy, vg)
    assert 'nothing was changed' in str(err.value).lower()


@REAL
def test_a_no_op_sort_asks_for_nothing(game_copy):
    """It must not go looking for songs or mid2agb when there is no work."""
    vg = VG('voicegroup013', [I('Apple'), I('Banjo')])
    plan = prepare(game_copy, vg)
    assert plan.is_noop and plan.songs == []


@REAL
def test_keysplit_detection_reads_the_real_file(game_copy):
    """voicegroup013 has nothing splitting into it; the reader must agree."""
    assert keysplits_into(game_copy, 'voicegroup013') == []


# Since 2026-12-15 (owner's authorization) the sort itself is checked on FIXED
# songs, not on the project's: there it failed whenever somebody composed a song
# on the voicegroup. tests/live_music_report.py reports on the project's songs.

FIXED = pytest.mark.skipif(
    not MF.have_reference(), reason='needs the read-only vanilla reference and mid2agb')

#: Stock songs put on one stock voicegroup, 162, in a throwaway midi.cfg. Between
#: them: repeats, loops, echo, held notes, several instrument changes, and the
#: silent events of se_m_sing.
SORTED_SONGS = ('mus_cycling', 'mus_net_center', 'mus_poke_center',
                'mus_rs_vs_trainer', 'mus_victory_gym_leader', 'se_m_sing')


@pytest.fixture
def fixed_game(tmp_path):
    from core.sound.voicegroup_parser import parse_voice_groups
    root = str(tmp_path / 'game')
    midi = MF.vanilla_project(root, SORTED_SONGS, voicegroup='162')
    shutil.copy2(os.path.join(MF.REF, 'sound', 'voice_groups.inc'),
                 os.path.join(root, 'sound'))
    vg = parse_voice_groups(
        os.path.join(root, 'sound', 'voice_groups.inc'))['voicegroup162']
    yield root, midi, vg
    from core.app_info import get_cache_dir
    shutil.rmtree(get_cache_dir(root), ignore_errors=True)


def _played(midi, label, instruments):
    """The instrument OBJECTS a song picks, in order. Objects, not names: two
    slots may share a name, and a swap between them must still be seen."""
    from core.sound.song_parser import parse_song_file
    return [id(instruments[c.value])
            for tr in parse_song_file(os.path.join(midi, label + '.s')).tracks
            for c in tr.commands
            if c.cmd == 'VOICE' and c.value is not None
            and c.value < len(instruments)]


def _everything_but_instruments(midi, label):
    """What the song plays, its instrument numbers left out."""
    from core.sound.safe_song_save import audible_signature
    from core.sound.song_parser import parse_song_file
    sig = audible_signature(parse_song_file(os.path.join(midi, label + '.s')))
    return {t: {g: v for g, v in groups.items() if 'instrument' not in g}
            for t, groups in sig.items()}


def _songs_the_sort_changed(root, midi, vg):
    """Plan and carry out the REAL sort, then every way in which a song is not
    what it was. Empty: every song keeps its instruments and all its music, and
    its .s is exactly what its new .mid builds."""
    from core.sound.safe_song_save import render_s_with_mid2agb
    from core.sound.voicegroup_sort import apply_sort
    labels = songs_using(root, vg.name)
    before = {l: (_played(midi, l, vg.instruments),
                  _everything_but_instruments(midi, l)) for l in labels}
    assert all(p for p, _e in before.values()), 'a song picks no instrument to check'
    plan = prepare(root, vg)                # refusing any of them is a failure
    assert not plan.is_noop and sorted(plan.songs) == sorted(labels)
    apply_sort(root, vg, plan)
    wrong = []
    for l in labels:
        if _played(midi, l, vg.instruments) != before[l][0]:
            wrong.append(f'{l} plays different instruments after the sort')
        if _everything_but_instruments(midi, l) != before[l][1]:
            wrong.append(f'{l} lost or changed music')
        built = render_s_with_mid2agb(
            root, l, MF.read(os.path.join(midi, l + '.mid')))
        if MF.strict_difference(
                MF.read_s(os.path.join(midi, l + '.s')), built, l):
            wrong.append(f'{l}: its .mid no longer builds its .s')
    return wrong


@FIXED
def test_every_song_keeps_the_instrument_it_had(fixed_game):
    """The whole point. Slot numbers move, the sound does not. The real planning
    stage must accept every song, and every song is sorted and checked."""
    root, midi, vg = fixed_game
    assert songs_using(root, 'voicegroup162') == sorted(SORTED_SONGS)
    assert _songs_the_sort_changed(root, midi, vg) == []
    # And the voicegroup really is in order now: the named slots ascend.
    named = [i.friendly_name for i in vg.instruments
             if i and i.friendly_name and not i.is_filler]
    assert named == sorted(named, key=str.lower), 'the slots are not sorted'


@FIXED
@pytest.mark.parametrize('broken', ['one track not renumbered', 'a note lost'])
def test_the_instrument_check_notices_a_broken_sort(fixed_game, monkeypatch, broken):
    """The check above must be able to fail. The renumbering is broken the two
    ways that matter, and the same check has to report it."""
    import io
    import mido
    from core.sound import voicegroup_sort as vs
    real = vs.remap_midi

    def remap(mid_bytes, table):
        good = mido.MidiFile(file=io.BytesIO(real(mid_bytes, table)))
        if broken == 'a note lost':
            tr = next(t for t in good.tracks if any(m.type == 'note_on' for m in t))
            note = next(m for m in tr if m.type == 'note_on' and m.velocity)
            tr[tr.index(note)] = note.copy(velocity=1)
        else:
            old = mido.MidiFile(file=io.BytesIO(mid_bytes))
            k = next(i for i, (a, b) in enumerate(zip(old.tracks, good.tracks))
                     if a != b)
            good.tracks[k] = old.tracks[k]
        buf = io.BytesIO()
        good.save(file=buf)
        return buf.getvalue()
    monkeypatch.setattr(vs, 'remap_midi', remap)
    assert _songs_the_sort_changed(*fixed_game)


@FIXED
def test_slots_past_127_refuse_the_sort_for_that_reason_only(fixed_game):
    """Owner's decision (2026-12-04): a voicegroup a sort would push a played
    instrument past slot 127 in is refused, whole. Any other reason given for
    these in-step songs is a regression."""
    from core.sound.song_parser import parse_song_file
    root, midi, _vg = fixed_game
    used = {c.value for l in SORTED_SONGS
            for tr in parse_song_file(os.path.join(midi, l + '.s')).tracks
            for c in tr.commands if c.cmd == 'VOICE'}
    vg = VG('voicegroup162', [I(('zz %03d' if n in used else 'aa %03d') % n, n)
                              for n in range(160)])
    before = {f: MF.read(os.path.join(midi, f)) for f in os.listdir(midi)}
    with pytest.raises(VoicegroupSortRefused) as err:
        prepare(root, vg)
    said = str(err.value)
    assert 'past slot 127' in said and 'Nothing was changed' in said
    for other in ('only source', 'no longer matches', 'shape of the rebuilt',
                  'no .mid to renumber', 'keysplit', 'could not be found'):
        assert other not in said, f'the sort was refused for another reason: {said}'
    assert before == {f: MF.read(os.path.join(midi, f)) for f in os.listdir(midi)}


@pytest.mark.skipif(not MF.mid2agb(), reason='needs a built mid2agb')
@pytest.mark.parametrize('label, sorts', [
    (MF.SILENT_EVENTS, True), (MF.HEADER_SETTING, False), (MF.WRITTEN_OUT, False)])
def test_songs_written_differently_are_sorted_or_refused_whole(tmp_path, label, sorts):
    """What the sort does today with the three harmless differences of BUGS.md
    2026-12-15. An .s that is exactly its .mid's build sorts, silent events and
    all. One that is not, even harmlessly, stops the sort before anything is
    written: the established contract (C70), pinned here, not changed."""
    root = str(tmp_path / 'game')
    midi = MF.fixture_project(root, [label])
    vg = VG('voicegroup900', [I('slot %03d' % (127 - n), n) for n in range(128)])
    try:
        if sorts:
            assert _songs_the_sort_changed(root, midi, vg) == []
            return
        before = {f: MF.read(os.path.join(midi, f)) for f in os.listdir(midi)}
        with pytest.raises(VoicegroupSortRefused) as err:
            prepare(root, vg)
        assert label in str(err.value) and 'no longer matches' in str(err.value)
        assert before == {f: MF.read(os.path.join(midi, f)) for f in os.listdir(midi)}
    finally:
        from core.app_info import get_cache_dir
        shutil.rmtree(get_cache_dir(root), ignore_errors=True)


REF = r'C:\GBA\READONLYREFERENCE\pokefirered'


@pytest.mark.skipif(
    not os.path.isfile(os.path.join(REF, 'sound', 'voice_groups.inc')),
    reason='needs the read-only vanilla reference')
def test_a_whole_vanilla_voicegroup_is_planned_and_sorted(tmp_path):
    """prepare() plans the WHOLE sort for a vanilla voicegroup (two songs, every
    .s what mid2agb builds from its .mid), and apply_sort carries every song:
    each keeps the instruments it played. Nothing in the plan is bypassed."""
    pytest.importorskip('mido')
    from core.sound.song_compiler import find_mid2agb
    exe = find_mid2agb(GAME)
    if not exe:
        pytest.skip('mid2agb is not available')
    from core.sound.safe_song_save import render_s_with_mid2agb
    from core.sound.song_parser import parse_song_file
    from core.sound.voicegroup_parser import parse_voice_groups
    root = str(tmp_path / 'game')
    midi = os.path.join(root, 'sound', 'songs', 'midi')
    os.makedirs(midi)
    os.makedirs(os.path.join(root, 'tools', 'mid2agb'))
    shutil.copy2(exe, os.path.join(root, 'tools', 'mid2agb'))
    ref_midi = os.path.join(REF, 'sound', 'songs', 'midi')
    shutil.copy2(os.path.join(ref_midi, 'midi.cfg'), midi)
    shutil.copy2(os.path.join(REF, 'sound', 'voice_groups.inc'), os.path.join(root, 'sound'))
    labels = ('mus_net_center', 'mus_poke_center')       # vanilla voicegroup162
    for label in labels:
        with open(os.path.join(ref_midi, label + '.mid'), 'rb') as fh:
            mid = fh.read()
        with open(os.path.join(midi, label + '.mid'), 'wb') as fh:
            fh.write(mid)
        with open(os.path.join(midi, label + '.s'), 'wb') as fh:
            fh.write(render_s_with_mid2agb(root, label, mid).encode('latin-1'))
    vg = parse_voice_groups(os.path.join(root, 'sound', 'voice_groups.inc'))['voicegroup162']
    names = [i.friendly_name if i else '' for i in vg.instruments]

    def played(label, names):
        return [names[c.value]
                for tr in parse_song_file(os.path.join(midi, label + '.s')).tracks
                for c in tr.commands
                if c.cmd == 'VOICE' and c.value is not None and c.value < len(names)]
    before = {label: played(label, names) for label in labels}
    assert all(before.values())

    plan = prepare(root, vg)
    assert sorted(plan.songs) == sorted(labels) and not plan.is_noop
    from core.sound.voicegroup_sort import apply_sort
    report = apply_sort(root, vg, plan)
    assert sorted(report['songs']) == sorted(labels)
    after_names = [i.friendly_name if i else '' for i in vg.instruments]
    for label in labels:
        assert played(label, after_names) == before[label], label
    try:
        from core.app_info import get_cache_dir
        shutil.rmtree(get_cache_dir(root), ignore_errors=True)
    except Exception:
        pass
