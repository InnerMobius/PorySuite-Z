# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 1, 10, 14 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""Putting a voicegroup's instruments in alphabetical order.

A voicegroup's slots are in whatever order they were added, so related
instruments end up scattered -- one project's voicegroup013 has trumpets at
17, 25, 28, 42, 43, 56 and 59. Sorting them by name makes the list readable.

Sorting is not a cosmetic change. **The slot number IS the instrument**, so
moving a slot moves what every song plays:

* Every song on the voicegroup picks its instrument by number (``VOICE , 24``).
  One voicegroup in this project is used by 45 songs with 186 of those
  commands between them.
* Those songs are rebuilt from their ``.mid``, where the number is a MIDI
  program change. Rewriting only the ``.s`` would last until the next build.
* A keysplit instrument reaches into another voicegroup by slot number, and
  the numbers live in ``keysplit_tables.inc`` as raw bytes.

So a sort is really a renumbering, and it is only safe when every reference
moves with it. This module plans the whole thing first, refuses outright if
anything in the plan cannot be carried through, and only then writes --
there is no half-sorted state.

The MIDI is treated as the source: its program changes are remapped and the
project's own mid2agb builds the result. Only the lines that build changes
are written into the ``.s``; its comments and other lines mid2agb never writes
are kept. A song whose ``.mid`` was edited in another MIDI editor after its
``.s`` was built (song_sync: MIDI_AHEAD) is rebuilt from the remapped ``.mid``,
as the build itself would; an ``.s`` holding its own work stops the sort.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Optional

MIDI_SUBDIR = os.path.join('sound', 'songs', 'midi')

_GRP_RE = re.compile(r'_grp\s*,\s*(voicegroup\d+)\b')


class VoicegroupSortRefused(Exception):
    """Raised before anything is written, when the sort cannot be carried
    through safely. Nothing on disk has been touched."""


@dataclass
class SortPlan:
    voicegroup: str
    order: list                      # new position -> old slot index
    remap: dict                      # old slot index -> new slot index
    songs: list = field(default_factory=list)      # labels to renumber
    moved: int = 0                   # how many slots actually move

    @property
    def is_noop(self) -> bool:
        return self.moved == 0


# ─────────────────────────────────────────────────────────────────────────────
# Planning
# ─────────────────────────────────────────────────────────────────────────────

def sort_key(inst, index: int):
    """Where a slot sorts. Named instruments A-Z first, placeholders last.

    Filler slots are all the same empty square wave, so they carry no name
    worth ordering and would otherwise scatter through the list. Ties keep
    their original order, so two slots with the same name stay as they were.
    """
    if inst is None:
        return (2, '', index)
    try:
        filler = bool(inst.is_filler)
    except Exception:
        filler = False
    name = (getattr(inst, 'friendly_name', '') or '').strip()
    if filler or not name:
        return (1, name.lower(), index)
    return (0, name.lower(), index)


def plan_sort(vg) -> SortPlan:
    """Work out the new slot order for *vg*. Reads nothing from disk."""
    instruments = list(vg.instruments)
    order = sorted(range(len(instruments)),
                   key=lambda i: sort_key(instruments[i], i))
    remap = {old: new for new, old in enumerate(order)}
    moved = sum(1 for old, new in remap.items() if old != new)
    return SortPlan(voicegroup=vg.name, order=order, remap=remap, moved=moved)


def songs_using(project_root: str, vg_name: str) -> list:
    """Labels of the songs whose ``.s`` names *vg_name* as its voicegroup."""
    d = os.path.join(project_root, MIDI_SUBDIR)
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d)):
        if not fn.endswith('.s'):
            continue
        try:
            with open(os.path.join(d, fn), encoding='utf-8', errors='replace') as fh:
                head = fh.read(4000)
        except OSError:
            continue
        m = _GRP_RE.search(head)
        if m and m.group(1) == vg_name:
            out.append(fn[:-2])
    return out


def keysplits_into(project_root: str, vg_name: str) -> list:
    """Voicegroups holding a keysplit instrument that reaches into *vg_name*.

    A keysplit maps note ranges to slot numbers in its target voicegroup,
    with the numbers stored as raw bytes in ``keysplit_tables.inc``.
    Renumbering the target without rewriting those tables would silently
    repoint a drum kit, so a sort stops here instead.
    """
    path = os.path.join(project_root, 'sound', 'voice_groups.inc')
    if not os.path.isfile(path):
        return []
    with open(path, encoding='utf-8', errors='replace') as fh:
        text = fh.read()
    out = []
    current = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith('::') and stripped.startswith('voicegroup'):
            current = stripped.rstrip(':')
            continue
        if 'voice_keysplit' in stripped and vg_name in stripped:
            # the target is the voicegroup named in the macro's arguments
            if re.search(r'\b' + re.escape(vg_name) + r'\b', stripped):
                out.append(current or '?')
    return sorted(set(out))


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14, §1 first. Contracts it carries: C70.
# What: Plans a slot sort and refuses before writing anything if a song cannot follow.
# Why: Keysplits, missing mid2agb/.mid; (audit) placeholder, out of step, cannot keep, past 127.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
# Record: BUGS.md: 'PorySuite: preserve-unknown audit CONCLUDED — remaining limitations classified;
#   sound architecture frozen — 2026-12-04'
def prepare(project_root: str, vg, *, require_midi: bool = True) -> SortPlan:
    """A plan that can be carried through, or an exception saying why not.

    Nothing is written. Every reason to stop is found HERE, so that `apply`
    either does the whole job or is never reached.
    """
    plan = plan_sort(vg)
    if plan.is_noop:
        return plan

    blockers = keysplits_into(project_root, vg.name)
    if blockers:
        raise VoicegroupSortRefused(
            f"{vg.name} is reached by a keysplit instrument in "
            f"{', '.join(blockers)}. A keysplit picks slots by number from raw "
            f"bytes in keysplit_tables.inc, which this cannot rewrite, so "
            f"sorting would repoint those notes at the wrong instruments. "
            f"Nothing was changed.")

    plan.songs = songs_using(project_root, vg.name)
    if not require_midi:
        return plan

    from core.sound.song_compiler import find_mid2agb
    if plan.songs and not find_mid2agb(project_root):
        raise VoicegroupSortRefused(
            "mid2agb could not be found (tools/mid2agb), so the songs on this "
            "voicegroup cannot be rebuilt against the new slot numbers. "
            "Nothing was changed.")

    missing = []
    d = os.path.join(project_root, MIDI_SUBDIR)
    for label in plan.songs:
        if not os.path.isfile(os.path.join(d, label + '.mid')):
            missing.append(label)
    if missing:
        raise VoicegroupSortRefused(
            "these songs on this voicegroup have no .mid to renumber, so the "
            "new slot numbers would be lost the next time they are built: "
            + ", ".join(missing[:6])
            + (" and others" if len(missing) > 6 else "")
            + ". Nothing was changed.")

    # The sort re-renders each song's .s from its .mid. That is only right
    # when the .mid IS the song. A placeholder .mid would have the .s's music
    # replaced by a render of nothing. When the .s is in step with its .mid,
    # only the lines the renumbering changes are written into it
    # (_renumbered_s), so its comments and other lines mid2agb never writes
    # stay. When it is not, song_sync's content check decides: a .mid edited
    # in another MIDI editor (MIDI_AHEAD) is rebuilt from, as before the audit;
    # an .s holding its own work, or a conflict, refuses the sort.
    from core.sound.safe_song_save import is_midi_sourced
    not_from_mid, out_of_step, cannot_keep, unreachable = [], [], [], []
    for label in plan.songs:
        if not is_midi_sourced(project_root, label):
            not_from_mid.append(label)
            continue
        state = _renumbered_s(project_root, label, plan.remap)
        if isinstance(state, _Refusal):
            {_OUT_OF_STEP: out_of_step, _CANNOT_KEEP: cannot_keep,
             _UNREACHABLE: unreachable}[state.kind].append(
                f"{label} ({state.reason})" if state.reason else label)
    if not_from_mid or out_of_step or cannot_keep or unreachable:
        parts = []
        if not_from_mid:
            parts.append("these songs' .s is their only source (their .mid is a "
                         "placeholder): " + ", ".join(not_from_mid[:6])
                         + (" and others" if len(not_from_mid) > 6 else ""))
        if out_of_step:
            parts.append("these songs' .s no longer matches what their .mid builds, "
                         "and their .mid is not simply the newer side: "
                         + ", ".join(out_of_step[:6])
                         + (" and others" if len(out_of_step) > 6 else ""))
        if cannot_keep:
            # Skipping them is not an option: after the sort their slot
            # numbers would point at other instruments.
            parts.append("in these songs the renumbering changes the shape of the "
                         "rebuilt .s, so it cannot be written into their .s without "
                         "losing lines only the .s holds: " + ", ".join(cannot_keep[:6])
                         + (" and others" if len(cannot_keep) > 6 else ""))
        if unreachable:
            parts.append("these songs play an instrument the sort would move past slot "
                         "127, which no MIDI program can reach: "
                         + ", ".join(unreachable[:6])
                         + (" and others" if len(unreachable) > 6 else ""))
        raise VoicegroupSortRefused(
            "the sort renumbers every song on this voicegroup through its .mid, "
            "and some songs cannot follow: " + "; ".join(parts)
            + ". Skipping them is not possible (they would play the wrong "
            "instruments after the sort). Nothing was changed.")
    return plan


_OUT_OF_STEP = "out_of_step"
_CANNOT_KEEP = "cannot_keep"
_UNREACHABLE = "unreachable"


@dataclass
class _Refusal:
    """Why one song cannot follow the sort (one of the kinds above)."""
    kind: str
    reason: str = ""


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14, §7 first. Contracts it carries: C70.
# What: New .mid/.s for a remap, or a refusal. An .s in step with its .mid gets only the changed
#   lines; an out-of-step .s is rebuilt from the remapped .mid only when song_sync says MIDI_AHEAD.
# Why: Round 3 carried lines into the .s; the owner's 2026-12-04 correction restored the rebuild for
#   songs whose .mid was edited in another MIDI editor (PoryDAW), decided by song_sync's content
#   check, never by file times.
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
# Record: BUGS.md: 'PorySuite: owner-authorized correction of three music regressions from the
#   preserve-unknown audit — FIXED 2026-12-04'
def _renumbered_s(project_root: str, label: str, remap: dict):
    """(new .mid bytes, new .s text, the plain build of the new .mid) for
    *label* after *remap*, or a `_Refusal`:

    * _OUT_OF_STEP: its .s is not what its .mid builds (leaving out lines
      only the .s holds) and song_sync does not find the .mid simply newer
      (S_AHEAD, CONFLICT, UNKNOWN, ...);
    * _UNREACHABLE: the sort moves an instrument it plays past slot 127 (no
      MIDI program reaches it);
    * _CANNOT_KEEP: the renumbered build cannot be written into the .s line
      for line.

    An in-step .s is the old one with only the lines the renumbering changed
    replaced. A MIDI_AHEAD .s holds nothing its .mid's history did not, so it
    is rebuilt from the remapped .mid, as the build itself would."""
    from core.sound.safe_song_save import (
        SongSaveRefused, carry_changes, mid2agb_flags, render_s_with_mid2agb)
    d = os.path.join(project_root, MIDI_SUBDIR)
    s_path = os.path.join(d, label + '.s')
    with open(os.path.join(d, label + '.mid'), 'rb') as fh:
        old_mid = fh.read()
    flags = mid2agb_flags(project_root, label)

    def build(mid):
        try:
            return render_s_with_mid2agb(project_root, label, mid, flags)
        except SongSaveRefused as exc:
            raise VoicegroupSortRefused(
                f"{label} could not be rebuilt from its .mid ({exc}). "
                f"Nothing was changed.") from exc
    built = build(old_mid)
    disk_s = None
    if os.path.isfile(s_path):
        with open(s_path, 'rb') as fh:
            disk_s = fh.read().decode('latin-1')
        if carry_changes(disk_s, built, built, label) is None:
            from core.sound.song_sync import MIDI_AHEAD, classify_song
            verdict = classify_song(project_root, label)
            if verdict.state != MIDI_AHEAD:
                return _Refusal(_OUT_OF_STEP, f"{verdict.state.replace('_', ' ')}: "
                                              f"{verdict.reason}")
            disk_s = None            # the .mid is the newer side: rebuild from it
    try:
        new_mid = remap_midi(old_mid, remap)
    except ValueError:
        return _Refusal(_UNREACHABLE)    # an instrument would move past slot 127
    except Exception as exc:
        raise VoicegroupSortRefused(f"{label}.mid could not be read ({exc}). "
                                    f"Nothing was changed.") from exc
    new_built = build(new_mid)
    if disk_s is None:
        return new_mid, new_built, new_built
    new_s = carry_changes(disk_s, built, new_built, label)
    if new_s is None:
        return _Refusal(_CANNOT_KEEP)
    return new_mid, new_s, new_built


# ─────────────────────────────────────────────────────────────────────────────
# Carrying it out
# ─────────────────────────────────────────────────────────────────────────────

# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14 first. Contracts it carries: C70.
# What: Remaps program changes in a .mid.
# Why: The MIDI is treated as the source.
def remap_midi(mid_bytes: bytes, remap: dict) -> bytes:
    """The same MIDI with every program change pointed at its new slot."""
    import io
    import mido
    mid = mido.MidiFile(file=io.BytesIO(mid_bytes))
    for track in mid.tracks:
        for msg in track:
            if msg.type == 'program_change':
                new = remap.get(msg.program)
                if new is not None and new != msg.program:
                    msg.program = new
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue()


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14, §10 first. Contracts it carries: C70.
# What: Prepares every song, backs up .mid and .s, writes remapped .mid and carried .s, reorders in
#   memory.
# Why: Rewriting only the .s would last until the next build (module docstring).
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def apply_sort(project_root: str, vg, plan: SortPlan) -> dict:
    """Renumber the songs, then reorder *vg* in memory.

    The caller saves the voicegroup itself (the Voicegroups tab's save writes
    voice_groups.inc, and backs it up first). Returns a small report.

    Each song's previous ``.mid`` and ``.s`` are copied into PorySuite's cache
    before being replaced, through the same helper the rest of the sound code
    uses.
    """
    from core.sound.safe_song_save import compare_s, mid2agb_flags
    from core.sound.song_sync import backup_song_file
    from core.sound import song_guard

    d = os.path.join(project_root, MIDI_SUBDIR)
    # Every song's new files first, so a song that turns out not to fit
    # stops the sort before anything is written.
    prepared = {}
    for label in plan.songs:
        state = _renumbered_s(project_root, label, plan.remap)
        if isinstance(state, _Refusal):
            raise VoicegroupSortRefused(
                f"{label} changed since the sort was planned, so its renumbering "
                f"cannot be carried out safely any more. Nothing was changed.")
        prepared[label] = state
    done = []
    for label in plan.songs:
        mid_path = os.path.join(d, label + '.mid')
        s_path = os.path.join(d, label + '.s')
        new_mid, new_s, new_built = prepared[label]
        flags = mid2agb_flags(project_root, label)

        backup_song_file(project_root, mid_path, why='voicegroup_sort')
        if os.path.isfile(s_path):
            backup_song_file(project_root, s_path, why='voicegroup_sort')

        with open(mid_path, 'wb') as fh:
            fh.write(new_mid)
        s_bytes = new_s.encode('latin-1')
        # The .s was just rendered FROM this .mid, so where Song Build
        # Protection is installed its record line says exactly that: the two
        # are in step, and a build has no reason to regenerate the .s or to
        # warn that it was edited behind the MIDI's back. The record names the
        # plain build, so an .s that also holds its own lines reads as edited
        # after the build (kept), not as one the build may regenerate.
        if song_guard.is_installed(project_root):
            same = compare_s(new_s, new_built, label)
            built_as = (s_bytes if same.same_length and not same.changed
                        else new_built.encode('latin-1'))
            s_bytes = song_guard.with_stamp(
                s_bytes,
                song_guard._sha1(new_mid),
                song_guard.fingerprint(built_as),
                song_guard.canon_flags(flags or ()))
        with open(s_path, 'wb') as fh:
            fh.write(s_bytes)
        done.append(label)

    vg.instruments = [vg.instruments[old] for old in plan.order]
    for new_index, inst in enumerate(vg.instruments):
        if inst is not None and hasattr(inst, 'slot_index'):
            inst.slot_index = new_index
    return {'voicegroup': vg.name, 'songs': done, 'moved': plan.moved}
