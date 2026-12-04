# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 4, 6, 12, 15 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""MIDI Import pipeline for PorySuite-Z Sound Editor.

Reads MIDI files, extracts metadata (tracks, instruments, tempo, duration),
runs mid2agb to convert to GBA assembly, and registers the new song in
song_table.inc, songs.h, and midi.cfg.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Optional, List, Tuple

import mido

_log = logging.getLogger("SoundEditor.MidiImport")


# ── General MIDI instrument names (0-127) ──────────────────────────────────

GM_INSTRUMENTS = [
    "Acoustic Grand Piano", "Bright Acoustic Piano", "Electric Grand Piano",
    "Honky-tonk Piano", "Electric Piano 1", "Electric Piano 2", "Harpsichord",
    "Clavinet", "Celesta", "Glockenspiel", "Music Box", "Vibraphone",
    "Marimba", "Xylophone", "Tubular Bells", "Dulcimer", "Drawbar Organ",
    "Percussive Organ", "Rock Organ", "Church Organ", "Reed Organ",
    "Accordion", "Harmonica", "Tango Accordion", "Nylon Guitar",
    "Steel Guitar", "Jazz Guitar", "Clean Guitar", "Muted Guitar",
    "Overdriven Guitar", "Distortion Guitar", "Guitar Harmonics",
    "Acoustic Bass", "Electric Bass (finger)", "Electric Bass (pick)",
    "Fretless Bass", "Slap Bass 1", "Slap Bass 2", "Synth Bass 1",
    "Synth Bass 2", "Violin", "Viola", "Cello", "Contrabass",
    "Tremolo Strings", "Pizzicato Strings", "Orchestral Harp", "Timpani",
    "String Ensemble 1", "String Ensemble 2", "Synth Strings 1",
    "Synth Strings 2", "Choir Aahs", "Voice Oohs", "Synth Choir",
    "Orchestra Hit", "Trumpet", "Trombone", "Tuba", "Muted Trumpet",
    "French Horn", "Brass Section", "Synth Brass 1", "Synth Brass 2",
    "Soprano Sax", "Alto Sax", "Tenor Sax", "Baritone Sax", "Oboe",
    "English Horn", "Bassoon", "Clarinet", "Piccolo", "Flute", "Recorder",
    "Pan Flute", "Blown Bottle", "Shakuhachi", "Whistle", "Ocarina",
    "Lead 1 (square)", "Lead 2 (sawtooth)", "Lead 3 (calliope)",
    "Lead 4 (chiff)", "Lead 5 (charang)", "Lead 6 (voice)",
    "Lead 7 (fifths)", "Lead 8 (bass + lead)", "Pad 1 (new age)",
    "Pad 2 (warm)", "Pad 3 (polysynth)", "Pad 4 (choir)",
    "Pad 5 (bowed)", "Pad 6 (metallic)", "Pad 7 (halo)", "Pad 8 (sweep)",
    "FX 1 (rain)", "FX 2 (soundtrack)", "FX 3 (crystal)", "FX 4 (atmosphere)",
    "FX 5 (brightness)", "FX 6 (goblins)", "FX 7 (echoes)", "FX 8 (sci-fi)",
    "Sitar", "Banjo", "Shamisen", "Koto", "Kalimba", "Bagpipe", "Fiddle",
    "Shanai", "Tinkle Bell", "Agogo", "Steel Drums", "Woodblock",
    "Taiko Drum", "Melodic Tom", "Synth Drum", "Reverse Cymbal",
    "Guitar Fret Noise", "Breath Noise", "Seashore", "Bird Tweet",
    "Telephone Ring", "Helicopter", "Applause", "Gunshot",
]


@dataclass
class MidiTrackInfo:
    """Info about one track in a MIDI file."""
    channel: int
    name: str              # Track name from MIDI, or "Track N"
    instrument_num: int    # GM instrument number (0-127), -1 for drums
    instrument_name: str   # Human-readable GM instrument name
    note_count: int
    note_min: int          # Lowest MIDI note
    note_max: int          # Highest MIDI note
    is_drums: bool         # True if channel 10 (drums)


@dataclass
class MidiFileInfo:
    """Parsed metadata from a MIDI file."""
    path: str
    filename: str
    tracks: List[MidiTrackInfo] = field(default_factory=list)
    tempo_bpm: float = 120.0
    duration_sec: float = 0.0
    ticks_per_beat: int = 480
    midi_type: int = 0     # 0 or 1
    total_notes: int = 0
    total_measures: int = 0
    time_sig_num: int = 4  # e.g. 4 in 4/4
    time_sig_den: int = 4  # e.g. 4 in 4/4


def read_midi_info(midi_path: str) -> MidiFileInfo:
    """Read a MIDI file and extract track/instrument/tempo metadata."""
    mid = mido.MidiFile(midi_path)

    info = MidiFileInfo(
        path=midi_path,
        filename=os.path.basename(midi_path),
        ticks_per_beat=mid.ticks_per_beat,
        midi_type=mid.type,
        duration_sec=mid.length,
    )

    # Extract tempo from the first tempo message
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'set_tempo':
                info.tempo_bpm = round(mido.tempo2bpm(msg.tempo), 1)
                break
        if info.tempo_bpm != 120.0:
            break

    # Build per-channel info
    channel_notes: dict[int, list[int]] = {}       # channel -> [note pitches]
    channel_programs: dict[int, int] = {}           # channel -> last program number
    channel_names: dict[int, str] = {}              # channel -> track name

    for i, track in enumerate(mid.tracks):
        track_name = None
        for msg in track:
            if msg.type == 'track_name':
                track_name = msg.name
            elif msg.type == 'program_change':
                channel_programs[msg.channel] = msg.program
            elif msg.type == 'note_on' and msg.velocity > 0:
                channel_notes.setdefault(msg.channel, []).append(msg.note)

        # Associate name with channels in this track
        if track_name:
            for msg in track:
                if hasattr(msg, 'channel') and msg.channel not in channel_names:
                    channel_names[msg.channel] = track_name

    # Build track info for each active channel
    for ch in sorted(channel_notes.keys()):
        notes = channel_notes[ch]
        is_drums = (ch == 9)  # MIDI channel 10 = index 9 = drums
        prog = channel_programs.get(ch, 0)
        gm_name = "Drums" if is_drums else (
            GM_INSTRUMENTS[prog] if 0 <= prog < 128 else f"Program {prog}")

        name = channel_names.get(ch, f"Channel {ch + 1}")

        info.tracks.append(MidiTrackInfo(
            channel=ch + 1,  # 1-based for display
            name=name,
            instrument_num=-1 if is_drums else prog,
            instrument_name=gm_name,
            note_count=len(notes),
            note_min=min(notes) if notes else 0,
            note_max=max(notes) if notes else 0,
            is_drums=is_drums,
        ))

    info.total_notes = sum(t.note_count for t in info.tracks)

    # Compute total measures from time signature and total ticks
    ts_num, ts_den = 4, 4
    total_ticks = 0
    for track in mid.tracks:
        track_ticks = 0
        for msg in track:
            track_ticks += msg.time
            if msg.type == 'time_signature':
                ts_num = msg.numerator
                ts_den = msg.denominator
        total_ticks = max(total_ticks, track_ticks)

    info.time_sig_num = ts_num
    info.time_sig_den = ts_den
    # ticks/measure = TPB * 4 * (num/den). Use real division so denominators
    # other than 4 (6/8, 7/8, …) don't collapse to zero via integer floor and
    # crash the measure count with a divide-by-zero.
    if ts_den:
        ticks_per_measure = max(1, round(mid.ticks_per_beat * 4 * ts_num / ts_den))
    else:
        ticks_per_measure = mid.ticks_per_beat * 4
    info.total_measures = max(1, -(-total_ticks // ticks_per_measure))  # ceiling division

    return info


# ── mid2agb conversion ─────────────────────────────────────────────────────

@dataclass
class Mid2AgbSettings:
    """Settings for mid2agb conversion."""
    voicegroup_num: int = 0
    reverb: int = 0           # 0 = off, 1-127
    master_volume: int = 127  # 0-127
    priority: int = 0         # 0-127
    exact_gate: bool = True   # -E flag (almost always True)
    high_resolution: bool = False  # -X flag (48 clocks/beat)
    no_compression: bool = False   # -N flag


def _find_mid2agb(project_root: str) -> Optional[str]:
    """Locate the mid2agb executable in the project."""
    if sys.platform == "win32":
        # Windows: only consider .exe — the extensionless file is a Linux ELF
        p = os.path.join(project_root, "tools", "mid2agb", "mid2agb.exe")
        return p if os.path.isfile(p) else None
    # Linux / macOS
    candidates = [
        os.path.join(project_root, "tools", "mid2agb", "mid2agb"),
        os.path.join(project_root, "tools", "mid2agb", "mid2agb.exe"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def _split_type0_to_type1(mid: mido.MidiFile) -> mido.MidiFile:
    """Convert a Type 0 MIDI (single track, all channels) to Type 1.

    mid2agb expects one MIDI track per channel. Type 0 files have everything
    in one track, so we split channel messages into separate tracks and put
    global meta events (tempo, time sig) in a conductor track.
    """
    src = mid.tracks[0]

    # Separate messages by channel; meta/sysex go to conductor track (key -1)
    buckets: dict[int, list] = {-1: []}  # -1 = conductor
    abs_time = 0
    for msg in src:
        abs_time += msg.time
        tagged = msg.copy(time=abs_time)  # store absolute time temporarily
        if msg.is_meta:
            buckets[-1].append(tagged)
        elif hasattr(msg, 'channel'):
            buckets.setdefault(msg.channel, []).append(tagged)
        else:
            # sysex or other — put in conductor
            buckets[-1].append(tagged)

    # Build new MidiFile
    out = mido.MidiFile(type=1, ticks_per_beat=mid.ticks_per_beat)

    # Ensure conductor track has end_of_track
    conductor = buckets.pop(-1)
    _abs_to_delta(conductor)
    if not any(m.type == 'end_of_track' for m in conductor):
        conductor.append(mido.MetaMessage('end_of_track', time=0))
    out.tracks.append(mido.MidiTrack(conductor))

    # One track per channel, sorted by channel number
    for ch in sorted(buckets.keys()):
        msgs = buckets[ch]
        _abs_to_delta(msgs)
        if not any(m.type == 'end_of_track' for m in msgs):
            msgs.append(mido.MetaMessage('end_of_track', time=0))
        out.tracks.append(mido.MidiTrack(msgs))

    return out


def _abs_to_delta(msgs: list) -> None:
    """Convert absolute-time messages back to delta-time (in place)."""
    prev = 0
    for msg in msgs:
        abs_t = msg.time
        msg.time = abs_t - prev
        prev = abs_t


def _deduplicate_simultaneous_notes(mid: mido.MidiFile) -> mido.MidiFile:
    """Remove duplicate simultaneous note_on events per channel per tick.

    When multiple note_on events fire on the same channel at the same absolute
    tick (e.g. kick+hihat+snare all on beat 1 of a drum track), mid2agb emits
    a separate NOTE command for every one. This bloats the per-track event
    count and causes mid2agb to truncate the track before the song ends.

    For each (channel, absolute_tick) group with more than one note_on, we keep
    only the highest-velocity note and drop the rest (plus their matching
    note_offs). No audible impact on GBA playback: M4A is monophonic per
    channel, so only one note plays at a time anyway.
    """
    out = mido.MidiFile(type=mid.type, ticks_per_beat=mid.ticks_per_beat)

    for track in mid.tracks:
        # Convert to absolute times (works for both Message and MetaMessage)
        abs_msgs = []
        t = 0
        for msg in track:
            t += msg.time
            abs_msgs.append(msg.copy(time=t))

        # Group note_ons by (channel, absolute_tick) — only real note_on events
        simultaneous: dict[tuple, list] = {}
        for i, msg in enumerate(abs_msgs):
            if msg.type == 'note_on' and msg.velocity > 0:
                key = (msg.channel, msg.time)
                simultaneous.setdefault(key, []).append((i, msg.note, msg.velocity))

        # For each chord (>1 note_on at the same channel+tick) keep ONE note.
        # Which one matters — M4A is monophonic per track, so the survivor is
        # what you hear:
        #   • Melodic channels: keep the HIGHEST-PITCH note. In almost all
        #     arrangements the melody is the top voice of a chord, so keeping
        #     the top note preserves the tune. (Keeping the loudest note here —
        #     the old behaviour — dropped the melody wherever a harmony/bass
        #     note happened to be louder, which is exactly "some notes are the
        #     wrong notes".)
        #   • Drum channel (9): keep the LOUDEST hit (a kick matters more than
        #     a hi-hat); pitch is meaningless for percussion.
        drop_indices: set[int] = set()
        # bag of (channel, note) → remaining note_offs to drop for each dropped note_on
        drop_note_off_bag: dict[tuple, int] = {}
        for (grp_ch, _tick), group in simultaneous.items():
            if len(group) < 2:
                continue
            if grp_ch == 9:  # drums — loudest wins
                group.sort(key=lambda x: x[2], reverse=True)
            else:            # melodic — top note (the melody) wins
                group.sort(key=lambda x: (x[1], x[2]), reverse=True)
            for idx, note, _vel in group[1:]:
                drop_indices.add(idx)
                key = (abs_msgs[idx].channel, note)
                drop_note_off_bag[key] = drop_note_off_bag.get(key, 0) + 1

        # Drop matching note_offs for each dropped note_on (one-for-one).
        # IMPORTANT: check msg.type BEFORE accessing .channel — MetaMessage
        # objects (end_of_track, set_tempo, etc.) have no .channel attribute.
        for i, msg in enumerate(abs_msgs):
            if i in drop_indices:
                continue
            if msg.type not in ('note_off', 'note_on'):
                continue
            if msg.type == 'note_off' or msg.velocity == 0:
                key = (msg.channel, msg.note)
                if drop_note_off_bag.get(key, 0) > 0:
                    drop_indices.add(i)
                    drop_note_off_bag[key] -= 1
                    if drop_note_off_bag[key] == 0:
                        del drop_note_off_bag[key]

        dropped = len(drop_indices)
        if dropped:
            _log.debug(
                "dedup track: dropped %d simultaneous note_on(s) "
                "(was %d events, now %d)",
                dropped, len(abs_msgs), len(abs_msgs) - dropped,
            )

        # Rebuild track with delta times
        clean = [msg for i, msg in enumerate(abs_msgs) if i not in drop_indices]
        _abs_to_delta(clean)
        out.tracks.append(mido.MidiTrack(clean))

    return out


def _split_polyphony_to_voices(mid: mido.MidiFile, drum_channel: int = 9):
    """Split overlapping notes on each MELODIC channel across extra channels so
    the monophonic GBA engine can play the whole chord/arpeggio.

    The old approach threw chord notes away (a 2-voice arpeggio became a
    scrambled single line). Instead, within any group of overlapping notes the
    HIGHEST pitch stays on the original channel (voice 0 = the top line) and
    each lower voice moves to a freshly-allocated free channel — so a track's
    worth of notes becomes one GBA track per voice, and nothing is lost.

    The drum channel is left untouched (percussion is genuinely one-shot).
    Returns a new MidiFile.
    """
    ticks = mid.ticks_per_beat

    # ── Collect notes + non-note events per channel (absolute time) ──────────
    # notes[ch] = list of dicts {start, end, note, vel}
    notes: dict[int, list[dict]] = {}
    others: dict[int, list] = {}   # ch -> [(abs_time, msg)] non-note channel msgs
    conductor: list = []           # (abs_time, meta msg)
    for track in mid.tracks:
        t = 0
        pending: dict[tuple, list[int]] = {}   # (ch, note) -> [start times]
        for msg in track:
            t += msg.time
            ch = getattr(msg, 'channel', None)
            if ch is None:
                if msg.is_meta and msg.type != 'end_of_track':
                    conductor.append((t, msg))
                continue
            if msg.type == 'note_on' and msg.velocity > 0:
                pending.setdefault((ch, msg.note), []).append((t, msg.velocity))
                notes.setdefault(ch, [])
            elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                st_list = pending.get((ch, msg.note))
                if st_list:
                    start, vel = st_list.pop(0)
                    notes.setdefault(ch, []).append(
                        {'start': start, 'end': t, 'note': msg.note, 'vel': vel})
            else:
                others.setdefault(ch, []).append((t, msg))

    used = set(notes) | set(others)
    free = [c for c in range(16) if c != drum_channel and c not in used]

    out = mido.MidiFile(type=1, ticks_per_beat=ticks)
    # conductor track
    conductor.sort(key=lambda x: x[0])
    cond = [m.copy(time=at) for at, m in conductor]
    _abs_to_delta(cond)
    cond.append(mido.MetaMessage('end_of_track', time=0))
    out.tracks.append(mido.MidiTrack(cond))

    def emit_channel(ch_out, chan_notes, chan_others):
        events = []
        for n in chan_notes:
            events.append((n['start'], mido.Message(
                'note_on', channel=ch_out, note=n['note'], velocity=n.get('vel', 100))))
            events.append((n['end'], mido.Message(
                'note_off', channel=ch_out, note=n['note'], velocity=0)))
        for at, m in chan_others:
            events.append((at, m.copy(channel=ch_out)))
        # stable sort: at a tick, note_off before note_on so a retrigger of the
        # same pitch doesn't cancel itself
        order = {'note_off': 0}
        events.sort(key=lambda e: (e[0], order.get(e[1].type, 1)))
        msgs = [m.copy(time=at) for at, m in events]
        _abs_to_delta(msgs)
        msgs.append(mido.MetaMessage('end_of_track', time=0))
        out.tracks.append(mido.MidiTrack(msgs))

    # A voice only earns its own GBA track if it's a real independent line;
    # a couple of stray legato overlaps fold back to the main voice (they play
    # mono, an inaudible cut) rather than burning a whole track on one note.
    MIN_VOICE_NOTES = 4

    for ch in sorted(notes):
        chan_notes = notes[ch]
        chan_others = others.get(ch, [])
        if ch == drum_channel:
            # percussion: collapse same-tick stacks to the loudest hit (the old
            # drum-thinning) — pitch is meaningless, and it keeps the buffer lean
            by_tick: dict[int, list[dict]] = {}
            for n in chan_notes:
                by_tick.setdefault(n['start'], []).append(n)
            kept = []
            for grp in by_tick.values():
                kept.append(max(grp, key=lambda n: n.get('vel', 0)))
            emit_channel(ch, kept, chan_others)
            continue
        # assign notes to voices: highest pitch = voice 0. Greedy — a note joins
        # the lowest voice whose previous note has already ended.
        chan_notes.sort(key=lambda n: (n['start'], -n['note']))
        voices: list[list[dict]] = []
        voice_end: list[int] = []
        for n in chan_notes:
            placed = False
            for vi in range(len(voices)):
                if voice_end[vi] <= n['start']:
                    voices[vi].append(n)
                    voice_end[vi] = n['end']
                    placed = True
                    break
            if not placed:
                voices.append([n])
                voice_end.append(n['end'])
        # keep substantial voices as separate tracks; fold thin ones into voice 0
        main = voices[0] if voices else []
        keep_voices = [main]
        for v in voices[1:]:
            if len(v) >= MIN_VOICE_NOTES and free:
                keep_voices.append(v)
            else:
                main.extend(v)   # fold back (plays mono where it overlaps)
        main.sort(key=lambda n: n['start'])
        for vi, vnotes in enumerate(keep_voices):
            # every voice carries the channel's control events (program change,
            # pan, volume…) so a split-off voice plays the SAME instrument as
            # its parent instead of defaulting to voicegroup slot 0.
            emit_channel(ch if vi == 0 else free.pop(0), vnotes, chan_others)
    return out


def process_midi_for_import(src_path, keep_channels, merge_map, out_path):
    """Rewrite a MIDI to honour the import wizard's track selection, then return
    `out_path`.

    keep_channels: set of 1-based MIDI channels to import (others are dropped).
    merge_map: {source_1based: target_1based} — the source channel's notes are
        folded onto the target channel, so a merged duplicate group becomes one
        M4A track. Global meta (tempo / time-sig) is kept on a conductor track.

    mid2agb's per-channel dedupe (run later) flattens any overlap a merge
    creates — M4A is monophonic per track — so a merged track costs one voice.
    """
    mid = mido.MidiFile(src_path)
    keep0 = {c - 1 for c in keep_channels}
    remap0 = {s - 1: t - 1 for s, t in (merge_map or {}).items()}
    conductor: list = []
    by_chan: dict[int, list] = {}
    for track in mid.tracks:
        t = 0
        for msg in track:
            t += msg.time
            ch = getattr(msg, "channel", None)
            if ch is None:
                if msg.is_meta and msg.type != "end_of_track":
                    conductor.append(msg.copy(time=t))
                continue
            if ch not in keep0:
                continue
            eff = remap0.get(ch, ch)
            m2 = msg.copy(time=t)
            try:
                m2.channel = eff
            except (AttributeError, ValueError):
                pass
            by_chan.setdefault(eff, []).append(m2)

    out = mido.MidiFile(type=1, ticks_per_beat=mid.ticks_per_beat)
    conductor.sort(key=lambda m: m.time)
    _abs_to_delta(conductor)
    if not any(m.type == "end_of_track" for m in conductor):
        conductor.append(mido.MetaMessage("end_of_track", time=0))
    out.tracks.append(mido.MidiTrack(conductor))
    for ch in sorted(by_chan):
        msgs = by_chan[ch]
        msgs.sort(key=lambda m: m.time)
        _abs_to_delta(msgs)
        if not any(m.type == "end_of_track" for m in msgs):
            msgs.append(mido.MetaMessage("end_of_track", time=0))
        out.tracks.append(mido.MidiTrack(msgs))
    out.save(out_path)
    return out_path


def run_mid2agb(
    project_root: str,
    midi_path: str,
    output_label: str,
    settings: Mid2AgbSettings,
) -> Tuple[bool, str, str]:
    """Run mid2agb to convert a MIDI file to a GBA .s assembly file.

    Args:
        project_root: Path to the pokefirered project root.
        midi_path: Path to the input .mid file.
        output_label: The song label (e.g. "mus_my_song") — used for
            the output filename and assembly label.
        settings: Conversion settings.

    Returns:
        (success, output_s_path, error_message)
    """
    mid2agb = _find_mid2agb(project_root)
    if not mid2agb:
        return False, "", "mid2agb not found in tools/mid2agb/"

    # The .mid must be in sound/songs/midi/ for the build system
    midi_dir = os.path.join(project_root, "sound", "songs", "midi")
    os.makedirs(midi_dir, exist_ok=True)

    # Copy MIDI to the project's midi directory, cleaning problematic
    # meta events that mid2agb can't handle ("failed to read event text").
    # mid2agb chokes on text events, lyrics, markers, cue points, etc.
    # Also converts Type 0 (single-track) MIDIs to Type 1 (multi-track)
    # because mid2agb expects one track per channel.
    # Save as <label>.mid, NOT the original filename. Using the original
    # name (e.g. "battletest_FINAL.mid") leaves a stray .mid that the
    # Makefile's wildcard picks up and tries to build, breaking make.
    midi_dest = os.path.join(midi_dir, output_label + ".mid")

    # Refuse to silently overwrite a populated .mid at the destination.
    # If midi_dest exists with >30 bytes (i.e. it's not a placeholder
    # stub) AND the incoming source has different content, bail out
    # with a clear error. The classic failure mode this prevents: the
    # user picks the wrong source file in the import dialog (e.g. another song's
    # MIDI when intending overture's), and shutil.copy2 silently destroys
    # the existing overture .mid. Subsequent builds then regenerate
    # overture.s from that other song's notes, corrupting hand-edited work.
    if os.path.isfile(midi_dest):
        try:
            existing_size = os.path.getsize(midi_dest)
        except OSError:
            existing_size = 0
        if existing_size > 30:
            try:
                with open(midi_dest, 'rb') as df:
                    existing_bytes = df.read()
                with open(midi_path, 'rb') as sf:
                    incoming_bytes = sf.read()
            except OSError:
                existing_bytes = b''
                incoming_bytes = b'\x00'
            if existing_bytes != incoming_bytes:
                raise FileExistsError(
                    f"Refusing to overwrite '{output_label}.mid' — "
                    f"destination already contains {existing_size} bytes "
                    f"of MIDI data that differs from the import source. "
                    f"This protects against accidentally destroying a "
                    f"song's existing .mid (which would otherwise cause "
                    f"its .s to be regenerated with wrong content on the "
                    f"next build). Back up or delete that .mid manually "
                    f"before retrying the import."
                )

    try:
        _KEEP_META = {'set_tempo', 'time_signature', 'end_of_track'}
        mid = mido.MidiFile(midi_path)

        # Strip unsupported meta events from all tracks
        for track in mid.tracks:
            track[:] = [
                msg for msg in track
                if not msg.is_meta or msg.type in _KEEP_META
            ]

        # Convert Type 0 → Type 1: split single track into per-channel tracks
        if mid.type == 0 and len(mid.tracks) == 1:
            mid = _split_type0_to_type1(mid)

        # Split polyphony into voices so chords/arpeggios survive the GBA's
        # one-note-per-track engine (a melodic chord becomes N tracks instead
        # of being collapsed to a scrambled single line), and thin same-tick
        # drum stacks to the loudest hit (keeps mid2agb's buffer from
        # overflowing on kick+snare+cymbal beats).
        mid = _split_polyphony_to_voices(mid)

        mid.save(midi_dest)
    except Exception:
        # If mido can't parse it either, just copy raw and let mid2agb
        # report the real error
        if os.path.abspath(midi_path) != os.path.abspath(midi_dest):
            shutil.copy2(midi_path, midi_dest)

    # Output .s file goes alongside the .mid
    s_filename = output_label + ".s"
    s_path = os.path.join(midi_dir, s_filename)

    # Build command
    cmd = [mid2agb, midi_dest, s_path, f"-L{output_label}"]
    cmd.append(f"-V{settings.master_volume}")
    cmd.append(f"-G{settings.voicegroup_num}")
    if settings.priority > 0:
        cmd.append(f"-P{settings.priority}")
    if settings.reverb > 0:
        cmd.append(f"-R{settings.reverb}")
    if settings.exact_gate:
        cmd.append("-E")
    if settings.high_resolution:
        cmd.append("-X")
    if settings.no_compression:
        cmd.append("-N")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
            cwd=project_root,
        )
        if result.returncode != 0:
            err = result.stderr.strip() or result.stdout.strip() or "Unknown error"
            return False, "", f"mid2agb failed: {err}"

        if not os.path.isfile(s_path):
            return False, "", "mid2agb ran but no .s file was produced"

        return True, s_path, ""

    except FileNotFoundError:
        return False, "", f"Could not run mid2agb at {mid2agb}"
    except subprocess.TimeoutExpired:
        return False, "", "mid2agb timed out (30s limit)"
    except Exception as e:
        return False, "", f"mid2agb error: {e}"


# ── Song registration ──────────────────────────────────────────────────────

def _next_constant_index(project_root: str) -> int:
    """Find the next available index by counting entries in song_table.inc.

    This is authoritative — song_table.inc defines the actual order, and
    the index in songs.h must match the position in the table.  Scanning
    songs.h for the max #define is unreliable because stale constants
    from deleted songs can inflate the number.
    """
    table_path = os.path.join(project_root, "sound", "song_table.inc")
    count = 0
    if os.path.isfile(table_path):
        with open(table_path, encoding="utf-8") as f:
            for line in f:
                if line.strip().startswith("song "):
                    count += 1
    return count


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4, §15, §6 first. Contracts it carries: C17.
# What: Registers an imported song (songs.h, song table, midi.cfg line) and settles midi.cfg by
#   content.
# Why: It used to touch every .s, which hid later DAW edits (2026-11-12); now content-based settle.
# Record: BUGS_ARCHIVE: 'FIXED — an edit made in PoryDAW never reaches the ROM: PorySuite backdated
#   the `.mid` so make skipped mid2agb — 2026-11-12'
# Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change made
#   the build rebuild every song - 2026-11-15'
def register_song(
    project_root: str,
    label: str,
    constant: str,
    music_player: int = 0,
    settings: Optional[Mid2AgbSettings] = None,
) -> Tuple[bool, str]:
    """Register a new song in song_table.inc, songs.h, and midi.cfg.

    Args:
        project_root: Path to pokefirered root.
        label: Assembly label (e.g. "mus_my_song").
        constant: Constant name (e.g. "MUS_MY_SONG").
        music_player: 0 = BGM, 1 = SE1, 2 = SE2, 3 = SE3.
        settings: Mid2AgbSettings used during conversion (for midi.cfg).

    Returns:
        (success, error_message)
    """
    if settings is None:
        settings = Mid2AgbSettings()

    # ── 1. Add to songs.h ──────────────────────────────────────────────
    songs_h = os.path.join(project_root, "include", "constants", "songs.h")
    if not os.path.isfile(songs_h):
        return False, "include/constants/songs.h not found"

    next_idx = _next_constant_index(project_root)

    with open(songs_h, encoding="utf-8") as f:
        content = f.read()

    # Find the last #define line and add after it
    lines = content.split('\n')
    last_define_idx = -1
    for i, line in enumerate(lines):
        if re.match(r'#define\s+(?:MUS|SE)_\w+', line):
            last_define_idx = i

    if last_define_idx == -1:
        return False, "Could not find existing constants in songs.h"

    # Check for duplicate
    if f"#define {constant} " in content or f"#define {constant}\t" in content:
        return False, f"Constant {constant} already exists in songs.h"

    new_line = f"#define {constant} {next_idx}"
    lines.insert(last_define_idx + 1, new_line)

    with open(songs_h, "w", encoding="utf-8", newline="\n") as f:
        f.write('\n'.join(lines))

    # ── 2. Add to song_table.inc ───────────────────────────────────────
    table_path = os.path.join(project_root, "sound", "song_table.inc")
    if not os.path.isfile(table_path):
        return False, "sound/song_table.inc not found"

    with open(table_path, encoding="utf-8") as f:
        table_content = f.read()

    # Add entry before the end marker or at the end of the song entries
    new_entry = f"\tsong {label}, {music_player}, 0\n"

    # Find the last 'song' line
    table_lines = table_content.split('\n')
    last_song_idx = -1
    for i, line in enumerate(table_lines):
        if line.strip().startswith('song '):
            last_song_idx = i

    if last_song_idx == -1:
        return False, "Could not find song entries in song_table.inc"

    table_lines.insert(last_song_idx + 1, new_entry.rstrip())

    with open(table_path, "w", encoding="utf-8", newline="\n") as f:
        f.write('\n'.join(table_lines))

    # ── 3. Add to midi.cfg ─────────────────────────────────────────────
    cfg_path = os.path.join(project_root, "sound", "songs", "midi", "midi.cfg")
    if os.path.isfile(cfg_path):
        # Build the config line to match existing format
        mid_filename = label + ".mid"
        flags = []
        if settings.exact_gate:
            flags.append("-E")
        if settings.reverb > 0:
            flags.append(f"-R{settings.reverb}")
        flags.append(f"-G{settings.voicegroup_num}")
        flags.append(f"-V{settings.master_volume:03d}")
        if settings.priority > 0:
            flags.append(f"-P{settings.priority}")

        cfg_line = f"{mid_filename}:{' ' * max(1, 30 - len(mid_filename))}{' '.join(flags)}\n"

        with open(cfg_path, "a", encoding="utf-8", newline="\n") as f:
            f.write(cfg_line)

        # midi.cfg is a Makefile dependency for EVERY .s, so appending to it
        # makes it newer than all of them and the next build would re-run
        # mid2agb on every song — including ones whose .mid is a placeholder,
        # which wipes them to a 0-track header.
        #
        # This used to stamp every .s to "now" to stop that. It worked, and it
        # also made every .s newer than every .mid, so a song edited in an
        # external DAW could never rebuild: make saw the .s as current and
        # skipped the conversion, and the edit never reached the ROM.
        #
        # Decide by content instead (midi_cfg_freshness): every song the new
        # line does not affect is left current, and a genuinely newer .mid
        # still rebuilds its own .s. If that fails, nothing is hidden: the
        # build rebuilds what make thinks is stale, which is never wrong.
        try:
            from core.sound.midi_cfg_freshness import settle_for_cfg_path
            settle_for_cfg_path(cfg_path)
        except Exception as exc:
            logging.getLogger("SoundEditor.MidiImporter").warning(
                "Could not settle midi.cfg after the import: %s", exc)

    return True, ""


# ── Full import pipeline ───────────────────────────────────────────────────

@dataclass
class ImportResult:
    """Result of a full MIDI import operation."""
    success: bool
    s_file_path: str = ""
    constant: str = ""
    label: str = ""
    error: str = ""
    warnings: List[str] = field(default_factory=list)


def import_midi(
    project_root: str,
    midi_path: str,
    constant: str,
    music_player: int = 0,
    settings: Optional[Mid2AgbSettings] = None,
) -> ImportResult:
    """Full MIDI import: convert with mid2agb, then register in all files.

    Args:
        project_root: Path to pokefirered root.
        midi_path: Path to the .mid file to import.
        constant: Song constant name (e.g. "MUS_MY_SONG").
        music_player: 0 = BGM, 1 = SE1, 2 = SE2, 3 = SE3.
        settings: Conversion settings.

    Returns:
        ImportResult with success status and details.
    """
    if settings is None:
        settings = Mid2AgbSettings()

    # Derive label from constant: MUS_MY_SONG -> mus_my_song
    label = constant.lower()

    result = ImportResult(success=False, constant=constant, label=label)

    # Step 1: Run mid2agb
    ok, s_path, err = run_mid2agb(project_root, midi_path, label, settings)
    if not ok:
        # Clean up the .mid copy so a failed import doesn't leave orphan files
        # that break the build system.  The MIDI was saved as <label>.mid, NOT
        # the original filename — must match what run_mid2agb() wrote.
        midi_dir = os.path.join(project_root, "sound", "songs", "midi")
        midi_copy = os.path.join(midi_dir, label + ".mid")
        if os.path.isfile(midi_copy):
            try:
                os.remove(midi_copy)
            except OSError:
                pass
        result.error = err
        return result

    result.s_file_path = s_path

    # Step 2: Register in song table, songs.h, midi.cfg
    ok, err = register_song(project_root, label, constant, music_player, settings)
    if not ok:
        result.error = err
        return result

    result.success = True
    return result


def validate_constant_name(name: str, project_root: str) -> Tuple[bool, str]:
    """Check if a song constant name is valid and available.

    Returns (valid, error_message).
    """
    if not name:
        return False, "Name cannot be empty"

    if not name.startswith("MUS_") and not name.startswith("SE_"):
        return False, "Must start with MUS_ or SE_"

    if not re.match(r'^[A-Z][A-Z0-9_]+$', name):
        return False, "Use only uppercase letters, numbers, and underscores"

    if len(name) < 5:
        return False, "Name too short"

    # Check for duplicates
    songs_h = os.path.join(project_root, "include", "constants", "songs.h")
    if os.path.isfile(songs_h):
        with open(songs_h, encoding="utf-8") as f:
            content = f.read()
        if f"#define {name} " in content or f"#define {name}\t" in content:
            return False, f"{name} already exists"

    return True, ""


# ── The import dialog's choices: instrument mapping, loop, layout ──────────
#
# Until 2026-11-15 the import dialog applied these by editing the .s text after
# conversion and then pushing the .mid an hour into the past so make would not
# convert it again. The choices then existed ONLY in the .s: any later rebuild
# from the .mid (a terminal make after a midi.cfg change, make clean, a fresh
# clone) silently replaced them, and the backdate hid later edits of the .mid.
# Now the mapping and the loop are written into the .mid through the editor's
# validated save (safe_song_save.save_editor_song: the .mid is patched, the
# build's own converter checks the result, both files or neither), so the
# build makes exactly the imported song from the .mid alone.

class ImportChoicesRefused(Exception):
    """The import's mapping / loop choices could not be applied safely."""


def import_loop_region(song, loop_config: Optional[dict]):
    """The loop the import dialog asked for, on the playback clock, as a
    ``SongEdit.loop`` value: None = keep the song's own (automatic, or nothing
    to change), (None, None) = no loop, (start, end) = loop. Also returns
    plain-English notes about choices that cannot be represented."""
    from core.sound.midi_exporter import (
        song_loop_region, song_structure, song_time_signatures, bar_starts_for)
    cfg = loop_config or {}
    mode = cfg.get('mode', 'automatic')
    current = song_loop_region(song)
    if mode == 'automatic':
        return None, []
    if mode == 'no_loop':
        return ((None, None) if current else None), []
    sections = cfg.get('sections') or []
    order = [i for i in (cfg.get('play_order') or []) if 0 <= i < len(sections)]
    loop_point = int(cfg.get('loop_point', 1) or 1)
    if not sections or not order:
        return None, []
    if loop_point > len(order):
        return ((None, None) if current else None), []
    notes = []
    starts = [sections[i]['start'] for i in order]
    if starts != sorted(starts) or len(set(order)) != len(order):
        notes.append("The section play order (reordering or repeating sections) is not "
                     "applied — only the loop point is. The song plays in its MIDI order.")
    end = song_structure(song).get('end') or 0
    bars = bar_starts_for(song_time_signatures(song), end)
    bar = int(sections[order[loop_point - 1]]['start'])
    if bar < 1 or bar - 1 >= len(bars) or bars[bar - 1] >= end:
        raise ImportChoicesRefused(f"the loop point (bar {bar}) is at or past the end of the song")
    return (bars[bar - 1], end), notes


def _flattened_text(s_path: str) -> str:
    """The import dialog's "No loop" layout: every track written out linearly,
    without the converter's repeated-pattern blocks. Returns the text; writes
    nothing."""
    from core.sound.song_parser import parse_song_file, extract_tie_notes, Track
    from core.sound.track_renderer import flatten_track_commands
    from core.sound.song_writer import notes_to_track_commands, write_song
    song = parse_song_file(s_path)
    controls_kinds = {'VOICE', 'VOL', 'PAN', 'MOD', 'BEND', 'BENDR', 'LFOS', 'LFODL',
                      'MODT', 'TUNE', 'TEMPO', 'KEYSH', 'XCMD', 'PRIO'}
    for i, track in enumerate(song.tracks):
        flat = flatten_track_commands(track.commands, loop_count=0)
        notes = [{'tick': c.tick, 'pitch': c.pitch, 'duration': c.duration,
                  'velocity': c.velocity if c.velocity else 100, 'track': i}
                 for c in flat if c.cmd == 'NOTE' and c.pitch is not None]
        tmp = Track(index=i, label=track.label)
        tmp.commands = flat
        for nd in extract_tie_notes(tmp):
            nd['track'] = i
            notes.append(nd)
        controls, seen = [], set()
        for c in flat:
            if c.cmd in controls_kinds and c.value is not None:
                key = (c.tick, c.cmd, c.value)
                if key not in seen:
                    seen.add(key)
                    controls.append(c)
        voice, volume, pan = 0, 100, 64
        for c in controls:
            if c.tick == 0:
                if c.cmd == 'VOICE':
                    voice = c.value
                elif c.cmd == 'VOL':
                    volume = c.value
                elif c.cmd == 'PAN':
                    pan = c.value
        track.commands = notes_to_track_commands(
            notes, i, voice, volume, pan, loop_start_tick=None, loop_end_tick=None,
            loop_label=None, original_commands=controls)
    return write_song(song)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4, §12 first. Contracts it carries: C18.
# What: Saves the import's instrument remap and loop into the .mid through save_editor_song;
#   flattens only when it plays the same.
# Why: The import's choices lived only in the .s and were lost to the next rebuild from the .mid
#   (2026-11-15 Priority-0).
# Record: BUGS_ARCHIVE: 'FIXED (Priority-0 repairs) - The Make button chose which song file to build
#   by timestamps / git tracking, the build cleanup deleted songs, and the MIDI import kept its
#   choices only in the .s - 2026-11-15'
def apply_import_choices(project_root: str, label: str, voice_remap: Optional[dict],
                         loop_config: Optional[dict]) -> List[str]:
    """Apply the import dialog's instrument mapping and loop to a just-imported
    song, through the validated save so they live in the .mid. Then, for the
    "No loop" layout, flatten the .s — kept only if it plays exactly what the
    build makes from the .mid (so a later rebuild cannot lose anything).

    Returns plain-English notes for the user. Raises ImportChoicesRefused when
    the mapping or loop cannot be applied safely; nothing is then written (the
    song stays exactly as the converter made it from the MIDI)."""
    from core.sound.song_parser import parse_song_file
    from core.sound.midi_exporter import SongEdit
    from core.sound.safe_song_save import (save_editor_song, SongSaveRefused,
                                           render_s_with_mid2agb, mid2agb_flags)
    from core.sound.song_sync import music_key
    md = os.path.join(project_root, "sound", "songs", "midi")
    s_path = os.path.join(md, label + ".s")
    notes: List[str] = []
    song = parse_song_file(s_path)
    song.file_path = s_path
    remapped = 0
    for track in song.tracks:
        for c in track.commands:
            if c.cmd == 'VOICE' and voice_remap and c.value in voice_remap \
                    and voice_remap[c.value] != c.value:
                c.value = voice_remap[c.value]
                remapped += 1
    loop, loop_notes = import_loop_region(song, loop_config)
    notes += loop_notes
    if remapped or loop is not None:
        try:
            save_editor_song(project_root, song, SongEdit(loop=loop))
        except SongSaveRefused as exc:
            raise ImportChoicesRefused(str(exc)) from exc
        if remapped:
            notes.append(f"{remapped} instrument change(s) remapped — saved into the song's .mid.")
        if loop and loop[0] is not None:
            notes.append(f"Loop set from tick {loop[0]} to {loop[1]} — saved into the song's .mid.")
        elif loop == (None, None):
            notes.append("Loop removed — saved into the song's .mid.")

    if (loop_config or {}).get('mode', 'automatic') == 'no_loop':
        try:
            flat = _flattened_text(s_path)
            with open(os.path.join(md, label + ".mid"), "rb") as fh:
                mid_bytes = fh.read()
            built = render_s_with_mid2agb(project_root, label, mid_bytes,
                                          mid2agb_flags(project_root, label))
            a, b = music_key(flat, label), music_key(built, label)
        except Exception as exc:
            a, b = None, None
            logging.getLogger("SoundEditor.MidiImporter").info("Flatten of %s skipped: %s", label, exc)
        if a is not None and a == b:
            with open(s_path, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(flat)
        else:
            notes.append("The song was kept in the converter's own layout (with repeated "
                         "patterns): writing it out linearly would have changed what it plays.")
    return notes
