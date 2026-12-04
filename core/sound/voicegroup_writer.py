# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 14 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""voicegroup_writer.py — write voicegroup edits back to sound/voice_groups.inc.

Shared by the Voicegroups tab's save and the MIDI importer (which must put a
generated voicegroup on disk before a song references it).

The file is PATCHED, never regenerated: only the voicegroups that were edited
are touched, and within them only the slot lines whose values changed, and
within those only the changed arguments. Comments, ``.include`` lines, labels
and macros the parser does not read, symbolic arguments, block order and the
file's line endings all survive a save. A whole-file rewrite from the parsed
model used to drop every one of those.
"""

from __future__ import annotations

import os
import re


def instrument_to_asm(inst) -> str:
    """Convert one Instrument back to its assembly macro line."""
    vt = inst.voice_type

    if vt in ('voice_directsound', 'voice_directsound_no_resample',
              'voice_directsound_alt'):
        return (f"{vt} {inst.base_midi_key}, {inst.pan}, "
                f"{inst.sample_label}, "
                f"{inst.attack}, {inst.decay}, "
                f"{inst.sustain}, {inst.release}")

    # PSG voices (square/noise/wave): clamp ADSR into hardware ranges so a
    # leaked DirectSound 0-255 value can never be written (that produced the
    # silent "attack 255" noise bug).
    from core.sound.sound_constants import clamp_psg_envelope
    a, d, s, r = clamp_psg_envelope(
        inst.attack, inst.decay, inst.sustain, inst.release)

    if vt in ('voice_square_1', 'voice_square_1_alt'):
        return (f"{vt} {inst.base_midi_key}, {inst.pan}, "
                f"{inst.sweep}, {inst.duty_cycle}, "
                f"{a}, {d}, {s}, {r}")

    if vt in ('voice_square_2', 'voice_square_2_alt'):
        return (f"{vt} {inst.base_midi_key}, {inst.pan}, "
                f"{inst.duty_cycle}, "
                f"{a}, {d}, {s}, {r}")

    if vt in ('voice_programmable_wave', 'voice_programmable_wave_alt'):
        return (f"{vt} {inst.base_midi_key}, {inst.pan}, "
                f"{inst.wave_label}, "
                f"{a}, {d}, {s}, {r}")

    if vt in ('voice_noise', 'voice_noise_alt'):
        return (f"{vt} {inst.base_midi_key}, {inst.pan}, "
                f"{inst.period}, "
                f"{a}, {d}, {s}, {r}")

    if vt == 'voice_keysplit':
        return f"{vt} {inst.target_voicegroup}, {inst.keysplit_table}"

    if vt == 'voice_keysplit_all':
        return f"{vt} {inst.target_voicegroup}"

    return f"@ unknown voice type: {vt}"


# Argument order of each voice macro, as the instrument fields that fill it.
_ENV = ['attack', 'decay', 'sustain', 'release']


def _arg_fields(voice_type: str) -> list:
    if voice_type in ('voice_directsound', 'voice_directsound_no_resample',
                      'voice_directsound_alt'):
        return ['base_midi_key', 'pan', 'sample_label'] + _ENV
    if voice_type in ('voice_square_1', 'voice_square_1_alt'):
        return ['base_midi_key', 'pan', 'sweep', 'duty_cycle'] + _ENV
    if voice_type in ('voice_square_2', 'voice_square_2_alt'):
        return ['base_midi_key', 'pan', 'duty_cycle'] + _ENV
    if voice_type in ('voice_programmable_wave', 'voice_programmable_wave_alt'):
        return ['base_midi_key', 'pan', 'wave_label'] + _ENV
    if voice_type in ('voice_noise', 'voice_noise_alt'):
        return ['base_midi_key', 'pan', 'period'] + _ENV
    if voice_type == 'voice_keysplit':
        return ['target_voicegroup', 'keysplit_table']
    if voice_type == 'voice_keysplit_all':
        return ['target_voicegroup']
    return []


def _written_values(inst) -> dict:
    """field -> the value the writer puts in the file (PSG ADSR clamped)."""
    vals = {f: getattr(inst, f) for f in _arg_fields(inst.voice_type)}
    if 'attack' in vals and inst.voice_type not in (
            'voice_directsound', 'voice_directsound_no_resample',
            'voice_directsound_alt'):
        from core.sound.sound_constants import clamp_psg_envelope
        vals.update(zip(_ENV, clamp_psg_envelope(
            inst.attack, inst.decay, inst.sustain, inst.release)))
    return vals


class VoicegroupWriteRefused(ValueError):
    """Raised before anything is written, when an edited slot holds something
    the editor cannot write back without losing it."""


def _patch_slot_line(line: str, voice_type: str, args_str: str, inst) -> str:
    """``line`` (no line ending) with only the arguments whose value changed
    rewritten.

    Unchanged arguments keep their exact text (symbolic values, spacing), and
    the indentation and trailing ``@`` comment are kept. Returns the line
    unchanged when nothing differs. A slot whose voice type changed is a
    different instrument and is written whole."""
    from core.sound.voicegroup_parser import _parse_voice_args
    body, sep, comment = line.partition('@')
    tail_comment = sep + comment
    indent = body[:len(body) - len(body.lstrip())]

    if inst.voice_type != voice_type:
        trailing = body[len(body.rstrip()):] if sep else ''
        return indent + instrument_to_asm(inst) + trailing + tail_comment

    fields = _arg_fields(voice_type)
    on_disk = _parse_voice_args(voice_type, args_str)
    disk_vals = {f: getattr(on_disk, f) for f in fields}
    mem_vals = {f: getattr(inst, f) for f in fields}
    if disk_vals == mem_vals:
        return line
    parts = args_str.split(',')
    if len(parts) != len(fields) or not all(p.strip() for p in parts):
        raise VoicegroupWriteRefused(
            f"{inst.voice_type} in slot {inst.slot_index} is written "
            f"'{line.strip()}', which does not have the {len(fields)} values "
            f"PorySuite expects, so it cannot be changed without losing what "
            f"is there. Nothing was saved; edit that line by hand instead.")
    want = _written_values(inst)
    for i, f in enumerate(fields):
        # An unchanged field keeps its text. The one exception is a PSG
        # envelope value of an EDITED slot that is out of hardware range:
        # it is written clamped, as it always was.
        if mem_vals[f] == disk_vals[f] and (f not in _ENV or want[f] == disk_vals[f]):
            continue
        old = parts[i]
        lead = old[:len(old) - len(old.lstrip())]
        tail = old[len(old.rstrip()):]
        parts[i] = f"{lead}{want[f]}{tail}"
    pos = body.index(voice_type) + len(voice_type)
    rest = body[pos:]
    ws = rest[:len(rest) - len(rest.lstrip())]
    after = rest[len(ws) + len(args_str):]
    return body[:pos] + ws + ','.join(parts) + after + tail_comment


def _block_lines(vg) -> list:
    lines = ["\t.align 2", f"{vg.name}::"]
    lines.extend(f"\t{instrument_to_asm(inst)}" for inst in vg.instruments)
    return lines


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14 first. Contracts it carries: C69.
# What: (audit) Patches only named voicegroups and changed slot arguments.
# Why: Round 1 of the 2026-12-04 audit: the tab rebuilt the whole file.
def patch_voice_groups_text(text: str, voicegroups: dict, names) -> str:
    """Return *text* (voice_groups.inc) with only the voicegroups in *names*
    brought in line with *voicegroups* (name -> Voicegroup).

    Everything else stays byte-identical: other voicegroups, their order,
    comments, ``.include`` lines, labels and macros the parser does not read,
    and every slot line whose values did not change. Per named voicegroup:

    * on disk and in memory -- each slot line is patched in place (only the
      changed arguments); slots added at the end are inserted after the last
      slot line, slots removed from the end lose their lines;
    * in memory only -- a new block is appended at the end of the file;
    * on disk only (deleted) -- its ``.align``, label and slot lines are
      removed, up to its last slot line; what follows (an ``.include``, a
      comment heading the next block) stays.

    Raises VoicegroupWriteRefused, before anything is written, if an edited
    slot cannot be written back without losing what is on its line.
    """
    from core.sound.voicegroup_parser import scan_voice_group_lines
    # Every line keeps its own ending (a file can mix them). New lines take
    # the ending of the line they follow; appended blocks take the last
    # line's. Split exactly where the parser's universal-newline read splits,
    # so line numbers agree.
    parts = re.split(r'(\r\n|\n|\r)', text)
    lines = parts[0::2]
    eols = parts[1::2] + ['']
    last_eol = next((e for e in reversed(eols) if e), '\n')

    # Same walk as the parser. A repeated label starts over, as the parser
    # keeps the last block of a repeated name.
    labels: dict = {}
    slots: dict = {}
    for entry in scan_voice_group_lines(lines):
        if entry[0] == 'label':
            labels[entry[2]] = entry[1]
            slots[entry[2]] = []
        elif entry[0] == 'slot':
            slots[entry[2]].append(entry)

    replace: dict = {}            # line index -> new text
    insert_after: dict = {}       # line index -> [new lines]
    delete: set = set()
    appended: list = []

    for name in sorted(names, key=lambda n: (labels.get(n, 1 << 30), n)):
        vg = voicegroups.get(name)
        if name not in labels:
            if vg is not None:
                appended.append(_block_lines(vg))
            continue
        disk = slots.get(name, [])
        if vg is None:
            start = labels[name]
            if start > 0 and lines[start - 1].strip().startswith('.align'):
                start -= 1
            end = disk[-1][1] if disk else labels[name]
            delete.update(range(start, end + 1))
            continue
        for (_, idx, _, vtype, args), inst in zip(disk, vg.instruments):
            new = _patch_slot_line(lines[idx], vtype, args, inst)
            if new != lines[idx]:
                replace[idx] = new
        extra = vg.instruments[len(disk):]
        if extra:
            anchor = disk[-1][1] if disk else labels[name]
            insert_after[anchor] = [f"\t{instrument_to_asm(i)}" for i in extra]
        for entry in disk[len(vg.instruments):]:
            delete.add(entry[1])

    out = []
    for idx, line in enumerate(lines):
        if idx not in delete:
            out.append(replace.get(idx, line) + eols[idx])
        added = insert_after.get(idx)
        if added:
            eol = eols[idx] or last_eol
            if out and not out[-1].endswith(('\n', '\r')):
                out[-1] += eol
            out.extend(a + eol for a in added)
    for block in appended:
        if out and not out[-1].endswith(('\n', '\r')):
            out[-1] += last_eol
        if out and out[-1].strip():
            out.append(last_eol)
        out.extend(a + last_eol for a in block)
    return ''.join(out)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14 first. Contracts it carries: C68, C69.
# What: Backs up voice_groups.inc (verified), then patches the named voicegroups in place.
# Why: Every path that rewrites voice_groups.inc backs it up first and a failed backup stops the
#   write (2026-11-18).
# Record: BUGS.md: 'Something overwrote 17 slots of voicegroup013, the vanilla flute among them —
#   OPEN 2026-11-18'
# Record: BUGS.md: 'PorySuite: round 3 of the preserve-unknown audit — the last silent-loss paths,
#   and standing rules — FIXED 2026-12-04'
def write_voicegroups_in_place(project_root: str, voicegroups: dict, names) -> str:
    """Patch sound/voice_groups.inc for the voicegroups in *names* (see
    `patch_voice_groups_text`). Backs the file up first; if the copy cannot
    be made nothing is written. Returns the path."""
    out_path = os.path.join(project_root, 'sound', 'voice_groups.inc')
    existing = ''
    if os.path.isfile(out_path):
        with open(out_path, 'r', encoding='utf-8', newline='') as f:
            existing = f.read()
    new_text = patch_voice_groups_text(existing, voicegroups, names)

    # Back up before overwriting. The copy goes to PorySuite's cache, never
    # the game tree, and is verified byte for byte; if it cannot be made,
    # nothing is written (BUGS.md 2026-11-18, voicegroup013).
    if existing:
        from core.sound.song_sync import backup_song_file
        try:
            backup_song_file(project_root, out_path, why='voicegroup_backups')
        except OSError as exc:
            raise OSError(
                "voice_groups.inc was not saved: the existing file could "
                f"not be backed up first ({exc}). Nothing was changed on "
                "disk, and the edits are still pending.") from exc

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8', newline='') as f:
        f.write(new_text)
    return out_path


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §14 first. Contracts it carries: C68.
# What: Adds or patches one voicegroup block through write_voicegroups_in_place.
# Why: Same.
# Record: BUGS.md: 'Something overwrote 17 slots of voicegroup013, the vanilla flute among them —
#   OPEN 2026-11-18'
def append_voicegroup_to_inc(vg, project_root: str) -> str:
    """Add ONE voicegroup block to sound/voice_groups.inc without touching the
    rest of the file. If a block with this name already exists it is patched
    in place, slot by slot, keeping comments and unchanged lines. Returns the
    path."""
    return write_voicegroups_in_place(project_root, {vg.name: vg}, [vg.name])
