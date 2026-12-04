# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 2, 5, 6, 7, 10, 17 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""Song integrity sweep — protects hand-edited .s files from build-time wipe.

Background
==========

pokefirered's `audio_rules.mk` has a single Make rule for every song:

    sound/songs/midi/%.s: sound/songs/midi/%.mid sound/songs/midi/midi.cfg
        mid2agb -L<label> $(opts) $< $@

This means the .s file is REGENERATED any time .mid OR midi.cfg appears newer
on the filesystem.  Two scenarios catastrophically destroy the user's work:

  A) **Hand-edited .s + placeholder .mid.**  The user opens an .s in a text
     editor, types in their composition, saves.  The corresponding .mid is
     a 26-byte placeholder left over from `_create_placeholder_mid`.  Later,
     some unrelated PorySuite operation touches midi.cfg (adding a song,
     renaming a song, rewriting the cfg).  midi.cfg.mtime becomes newer
     than the user's .s, so the next `make` runs mid2agb on the placeholder
     .mid and overwrites the .s with a 0-track empty header.  All hand work
     is gone.

  B) **Stale committed .mid restored by git.**  Project A has a overture
     song that started as a copy of another song's MIDI.  User hand-composes new
     notes in overture's .s.  Only the .s is local; the .mid in git still
     holds that other song's content.  `git reset --hard FETCH_HEAD` (or any pull
     that restores the .mid) sets the .mid mtime to "now", and the next
     `make` runs mid2agb on that other song's notes — wiping overture's hand work
     and replacing it with the other song's music.

This module closes both holes by walking every song at project-open time
(and on demand via the Sound Editor menu) and ensuring two invariants:

  1. **Every song with non-empty tracks in its .s has a real,
     content-matching .mid on disk.**  Empty/placeholder .mids (anything
     under 30 bytes, or anything that round-trips to zero notes via mido)
     get regenerated from the .s using `midi_exporter`.

  2. **.s mtime is newer than both its .mid and midi.cfg.**  After step
     1's regeneration the .mid is freshly written, so we backdate it by
     1 hour.  midi.cfg gets backdated if it's currently at/after the
     newest .s; we don't push it back unnecessarily so unrelated cfg
     edits aren't disturbed.

The sweep is idempotent: re-running it on a clean project does nothing
(content matches → byte-equality short-circuit fires → no writes).

What this does NOT do
=====================

This sweep ONLY regenerates `.mid`s from `.s`s.  It does NOT:

  - Reconstruct lost `.s` content.  If the user lost a song to a previous
    wipe (e.g. mid2agb already ran on a placeholder before the sweep was
    added), the `.s` is already empty and the regenerated `.mid` will
    also be empty.  The sweep CAN'T recover what was already destroyed —
    only prevent future destruction.

  - Touch `.mid` files that legitimately have content from an external
    DAW.  If `.mid` size > 30 bytes AND parses to a non-zero note count,
    we leave it alone — the user may have intentionally hand-edited the
    `.mid` in FL Studio / Anvil / etc., and that case should round-trip
    through mid2agb naturally.

  - Touch songs whose `.s` is missing entirely.  Those are build
    artifacts that haven't been generated yet (fresh git clone, etc.).
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Optional

_log = logging.getLogger("SoundEditor.SongIntegrity")


# .mid files at or below this size are treated as placeholders that
# should be replaced.  The 26-byte stub is the canonical placeholder
# size; we allow a little headroom (30 bytes) for any near-empty SMF
# variations that mid2agb still treats as content-free.
_PLACEHOLDER_MAX_BYTES = 30


@dataclass
class SongIntegrityReport:
    """Result of a single sweep pass.

    `regenerated`: list of song labels whose .mid was regenerated from .s
        (the .mid was a placeholder / empty).
    `refreshed_stale`: labels whose real-content .mid DIVERGED from the .s
        (same notes, different tempo/metadata — a stale render) and was
        re-rendered from the .s so the committed .mid matches the source.
    `skipped_no_s`: songs whose .s file is missing entirely.
    `skipped_empty_s`: .s exists but has 0 tracks — nothing to regenerate.
    `skipped_real_mid`: .mid has real content that matches the .s, OR is an
        external/DAW composition (different notes) — left alone.
    `errors`: (label, exception_str) for songs that hit a parse/render error.
    `timestamps_locked`: True if the final mtime backdate pass ran.
    """
    regenerated: list[str] = field(default_factory=list)
    refreshed_stale: list[str] = field(default_factory=list)
    skipped_no_s: list[str] = field(default_factory=list)
    skipped_empty_s: list[str] = field(default_factory=list)
    skipped_real_mid: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    timestamps_locked: bool = False

    def summary(self) -> str:
        bits = []
        if self.regenerated:
            bits.append(f"{len(self.regenerated)} regenerated")
        if self.refreshed_stale:
            bits.append(f"{len(self.refreshed_stale)} stale-refreshed")
        if self.errors:
            bits.append(f"{len(self.errors)} errored")
        if not bits:
            return "all songs clean"
        return ", ".join(bits)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2, §5, §6, §7, §10, §17 first. Contracts it carries: C5-C12, C78.
# What: Renders a .mid from the .s for songs whose .mid is missing or a placeholder; refreshes a
#   stale PorySuite-written render; backdates what it wrote; settles midi.cfg.
# Why: A hand-edited .s beside a placeholder .mid is wiped to an empty header the moment mid2agb
#   runs (module docstring; recorded 2026-11-12). The 2026-10-29 SONG WRITER correction records it
#   as 'by design, to rescue hand-edits out of a generated file before clean eats them'; 2026-11-16
#   added mark_source.
# INTENTIONAL AND PERMANENT: rendering a .mid for EVERY .s-only song that plays notes, whatever
#   other lines its .s holds. Other MIDI tools (PoryDAW in particular) can only open a song that
#   has a real .mid. Rendering a .mid never writes the .s and never replaces a real .mid, so it is
#   not data loss. On 2026-12-04 a data-preservation audit made this skip songs with their own .s
#   lines; the owner had that put back the same day and ordered this protection. Preservation
#   audits must never remove, disable or narrow it.
# Record: BUGS.md: 'SONG WRITER — CORRECTION: I had the two halves BACKWARDS. The .mid is the build
#   source. — 2026-10-29'
# Record: BUGS.md: 'NOTE - Any change to sound/songs/midi/midi.cfg regenerates EVERY song .s from
#   its .mid - 2026-11-15'
# Record: BUGS_ARCHIVE: 'FIXED - Music build protection assumed one project's layout ([project
#   name]) instead of each project's own rules - 2026-11-15'
# Record: BUGS_ARCHIVE: 'FIXED (opt-in) - Terminal `make`, `make clean`, pulls and branch switches
#   overwrote, deleted or ignored song music - 2026-11-16'
# Record: BUGS.md: 'PorySuite: round 2 of the preserve-unknown audit — destructive behaviour earlier
#   documented as "by design" — FIXED 2026-12-04'
# Record: BUGS.md: 'PorySuite: preserve-unknown audit CONCLUDED — remaining limitations classified;
#   sound architecture frozen — 2026-12-04'
def run_sweep(
    project_root: str,
    song_labels: Optional[list[str]] = None,
) -> SongIntegrityReport:
    """Walk every song and ensure .mid matches .s content.

    Args:
        project_root: Project root path (the pokefirered/ directory).
        song_labels: Optional explicit list of labels to check.  If None,
            scans `sound/songs/midi/*.s` directly so a song doesn't have
            to be registered in the table to be protected.  This catches
            hand-edited .s files that the user added but never registered
            via the PorySuite UI (rare but possible).

    Returns:
        SongIntegrityReport with per-song outcomes.
    """
    report = SongIntegrityReport()

    midi_dir = os.path.join(project_root, "sound", "songs", "midi")
    if not os.path.isdir(midi_dir):
        _log.warning("Sound dir missing: %s", midi_dir)
        return report

    # Build the list of labels to check.
    labels: list[str]
    if song_labels is not None:
        labels = list(song_labels)
    else:
        labels = sorted(
            fn[:-2] for fn in os.listdir(midi_dir)
            if fn.endswith(".s")
        )

    # Lazy imports — the parser/exporter modules are heavy and only
    # needed if we actually have songs to check.
    from core.sound.song_parser import parse_song_file
    from core.sound.midi_exporter import write_midi_file, song_to_midi

    for label in labels:
        s_path = os.path.join(midi_dir, label + ".s")
        mid_path = os.path.join(midi_dir, label + ".mid")

        if not os.path.isfile(s_path):
            report.skipped_no_s.append(label)
            continue

        # Parse the .s up front — it is the authoritative source, and we
        # need it both to detect a stale .mid and to (re)render one.
        try:
            song = parse_song_file(s_path)
        except Exception as exc:
            report.errors.append((label, f"parse failed: {exc}"))
            _log.warning("Integrity sweep: parse failed for %s: %s",
                         label, exc)
            continue

        if not song.tracks or all(
                _track_has_no_notes(t) for t in song.tracks):
            # .s exists but encodes silence.  Don't regenerate — there's
            # nothing to put in the .mid that wouldn't itself be a
            # placeholder.  The 0-track .s is its own problem; the user
            # presumably has a separate process for hand-composing it.
            report.skipped_empty_s.append(label)
            continue

        # Decide whether the .mid needs (re)rendering.
        #
        #   • Missing / placeholder .mid (<=30 bytes or no notes) -> render
        #     it from the .s (the original protection).
        #
        #   • Real-content .mid -> it is EITHER our own render (possibly
        #     STALE: an old render still carrying tempo/metadata the .s no
        #     longer has — exactly the mid-song-tempo "phantom edit" bug) OR
        #     a genuine external/DAW composition.  Distinguish by NOTE
        #     content: render the .s in memory and compare note events.
        #       - notes MATCH but tempo DIVERGES -> it's our render gone
        #         stale; refresh it from the .s so the committed .mid stops
        #         carrying phantom tempo (mid2agb rebuilds a clean .s on a
        #         fresh clone).  Safe: identical notes => no music is lost.
        #       - notes MATCH and tempo matches -> already correct; leave it.
        #       - notes DIFFER -> external composition; never touch it.
        is_stale = False
        needs_regen = True
        if os.path.isfile(mid_path):
            try:
                size = os.path.getsize(mid_path)
            except OSError:
                size = 0
            if size > _PLACEHOLDER_MAX_BYTES and _mid_has_audible_content(mid_path):
                try:
                    rendered = song_to_midi(song)
                    notes_match, tempo_diverges = _compare_render_to_disk(
                        rendered, mid_path)
                except Exception as exc:
                    # Conservative on any comparison error: leave the .mid.
                    notes_match, tempo_diverges = False, False
                    _log.warning("Integrity sweep: divergence check failed "
                                 "for %s: %s", label, exc)
                # Only a .mid PorySuite itself wrote (its exact bytes are in
                # the MIDI ledger) can be a stale render of ours. Any other
                # .mid — a composer's, a pull's, another editor's — whose
                # tempo differs from a stale .s is a real change: rewriting
                # it from the .s would revert that change.
                from core.sound.midi_ownership import is_external_edit
                ours = not is_external_edit(project_root, label, when_unknown=True)
                if notes_match and tempo_diverges and ours:
                    is_stale = True
                    needs_regen = True
                    _log.info(
                        "Integrity sweep: %s.mid diverged from .s (same notes, "
                        "stale tempo) — refreshing to kill phantom tempo", label)
                else:
                    # Matches the .s, or is an external/DAW .mid — leave alone.
                    report.skipped_real_mid.append(label)
                    needs_regen = False

        if not needs_regen:
            continue

        # (Re)render the .mid from the .s.  write_midi_file is byte-equality
        # guarded, so an already-current .mid is a no-op.
        try:
            wrote = write_midi_file(song, mid_path)
            if wrote:
                if is_stale:
                    report.refreshed_stale.append(label)
                else:
                    report.regenerated.append(label)
                _log.info(
                    "Integrity sweep: wrote %s.mid from %s.s", label, label)
                # Song build protection: the .mid was just rendered FROM the
                # .s, so record the .s as this song's source against the new
                # .mid — otherwise the build's guard would see both files
                # changed and stop. No-op in unprotected projects.
                try:
                    from core.sound.song_guard import mark_source
                    mark_source(project_root, label)
                except Exception as exc:
                    _log.warning("Integrity sweep: could not record %s.s as its "
                                 "song's source: %s", label, exc)
            # wrote == False => already byte-identical; nothing to record.
        except Exception as exc:
            report.errors.append((label, f"render failed: {exc}"))
            _log.warning("Integrity sweep: render failed for %s: %s",
                         label, exc)
            continue

    # Final mtime lock pass.  Push the regenerated .mids 1 hour into the
    # past relative to NOW (not relative to .s — we want a stable target
    # that doesn't drift if the user's clock jumps).
    now = time.time()
    far_past = now - 3600

    for label in report.regenerated + report.refreshed_stale:
        mid_path = os.path.join(midi_dir, label + ".mid")
        if os.path.isfile(mid_path):
            try:
                os.utime(mid_path, (far_past, far_past))
            except OSError:
                pass

    # midi.cfg: judged by content against EVERY song, not "an hour ago" and
    # not just the songs in this sweep. The old rule moved it to now - 1 h
    # when it was newer than the newest .s of the sweep — with a one-song
    # sweep (the file watcher's) that left every song built earlier than an
    # hour ago older than midi.cfg, and a plain make rebuilt all 371 of them
    # (2026-11-15). midi_cfg_freshness rebuilds only songs whose flags
    # really changed.
    try:
        from core.sound.midi_cfg_freshness import settle_midi_cfg
        settle_midi_cfg(project_root)
    except Exception as exc:
        _log.warning("Integrity sweep: could not settle midi.cfg: %s", exc)

    report.timestamps_locked = True

    _log.info("Integrity sweep complete: %s", report.summary())
    return report


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2 first. Contracts it carries: C5, C8.
# What: True when a track has no NOTE or TIE.
# Why: Decides that an empty .s is skipped rather than rendered.
def _track_has_no_notes(track) -> bool:
    """True if the track has zero NOTE / TIE commands."""
    for cmd in track.commands:
        if cmd.cmd in ("NOTE", "TIE"):
            return False
    return True


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2 first. Contracts it carries: C5, C7.
# What: True when a .mid has a note_on with velocity > 0; unreadable files count as content.
# Why: Unreadable .mid is left alone (docstring: may be a format mid2agb supports).
def _mid_has_audible_content(mid_path: str) -> bool:
    """Return True if the .mid contains at least one note_on event.

    Anything that parses to zero notes is treated as effectively a
    placeholder — even if its byte size is larger than the 26-byte stub.
    """
    try:
        import mido
        mid = mido.MidiFile(mid_path)
    except Exception:
        # Unparseable .mid — better to NOT trash it (might be a format
        # we don't know about that mid2agb does support).  Return True
        # so the sweep leaves it alone.
        return True

    for track in mid.tracks:
        for msg in track:
            if msg.type == "note_on" and getattr(msg, "velocity", 0) > 0:
                return True
    return False


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2 first. Contracts it carries: C7.
# What: Multiset of (tick, note, channel) for audible notes.
# Why: Channel is part of it so a DAW .mid with different routing is never judged the same song
#   (docstring).
def _note_signature(mid) -> tuple:
    """Multiset (sorted tuple) of (abs_tick, note, channel) for every note_on
    with velocity > 0, across all tracks.  Identifies a song's musical content
    independent of tempo / control metadata.

    Channel is part of the signature so two songs with identical notes but
    different per-channel instrument routing are NOT judged the same song — the
    sweep must never refresh (overwrite) a .mid whose notes are routed onto
    different channels than our own render (e.g. a hand-made / DAW .mid)."""
    out = []
    for track in mid.tracks:
        t = 0
        for msg in track:
            t += msg.time
            if msg.type == "note_on" and getattr(msg, "velocity", 0) > 0:
                out.append((t, msg.note, getattr(msg, "channel", -1)))
    return tuple(sorted(out))


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2 first. Contracts it carries: C7.
# What: Sorted (tick, rounded BPM) of every tempo event.
# Why: Rounded BPM so a 1 µs rounding difference is not taken as a tempo change (docstring).
def _tempo_signature(mid) -> tuple:
    """Sorted tuple of (abs_tick, bpm) for every set_tempo event.

    Uses ROUNDED bpm, NOT raw microseconds-per-beat. The original render
    (mid2agb) and a fresh song_to_midi render can compute a tempo's µs one unit
    apart purely from rounding — e.g. 545454 vs 545455 µs is the SAME 110 bpm —
    and comparing raw µs would flag that as a 'divergence' and needlessly refresh
    an unchanged song (spurious .mid churn). GBA tempos are integers, so a real
    tempo change is >= 1 bpm and still trips this.
    """
    out = []
    for track in mid.tracks:
        t = 0
        for msg in track:
            t += msg.time
            if msg.type == "set_tempo":
                out.append((t, round(60_000_000 / msg.tempo)))
    return tuple(sorted(out))


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §2 first. Contracts it carries: C7.
# What: (notes_match, tempo_diverges) between an in-memory render and the .mid on disk; (False,
#   False) on read failure.
# Why: Recorded: 'Re-check if _compare_render_to_disk changes' (2026-11-15 tempo-save entry).
# Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a lossy
#   converter and destroys music - 2026-11-15'
def _compare_render_to_disk(rendered_mid, on_disk_path: str) -> tuple[bool, bool]:
    """Compare an in-memory render of the .s against the on-disk .mid.

    Returns (notes_match, tempo_diverges):
      • notes_match   — identical note_on content (musically the same song).
      • tempo_diverges — the set_tempo events differ (phantom / stale tempo).

    On any load failure returns (False, False) so the caller leaves the .mid
    untouched — we never trash a .mid we can't read.
    """
    try:
        import mido
        disk = mido.MidiFile(on_disk_path)
    except Exception:
        return (False, False)
    notes_match = _note_signature(rendered_mid) == _note_signature(disk)
    tempo_diverges = _tempo_signature(rendered_mid) != _tempo_signature(disk)
    return (notes_match, tempo_diverges)
