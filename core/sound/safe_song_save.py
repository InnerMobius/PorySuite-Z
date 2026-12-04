# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 1, 2, 4, 6, 7, 10, 11,
#   12, 13, 14, 15, 16, 17 of docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or
#   backwards is intentional and exists for recorded reasons: stock and per-song build rules, git
#   pulls, Make / Make Modern, Song Build Protection and other MIDI editors (such as PoryDAW) depend
#   on it. A general bug-fix, audit, data-preservation, compatibility or clean-up request does NOT
#   authorize changing it. Each protected function below carries its own warning, and
#   tests/test_music_architecture_contract.py checks both the behaviour and these warnings. If
#   something here looks wrong, report it to the project owner with evidence and change nothing.
# ==================================================================================================
"""Validated, all-or-nothing saves for songs that have a real ``.mid`` source.

Why this module exists
======================

In this project the build source of a song is its ``.mid`` plus its line in
``midi.cfg``; the ``.s`` is what mid2agb makes from them. The Sound Editor's
tempo edit used to throw the real ``.mid`` away, re-draw it from PorySuite's
reading of the ``.s`` (``midi_exporter.song_to_midi``) and rebuild the ``.s``
from that. The re-drawing dropped repeated sections, effects, trailing silence
and a point of volume, so a tempo save — even one that left the tempo where it
was — damaged 355 of the project's 380 tempo-editable songs. See BUGS.md,
"Sound Editor tempo save rewrites the song's .mid through a lossy converter".

The rule here is the opposite: **edit the source in place, change only what the
user changed, prove it, then write.**

* ``save_tempo_change`` patches only the three-byte payloads of the tempo
  events inside the existing ``.mid``. Every other byte of the file is left as
  it was, so nothing else in the song can change.
* Before anything is written, mid2agb (the build's own encoder) is run on the
  candidate ``.mid`` in a temporary folder, and the ``.s`` it produces is
  compared with the ``.s`` on disk. Only the lines the operation is allowed to
  change may differ. Anything else refuses the save.
* ``commit_files`` writes the ``.mid`` and ``.s`` as a pair: both land, or
  neither does. A failure half way puts the first file back.

Nothing in this module writes to the project except ``commit_files``, and it
only does so after validation passed.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

_log = logging.getLogger("SoundEditor.SafeSave")

MIDI_SUBDIR = os.path.join("sound", "songs", "midi")


class SongSaveRefused(Exception):
    """A save was stopped before it could change any file.

    ``str(exc)`` is a plain-English reason, suitable for showing the user.
    """


# ─────────────────────────────────────────────────────────────────────────────
# Standard MIDI File walking — just enough to find the tempo events
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TempoEvent:
    payload_offset: int     # byte offset of the 3-byte tempo value in the file
    track: int              # index of the MTrk chunk (0-based)
    abs_tick: int           # absolute tick within that track
    usec_per_beat: int

    @property
    def bpm(self) -> float:
        return 60_000_000 / self.usec_per_beat


def _read_vlq(data: bytes, i: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if i >= len(data):
            raise ValueError("truncated variable-length quantity")
        b = data[i]
        i += 1
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            return value, i
    raise ValueError("variable-length quantity longer than 4 bytes")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C62.
# What: Locates tempo events' 3-byte payloads in a .mid.
# Why: Patch only the tempo bytes.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def find_tempo_events(data: bytes) -> list[TempoEvent]:
    """Every Set Tempo meta event in a Standard MIDI File, with its byte offset.

    A real event walk, not a byte search: ``FF 51 03`` can occur inside a text
    or SysEx payload, and patching one of those would corrupt the file.
    Raises ValueError for anything that is not a well-formed SMF.
    """
    if data[:4] != b"MThd":
        raise ValueError("not a Standard MIDI File (no MThd header)")
    hlen = int.from_bytes(data[4:8], "big")
    i = 8 + hlen
    out: list[TempoEvent] = []
    track = -1
    while i + 8 <= len(data):
        cid = data[i:i + 4]
        clen = int.from_bytes(data[i + 4:i + 8], "big")
        start, end = i + 8, i + 8 + clen
        if end > len(data):
            raise ValueError("chunk runs past the end of the file")
        i = end
        if cid != b"MTrk":
            continue
        track += 1
        j, tick, running = start, 0, None
        while j < end:
            delta, j = _read_vlq(data, j)
            tick += delta
            status = data[j]
            if status & 0x80:
                j += 1
            else:
                if running is None:
                    raise ValueError("running status with no previous status")
                status = running
            if status == 0xFF:
                mtype = data[j]
                length, j = _read_vlq(data, j + 1)
                if mtype == 0x51 and length == 3:
                    out.append(TempoEvent(j, track, tick,
                                          int.from_bytes(data[j:j + 3], "big")))
                j += length
                running = None
            elif status in (0xF0, 0xF7):
                length, j = _read_vlq(data, j)
                j += length
                running = None
            else:
                running = status
                kind = status & 0xF0
                # Data bytes start at j whether the status byte was explicit
                # (already stepped over) or implied by running status.
                j += 1 if kind in (0xC0, 0xD0) else 2
        if j != end:
            raise ValueError("track events overrun their chunk")
    return out


def displayed_bpm(usec_per_beat: int) -> int:
    """The BPM mid2agb writes for this tempo (``agb.cpp``: round(60e6 / usec))."""
    return int(round(60_000_000 / usec_per_beat))


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C62.
# What: Scales every tempo by the same factor.
# Why: Owner's choice: a slow-down stays a slow-down.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def scale_tempos(data: bytes, new_first_bpm: int) -> tuple[bytes, list[tuple[int, int]]]:
    """Return a copy of *data* with every tempo scaled so the FIRST tempo is
    *new_first_bpm* and every later tempo keeps its proportion to it.

    Only tempo payload bytes change; the file length and every other byte stay
    identical. Returns (new_bytes, [(old_usec, new_usec), ...]). If the first
    tempo already shows as *new_first_bpm* the input is returned unchanged.
    """
    events = find_tempo_events(data)
    if not events:
        raise SongSaveRefused("this song's MIDI file has no tempo to change")
    first = min(events, key=lambda e: (e.abs_tick, e.track, e.payload_offset))
    base = displayed_bpm(first.usec_per_beat)
    if new_first_bpm <= 0:
        raise SongSaveRefused(f"{new_first_bpm} BPM is not a valid tempo")
    if new_first_bpm == base:
        return data, []
    ratio = new_first_bpm / base
    buf = bytearray(data)
    changes = []
    for ev in events:
        if ev is first:
            new_us = int(round(60_000_000 / new_first_bpm))
        else:
            new_us = int(round(ev.usec_per_beat / ratio))
        new_us = max(1, min(0xFFFFFF, new_us))
        buf[ev.payload_offset:ev.payload_offset + 3] = new_us.to_bytes(3, "big")
        changes.append((ev.usec_per_beat, new_us))
    return bytes(buf), changes


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C62.
# What: Proves a tempo edit changed nothing but tempo bytes.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def midi_differences_except_tempo(old: bytes, new: bytes) -> list[str]:
    """Every difference between two MIDI files other than tempo values.

    Empty list = the files carry exactly the same notes, controllers, program
    changes, markers and timing; only Set Tempo values may differ.
    """
    import io
    import mido
    a = mido.MidiFile(file=io.BytesIO(old))
    b = mido.MidiFile(file=io.BytesIO(new))
    problems = []
    if (a.type, a.ticks_per_beat, len(a.tracks)) != (b.type, b.ticks_per_beat, len(b.tracks)):
        problems.append("file layout changed (type, resolution or track count)")
        return problems
    for ti, (ta, tb) in enumerate(zip(a.tracks, b.tracks)):
        if len(ta) != len(tb):
            problems.append(f"track {ti}: event count {len(ta)} -> {len(tb)}")
            continue
        for k, (ma, mb) in enumerate(zip(ta, tb)):
            if ma.type == "set_tempo" and mb.type == "set_tempo" and ma.time == mb.time:
                continue
            if ma != mb:
                problems.append(f"track {ti} event {k}: {ma!r} -> {mb!r}")
                if len(problems) > 20:
                    return problems
    return problems


# ─────────────────────────────────────────────────────────────────────────────
# mid2agb into a temporary folder
# ─────────────────────────────────────────────────────────────────────────────

def _no_window() -> dict:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return {"creationflags": flags} if flags else {}


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4, §15 first. Contracts it carries: C16.
# What: The song's mid2agb flags from midi.cfg.
# Why: The editor must produce exactly what the build would.
def mid2agb_flags(project_root: str, label: str) -> Optional[list[str]]:
    from core.sound.song_compiler import _flags_for
    return _flags_for(project_root, label)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4, §2, §7, §11, §12, §13, §14, §15 first. Contracts it carries:
#   C16, C27, C36, C49-C50, C54, C62, C64, C70.
# What: Runs the project's own mid2agb with the song's flags in a temp folder and returns the .s
#   text; never touches the project.
# Why: Recorded DO-NOT: never write a song file before mid2agb (in a temp folder) and the comparison
#   have passed; never fall back to PorySuite's own .s writer (2026-11-15).
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def render_s_with_mid2agb(project_root: str, label: str, mid_bytes: bytes,
                          flags: Optional[list[str]] = None) -> str:
    """Run the project's own mid2agb on *mid_bytes* in a temporary folder and
    return the ``.s`` text it produced (line endings normalised to LF).

    Never touches the project: the input and output live in a fresh temp
    directory that is removed afterwards, whatever happens. Raises
    SongSaveRefused with the reason if mid2agb is missing, the song has no
    midi.cfg line, or mid2agb fails.
    """
    from core.sound.song_compiler import find_mid2agb
    exe = find_mid2agb(project_root)
    if not exe:
        raise SongSaveRefused(
            "mid2agb could not be found (tools/mid2agb), so the change cannot "
            "be checked before saving")
    if flags is None:
        flags = mid2agb_flags(project_root, label)
    if flags is None:
        raise SongSaveRefused(f"{label}.mid has no line in midi.cfg")
    tmp = tempfile.mkdtemp(prefix="porysuite_song_")
    try:
        # The output file name decides every label mid2agb writes, so it must
        # be the song's own label.
        mid = os.path.join(tmp, label + ".mid")
        out = os.path.join(tmp, label + ".s")
        with open(mid, "wb") as fh:
            fh.write(mid_bytes)
        try:
            proc = subprocess.run([exe, mid, out] + list(flags),
                                  capture_output=True, text=True, timeout=60,
                                  **_no_window())
        except (OSError, subprocess.SubprocessError) as exc:
            raise SongSaveRefused(f"mid2agb could not be run: {exc}") from exc
        if proc.returncode != 0 or not os.path.isfile(out):
            msg = (proc.stderr or proc.stdout or "no output").strip()
            raise SongSaveRefused(f"mid2agb rejected the song: {msg}")
        with open(out, "rb") as fh:
            return fh.read().replace(b"\r\n", b"\n").decode("latin-1")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ─────────────────────────────────────────────────────────────────────────────
# What a song actually plays — for checking edits made in an editor
# ─────────────────────────────────────────────────────────────────────────────

# Plain-English names for each kind of musical information, used in messages.
SIGNATURE_GROUPS = {
    'NOTE': 'notes', 'TIE': 'notes', 'EOT': 'notes',
    'VOICE': 'instrument changes', 'VOL': 'volume', 'PAN': 'pan',
    'MOD': 'vibrato', 'LFOS': 'vibrato', 'LFODL': 'vibrato', 'MODT': 'vibrato',
    'BEND': 'pitch bend', 'BENDR': 'pitch bend', 'TUNE': 'tuning',
    'XCMD': 'echo', 'PRIO': 'priority', 'MEMACC': 'memory commands',
    'TEMPO': 'tempo', 'KEYSH': 'key shift',
}
# Values the engine starts a track with; an explicit one at tick 0 sounds the
# same as none (an editor may drop "PAN , c_v+0" without changing anything).
_DEFAULT_AT_START = {('PAN', 64), ('BEND', 64), ('MOD', 0), ('KEYSH', 0), ('TUNE', 64)}
# A track's opening value of these is its own group ("starting volume"), so an
# edit to how a track starts is told apart from a change in the middle.
_STARTING = frozenset(('VOICE', 'VOL', 'PAN', 'MOD', 'TEMPO'))


class _HeldEvent:
    """One NOTE / TIE / EOT at its PLAYED tick, for the pairing pass.

    The walk below works on an expanded stream, where a command inside a
    pattern is heard at a different tick each time the pattern plays, so the
    pairing cannot read the raw commands -- it needs the tick the note was
    actually heard at.
    """
    __slots__ = ('cmd', 'tick', 'pitch', 'velocity')

    def __init__(self, cmd, tick, pitch, velocity):
        self.cmd, self.tick, self.pitch, self.velocity = cmd, tick, pitch, velocity


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §7, §13 first. Contracts it carries: C54, C27.
# What: What a song plays, per track, for the save checks and song_sync's music key.
# Why: The save must refuse if the build does not play what the editor shows.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
# Record: BUGS_ARCHIVE: 'Piano Roll: [song] could not be saved — three different TIE/EOT pairings
#   disagreed — FIXED 2026-11-18'
# Record: 2026-12-04 protection review: after the audit made the song reader keep values it cannot
#   work out as UNRESOLVED, the Make check stopped seeing them; count_unresolved=True (used only by
#   song_sync.music_key) restores Make's earlier result. Proved by
#   tests/test_preserve_round3_songs.py::test_make_check_still_sees_an_s_with_unresolved_values_as_its_own.
def audible_signature(song, expanded=None, *, count_unresolved: bool = False) -> dict:
    """Everything the engine plays, per track, grouped by kind.

    Built on the same playback walk the MIDI exporter uses (or on *expanded*,
    an edited walk from ``midi_exporter.expand_song``): pattern calls are
    followed, so a repeat counts every time it is heard, at the time it is
    heard. Events after the loop's GOTO are left out (the engine never reaches
    them). Every note is compared as (start, pitch, velocity, audible length),
    so a long note written as TIE/EOT equals the same note written as one
    command. A volume is its raw level as the .s writes it, a tempo its BPM,
    and default values at the very start count as absent.

    Returns {track_index: {group: Counter(event_key)}} plus, per track, the
    'length' (loop end, or end of track) and the 'loop' (start, end).
    """
    from collections import Counter
    from core.sound.midi_exporter import expand_song, _raw_vol, _tempo_bpm, _clamp_velocity
    from core.sound.tie_pairing import tie_spans
    if expanded is None:
        expanded = expand_song(song)
    master = getattr(song, 'master_volume', None)
    tbs = max(1, int(getattr(song, 'tempo_base', 1) or 1))
    sig: dict = {}
    for ti, ex in enumerate(expanded):
        groups: dict = {}

        def put(group, key):
            groups.setdefault(group, Counter())[key] += 1

        held: list = []
        played = ex.events[:ex.played_count]
        for t, _seq, c in played:
            kind = c.cmd
            if kind == 'NOTE':
                # Not held, but it sets the running key a keyless EOT reads,
                # so the pairing pass has to see it too.
                held.append(_HeldEvent(kind, t, c.pitch, c.velocity))
                put('notes', (t, c.pitch, _clamp_velocity(c.velocity),
                              int(c.duration or 0) + int(c.gate_time or 0)))
            elif kind in ('TIE', 'EOT'):
                # Held notes are paired after the walk, by the one shared
                # rule in core.sound.tie_pairing. Pairing them here, in a
                # rule of this function's own, is what let the save check
                # and the editor read the same note as two different
                # lengths -- BUGS.md 2026-11-18.
                held.append(_HeldEvent(kind, t, c.pitch, c.velocity))
            elif kind in SIGNATURE_GROUPS:
                if kind == 'VOL':
                    value = _raw_vol(c, master)
                elif kind == 'TEMPO':
                    value = round(_tempo_bpm(c, tbs))
                else:
                    value = c.value
                if t == 0 and (kind, value) in _DEFAULT_AT_START:
                    continue
                group = SIGNATURE_GROUPS[kind]
                if t == 0 and kind in _STARTING:
                    group = 'starting ' + group
                put(group, (kind, t, value, getattr(c, 'sub', None), getattr(c, 'arg1', None)))
            elif kind == 'UNRESOLVED' and count_unresolved:
                # Only for the Make button's song check (song_sync.music_key).
                # Before 2026-12-04 the reader turned a value it could not
                # work out into 0, so an .s holding one never matched a
                # mid2agb build of its .mid, and Make kept that .s as the
                # song's own work. The reader now keeps such values as
                # UNRESOLVED; counting them here keeps Make's established
                # result exactly. The editor's save checks do NOT count them:
                # both sides of those comparisons hold the same unresolved
                # text, and counting it there refuses good saves.
                put('unresolved', (t, getattr(c, 'sub', None)))
        end = ex.goto_time if ex.goto_time is not None else ex.end_time
        for t0, pitch, vel, t1 in tie_spans(held, end_tick=end):
            put('notes', (t0, pitch, _clamp_velocity(vel), t1 - t0))
        # mid2agb gives a track with no volume before its first note a full one
        # at the start (agb.cpp PrintAgbTrack: "VOL , 127*mvl/mxv"); that is
        # what the engine then plays, so it is what is compared.
        first_note = min((k[0] for k in groups.get('notes', ())), default=None)
        if first_note is not None and not any(
                c.cmd == 'VOL' and t <= first_note for t, _seq, c in played):
            put('starting volume', ('VOL', 0, 127, None, None))
        loop_start = ex.label_times.get(ex.goto_target) if ex.goto_target else None
        groups['length'] = end
        groups['loop'] = (loop_start, ex.goto_time)
        sig[ti] = groups
    return sig


def _signature_before(track_sig: dict, cutoff: int) -> dict:
    """One track's signature with only the events that start before *cutoff*;
    a note still sounding at *cutoff* is measured up to it (the loop's end
    cuts it there)."""
    from collections import Counter
    out = {}
    for group, value in track_sig.items():
        if not isinstance(value, Counter):
            out[group] = value
            continue
        if group == 'notes':                 # (t, pitch, velocity, length)
            kept = Counter()
            for k, n in value.items():
                if k[0] < cutoff:
                    kept[(k[0], k[1], k[2], min(k[3], cutoff - k[0]))] += n
            out[group] = kept
        else:                                # (kind, t, ...)
            out[group] = Counter({k: n for k, n in value.items() if k[1] < cutoff})
    return out


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C54.
# What: Differences between two audible signatures, with per-track allowances.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def signature_differences(before: dict, after: dict, ignore=(),
                          ignore_by_track: Optional[dict] = None) -> list[str]:
    """Plain-English list of what differs between two audible signatures.

    *ignore* names groups (e.g. 'notes') that the operation is allowed to
    change on every track; *ignore_by_track* adds groups per track index.
    """
    from collections import Counter
    out = []
    if len(before) != len(after):
        out.append(f"the number of tracks changes from {len(before)} to {len(after)}")
    for ti in sorted(set(before) | set(after)):
        a, b = before.get(ti, {}), after.get(ti, {})
        skip = set(ignore) | set((ignore_by_track or {}).get(ti, ()))
        for group in sorted(set(a) | set(b)):
            if group in skip:
                continue
            va, vb = a.get(group), b.get(group)
            if group in ('length', 'loop'):
                if va != vb:
                    out.append(f"track {ti + 1}: {group} changes ({va} -> {vb} ticks)")
                continue
            ca, cb = va or Counter(), vb or Counter()
            if ca != cb:
                lost = sum((ca - cb).values())
                added = sum((cb - ca).values())
                bits = []
                if lost:
                    bits.append(f"{lost} lost or moved")
                if added:
                    bits.append(f"{added} new or moved")
                line = f"track {ti + 1}: {group} — {', '.join(bits)}"
                detail = _examples(group, ca - cb, cb - ca)
                if detail:
                    line += f" ({detail})"
                out.append(line)
    return out


def _examples(group: str, lost, added, limit: int = 2) -> str:
    """A couple of concrete items behind a count.

    "2 lost or moved, 2 new or moved" says nothing a person can act on. This
    names the notes and, where the same note is on both sides, what actually
    differs about it. Diagnosing the 2026-11-18 mus_lab refusal needed the
    comparison monkeypatched in a scratch script to get at exactly this.
    """
    if group != 'notes':
        gone = sorted(lost)[:limit]
        came = sorted(added)[:limit]
        parts = [f"gone: {g}" for g in gone] + [f"new: {c}" for c in came]
        return "; ".join(parts)
    # (tick, pitch, velocity, length) — pair the two sides up by the note's
    # identity so a changed length reads as a change rather than as two
    # unrelated notes.
    by_head = {}
    for k in lost:
        by_head.setdefault((k[0], k[1]), [None, None])[0] = k
    for k in added:
        by_head.setdefault((k[0], k[1]), [None, None])[1] = k
    parts = []
    for (tick, pitch), (a, b) in sorted(by_head.items()):
        if a and b and a[3] != b[3]:
            parts.append(f"tick {tick} key {pitch}: length {a[3]} on screen, "
                         f"{b[3]} in the build")
        elif a and b:
            parts.append(f"tick {tick} key {pitch}: velocity {a[2]} on screen, "
                         f"{b[2]} in the build")
        elif a:
            parts.append(f"tick {tick} key {pitch}: on screen, not in the build")
        else:
            parts.append(f"tick {tick} key {pitch}: in the build, not on screen")
        if len(parts) >= limit:
            break
    return "; ".join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# Comparing two .s files by what they assemble to
# ─────────────────────────────────────────────────────────────────────────────

_EQU_PREFIX = re.compile(r"^\s*\.equ\s+(\w+?)_grp\s*,", re.M)
TEMPO_LINE = re.compile(r"^\s*\.byte\s+TEMPO\s*,")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §7 first. Contracts it carries: C27, C54.
# What: Assembler-relevant lines (comments/blank lines dropped, internal names normalised).
# Why: Clone songs whose internal names differ assemble to the same bytes.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def semantic_lines(s_text: str, label: str) -> list[str]:
    """The lines of a song ``.s`` that matter to the assembler.

    Comments (``@ ...``) and blank lines are dropped; they carry no music.
    Internal names are normalised to *label*: two songs in this project are
    copies whose internal names still say ``deoxys`` while mid2agb names
    everything after the file — same bytes once assembled, different text.
    """
    text = s_text.replace("\r\n", "\n")
    for prefix in set(_EQU_PREFIX.findall(text)):
        if prefix != label:
            text = re.sub(r"\b" + re.escape(prefix) + r"(?=_)", label, text)
    out = []
    for line in text.split("\n"):
        line = line.split("@", 1)[0].rstrip()
        if line.strip():
            out.append(line)
    return out


@dataclass
class SDiff:
    same_length: bool
    changed: list[tuple[int, str, str]] = field(default_factory=list)

    def only(self, allowed: Callable[[str, str], bool]) -> bool:
        return self.same_length and all(allowed(a, b) for _, a, b in self.changed)

    def describe(self, limit: int = 6) -> str:
        if not self.same_length:
            return "the song's structure changed (different number of commands)"
        bits = [f"line {n}: '{a.strip()}' -> '{b.strip()}'" for n, a, b in self.changed[:limit]]
        more = len(self.changed) - limit
        return "; ".join(bits) + (f"; and {more} more" if more > 0 else "")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §11, §13, §14 first. Contracts it carries: C49, C56, C62,
#   C64.
# What: Compares the assembler-relevant lines of two .s texts.
# Why: Used by every staleness check.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def compare_s(old_text: str, new_text: str, label: str) -> SDiff:
    a, b = semantic_lines(old_text, label), semantic_lines(new_text, label)
    d = SDiff(same_length=len(a) == len(b))
    for n, (x, y) in enumerate(zip(a, b), 1):
        if x != y:
            d.changed.append((n, x, y))
    return d


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14 first. Contracts it carries: C70.
# What: (audit) Carries mid2agb's line changes into the disk .s; None when out of step.
# Why: Round 3.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def carry_changes(disk_text: str, base_text: str, new_text: str, label: str) -> Optional[str]:
    """What mid2agb changed between two builds (*base_text* -> *new_text*,
    e.g. before and after a renumbering of the .mid) written into *disk_text*
    line for line, keeping every line of *disk_text* mid2agb never writes
    (comments, custom labels and equates, macros) and each changed line's
    own comment.

    None when that cannot be done exactly: the builds differ in structure, or
    *disk_text* -- leaving out its own lines -- is not what *base_text*
    builds (it holds other edits)."""
    def code_lines(text, own=()):
        out = []
        norm = text.replace("\r\n", "\n")
        for prefix in set(_EQU_PREFIX.findall(norm)):
            if prefix != label:
                norm = re.sub(r"\b" + re.escape(prefix) + r"(?=_)", label, norm)
        for i, line in enumerate(norm.split("\n")):
            code = line.split("@", 1)[0].rstrip()
            if code.strip() and i + 1 not in own:
                out.append((i, code))
        return out
    own = {n for n, _t in s_only_lines(disk_text)}
    disk = code_lines(disk_text, own)
    base, new = code_lines(base_text), code_lines(new_text)
    if len(base) != len(new) or [c for _i, c in disk] != [c for _i, c in base]:
        return None
    _song, stem = _s_names(disk_text)
    lines = disk_text.split("\n")
    for (i, _c), (_j, a), (_k, b) in zip(disk, base, new):
        if a == b:
            continue
        raw = lines[i]
        cr = "\r" if raw.endswith("\r") else ""
        body = raw[:-1] if cr else raw
        code, at, comment = body.partition("@")
        new_code = b if stem == label else re.sub(r"\b" + re.escape(label) + r"(?=_)", stem, b)
        gap = code[len(code.rstrip()):] if at else ""
        lines[i] = new_code + (gap + at + comment if at else "") + cr
    return "\n".join(lines)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C66.
# What: (audit) Carries only changed lines into the old .s.
# Why: Round 3: tempo save dropped comments.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def keep_own_lines(old_text: str, new_text: str, label: str) -> str:
    """*new_text*'s changes carried into *old_text* line for line, when the two
    differ only in some of the lines the assembler reads (``compare_s``): each
    changed line takes the new code and keeps its own comment, and every other
    line -- comments, blank lines, layout, line endings -- stays as it was.

    For a save that checked the rebuilt .s changes only certain lines (tempo,
    header) of an .s that holds lines mid2agb never writes: writing mid2agb's
    whole output would silently drop them.
    """
    diff = compare_s(old_text, new_text, label)
    if not diff.same_length:
        raise SongSaveRefused("the song's structure changed (different number of commands)")
    if not diff.changed:
        return old_text
    _song, stem = _s_names(old_text)
    lines = old_text.split("\n")
    physical = [i for i, l in enumerate(lines) if l.split("@", 1)[0].rstrip("\r").rstrip().strip()]
    for n, _a, b in diff.changed:
        i = physical[n - 1]
        raw = lines[i]
        cr = "\r" if raw.endswith("\r") else ""
        body = raw[:-1] if cr else raw
        code, at, comment = body.partition("@")
        new_code = b if stem == label else re.sub(r"\b" + re.escape(label) + r"(?=_)", stem, b)
        gap = code[len(code.rstrip()):] if at else ""
        lines[i] = new_code + (gap + at + comment if at else "") + cr
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# All-or-nothing commit of several files
# ─────────────────────────────────────────────────────────────────────────────

# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C58.
# What: os.replace retried on PermissionError.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - A save could fail on Windows when another program held a song file
#   for a moment - 2026-11-15'
def _replace(src: str, dst: str, tries: int = 10, wait: float = 0.05) -> None:
    """os.replace, retried briefly on "access denied / in use". On Windows a
    file another program has open for a moment (a virus scanner reading the
    file just written, an indexer, a file watch) refuses replacement for that
    moment. A lasting refusal still raises, and the caller rolls back."""
    for attempt in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(wait)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §13, §11, §10 first. Contracts it carries: C43, C50, C58.
# What: Writes several files all or nothing, retrying brief Windows locks and rolling back.
# Why: A save could fail on Windows when another program held a file for a moment (2026-11-15).
# Record: BUGS_ARCHIVE: 'FIXED - A save could fail on Windows when another program held a song file
#   for a moment - 2026-11-15'
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def commit_files(writes: list[tuple[str, bytes]]) -> None:
    """Write every (path, bytes) pair, or none of them.

    Each new file is written in full to a temporary file beside its target
    first, so a failure while writing leaves every target untouched. The
    replacements then happen in order; if one fails, the files already
    replaced are put back from the copies read beforehand, and the error is
    raised. Temporary files are always removed.
    """
    originals: dict[str, Optional[bytes]] = {}
    temps: dict[str, str] = {}
    try:
        for path, data in writes:
            originals[path] = open(path, "rb").read() if os.path.isfile(path) else None
            tmp = f"{path}.porysuite-tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            temps[path] = tmp
        done: list[str] = []
        try:
            for path, _ in writes:
                _replace(temps[path], path)
                del temps[path]      # only once it has landed; else cleaned below
                done.append(path)
        except Exception:
            for path in reversed(done):
                try:
                    orig = originals[path]
                    if orig is None:
                        os.remove(path)
                    else:
                        with open(path, "wb") as fh:
                            fh.write(orig)
                except OSError as exc:
                    _log.error("Could not put %s back after a failed save: %s", path, exc)
            raise
    finally:
        for tmp in temps.values():
            try:
                os.remove(tmp)
            except OSError:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# The tempo edit
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TempoSaveResult:
    changed: bool
    old_bpm: int
    new_bpm: int
    tempo_events: int = 0
    message: str = ""


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13, §6, §16 first. Contracts it carries: C62, C66.
# What: Tempo edit on a MIDI-sourced song: patch tempo bytes in place, verify with mid2agb, write
#   .mid + .s.
# Why: The old path re-drew the .mid and damaged 355 of 380 songs; a slow-down stays a slow-down
#   (owner's choice) (2026-11-15).
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def save_tempo_change(project_root: str, label: str, new_bpm: int) -> TempoSaveResult:
    """Change a song's tempo by editing its ``.mid`` in place.

    Every tempo event is scaled by the same factor, so the first tempo becomes
    *new_bpm* and any later tempo changes keep their proportion (a slow-down
    stays a slow-down). Nothing else in the ``.mid`` changes, ``midi.cfg`` is
    not touched, and the ``.s`` is rebuilt by mid2agb exactly as the build
    would.

    Refuses — changing nothing — when:
      * the ``.s`` on disk is not what mid2agb makes from the ``.mid`` (it
        holds edits the ``.mid`` does not, which this save would discard);
      * the rebuilt ``.s`` differs from the old one anywhere except TEMPO lines;
      * mid2agb is missing or fails.
    A no-op (the tempo already shows as *new_bpm*) writes nothing at all.
    """
    md = os.path.join(project_root, MIDI_SUBDIR)
    mid_path = os.path.join(md, label + ".mid")
    s_path = os.path.join(md, label + ".s")
    if not os.path.isfile(mid_path):
        raise SongSaveRefused(f"{label} has no .mid file, so its tempo cannot be edited safely")
    if not os.path.isfile(s_path):
        raise SongSaveRefused(f"{label}.s is missing; build the project first")

    old_mid = open(mid_path, "rb").read()
    old_s = open(s_path, "rb").read().decode("latin-1")
    try:
        events = find_tempo_events(old_mid)
    except ValueError as exc:
        raise SongSaveRefused(f"{label}.mid could not be read: {exc}") from exc
    if not events:
        raise SongSaveRefused(f"{label}.mid has no tempo to change")
    first = min(events, key=lambda e: (e.abs_tick, e.track, e.payload_offset))
    old_bpm = displayed_bpm(first.usec_per_beat)

    new_mid, changes = scale_tempos(old_mid, int(new_bpm))
    if not changes:
        return TempoSaveResult(False, old_bpm, old_bpm, len(events),
                               "tempo unchanged — nothing written")

    problems = midi_differences_except_tempo(old_mid, new_mid)
    if problems or len(new_mid) != len(old_mid):
        raise SongSaveRefused("the tempo edit would have changed more than the tempo: "
                              + "; ".join(problems[:5]))

    flags = mid2agb_flags(project_root, label)
    baseline = render_s_with_mid2agb(project_root, label, old_mid, flags)
    base_diff = compare_s(old_s, baseline, label)
    if base_diff.changed or not base_diff.same_length:
        raise SongSaveRefused(
            f"{label}.s does not match what its .mid builds to, so it holds changes the "
            f".mid does not. Saving a tempo would rebuild the .s from the .mid and lose "
            f"them. Differences: {base_diff.describe()}")

    new_s = render_s_with_mid2agb(project_root, label, new_mid, flags)
    diff = compare_s(old_s, new_s, label)
    tempo_only = diff.only(lambda a, b: bool(TEMPO_LINE.match(a) and TEMPO_LINE.match(b)))
    first_tempo = next((l for l in semantic_lines(new_s, label) if TEMPO_LINE.match(l)), "")
    if not tempo_only:
        raise SongSaveRefused("after the tempo edit, mid2agb's output changed outside the "
                              "tempo lines: " + diff.describe())
    if not re.search(rf"TEMPO\s*,\s*{int(new_bpm)}\*", first_tempo):
        raise SongSaveRefused(f"the rebuilt song does not start at {new_bpm} BPM "
                              f"('{first_tempo.strip()}')")
    if s_only_lines(old_s):
        # Lines mid2agb never writes (comments, custom names) stay put.
        new_s = keep_own_lines(old_s, new_s, label)

    commit_files([(mid_path, new_mid), (s_path, new_s.encode("latin-1"))])
    # .s must stay newer than its .mid, or make would regenerate it needlessly.
    now = time.time()
    try:
        os.utime(mid_path, (now - 2, now - 2))
        os.utime(s_path, (now, now))
    except OSError:
        pass
    try:
        from core.sound.midi_ownership import record_own_write
        record_own_write(project_root, label)
    except Exception:
        pass
    _log.info("Tempo save %s: %d -> %d BPM (%d tempo event(s), %d .s line(s) changed)",
              label, old_bpm, new_bpm, len(changes), len(diff.changed))
    return TempoSaveResult(True, old_bpm, int(new_bpm), len(changes),
                           f"tempo {old_bpm} -> {new_bpm} BPM")


# ─────────────────────────────────────────────────────────────────────────────
# Songs whose .s is the only source (no .mid, or a placeholder one)
# ─────────────────────────────────────────────────────────────────────────────

# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §1, §12, §13, §14 first. Contracts it carries: C2, C55, C60,
#   C62-C65, C70.
# What: A song is MIDI-sourced when its .mid exists and is not a placeholder.
# Why: Chooses between the MIDI path (edit the .mid, rebuild the .s with mid2agb) and the .s-only
#   path. Round 3 recorded that 'any .mid as the source' was a root cause, now narrowed by
#   mid_is_render_of in the editor save.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def is_midi_sourced(project_root: str, label: str) -> bool:
    """True when the song's ``.mid`` holds real music, i.e. it is the build
    source and the ``.s`` is what mid2agb makes from it."""
    mid = os.path.join(project_root, MIDI_SUBDIR, label + ".mid")
    if not os.path.isfile(mid):
        return False
    from core.sound.midi_ownership import is_placeholder_mid
    return not is_placeholder_mid(mid)


_S_TEMPO = re.compile(r"(\.byte\s+TEMPO\s*,\s*)(\d+)(\s*\*\s*\w+_tbs\s*/\s*2)")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C63.
# What: Scales only the numbers on TEMPO lines of a .s.
# Why: .s-only songs get only TEMPO numbers edited (2026-11-15).
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def retempo_s_text(s_text: str, new_first_bpm: int) -> tuple[str, int]:
    """Scale every ``TEMPO , N*x_tbs/2`` line of an ``.s`` so the first becomes
    *new_first_bpm* and the rest keep their proportion. Only the numbers on
    those lines change. Returns (new_text, number_of_lines_changed)."""
    found = list(_S_TEMPO.finditer(s_text))
    if not found:
        raise SongSaveRefused("this song has no tempo command to change")
    base = int(found[0].group(2))
    if base == new_first_bpm:
        return s_text, 0
    ratio = new_first_bpm / base
    pieces, last, n = [], 0, 0
    for k, m in enumerate(found):
        new = new_first_bpm if k == 0 else max(1, int(round(int(m.group(2)) * ratio)))
        pieces.append(s_text[last:m.start(2)])
        pieces.append(str(new))
        last = m.end(2)
        n += int(new) != int(m.group(2))
    pieces.append(s_text[last:])
    return "".join(pieces), n


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13, §6 first. Contracts it carries: C63, C65.
# What: Writes an .s-only edit after checking only allowed lines changed, then locks timestamps.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def _commit_s_only(project_root: str, label: str, old_s: str, new_s: str,
                   allowed: Callable[[str, str], bool], what: str) -> None:
    diff = compare_s(old_s, new_s, label)
    if not diff.only(allowed):
        raise SongSaveRefused(f"the {what} edit would have changed more than the {what}: "
                              + diff.describe())
    md = os.path.join(project_root, MIDI_SUBDIR)
    s_path = os.path.join(md, label + ".s")
    commit_files([(s_path, new_s.encode("latin-1"))])
    # The .s is this song's source: keep make from regenerating it from the
    # placeholder beside it (song_writer.lock_song_timestamps only moves the
    # .mid if it IS a placeholder).
    try:
        from core.sound.song_writer import lock_song_timestamps
        lock_song_timestamps(s_path, os.path.join(md, label + ".mid"),
                             os.path.join(md, "midi.cfg"))
    except Exception as exc:
        _log.warning("Could not lock timestamps for %s: %s", label, exc)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C62, C63.
# What: Routes the Sound Editor tempo save to the MIDI or .s-only path.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def save_song_tempo(project_root: str, label: str, new_bpm: int) -> TempoSaveResult:
    """The Sound Editor's tempo save, for either kind of song."""
    if is_midi_sourced(project_root, label):
        return save_tempo_change(project_root, label, new_bpm)
    s_path = os.path.join(project_root, MIDI_SUBDIR, label + ".s")
    if not os.path.isfile(s_path):
        raise SongSaveRefused(f"{label}.s is missing")
    old_s = open(s_path, "rb").read().decode("latin-1")
    new_s, n = retempo_s_text(old_s, int(new_bpm))
    old_bpm = int(_S_TEMPO.search(old_s).group(2))
    if not n:
        return TempoSaveResult(False, old_bpm, old_bpm, 0, "tempo unchanged — nothing written")
    _commit_s_only(project_root, label, old_s, new_s,
                   lambda a, b: bool(TEMPO_LINE.match(a) and TEMPO_LINE.match(b)), "tempo")
    _log.info("Tempo save (.s-sourced) %s: %d -> %d BPM", label, old_bpm, new_bpm)
    return TempoSaveResult(True, old_bpm, int(new_bpm), n, f"tempo {old_bpm} -> {new_bpm} BPM")


# ─────────────────────────────────────────────────────────────────────────────
# Header flags: volume / priority / reverb / voicegroup
# ─────────────────────────────────────────────────────────────────────────────

HEADER_EQU = re.compile(r"^\s*\.equ\s+\w+_(grp|pri|rev|mvl)\s*,")


def _cfg_path(project_root: str) -> str:
    return os.path.join(project_root, MIDI_SUBDIR, "midi.cfg")


def _equ_value(kind: str, value: int) -> str:
    if kind == "grp":
        return f"voicegroup{value:03d}"
    if kind == "rev":
        return f"reverb_set+{value}" if value and value > 0 else "0"
    return str(value)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C65.
# What: Rewrites only the _pri/_rev/_mvl/_grp .equ lines.
# Why: Same.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def set_s_header(s_text: str, *, priority=None, reverb=None, volume=None,
                 voicegroup=None) -> str:
    """Rewrite only the ``.equ <label>_pri/_rev/_mvl/_grp`` lines of an ``.s``,
    in mid2agb's own format. ``None`` leaves that line alone."""
    wanted = {"pri": priority, "rev": reverb, "mvl": volume, "grp": voicegroup}

    def sub(m):
        kind = m.group(2)
        val = wanted.get(kind)
        if val is None:
            return m.group(0)
        return f"{m.group(1)}{_equ_value(kind, int(val))}"
    return re.sub(r"(^\s*\.equ\s+\w+_(grp|pri|rev|mvl)\s*,\s*)([^\n@]*?)(?=\s*(?:@|$))",
                  sub, s_text, flags=re.M)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §13, §15 first. Contracts it carries: C64, C65, C66.
# What: Header edit: MIDI songs change only their midi.cfg line and rebuild the .s from the
#   unchanged .mid; .s-only songs edit the .equ lines.
# Why: Recorded 2026-11-15 fix of the lossy-converter entry.
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def save_song_header(project_root: str, label: str, *, priority=None, reverb=None,
                     volume=None, voicegroup=None) -> bool:
    """Save a header edit. Returns False when nothing needed to change.

    For a MIDI-sourced song these values are mid2agb flags: midi.cfg's line is
    updated and the ``.s`` is rebuilt by mid2agb from the UNCHANGED ``.mid``.
    Before writing, the old ``.s`` must match what the old flags build to (so no
    ``.s``-only work is discarded) and the new ``.s`` may differ only on its
    header ``.equ`` lines. Both files are written together or not at all.
    """
    cfg_path = _cfg_path(project_root)
    md = os.path.join(project_root, MIDI_SUBDIR)
    s_path = os.path.join(md, label + ".s")
    if not os.path.isfile(s_path):
        raise SongSaveRefused(f"{label}.s is missing; build the project first")
    old_s = open(s_path, "rb").read().decode("latin-1")
    cfg_text = open(cfg_path, "rb").read().decode("utf-8") if os.path.isfile(cfg_path) else ""

    from core.sound.song_table_manager import midi_cfg_with_flags
    new_cfg, old_flags, new_flags = midi_cfg_with_flags(
        cfg_text, label, priority=priority, reverb=reverb, volume=volume, voicegroup=voicegroup)

    if not is_midi_sourced(project_root, label):
        new_s = set_s_header(old_s, priority=priority, reverb=reverb, volume=volume,
                             voicegroup=voicegroup)
        cfg_changed = old_flags is not None and new_cfg != cfg_text
        if new_s == old_s and not cfg_changed:
            return False
        if new_s != old_s:
            _commit_s_only(project_root, label, old_s, new_s,
                           lambda a, b: bool(HEADER_EQU.match(a) and HEADER_EQU.match(b)), "header")
        if cfg_changed:
            commit_files([(cfg_path, new_cfg.encode("utf-8"))])
            from core.sound.midi_cfg_freshness import settle_for_cfg_path
            settle_for_cfg_path(cfg_path)
        return True

    if old_flags is None:
        raise SongSaveRefused(f"{label}.mid has no line in midi.cfg")
    if new_cfg == cfg_text:
        return False
    mid_bytes = open(os.path.join(md, label + ".mid"), "rb").read()
    baseline = render_s_with_mid2agb(project_root, label, mid_bytes, old_flags)
    base_diff = compare_s(old_s, baseline, label)
    if base_diff.changed or not base_diff.same_length:
        raise SongSaveRefused(
            f"{label}.s does not match what its .mid builds to, so it holds changes the "
            f".mid does not. Saving would rebuild the .s and lose them. Differences: "
            f"{base_diff.describe()}")
    new_s = render_s_with_mid2agb(project_root, label, mid_bytes, new_flags)
    diff = compare_s(old_s, new_s, label)
    if not diff.only(lambda a, b: bool(HEADER_EQU.match(a) and HEADER_EQU.match(b))):
        raise SongSaveRefused("the header edit would have changed more than the header: "
                              + diff.describe())
    if s_only_lines(old_s):
        # Lines mid2agb never writes (comments, custom names) stay put.
        new_s = keep_own_lines(old_s, new_s, label)
    commit_files([(s_path, new_s.encode("latin-1")), (cfg_path, new_cfg.encode("utf-8"))])
    from core.sound.midi_cfg_freshness import settle_for_cfg_path
    settle_for_cfg_path(cfg_path)
    try:
        os.utime(s_path, None)
    except OSError:
        pass
    _log.info("Header save %s: %s -> %s", label, " ".join(old_flags), " ".join(new_flags))
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Editor saves (the Piano Roll)
# ─────────────────────────────────────────────────────────────────────────────

# Which commands an editor edits the value of lives with the parser, beside
# the identity that is numbered from it -- the two have to agree, or a
# command gets an identity the matching below never looks for.
from core.sound.song_parser import is_value_command


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C53.
# What: Replays the editor's value edits onto the freshly read track by origin.
# Why: Do not drop or loosen the parsed_value / cmd comparison (2026-11-18).
# Record: BUGS_ARCHIVE: 'Piano Roll: a save is refused as "changed on disk" after anything rewrites
#   the .s — FIXED 2026-11-18'
def apply_command_edits(base_track, live_track) -> set:
    """Replay the value edits an editor made to *live_track*'s commands onto
    *base_track* (the same track freshly read from disk), in place.

    Notes, waits and structure are not touched here (the editor's notes come
    from its canvas; the timing and structure come from the file). Every other
    command is matched to its counterpart by ``origin`` — where it came from in
    the file, the same on every read of the same file. A changed value is
    copied, a command the editor removed is removed, and one it created (no
    origin) is placed just before the next command that follows it in the
    editor. Returns the command kinds that changed.

    Refuses when the editor's song does not come from the file as it is now
    (it was changed on disk after the editor opened it): matching it up would
    be guessing.

    "The file as it is now" means its MUSIC, not its layout. Commands are
    matched by (track, ordinal among that track's value commands), so a .s
    rebuilt from the same .mid -- or one that Song Build Protection has added
    its header line to -- still lines up and still saves. A command added to
    or removed from the file shifts the ordinals after it, the values stop
    matching, and the save is refused as it should be.
    """
    import copy

    def relevant(cmds):
        return [c for c in cmds if is_value_command(c.cmd)]

    base_ns = relevant(base_track.commands)
    live_ns = relevant(live_track.commands)
    by_origin = {c.origin: c for c in base_ns if getattr(c, 'origin', None) is not None}
    stale = SongSaveRefused(
        f"{live_track.label} no longer matches its file — the song was changed on disk "
        f"after it was opened here. Reopen it and make the edit again.")
    changed: set = set()
    kept: set = set()
    inserts: list = []   # (base command it goes before, or None for the end; new command)
    pending: list = []
    for lc in live_ns:
        origin = getattr(lc, 'origin', None)
        if origin is None:
            pending.append(copy.copy(lc))
            changed.add(lc.cmd)
            continue
        bc = by_origin.get(origin)
        if bc is None or bc.cmd != lc.cmd or bc.parsed_value != lc.parsed_value:
            raise stale
        kept.add(id(bc))
        inserts.extend((bc, p) for p in pending)
        pending = []
        if lc.value != bc.value:
            bc.value = lc.value
            changed.add(bc.cmd)
    inserts.extend((None, p) for p in pending)
    removed = {id(c) for c in base_ns if id(c) not in kept}
    changed.update(c.cmd for c in base_ns if id(c) in removed)
    if not removed and not inserts:
        return changed
    rebuilt = []
    for c in base_track.commands:
        rebuilt.extend(n for a, n in inserts if a is c)
        if id(c) not in removed:
            rebuilt.append(c)
    tail = [n for a, n in inserts if a is None]
    if tail:
        # Before the track's closing GOTO / FINE, so the engine still plays them.
        end = len(rebuilt)
        while end > 0 and rebuilt[end - 1].cmd in ('GOTO', 'FINE'):
            end -= 1
        rebuilt[end:end] = tail
    base_track.commands = rebuilt
    return changed


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §16 first. Contracts it carries: C55, C77.
# What: What a full export would drop from an existing .mid (for the refusal message).
# Why: Part of the 'never re-export a .mid PorySuite did not write' refusal.
# Record: BUGS_ARCHIVE: 'FIXED - A Piano Roll edit replaced the song's .mid with a fresh export,
#   losing what only the .mid held - 2026-11-15'
def midi_export_would_lose(original: bytes, exported: bytes) -> list:
    """What replacing *original* with *exported* would drop, in plain words:
    events of a kind the export has fewer of (by type / controller / meta
    kind), and changed track names. Empty = nothing is lost."""
    import io
    from collections import Counter
    import mido

    def census(data):
        m = mido.MidiFile(file=io.BytesIO(data))
        c = Counter()
        names = []
        for t in m.tracks:
            for e in t:
                if e.type == 'control_change':
                    c[f"controller {e.control}"] += 1
                elif e.type == 'track_name':
                    names.append(e.name)
                elif e.type != 'end_of_track':
                    c[e.type] += 1
        return c, names, len(m.tracks)
    a, names_a, tracks_a = census(original)
    b, names_b, tracks_b = census(exported)
    out = [f"{a[k] - b.get(k, 0)} × {k}" for k in sorted(a) if a[k] > b.get(k, 0)]
    if names_a != names_b:
        out.append("the track names")
    if tracks_a > tracks_b:
        out.append(f"{tracks_a - tracks_b} MIDI track(s)")
    return out


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §15 first. Contracts it carries: C59.
# What: Whether the song's midi.cfg line makes patterns (-N).
# Why: Pattern removal must stay real saved data (2026-11-16).
# Record: BUGS_ARCHIVE: 'FIXED - Song Structure list: the pattern lines (and everything but the
#   loop) still could not be removed; no Clear All - 2026-11-16'
def song_makes_patterns(project_root: str, label: str):
    """Whether the build makes patterns of the song's repeats: True, False
    (its midi.cfg line has -N), or None when the song has no midi.cfg line."""
    from core.sound.song_table_manager import midi_cfg_with_flags
    cfg_path = _cfg_path(project_root)
    if not os.path.isfile(cfg_path):
        return None
    cfg_text = open(cfg_path, "rb").read().decode("utf-8")
    _new, flags, _ = midi_cfg_with_flags(cfg_text, label)
    if flags is None:
        return None
    return not any(f.upper() == '-N' for f in flags)


# ── Songs whose .s is their only source ──────────────────────────────────────
#
# A hand-written or imported .s whose .mid is missing or a placeholder holds
# its music nowhere else. mid2agb only ever writes a small, fixed vocabulary;
# anything else in such an .s (a comment, a custom label or .equ, a macro, a
# line the song reader skips) exists only in that file, and a .s rebuilt by
# mid2agb would not have it. So an editor save of such a song replaces only
# the tracks the edit touched, keeps every other line byte for byte, and
# refuses when a touched track holds a line a rebuild would drop.

# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C61.
# What: (audit) The refusal raised when a save would drop .s-only lines.
# Why: Round 2.
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
class SongSaveWouldLoseLines(SongSaveRefused):
    """The save would drop lines that exist only in the song's .s.

    ``lines`` lists them as (line number, text). The caller may offer to save
    anyway with ``allow_rebuild=True``, which first copies the .s to
    ``song_backup_dir``.
    """

    def __init__(self, message: str, lines: list):
        super().__init__(message)
        self.lines = lines


_S_LABEL = re.compile(r"^(\w+):")
_S_BAR = re.compile(r"^@\s*\d{3,}\s+-{4,}\s*$")
_S_BANNER = re.compile(r"^@\*+(?:\s*Track\s+\d+\s+\(Midi-Chn\.\d+\)\s*\*+)?@$")
_S_FIXED = frozenset(('.include "MPlayDef.s"', '.section .rodata', '.align 2', '.end'))
_S_HEADER_KINDS = ('grp', 'pri', 'rev', 'mvl', 'key', 'tbs', 'exg', 'cmp')
_S_EXPR = re.compile(r"^[\w\s+\-*/()]+$")
_S_NAME = re.compile(r"[A-Za-z_]\w*")


def _s_names(s_text: str) -> tuple[str, str]:
    """(song label, the stem its tracks and equates are named with)."""
    glob = re.search(r"^\s*\.global\s+(\w+)", s_text, re.M)
    song = glob.group(1) if glob else ''
    grp = _EQU_PREFIX.search(s_text)
    return song, (grp.group(1) if grp else song)


def _s_token_known(tok: str, stem: str) -> bool:
    """Whether mid2agb could write this ``.byte`` operand."""
    from core.sound.sound_constants import WAIT_TICKS, NOTE_TICKS, NOTE_NAMES, COMMAND_NAMES
    if (tok in WAIT_TICKS or tok in NOTE_TICKS or tok in NOTE_NAMES or tok in COMMAND_NAMES
            or tok in ('gtp1', 'gtp2', 'gtp3', 'xIECV', 'xIECL')
            or re.fullmatch(r"v\d{1,3}|mem_[a-z_]+|0[xX][0-9A-Fa-f]+", tok)):
        return True
    if not _S_EXPR.match(tok):
        return False
    allowed = {'mxv', 'c_v', f'{stem}_key', f'{stem}_tbs', f'{stem}_mvl'}
    return all(n in allowed for n in _S_NAME.findall(tok))


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §13, §14 first. Contracts it carries: C60, C61, C66.
# What: (audit) Lines of a .s that mid2agb never writes.
# Why: Round 2/3: saves must not silently drop them.
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def s_only_lines(s_text: str, start: int = 0, end: Optional[int] = None) -> list:
    """Lines of a song ``.s`` that mid2agb would never write, as (1-based line
    number, text) — lines that exist only in this file and that a rebuild from
    a MIDI would drop. *start* / *end* limit the check to a range of line
    indexes. PorySuite's own Song Build Protection record line counts as
    known; layout (tabs vs spaces) does not matter, content does."""
    song, stem = _s_names(s_text)
    lines = s_text.split("\n")
    regen_label = re.compile(re.escape(stem) + r"_\d+(?:_B\d+|_\d+)?$")
    out = []
    for idx in range(start, len(lines) if end is None else end):
        raw = lines[idx].rstrip("\r")
        text = raw.strip()
        if not text:
            continue
        if idx == 0:
            from core.sound.song_guard import parse_stamp
            if parse_stamp(raw.encode("latin-1", "replace")) is not None:
                continue
        code, _, comment = text.partition("@")
        code = code.strip()
        if not code:
            if not (_S_BAR.match(text) or _S_BANNER.match(text)):
                out.append((idx + 1, raw))
            continue
        norm = " ".join(code.replace(",", " , ").split())
        m = _S_LABEL.match(code)
        if m:
            name = m.group(1)
            ok = (name == song or regen_label.match(name)) and code == name + ":" and not comment
            if not ok:
                out.append((idx + 1, raw))
            continue
        if norm in _S_FIXED or (norm.startswith(".global ") and norm == f".global {song}"):
            ok = not comment
        elif norm.startswith(".equ "):
            em = re.match(r"\.equ (\w+) ,", norm)
            ok = (not comment and em is not None
                  and em.group(1) in {f"{stem}_{k}" for k in _S_HEADER_KINDS})
        elif norm.startswith(".word "):
            target = norm[6:].strip()
            ok = (not comment and (target == f"{stem}_grp" or bool(regen_label.match(target))))
        elif norm.startswith(".byte "):
            operand = norm[6:]
            if comment:
                c = comment.strip()
                ok = ((c in ('NumTrks', 'NumBlks') and operand.isdigit())
                      or (c == 'Priority' and operand == f"{stem}_pri")
                      or (c == 'Reverb.' and operand == f"{stem}_rev"))
            else:
                ok = all(_s_token_known(t.strip(), stem)
                         for t in operand.split(",") if t.strip())
        else:
            ok = False
        if not ok:
            out.append((idx + 1, raw))
    return out


def _s_track_spans(lines: list, song: str, stem: str) -> list:
    """[(label, first line index, end line index)] of each track's code in file
    order: from its label line through its last code line. Lines between
    tracks (the banners mid2agb writes) belong to no track."""
    track_label = re.compile(re.escape(stem) + r"_\d+$")
    starts, footer = [], len(lines)
    for i, raw in enumerate(lines):
        m = _S_LABEL.match(raw.split("@", 1)[0].strip())
        if not m:
            continue
        if m.group(1) == song and starts:
            footer = i
            break
        if track_label.match(m.group(1)):
            starts.append((m.group(1), i))
    spans = []
    for k, (name, s) in enumerate(starts):
        stop = starts[k + 1][1] if k + 1 < len(starts) else footer
        e = s + 1
        for j in range(s, stop):
            if lines[j].split("@", 1)[0].strip():
                e = j + 1
        spans.append((name, s, e))
    return spans


def _retarget_block(block: list, label: str, new_track: str, old_track: str,
                    stem: str) -> list:
    """A track block mid2agb wrote, renamed to the names of the file it goes
    into: its track label to *old_track*, other ``<label>_`` names to *stem*."""
    def name(m):
        w = m.group(0)
        if w == new_track or w.startswith(new_track + "_"):
            return old_track + w[len(new_track):]
        if w.startswith(label + "_"):
            return stem + w[len(label):]
        return w
    return [re.sub(r"\b\w+\b", name, line) for line in block]


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C60.
# What: (audit) Replaces only touched tracks of a .s with mid2agb's build of them.
# Why: Round 2.
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
def splice_s_source(old_s: str, new_s: str, label: str, touched: set) -> Optional[tuple]:
    """Put the tracks in *touched* (file-order indexes) of mid2agb's *new_s*
    into *old_s* in place of the old ones, leaving every other line of
    *old_s* exactly as it is. Returns (text, lines the replaced tracks held
    that only exist in the old file), or None when the two files do not have
    the same tracks (then no track-by-track splice is possible)."""
    song, stem = _s_names(old_s)
    old_lines = old_s.split("\n")
    new_lines = new_s.replace("\r\n", "\n").split("\n")
    old_spans = _s_track_spans(old_lines, song, stem)
    new_spans = _s_track_spans(new_lines, label, label)
    if not old_spans or len(old_spans) != len(new_spans):
        return None
    crlf = "\r\n" in old_s
    lost = []
    out = list(old_lines)
    for ti in sorted(touched, reverse=True):
        if ti >= len(old_spans):
            return None
        old_name, os_, oe = old_spans[ti]
        new_name, ns, ne = new_spans[ti]
        lost[:0] = s_only_lines(old_s, os_, oe)
        block = _retarget_block(new_lines[ns:ne], label, new_name, old_name, stem)
        if crlf:
            block = [b + "\r" for b in block]
        out[os_:oe] = block
    text = "\n".join(out)
    defined = [m.group(1) for m in (_S_LABEL.match(l.split("@", 1)[0].strip()) for l in out) if m]
    if len(defined) != len(set(defined)):
        raise SongSaveRefused(
            f"the edited tracks of {label}.s would reuse a label another part of the file "
            f"already has, so the song could not be built. Nothing was written.")
    return text, sorted(lost)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §1, §12 first. Contracts it carries: C4, C56, C60.
# What: (audit) True when a .mid is only a render of the .s (same notes/tempos, nothing more).
# Why: Round 3 (2026-12-04): a .mid an older sweep rendered was treated as the source and the next
#   save dropped the .s's own lines.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def mid_is_render_of(mid_bytes: bytes, song) -> bool:
    """True when *mid_bytes* holds nothing a MIDI render of *song* (read from
    its .s) does not: the same bytes, or the same notes and tempos with no
    event of a kind the render lacks. Older integrity sweeps rendered such a
    .mid from songs that only had an .s; it is not a newer version of the song
    but a copy of the .s, so the .s stays the song's source."""
    import io
    from core.sound.midi_exporter import song_to_midi
    buf = io.BytesIO()
    try:
        song_to_midi(song).save(file=buf)
    except Exception:
        return False
    render = buf.getvalue()
    if render == mid_bytes:
        return True
    try:
        import mido
        from core.sound.song_integrity import _note_signature, _tempo_signature
        disk = mido.MidiFile(file=io.BytesIO(mid_bytes))
        ours = mido.MidiFile(file=io.BytesIO(render))
        return (_note_signature(disk) == _note_signature(ours)
                and _tempo_signature(disk) == _tempo_signature(ours)
                and not midi_export_would_lose(mid_bytes, render))
    except Exception:
        return False


_BYTE_OPERANDS = re.compile(r"^(\s*\.byte\s+)([^@\r]*)(.*)$", re.S)


def _operand(line: str, k: int) -> Optional[str]:
    m = _BYTE_OPERANDS.match(line)
    if not m:
        return None
    parts = m.group(2).split(",")
    return parts[k].strip() if k < len(parts) else None


def _with_operand(line: str, k: int, text: str) -> str:
    """*line* with its k-th ``.byte`` operand replaced; spacing, the comment
    and the line ending stay as they were."""
    m = _BYTE_OPERANDS.match(line)
    parts = m.group(2).split(",")
    p = parts[k]
    lead, trail = p[:len(p) - len(p.lstrip())], p[len(p.rstrip()):]
    parts[k] = lead + text + trail
    return m.group(1) + ",".join(parts) + m.group(3)


def _value_text(kind: str, token: str, value: int, song) -> Optional[str]:
    """*token* rewritten in its own form so the song reader reads *value* from
    it, or None when that form is not one this knows how to write."""
    if value is None:
        return None
    value = int(value)
    m = re.fullmatch(r"(\d+)(\s*\*\s*\w+_tbs\s*/\s*2)", token)
    if m and kind == 'TEMPO':
        tbs = max(1, int(getattr(song, 'tempo_base', 1) or 1))
        n = round(value * 2 / tbs)
        return f"{n}{m.group(2)}" if n >= 0 and int(n * tbs / 2) == value else None
    m = re.fullmatch(r"(\d+)(\s*\*\s*\w+_mvl\s*/\s*mxv)", token)
    if m and kind == 'VOL':
        mvl = int(getattr(song, 'master_volume', 127) or 0)
        fits = [n for n in range(128) if mvl and int(n * mvl / 127) == value]
        if not fits:
            return None
        return f"{min(fits, key=lambda n: abs(n - value * 127 / mvl))}{m.group(2)}"
    if re.fullmatch(r"-?\d+", token):
        return str(value)
    if re.fullmatch(r"c_v\s*(?:[+-]\s*\d+)?", token):
        return f"c_v{value - 64:+d}"
    return None


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C60.
# What: (audit) Writes a value edit into its own token in the .s.
# Why: Round 3: BPM change on .s-only songs was refused.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def patch_values_in_place(s_text: str, pristine, edited, edit, track_indexes) -> tuple:
    """Write the value edits (tempo, instrument, pan, ...) of the tracks in
    *track_indexes* straight into their own lines of *s_text*, leaving every
    other character alone. A track qualifies when its only change is new
    values for commands the file already has: no note edit, no command added
    or removed, and a drawn-controls edit that plays exactly like the command
    edit (the Piano Roll's BPM box changes both). Returns (text, the track
    indexes written this way); the others need their track rebuilt."""
    import dataclasses
    from core.sound.midi_exporter import expand_song
    lines = s_text.split("\n")
    done = set()
    edits_by_track = getattr(edit, 'tracks', None) or {}
    for ti in sorted(track_indexes):
        if ti >= len(pristine.tracks) or ti >= len(edited.tracks):
            continue
        te = edits_by_track.get(ti)
        if te is not None and te.notes is not None:
            continue
        if te is not None and te.controls is not None:
            plain = dataclasses.replace(edit, tracks={k: v for k, v in edits_by_track.items()
                                                      if k != ti})
            if audible_signature(edited, expand_song(edited, edit)).get(ti) != \
                    audible_signature(edited, expand_song(edited, plain)).get(ti):
                continue
        new_lines = _track_value_lines(lines, pristine.tracks[ti], edited.tracks[ti], pristine,
                                       edited)
        if new_lines is None:
            continue
        for i, text in new_lines.items():
            lines[i] = text
        done.add(ti)
    return "\n".join(lines), done


def _track_value_lines(lines, before, after, song_before, song_after) -> Optional[dict]:
    """{line index: new text} for one track's value edits, or None when the
    track changed in any other way or a value cannot be written in place."""
    from core.sound.song_parser import is_value_command
    if len(before.commands) != len(after.commands):
        return None
    out: dict = {}
    for p, e in zip(before.commands, after.commands):
        if p.cmd != e.cmd:
            return None
        if not is_value_command(p.cmd):
            if (p.tick, p.duration, p.pitch, p.velocity, p.gate_time, p.target_label) != \
                    (e.tick, e.duration, e.pitch, e.velocity, e.gate_time, e.target_label):
                return None
            continue
        if getattr(p, 'sub', None) != getattr(e, 'sub', None) or \
                getattr(p, 'arg1', None) != getattr(e, 'arg1', None):
            return None
        if e.value == p.value:
            continue
        if p.cmd == 'VOL' and getattr(song_before, 'master_volume', None) != \
                getattr(song_after, 'master_volume', None):
            return None
        src = getattr(p, 'src', None)
        if src is None or src[0] >= len(lines):
            return None
        i, k = src
        if lines[i].strip() != p.raw_line:
            return None
        line = out.get(i, lines[i])
        token = _operand(line, k)
        text = _value_text(p.cmd, token, e.value, song_after) if token is not None else None
        if text is None:
            return None
        out[i] = _with_operand(line, k, text)
    return out


def song_backup_dir(project_root: str) -> str:
    """Where a song's .s is copied before a save that the owner allowed to
    drop lines from it (PorySuite's own state folder, never the project)."""
    from core.app_info import state_path
    name = os.path.basename(os.path.normpath(project_root)) or "project"
    return state_path("song_backups", name)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12 first. Contracts it carries: C61.
# What: (audit) Verified backup of the .s before an allowed rebuild.
# Why: Round 2.
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
def _backup_s(project_root: str, label: str, data: bytes) -> str:
    folder = song_backup_dir(project_root)
    os.makedirs(folder, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    path = os.path.join(folder, f"{label}_{stamp}.s")
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{label}_{stamp}_{n}.s")
    with open(path, "wb") as fh:
        fh.write(data)
    with open(path, "rb") as fh:
        if fh.read() != data:
            raise SongSaveRefused(f"the backup copy of {label}.s could not be verified "
                                  f"({path}). Nothing was written.")
    return path


def _lose_lines_refusal(project_root: str, label: str, lost: list,
                        where: str) -> SongSaveWouldLoseLines:
    folder = song_backup_dir(project_root)
    shown = "; ".join(f"line {n}: '{t.strip()}'" for n, t in lost[:5])
    more = f"; and {len(lost) - 5} more" if len(lost) > 5 else ""
    return SongSaveWouldLoseLines(
        f"{label}.s is this song's source (its .mid is missing, a placeholder or only a "
        f"render of this .s), and "
        f"{where} holds {len(lost)} line(s) PorySuite cannot rebuild: {shown}{more}. "
        f"Saving the edit would delete them, so nothing was written.\n\n"
        f"To keep them, make this change by hand in {label}.s with a text editor, or undo "
        f"the edit. Or choose \"Rebuild from my edits\": the current {label}.s is first "
        f"copied to {folder}, then the edited song is written without those lines.",
        lost)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §2, §16, §17 first. Contracts it carries: C60, C78.
# What: After a Piano Roll save that wrote only the .s, runs the existing one-song integrity sweep
#   (which renders the .mid other MIDI tools need) and records that .mid as PorySuite's own.
# Why: Without it the folder watcher's sweep wrote the .mid AFTER the Piano Roll noted the files, so
#   PorySuite reported its own .mid as an outside change, marked the window modified, and the
#   ledger no longer matched the .mid (owner's correction, 2026-12-04).
# Record: BUGS.md: 'PorySuite: owner-authorized correction of three music regressions from the
#   preserve-unknown audit — FIXED 2026-12-04'
def _sync_s_only_mid(project_root: str, label: str) -> None:
    """The .s-only save leaves the .mid alone; the integrity sweep then gives
    the song the rendered .mid it gives every .s-only song (C5, C78). Running
    it here, before the editor records how the files look, keeps the .mid,
    its ledger entry and its time consistent with what PorySuite wrote."""
    try:
        from core.sound.song_integrity import run_sweep
        report = run_sweep(project_root, song_labels=[label])
    except Exception as exc:
        _log.warning("Editor save %s: integrity sweep failed: %s", label, exc)
        return
    if label in report.regenerated or label in report.refreshed_stale:
        try:
            from core.sound.midi_ownership import record_own_write
            record_own_write(project_root, label)
        except Exception as exc:
            _log.warning("Editor save %s: could not record the rendered .mid: %s", label, exc)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §12, §1, §4, §6, §15, §16, §17 first. Contracts it carries:
#   C53-C61, C18, C80.
# What: The Piano Roll save: replay edits by origin onto the re-read song, edit the .mid in place or
#   the .s, check with mid2agb, write all or nothing.
# Why: A fresh export lost what only the .mid held; edits must be measured against the file on disk;
#   a no-op writes nothing (2026-11-15). Round 2/3 added the .s-only splice path.
# Record: BUGS_ARCHIVE: 'FIXED - A Piano Roll edit replaced the song's .mid with a fresh export,
#   losing what only the .mid held - 2026-11-15'
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
# Record: BUGS_ARCHIVE: 'Piano Roll: a save is refused as "changed on disk" after anything rewrites
#   the .s — FIXED 2026-11-18'
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def save_editor_song(project_root: str, live_song, edit, *, voicegroup=None,
                     patterns=None, allow_rebuild: bool = False) -> str:
    """Save an editor's version of a song — validated, all files or none.

    *live_song* is the editor's in-memory song (its header and its non-note
    command values carry the editor's edits); *edit* is a
    ``midi_exporter.SongEdit`` with what the editor changed on its canvas
    (notes, drawn controls, the loop). The song is re-read from disk and only
    those edits are applied to it, on the playback clock — so instrument
    changes, effects, tempo changes and everything else the editor did not
    touch stay exactly as they were.

    Refuses, writing nothing, when the build (mid2agb, run in a temp folder)
    would not play exactly what the editor holds, or would change anything the
    edit did not. Returns the .s path on success.

    *patterns* (True / False / None = leave it) is whether the build makes
    patterns of the song's repeats (midi.cfg's -N). It changes how the song
    is stored, never what plays, so the checks below hold it to that.

    A song whose ``.s`` is its only source (no ``.mid``, a placeholder, or a
    ``.mid`` that is only a render of the ``.s`` -- ``mid_is_render_of``), and
    any song whose ``.s`` holds lines mid2agb never writes (``s_only_lines``),
    is edited in its ``.s``: value edits (tempo, instrument, pan, ...) are
    written into their own lines (``patch_values_in_place``), other touched
    tracks are replaced by mid2agb's build of them, and every other line stays
    byte for byte. A placeholder ``.mid`` is left alone; a real or rendered
    one gets the edit too. When a rebuilt track (or, for an edit that changes
    the track list, the file) holds lines mid2agb cannot write, the save
    raises ``SongSaveWouldLoseLines`` and writes nothing — unless
    *allow_rebuild* is set, in which case the ``.s`` is copied to
    ``song_backup_dir`` first.
    """
    import copy
    import tempfile
    from core.sound.song_parser import parse_song_file
    from core.sound.midi_exporter import expand_song, song_to_midi
    from core.sound.song_table_manager import midi_cfg_with_flags
    from core.sound.midi_cfg_freshness import settle_for_cfg_path

    label = live_song.label
    md = os.path.join(project_root, MIDI_SUBDIR)
    s_path = os.path.join(md, label + ".s")
    mid_path = os.path.join(md, label + ".mid")
    cfg_path = _cfg_path(project_root)
    if not os.path.isfile(s_path):
        raise SongSaveRefused(f"{label}.s is missing; build the project first")

    pristine = parse_song_file(s_path)
    # Replaying the editor's edits needs every command's `origin`. A PorySuite
    # that was running when it was updated still holds the old song reader,
    # whose commands have no such field: matching would be guessing, so stop.
    for song in (live_song, pristine):
        probe = next((c for t in song.tracks for c in t.commands), None)
        if probe is not None and not hasattr(probe, 'origin'):
            raise SongSaveRefused(
                "PorySuite was updated while it was running, and this song was read by "
                "the older version. Restart PorySuite, reopen the song and make the edit "
                "again.")
    edited = copy.deepcopy(pristine)

    # Line the editor's tracks up with the file's (add / remove / duplicate
    # keep labels; a track the file does not have is new).
    by_label: dict = {}
    for bi, bt in enumerate(edited.tracks):
        by_label.setdefault(bt.label, []).append(bi)
    # A track the editor added but never put a note on is left out: mid2agb
    # writes no track for a MIDI channel without notes, so keeping it would
    # shift every later track by one and the checks below would (rightly)
    # refuse the save. The editor's edit is renumbered to match.
    edit_tracks = getattr(edit, 'tracks', None) or {}
    renumbered = {}
    tracks, mapped, changed = [], {}, {}
    used: set = set()
    for li, lt in enumerate(live_song.tracks):
        hits = [bi for bi in by_label.get(lt.label, []) if bi not in used]
        te = edit_tracks.get(li)
        ni = len(tracks)
        if hits:
            bi = hits[0]
            used.add(bi)
            changed[ni] = apply_command_edits(edited.tracks[bi], lt)
            mapped[ni] = bi
            tracks.append(edited.tracks[bi])
        else:
            if te is not None and te.notes is not None:
                has_notes = bool(te.notes)
            else:
                has_notes = any(c.cmd in ('NOTE', 'TIE') for c in lt.commands)
            if not has_notes:
                _log.info("Editor save %s: new track %s has no notes — not written",
                          label, lt.label)
                continue
            tracks.append(copy.deepcopy(lt))
        if te is not None:
            renumbered[ni] = te
    if edit is not None:
        # Every other part of the edit (loop, time signatures, ...) is kept.
        import dataclasses
        edit = dataclasses.replace(edit, tracks=renumbered)
    for i, t in enumerate(tracks):
        t.index = i
    edited.tracks = tracks
    edited.num_tracks = len(tracks)
    for attr in ('master_volume', 'priority', 'reverb', 'voicegroup'):
        if hasattr(live_song, attr):
            setattr(edited, attr, getattr(live_song, attr))

    expected = expand_song(edited, edit)
    cfg_text = open(cfg_path, "rb").read().decode("utf-8") if os.path.isfile(cfg_path) else ""
    # A header value the .s names by a symbol nothing defines shows as a
    # default. Unless the user changed it, midi.cfg keeps its own flag for it
    # exactly as written, and a flag the line does not have stays absent.
    unknown = getattr(pristine, 'unresolved_header', set())
    _same, current, _ = midi_cfg_with_flags(cfg_text, label)
    kept = {}                    # generated flag -> the line's own spelling

    def header_value(attr, kind, prefix):
        value = getattr(edited, attr, None)
        if kind not in unknown or value != getattr(pristine, attr, None):
            return value
        token = next((f for f in current or () if f.upper().startswith(prefix)), None)
        if token is None:
            return None          # absent: passing nothing leaves it absent
        try:
            value = int(token[2:])
        except ValueError:
            pass                 # spelled some other way: put back below
        kept[prefix] = token
        return value
    new_cfg, old_flags, new_flags = midi_cfg_with_flags(
        cfg_text, label, priority=header_value('priority', 'pri', '-P'),
        reverb=header_value('reverb', 'rev', '-R'),
        volume=header_value('master_volume', 'mvl', '-V'),
        voicegroup=voicegroup, patterns=patterns)
    if kept and new_cfg is not cfg_text:
        new_flags = [kept.get(f[:2].upper(), f) for f in new_flags]
        new_flags += [t for p, t in kept.items()
                      if not any(f[:2].upper() == p for f in new_flags)]
        if sorted(f.upper() for f in new_flags) == sorted(f.upper() for f in old_flags):
            new_cfg, new_flags = cfg_text, old_flags
        else:                    # other flags changed: the same line, rewritten
            lines = cfg_text.splitlines(keepends=True)
            for i, line in enumerate(lines):
                head, sep, _rest = line.partition(':')
                if sep and head.strip() == label + '.mid':
                    body = line.rstrip('\r\n')
                    lines[i] = (f"{(label + '.mid:').ljust(30)}{' '.join(new_flags)}"
                                f"{line[len(body):] or chr(10)}")
                    break
            new_cfg = ''.join(lines)
    if old_flags is None:
        raise SongSaveRefused(f"{label}.mid has no line in midi.cfg")
    import io
    buf = io.BytesIO()
    song_to_midi(edited, edit).save(file=buf)
    exported = buf.getvalue()
    # Prefer editing the existing .mid in place: it keeps everything the .s
    # does not hold (track names, time signatures, controllers mid2agb
    # ignores, a DAW's own events). A full export is only used when the song
    # has no real .mid, or when it would lose nothing from the one there.
    mid_bytes = exported
    old_s = open(s_path, "rb").read().decode("latin-1")
    own_lines = s_only_lines(old_s)
    midi_sourced = is_midi_sourced(project_root, label)
    rendered = False             # the .mid is only a render of this .s
    if midi_sourced:
        from core.sound.midi_patch import patch_midi, MidiPatchUnavailable
        original_mid = open(mid_path, "rb").read()
        # The editor shows the .s. If the .mid was changed since that .s was
        # built (PoryDAW writes only the .mid), the .s no longer describes it
        # and an edit measured against the .s cannot be placed in the .mid.
        built = render_s_with_mid2agb(project_root, label, original_mid, old_flags)
        stale = compare_s(old_s, built, label)
        if stale.changed or not stale.same_length:
            if mid_is_render_of(original_mid, pristine):
                # Not a newer .mid: one rendered FROM this .s (older integrity
                # sweeps did that for songs with only an .s). The .s is the
                # source; the .mid is rendered again from the edited song.
                rendered = True
            else:
                note = ""
                if own_lines:
                    note = (f" Note: {label}.s also holds {len(own_lines)} line(s) no MIDI "
                            f"can carry (first: line {own_lines[0][0]}: "
                            f"'{own_lines[0][1].strip()}'); rebuilding it from the .mid "
                            f"removes them, so copy them somewhere first.")
                raise SongSaveRefused(
                    f"{label}.mid was changed after {label}.s was built (another editor such "
                    f"as PoryDAW writes only the .mid), so what this editor shows is out of "
                    f"date. Use Refresh from MIDI in the Sound Editor (or build the project), "
                    f"reopen the song and make the edit again. "
                    f"Differences: {stale.describe(3)}." + note)
    if midi_sourced and not rendered and own_lines and mid_is_render_of(original_mid, pristine):
        # In step, but the .mid is only a render of this .s (an older or the
        # current integrity sweep wrote it from the .s): the .s, with lines no
        # MIDI carries, stays the source (C4), so its lines are kept below.
        rendered = True
    if midi_sourced and not rendered:
        try:
            mid_bytes = patch_midi(original_mid, pristine, edited, edit, mapped)
        except MidiPatchUnavailable as exc:
            # A full export is only safe for a .mid PorySuite itself wrote last
            # (the MIDI ledger knows its digest): anything else may be a DAW's
            # file, and a re-export loses what only the DAW reads — exact
            # velocities, names, unknown events.
            from core.sound.midi_ownership import is_external_edit
            if is_external_edit(project_root, label, when_unknown=True):
                lost = midi_export_would_lose(original_mid, exported)
                raise SongSaveRefused(
                    f"the edit cannot be placed in the existing {label}.mid ({exc}). That "
                    f"file was not written by PorySuite, so replacing it could lose another "
                    f"editor's data" + (f" — at least: {'; '.join(lost[:6])}" if lost else "")
                    + ". Nothing was written.") from exc
            _log.info("Editor save %s: no in-place edit (%s); the .mid is PorySuite's own, "
                      "so it is re-exported", label, exc)

    new_s = render_s_with_mid2agb(project_root, label, mid_bytes, new_flags)

    # The .s is the song's source (no real .mid, or the .mid is only a render
    # of it): keep every line the edit does not touch. Value changes (tempo,
    # instrument, pan, ...) are written into their own lines; other edited
    # tracks are replaced by mid2agb's build of them.
    # A song whose real .mid holds its music is NOT handled here: its .s is
    # what the build makes from that .mid, so it is rebuilt by mid2agb exactly
    # as before the 2026-12-04 audit (owner's correction, 2026-12-04, C61).
    s_only_save = False          # True: write the .s (and midi.cfg) only
    lost: list = []
    if not midi_sourced or rendered:
        same_tracks = (len(tracks) == len(pristine.tracks) and patterns is None
                       and all(li == bi for li, bi in mapped.items())
                       and len(mapped) == len(tracks))
        spliced = None
        if same_tracks:
            whole_song = (getattr(edit, 'loop', None) is not None
                          or getattr(edit, 'time_signatures', None) is not None)
            if whole_song:
                touched = set(range(len(tracks)))
            else:
                touched = {li for li in mapped if changed.get(li)}
                for li, te in (getattr(edit, 'tracks', None) or {}).items():
                    if te is not None and (te.notes is not None or te.controls is not None):
                        touched.add(li)
            base, rest = old_s, set(touched)
            if not whole_song:
                base, done = patch_values_in_place(old_s, pristine, edited, edit, touched)
                rest -= done
            spliced = (base, []) if not rest else splice_s_source(base, new_s, label, rest)
        if spliced is not None:
            new_s, lost = spliced
            from core.sound.song_table_manager import voicegroup_index_from_name
            header = {}
            for key, attr in (('priority', 'priority'), ('reverb', 'reverb'),
                              ('volume', 'master_volume')):
                if getattr(edited, attr, None) != getattr(pristine, attr, None):
                    header[key] = getattr(edited, attr)
            if voicegroup is not None and \
                    voicegroup != voicegroup_index_from_name(pristine.voicegroup):
                header['voicegroup'] = voicegroup
            if header:
                new_s = set_s_header(new_s, **header)
            s_only_save = not midi_sourced
            where = "the part of it this edit changes"
        else:
            # The track list changes: only a whole rebuild can hold the edit.
            lost = s_only_lines(old_s)
            where = "this edit rebuilds the whole file, which"
        if lost and not allow_rebuild:
            raise _lose_lines_refusal(project_root, label, lost, where)

    tmp = tempfile.mkdtemp(prefix="porysuite_check_")
    try:
        p = os.path.join(tmp, label + ".s")
        with open(p, "w", encoding="latin-1", newline="\n") as fh:
            fh.write(new_s)
        result = parse_song_file(p, constants_from=s_path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # 1. The build must play exactly what the editor holds.
    mismatch = signature_differences(audible_signature(edited, expected),
                                     audible_signature(result))
    if mismatch:
        raise SongSaveRefused(
            "the built song would not play what the editor shows: " + "; ".join(mismatch[:6]))

    # 2. Nothing the edit did not touch may change.
    before = audible_signature(pristine)
    after = audible_signature(result)
    b_m, a_m, allowed = {}, {}, {}
    edits = getattr(edit, 'tracks', None) or {}
    new_loop = getattr(edit, 'loop', None)
    for li, bi in mapped.items():
        b_m[li], a_m[li] = before[bi], after[li]
        if new_loop is not None:
            # Moving the loop changes what plays after its end — that is the
            # edit. Everything before the earlier of the two ends must match.
            ends = [e for e in (before[bi]['length'], new_loop[1]) if e is not None]
            cutoff = min(ends) if ends else None
            if cutoff is not None:
                b_m[li] = _signature_before(before[bi], cutoff)
                a_m[li] = _signature_before(after[li], cutoff)
        skip: set = set()
        te = edits.get(li)
        if te is not None and te.notes is not None:
            skip |= {'notes', 'length'}
        if te is not None and te.controls is not None:
            # A controls edit may change any editable control's mid-song events.
            from core.sound.midi_exporter import EDITABLE_CONTROLS
            skip |= {SIGNATURE_GROUPS[k] for k in EDITABLE_CONTROLS}
        for kind in changed.get(li, ()):
            group = SIGNATURE_GROUPS.get(kind)
            if group:
                skip |= {group, 'starting ' + group}
        if getattr(edit, 'loop', None) is not None:
            skip |= {'loop', 'length'}
        allowed[li] = skip
    unintended = signature_differences(b_m, a_m, ignore_by_track=allowed)
    if unintended:
        raise SongSaveRefused(
            "the save would also change things that were not edited: "
            + "; ".join(unintended[:6]))

    # Nothing to change: the build would give back the .s already on disk. Then
    # nothing is written — not even the .mid, which may be a DAW's file and
    # carry things only the DAW reads.
    # A time-signature edit only moves bar comments in the .s, which the
    # comparison ignores — it is an edit all the same, so it is written.
    same = compare_s(old_s, new_s, label)
    bars_edited = getattr(edit, 'time_signatures', None) is not None and old_s != new_s
    if (new_cfg == cfg_text and same.same_length and not same.changed and not bars_edited
            and (s_only_save or os.path.isfile(mid_path))):
        _log.info("Editor save %s: nothing changed — no file written", label)
        return s_path

    if lost:
        # The owner chose to rebuild anyway (allow_rebuild): keep the old .s.
        backup = _backup_s(project_root, label, old_s.encode("latin-1"))
        _log.info("Editor save %s: %d .s-only line(s) dropped by choice; old .s copied to %s",
                  label, len(lost), backup)

    if s_only_save:
        # The .s is the source: the .mid beside it (none, or a placeholder) is
        # not touched, and make is kept from rebuilding the .s from it.
        writes = [(s_path, new_s.encode("latin-1"))]
        if new_cfg != cfg_text:
            writes.append((cfg_path, new_cfg.encode("utf-8")))
        commit_files(writes)
        from core.sound.song_writer import lock_song_timestamps
        try:
            lock_song_timestamps(s_path, mid_path, cfg_path)
        except Exception as exc:
            _log.warning("Could not lock timestamps for %s: %s", label, exc)
        if new_cfg != cfg_text:
            settle_for_cfg_path(cfg_path)
        _sync_s_only_mid(project_root, label)
        _log.info("Editor save %s (.s is the source): %d track(s), %d edited",
                  label, len(tracks), len(edits))
        return s_path

    writes = [(mid_path, mid_bytes), (s_path, new_s.encode("latin-1"))]
    if new_cfg != cfg_text:
        writes.append((cfg_path, new_cfg.encode("utf-8")))
    commit_files(writes)
    now = time.time()
    try:
        os.utime(mid_path, (now - 2, now - 2))
        os.utime(s_path, (now, now))
    except OSError:
        pass
    if new_cfg != cfg_text:
        settle_for_cfg_path(cfg_path)
    try:
        from core.sound.midi_ownership import record_own_write
        record_own_write(project_root, label)
    except Exception:
        pass
    _log.info("Editor save %s: %d track(s), %d edited", label, len(tracks), len(edits))
    return s_path
