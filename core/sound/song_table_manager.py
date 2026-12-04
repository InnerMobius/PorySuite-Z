# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 6, 12, 13, 15, 17 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""
Manages the song table, songs.h constants, and midi.cfg configuration.

Reads and writes:
  - sound/song_table.inc  (gSongTable — label + player mapping)
  - include/constants/songs.h  (MUS_*/SE_* #defines)
  - sound/songs/midi/midi.cfg  (mid2agb options per song)
"""

from __future__ import annotations

import os
import re
import shutil
import logging
from dataclasses import dataclass, field
from typing import Optional

from core.sound.sound_constants import PLAYER_NAMES

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class SongEntry:
    """One entry in the song table."""
    index: int               # position in gSongTable (= the #define value)
    label: str               # assembly label e.g. 'mus_cycling'
    constant: str            # C constant e.g. 'MUS_CYCLING'
    music_player: int        # 0=BGM, 1=SE1, 2=SE2, 3=SE3
    unknown: int             # second field (often same as music_player)

    # From midi.cfg (if available)
    voicegroup_index: Optional[int] = None   # -G flag value
    reverb: Optional[int] = None             # -R flag value
    volume: Optional[int] = None             # -V flag value
    priority: Optional[int] = None           # -P flag value
    extra_flags: str = ''                    # any other flags (e.g. -E)
    midi_filename: Optional[str] = None      # e.g. 'mus_cycling.mid'

    # Where this entry was read from, so the writers can patch that row and
    # that #define in place instead of regenerating the files. None for an
    # entry that is not on disk yet.
    source_row: Optional[int] = None         # its row in song_table.inc
    source_constant: Optional[str] = None    # its name in songs.h as read

    @property
    def player_name(self) -> str:
        return PLAYER_NAMES.get(self.music_player, f'PLAYER_{self.music_player}')

    @property
    def is_bgm(self) -> bool:
        return self.music_player == 0

    @property
    def is_se(self) -> bool:
        return self.music_player != 0

    @property
    def friendly_name(self) -> str:
        """Convert MUS_CYCLING -> Cycling, SE_USE_ITEM -> Use Item."""
        name = self.constant
        for prefix in ('MUS_', 'SE_'):
            if name.startswith(prefix):
                name = name[len(prefix):]
                break
        return name.replace('_', ' ').title()


@dataclass
class SongTableData:
    """Complete parsed song table + constants + config."""
    entries: list[SongEntry] = field(default_factory=list)

    #: ``(label, token)`` for every song-table field holding a name this
    #: project does not define. Such a row also will not assemble, so this is
    #: a build breaker to surface, not a curiosity to swallow.
    unresolved_fields: list[tuple[str, str]] = field(default_factory=list)

    #: How many ``song`` rows song_table.inc had when this was read. A
    #: songs.h number below it names a row; above it (MUS_NONE) it does not.
    source_row_count: int = 0

    # Lookup helpers
    _by_index: dict[int, SongEntry] = field(default_factory=dict, repr=False)
    _by_label: dict[str, SongEntry] = field(default_factory=dict, repr=False)
    _by_constant: dict[str, SongEntry] = field(default_factory=dict, repr=False)

    def rebuild_indices(self):
        self._by_index = {e.index: e for e in self.entries}
        self._by_label = {e.label: e for e in self.entries}
        self._by_constant = {e.constant: e for e in self.entries}

    def by_index(self, idx: int) -> Optional[SongEntry]:
        return self._by_index.get(idx)

    def by_label(self, label: str) -> Optional[SongEntry]:
        return self._by_label.get(label)

    def by_constant(self, const: str) -> Optional[SongEntry]:
        return self._by_constant.get(const)

    @property
    def bgm_entries(self) -> list[SongEntry]:
        return [e for e in self.entries if e.is_bgm]

    @property
    def se_entries(self) -> list[SongEntry]:
        return [e for e in self.entries if e.is_se]

    @property
    def next_index(self) -> int:
        return max((e.index for e in self.entries), default=-1) + 1


# ---------------------------------------------------------------------------
# Parsers
# ---------------------------------------------------------------------------

# The middle and last fields accept a NAME as well as a number. Vanilla
# FireRed writes bare numbers, but PoryDAW registers songs with pokeemerald's
# symbolic constants (`MUSIC_PLAYER_BGM`, `MUSIC_PLAYER_SE1` — both strings are
# in porydaw.exe), and FireRed defines neither.
#
# This pattern used to be `(\d+)`, digits only. A row it could not match was
# skipped in SILENCE, and since an entry's index comes from its position in
# this list, dropping one row shifted every song after it by one. Measured on
# a real project: one PoryDAW-added song at index 332 made PorySuite label
# `mus_sevii_route` as MUS_CASTLE_TOWN, and 52 songs after it were wrong too.
# Clicking "Castle Town" played sevii route, which is exactly how it was
# reported.
_RE_SONG_MACRO = re.compile(
    r'song\s+([A-Za-z_]\w*)\s*,\s*([A-Za-z0-9_]+)\s*,\s*([A-Za-z0-9_]+)')
_RE_DEFINE = re.compile(
    r'#define\s+((?:MUS|SE)_\w+)\s+(0[xX][0-9A-Fa-f]+|\d+)(?=\s|$)'
)
_RE_CFG_LINE = re.compile(
    r'^(\S+\.mid):\s*(.*)'
)


_RE_MUSIC_PLAYER_ROW = re.compile(r'music_player\s+gMPlayInfo_(\w+)\s*,')


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §17 first. Contracts it carries: C79.
# What: Player name -> index from the project's music_player_table.inc row order.
# Why: Resolve against music_player_table.inc, never a hardcoded map (2026-11-12).
# Record: BUGS.md: 'FIXED — a song added by PoryDAW is dropped silently, and its table row will not
#   assemble — 2026-11-12'
def parse_music_players(project_root: str) -> dict[str, int]:
    """``{'MUSIC_PLAYER_BGM': 0, 'MUSIC_PLAYER_SE1': 1, ...}``.

    Read from the project's own ``sound/music_player_table.inc``, where the
    row ORDER is the index the song table's middle field refers to. Not a
    table written down in here: a project is free to add players or reorder
    them, and a name resolved against a guess would point a song at the wrong
    one — which plays it on the wrong channel rather than failing loudly.
    """
    path = os.path.join(project_root, 'sound', 'music_player_table.inc')
    out: dict[str, int] = {}
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                m = _RE_MUSIC_PLAYER_ROW.search(line)
                if m:
                    out['MUSIC_PLAYER_' + m.group(1).upper()] = len(out)
    except OSError:
        pass
    return out


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §17 first. Contracts it carries: C79.
# What: A song-table field as a number; names resolved against the players.
# Why: Same.
# Record: BUGS.md: 'FIXED — a song added by PoryDAW is dropped silently, and its table row will not
#   assemble — 2026-11-12'
def _resolve_field(token: str, players: dict[str, int]) -> tuple[int, bool]:
    """A song-table field as a number. Returns (value, understood)."""
    if token.isdigit():
        return int(token), True
    hit = players.get(token.upper())
    if hit is not None:
        return hit, True
    return 0, False


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §17 first. Contracts it carries: C79.
# What: Parses song_table.inc, keeping unresolvable rows (value 0) and reporting them.
# Why: Never drop a song table row: every later index shifts.
# Record: BUGS.md: 'FIXED — a song added by PoryDAW is dropped silently, and its table row will not
#   assemble — 2026-11-12'
def _parse_song_table(filepath: str,
                      players: dict[str, int] | None = None,
                      unresolved: list | None = None
                      ) -> list[tuple[str, int, int]]:
    """Parse song_table.inc -> [(label, music_player, unknown), ...]

    A row whose fields cannot be resolved is KEPT, with 0 in the unresolved
    field, and recorded in *unresolved*. Keeping it is the important part:
    every entry's index is its position in this list, so dropping one row
    renumbers every song after it.
    """
    players = players or {}
    entries = []
    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            m = _RE_SONG_MACRO.search(line)
            if not m:
                continue
            label = m.group(1)
            player, ok_p = _resolve_field(m.group(2), players)
            unk, ok_u = _resolve_field(m.group(3), players)
            if unresolved is not None:
                for token, ok in ((m.group(2), ok_p), (m.group(3), ok_u)):
                    if not ok:
                        unresolved.append((label, token))
            entries.append((label, player, unk))
    return entries


def _parse_songs_h(filepath: str) -> dict[int, str]:
    """Parse songs.h -> {index: constant_name}"""
    mapping = {}
    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            m = _RE_DEFINE.search(line)
            if m:
                num = m.group(2)
                value = int(num, 16) if num[:2].lower() == '0x' else int(num)
                mapping[value] = m.group(1)
    return mapping


def _parse_midi_cfg(filepath: str) -> dict[str, dict]:
    """Parse midi.cfg -> {midi_filename: {voicegroup_index, reverb, volume, priority, extra_flags}}"""
    config = {}
    if not os.path.isfile(filepath):
        return config
    with open(filepath, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            m = _RE_CFG_LINE.match(line)
            if not m:
                continue
            config[m.group(1)] = _parse_cfg_flags(m.group(1), m.group(2))

    return config


_CFG_FLAG_KEYS = {'-G': 'voicegroup_index', '-R': 'reverb',
                  '-V': 'volume', '-P': 'priority'}


def _parse_cfg_flags(midi_file: str, flags_str: str) -> dict:
    """One midi.cfg line's flags as {midi_filename, voicegroup_index, reverb,
    volume, priority, extra_flags}."""
    entry: dict = {'midi_filename': midi_file}
    extra = []
    for flag in flags_str.split():
        key = _CFG_FLAG_KEYS.get(flag[:2])
        if key is not None:
            try:
                entry[key] = int(flag[2:])
                continue
            except ValueError:
                pass
        extra.append(flag)
    entry['extra_flags'] = ' '.join(extra)
    return entry


def _cfg_line_matches(entry: SongEntry, midi_file: str, flags_str: str) -> bool:
    """True when a midi.cfg line already says what *entry* holds."""
    have = _parse_cfg_flags(midi_file, flags_str)
    return (all(have.get(k) == getattr(entry, k) for k in _CFG_FLAG_KEYS.values())
            and have['extra_flags'] == (entry.extra_flags or ''))


# ---------------------------------------------------------------------------
# Main loader
# ---------------------------------------------------------------------------

def load_song_table(project_root: str) -> SongTableData:
    """Load the complete song table from a pokefirered project."""
    table_path = os.path.join(project_root, 'sound', 'song_table.inc')
    songs_h_path = os.path.join(project_root, 'include', 'constants', 'songs.h')
    cfg_path = os.path.join(project_root, 'sound', 'songs', 'midi', 'midi.cfg')

    # Parse all three sources
    players = parse_music_players(project_root)
    unresolved: list[tuple[str, str]] = []
    raw_entries = _parse_song_table(table_path, players, unresolved)
    constants_map = _parse_songs_h(songs_h_path)
    midi_config = _parse_midi_cfg(cfg_path)

    # Build unified entries
    data = SongTableData()
    data.unresolved_fields = unresolved
    data.source_row_count = len(raw_entries)
    if unresolved:
        # Never let this pass unmentioned. A name this project does not define
        # also will not ASSEMBLE — `.2byte MUSIC_PLAYER_BGM` has no value to
        # emit — so the user's build is broken too, and until now nothing said
        # so anywhere.
        import logging
        logging.getLogger("SoundEditor.SongTable").warning(
            "%d song table field(s) use a name this project does not define: "
            "%s. Those rows will not assemble.",
            len(unresolved),
            ", ".join(f"{lbl} -> {tok}" for lbl, tok in unresolved[:6]))
    for idx, (label, player, unk) in enumerate(raw_entries):
        constant = constants_map.get(idx, label.upper())

        entry = SongEntry(
            index=idx,
            label=label,
            constant=constant,
            music_player=player,
            unknown=unk,
            source_row=idx,
            source_constant=constant,
        )

        # Match midi.cfg by filename convention: label + '.mid'
        midi_file = label + '.mid'
        cfg = midi_config.get(midi_file, {})
        if cfg:
            entry.midi_filename = cfg.get('midi_filename', midi_file)
            entry.voicegroup_index = cfg.get('voicegroup_index')
            entry.reverb = cfg.get('reverb')
            entry.volume = cfg.get('volume')
            entry.priority = cfg.get('priority')
            entry.extra_flags = cfg.get('extra_flags', '')

        data.entries.append(entry)

    data.rebuild_indices()
    return data


# ---------------------------------------------------------------------------
# Writers (for add/remove/edit song operations)
# ---------------------------------------------------------------------------

def _count_on_disk_songs(project_root: str) -> int:
    """Count `song ...` lines currently in song_table.inc on disk — the
    authoritative live song count, independent of any in-memory model."""
    path = os.path.join(project_root, 'sound', 'song_table.inc')
    n = 0
    if os.path.isfile(path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                if line.strip().startswith('song '):
                    n += 1
    return n


def _shrink_blocked(project_root: str, file_path: str, model_count: int,
                    allow_shrink: bool, what: str) -> bool:
    """Return True (and back up + log) if writing *model_count* songs would
    drop sounds currently registered on disk.

    A wholesale rebuild of songs.h / song_table.inc from a STALE in-memory
    model silently deleted custom sounds and corrupted the build — every later
    sound shifts onto the wrong data and the bag crashes. Never let a shrink
    reach disk unless it was explicitly requested (a real delete / cleanup)."""
    if allow_shrink:
        return False
    on_disk = _count_on_disk_songs(project_root)
    if model_count >= on_disk:
        return False
    msg = (f"REFUSED {what} write: would drop sounds "
           f"({model_count} in-memory vs {on_disk} on disk). A stale song "
           f"model must not truncate the registered song list — that shifts "
           f"every later sound onto wrong data and breaks the build. On-disk "
           f"file left intact.")
    logger.error(msg)
    print(msg)
    try:
        if os.path.isfile(file_path):
            shutil.copy2(file_path, file_path + ".prewrite_backup")
    except OSError as exc:
        logger.error("Backup of %s failed: %s", file_path, exc)
    return True


def _split_lines(text: str):
    """``(lines, eols)`` -- every line keeps its own ending."""
    parts = re.split(r'(\r\n|\n|\r)', text)
    return parts[0::2], parts[1::2] + ['']


def _check_model_order(data: SongTableData, n_rows: int) -> None:
    """The in-place writers map the model back to the rows it was read from.
    They can delete rows and append new ones at the end, nothing else."""
    rows = [e.source_row for e in data.entries if e.source_row is not None]
    if rows != sorted(set(rows)) or any(r >= n_rows for r in rows):
        raise ValueError(
            "the song list in memory no longer lines up with song_table.inc "
            "on disk (it was changed by something else since it was read). "
            "Nothing was written; reload the Sound Editor and try again.")
    seen_new = False
    for e in data.entries:
        if e.source_row is None:
            seen_new = True
        elif seen_new:
            raise ValueError(
                "a new song sits between existing ones; songs can only be "
                "added at the end of the song table. Nothing was written.")


def patch_song_table_text(text: str, data: SongTableData,
                          players: dict[str, int]) -> str:
    """*text* (song_table.inc) brought in line with *data*, in place.

    Each ``song`` row maps to the model entry read from it
    (``SongEntry.source_row``). A row with no entry is removed; a row whose
    label or numbers changed has only those fields rewritten (a field whose
    value did not change keeps its text, e.g. ``MUSIC_PLAYER_BGM``); new
    entries are added after the last row. Every other line -- comments,
    directives, ``.if`` blocks, the footer -- stays byte-identical.
    """
    lines, eols = _split_lines(text)
    rows = [i for i, ln in enumerate(lines) if _RE_SONG_MACRO.search(ln)]
    _check_model_order(data, len(rows))
    by_row = {e.source_row: e for e in data.entries if e.source_row is not None}

    replace: dict[int, str] = {}
    delete: set[int] = set()
    for k, i in enumerate(rows):
        e = by_row.get(k)
        if e is None:
            delete.add(i)
            continue
        line = lines[i]
        m = _RE_SONG_MACRO.search(line)
        new_tokens = [m.group(1), m.group(2), m.group(3)]
        if e.label != m.group(1):
            new_tokens[0] = e.label
        if _resolve_field(m.group(2), players)[0] != e.music_player:
            new_tokens[1] = str(e.music_player)
        if _resolve_field(m.group(3), players)[0] != e.unknown:
            new_tokens[2] = str(e.unknown)
        out = line
        for g in (3, 2, 1):                       # right to left keeps spans valid
            if new_tokens[g - 1] != m.group(g):
                out = out[:m.start(g)] + new_tokens[g - 1] + out[m.end(g):]
        if out != line:
            replace[i] = out

    new_rows = [f'\tsong {e.label}, {e.music_player}, {e.unknown}'
                for e in data.entries if e.source_row is None]
    if rows:
        anchor = rows[-1]
    else:
        anchor = next((i for i, ln in enumerate(lines)
                       if ln.strip().startswith('gSongTable')), len(lines) - 1)

    out_parts: list[str] = []
    for i, line in enumerate(lines):
        if i not in delete:
            out_parts.append(replace.get(i, line) + eols[i])
        if i == anchor and new_rows:
            eol = eols[i] or next((x for x in eols if x), '\n')
            if out_parts and not out_parts[-1].endswith(('\n', '\r')):
                out_parts[-1] += eol
            out_parts.extend(r + eol for r in new_rows)
    return ''.join(out_parts)


def write_song_table(project_root: str, data: SongTableData,
                     allow_shrink: bool = False):
    """Write *data* into song_table.inc, patching the rows in place
    (`patch_song_table_text`). A missing file is created."""
    table_path = os.path.join(project_root, 'sound', 'song_table.inc')
    if _shrink_blocked(project_root, table_path, len(data.entries),
                       allow_shrink, 'song_table.inc'):
        return
    if not os.path.isfile(table_path):
        lines = ['gSongTable::\n']
        for entry in data.entries:
            lines.append(f'\tsong {entry.label}, {entry.music_player}, {entry.unknown}\n')
        # Footer: dummy_song_header is required by the engine
        lines.append('\n')
        lines.append('dummy_song_header:\n')
        lines.append('\t.byte 0, 0, 0, 0\n')
        with open(table_path, 'w', encoding='utf-8', newline='\n') as f:
            f.writelines(lines)
        return
    with open(table_path, 'r', encoding='utf-8', newline='') as f:
        text = f.read()
    new_text = patch_song_table_text(text, data, parse_music_players(project_root))
    if new_text != text:
        with open(table_path, 'w', encoding='utf-8', newline='') as f:
            f.write(new_text)


_RE_DEFINE_LINE = re.compile(
    r'^(\s*#\s*define\s+)((?:MUS|SE)_\w+)(\s+)(0[xX][0-9A-Fa-f]+|\d+)(?=\s|$)')


def _format_like(old: str, value: int) -> str:
    """*value* written the way *old* was (hex stays hex, same digit width)."""
    if old[:2].lower() == '0x':
        digits = old[2:]
        body = f'{value:0{len(digits)}x}'
        if digits.upper() == digits:
            body = body.upper()
        return old[:2] + body
    return str(value)


def patch_songs_h_text(text: str, data: SongTableData) -> str:
    """*text* (songs.h) brought in line with *data*, in place.

    A ``#define MUS_/SE_ <n>`` whose number is a song-table row maps to the
    entry read from that row. Its number is updated when the row moved (a
    delete renumbers the rows after it), its name when that entry was
    renamed, and the line is removed when the row was deleted. Every other
    line -- comments, trailing ``// ...`` notes, ``#if`` blocks, other
    defines, aliases sharing a number, the value format (hex stays hex),
    alignment -- is kept. Defines for new or newly named entries that have
    no line are added after the last song define.
    """
    lines, eols = _split_lines(text)
    n_rows = data.source_row_count
    by_row = {e.source_row: e for e in data.entries if e.source_row is not None}

    replace: dict[int, str] = {}
    delete: set[int] = set()
    defined: set[str] = set()
    last_song_define = None
    for i, line in enumerate(lines):
        m = _RE_DEFINE_LINE.match(line)
        if not m:
            continue
        name, ws, num = m.group(2), m.group(3), m.group(4)
        value = int(num, 16) if num[:2].lower() == '0x' else int(num)
        if value >= n_rows:
            defined.add(name)                     # MUS_NONE and the like
            continue
        last_song_define = i
        e = by_row.get(value)
        if e is None:
            delete.add(i)                         # its row was deleted
            continue
        new_name = name
        if (e.source_constant is not None and name == e.source_constant
                and e.constant != e.source_constant):
            new_name = e.constant
        new_num = num if e.index == value else _format_like(num, e.index)
        defined.add(new_name)
        if new_name == name and new_num == num:
            continue
        new_ws = ws
        grow = len(new_name) - len(name)
        if grow and ws.strip(' ') == '':
            new_ws = ' ' * max(1, len(ws) - grow)
        rest = line[m.end(4):]
        shift = len(new_num) - len(num)
        if shift and rest[:1] == ' ' and rest.strip():
            lead = len(rest) - len(rest.lstrip(' '))
            rest = ' ' * max(1, lead - shift) + rest.lstrip(' ')
        replace[i] = m.group(1) + new_name + new_ws + new_num + rest

    added = []
    for e in data.entries:
        if e.constant in defined:
            continue
        if e.source_row is None or e.constant != e.source_constant:
            defined.add(e.constant)
            added.append(f'#define {e.constant.ljust(25)} {e.index}')

    if last_song_define is None:
        last_song_define = next(
            (i for i in range(len(lines) - 1, -1, -1)
             if lines[i].strip().startswith('#endif')), len(lines)) - 1
    out_parts: list[str] = []
    if last_song_define < 0 and added:
        out_parts.extend(a + (eols[0] or '\n') for a in added)
    for i, line in enumerate(lines):
        if i not in delete:
            out_parts.append(replace.get(i, line) + eols[i])
        if i == last_song_define and added:
            eol = eols[i] or next((x for x in eols if x), '\n')
            if out_parts and not out_parts[-1].endswith(('\n', '\r')):
                out_parts[-1] += eol
            out_parts.extend(a + eol for a in added)
    return ''.join(out_parts)


def write_songs_h(project_root: str, data: SongTableData,
                  allow_shrink: bool = False):
    """Write *data* into songs.h, patching the defines in place
    (`patch_songs_h_text`). A missing file is created."""
    songs_h_path = os.path.join(project_root, 'include', 'constants', 'songs.h')
    if _shrink_blocked(project_root, songs_h_path, len(data.entries),
                       allow_shrink, 'songs.h'):
        return
    if os.path.isfile(songs_h_path):
        with open(songs_h_path, 'r', encoding='utf-8', newline='') as f:
            text = f.read()
    else:
        text = ('#ifndef GUARD_CONSTANTS_SONGS_H\n#define GUARD_CONSTANTS_SONGS_H\n\n'
                '#define MUS_NONE                    0xFFFF\n\n'
                '#endif  // GUARD_CONSTANTS_SONGS_H\n')
    new_text = patch_songs_h_text(text, data)
    if new_text != text:
        with open(songs_h_path, 'w', encoding='utf-8', newline='') as f:
            f.write(new_text)


def _resolve_voicegroup_index_from_s(project_root: str, entry) -> None:
    """If an entry has no voicegroup index, recover it from the song's .s file
    (``.equ <label>_grp, voicegroupNNN``) so midi.cfg never drops the -G flag.

    A midi.cfg line written without -G makes mid2agb default the song to
    voicegroup000 — which strands custom SFX (e.g. a VOICE 127 sound) on the
    wrong bank and plays garbage. The .s file is the source of truth for the
    voicegroup, so we read it back rather than ever omitting -G.
    """
    if getattr(entry, 'voicegroup_index', None) is not None:
        return
    label = getattr(entry, 'label', None)
    if not label:
        return
    s_path = os.path.join(project_root, 'sound', 'songs', 'midi', label + '.s')
    if not os.path.isfile(s_path):
        return
    try:
        with open(s_path, encoding='utf-8') as f:
            txt = f.read()
        m = re.search(r'\.equ\s+\w+_grp\s*,\s*voicegroup(\d+)', txt)
        if m:
            entry.voicegroup_index = int(m.group(1))
    except OSError:
        pass


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §15, §6 first. Contracts it carries: C71.
# What: Rewrites only managed lines whose flags changed; keeps every other line; settles midi.cfg.
# Why: A midi.cfg rewrite makes every .s stale under pret's rule (2026-11-15).
# Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change made
#   the build rebuild every song - 2026-11-15'
def write_midi_cfg(project_root: str, data: SongTableData,
                   removed_midi_files: set[str] | None = None):
    """Write the midi.cfg file, preserving entries not in our data model.

    midi.cfg contains build rules for ALL songs — both MUS_ (background music)
    and SE_ (sound effects).  Our SongTableData only tracks entries from
    song_table.inc, which may not include every SE_.  A full rewrite would
    drop those untracked entries, breaking the build.

    Strategy: read the existing file, update/add/remove only entries whose
    label matches one in our data, and leave everything else untouched.

    Args:
        removed_midi_files: optional set of midi filenames (e.g. 'mus_old.mid')
            that should be REMOVED from the file. Used by delete_song and
            rename_song to clean up old entries.
    """
    cfg_path = os.path.join(project_root, 'sound', 'songs', 'midi', 'midi.cfg')
    removed = removed_midi_files or set()

    # Build a set of midi filenames we manage. Recover any missing voicegroup
    # index from the .s first so the rewritten line ALWAYS carries -G (a
    # -G-less line would default the song to voicegroup000 on the next build).
    managed: dict[str, SongEntry] = {}
    for entry in data.entries:
        _resolve_voicegroup_index_from_s(project_root, entry)
        midi_file = entry.midi_filename or (entry.label + '.mid')
        managed[midi_file] = entry

    # Read existing lines, tracking which managed entries we've seen
    existing_lines: list[str] = []
    seen_managed: set[str] = set()
    if os.path.isfile(cfg_path):
        # newline='' keeps each line's own ending. A managed line whose flags
        # did not change is kept exactly as written (flag order, -V90 vs
        # -V090, padding) rather than re-formatted.
        with open(cfg_path, 'r', encoding='utf-8', newline='') as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith('#'):
                    existing_lines.append(line)
                    continue

                m = _RE_CFG_LINE.match(stripped)
                if m:
                    midi_file = m.group(1)
                    if midi_file in removed:
                        # Explicitly removed — skip this line
                        continue
                    elif midi_file in managed:
                        seen_managed.add(midi_file)
                        entry = managed[midi_file]
                        if _cfg_line_matches(entry, midi_file, m.group(2)):
                            existing_lines.append(line)
                        else:
                            eol = line[len(line.rstrip('\r\n')):] or '\n'
                            existing_lines.append(_format_cfg_line(entry) + eol)
                    else:
                        # Not managed by us — preserve as-is
                        existing_lines.append(line)
                else:
                    existing_lines.append(line)

    # Append any managed entries that weren't already in the file, with the
    # file's own line ending.
    file_eol = next((ln[len(ln.rstrip('\r\n')):] for ln in existing_lines
                     if ln.endswith(('\n', '\r'))), '\n')
    for midi_file, entry in managed.items():
        if midi_file not in seen_managed:
            if existing_lines and not existing_lines[-1].endswith(('\n', '\r')):
                existing_lines[-1] += file_eol
            existing_lines.append(_format_cfg_line(entry) + file_eol)

    with open(cfg_path, 'w', encoding='utf-8', newline='') as f:
        f.writelines(existing_lines)

    # midi.cfg is a Makefile prerequisite of EVERY generated .s (rule:
    # %.s: %.mid midi.cfg), so rewriting it would make the next `make` rebuild
    # every song. Decide by content which songs the rewrite really affects and
    # let the build rebuild only those (midi_cfg_freshness).
    from core.sound.midi_cfg_freshness import settle_for_cfg_path
    settle_for_cfg_path(cfg_path)


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §15, §12, §13 first. Contracts it carries: C59, C64.
# What: Voicegroup name to -G index.
# Why: A stale -G silently reverts a voicegroup change (docstring).
def voicegroup_index_from_name(name: Optional[str]) -> Optional[int]:
    """Parse a voicegroup NAME ('voicegroup008', 'voicegroup8') to its int index
    (8). None if there's no number. Used to sync midi.cfg's -G to a song's
    current voicegroup on save — mid2agb regenerates the .s from the .mid using
    that -G, so a stale -G silently reverts a voicegroup change."""
    if not name:
        return None
    m = re.search(r'(\d+)', str(name))
    return int(m.group(1)) if m else None


def apply_header_flags(flags: list[str], *, priority: Optional[int] = None,
                       reverb: Optional[int] = None, volume: Optional[int] = None,
                       voicegroup: Optional[int] = None) -> list[str]:
    """One song's mid2agb flags with -P/-R/-V (and -G when given) set.

    mid2agb omits -P0/-R0 (matching register_song); -V is always written when a
    volume is given; -G only when `voicegroup` is given (None keeps the bank).
    Every other flag (-E, ...) is kept."""
    out = list(flags)

    def setf(prefix: str, text: Optional[str]):
        nonlocal out
        # mid2agb reads option letters case-insensitively (main.cpp toupper),
        # so "-v100" IS a volume flag; leaving it would give the line two.
        out = [g for g in out if not g.upper().startswith(prefix)]
        if text is not None:
            out.append(prefix + text)

    setf('-P', str(priority) if (priority is not None and priority > 0) else None)
    setf('-R', str(reverb) if (reverb is not None and reverb > 0) else None)
    setf('-V', f"{volume:03d}" if volume is not None else None)
    if voicegroup is not None:
        setf('-G', f"{voicegroup:03d}")
    return out


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §15, §12, §13 first. Contracts it carries: C72, C59, C64.
# What: Pure: new midi.cfg text plus old/new flags for one song.
# Why: Used by header and editor saves.
def midi_cfg_with_flags(cfg_text: str, label: str, *, priority: Optional[int] = None,
                        reverb: Optional[int] = None, volume: Optional[int] = None,
                        voicegroup: Optional[int] = None,
                        patterns: Optional[bool] = None):
    """Pure version of update_midi_cfg_flags: nothing is written.

    *patterns* False adds mid2agb's -N (the build writes repeats out in full
    instead of making patterns of them; the song plays the same), True
    removes it, None leaves the line's choice alone.

    Returns (new_text, old_flags, new_flags). old_flags is None when the song
    has no line. When the flags are the same set as before, new_text IS
    cfg_text, so a no-op edit cannot reorder or rewrite the line. Only the
    song's own line can change, and it keeps its original line ending."""
    mid_name = label + '.mid'
    lines = cfg_text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        body = line.rstrip('\r\n')
        ending = line[len(body):]
        stripped = body.strip()
        if not stripped or stripped.startswith('#'):
            continue
        head, sep, rest = body.partition(':')
        if not sep or head.strip() != mid_name:
            continue
        old_flags = rest.split()
        new_flags = apply_header_flags(old_flags, priority=priority, reverb=reverb,
                                       volume=volume, voicegroup=voicegroup)
        if patterns is not None:
            new_flags = [f for f in new_flags if f.upper() != '-N']
            if not patterns:
                new_flags.append('-N')
        # mid2agb's master volume defaults to 127 when -V is absent, so adding
        # "-V127" to a line that had no -V changes nothing that is built.
        if not any(f.upper().startswith('-V') for f in old_flags):
            new_flags = [f for f in new_flags if f != '-V127']
        if sorted(f.upper() for f in old_flags) == sorted(f.upper() for f in new_flags):
            return cfg_text, old_flags, old_flags
        lines[i] = f"{(mid_name + ':').ljust(30)}{' '.join(new_flags)}{ending or chr(10)}"
        return ''.join(lines), old_flags, new_flags
    return cfg_text, None, []


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §15 first. Contracts it carries: C71.
# What: Updates one song's flags in midi.cfg and settles.
# Why: Same settle rule.
# Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change made
#   the build rebuild every song - 2026-11-15'
def update_midi_cfg_flags(project_root: str, label: str,
                          priority: Optional[int] = None,
                          reverb: Optional[int] = None,
                          volume: Optional[int] = None,
                          voicegroup: Optional[int] = None) -> bool:
    """Surgically update the -P / -R / -V (and optionally -G) flags for ONE
    song's line in midi.cfg, preserving every other line AND that line's other
    flags (-E, ...).

    Keeps midi.cfg in sync with the song's .s equates so a mid2agb regeneration
    on build reproduces a priority/reverb/volume/voicegroup edit instead of
    reverting it. mid2agb omits -P0/-R0 (matching register_song); -V is always
    written. -G is only touched when `voicegroup` is given (None preserves the
    existing -G — used by inline property edits that don't change the bank; a
    re-import passes it so a remapped voicegroup survives a regen).
    Backdates midi.cfg afterwards so it never out-dates a freshly-saved .s and
    triggers a needless mid2agb re-run. Returns True if the line was rewritten."""
    cfg_path = os.path.join(project_root, 'sound', 'songs', 'midi', 'midi.cfg')
    if not os.path.isfile(cfg_path):
        return False
    mid_name = label + '.mid'
    # newline='' keeps each line's own ending (vanilla midi.cfg is CRLF).
    with open(cfg_path, encoding='utf-8', newline='') as f:
        lines = f.readlines()

    def _apply(flags: list[str]) -> list[str]:
        return apply_header_flags(flags, priority=priority, reverb=reverb,
                                  volume=volume, voicegroup=voicegroup)

    changed = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith('#'):
            continue
        head, sep, rest = line.partition(':')
        if not sep or head.strip() != mid_name:
            continue
        ending = line[len(line.rstrip('\r\n')):] or '\n'
        lines[i] = f"{(mid_name + ':').ljust(30)}{' '.join(_apply(rest.split()))}{ending}"
        changed = True
        break

    if changed:
        with open(cfg_path, 'w', encoding='utf-8', newline='') as f:
            f.writelines(lines)
        # Only songs whose flags really changed are left for the build to
        # rebuild (midi_cfg_freshness); this one is, unless its .s already
        # carries the new flags.
        from core.sound.midi_cfg_freshness import settle_for_cfg_path
        settle_for_cfg_path(cfg_path)
    return changed


def _format_cfg_line(entry: SongEntry) -> str:
    """Format a single midi.cfg line from a SongEntry."""
    midi_file = entry.midi_filename or (entry.label + '.mid')
    padded_fn = (midi_file + ':').ljust(30)

    flags = []
    if entry.extra_flags:
        flags.append(entry.extra_flags)
    if entry.reverb is not None:
        flags.append(f'-R{entry.reverb:02d}')
    if entry.voicegroup_index is not None:
        flags.append(f'-G{entry.voicegroup_index:03d}')
    if entry.volume is not None:
        flags.append(f'-V{entry.volume:03d}')
    if entry.priority is not None:
        flags.append(f'-P{entry.priority}')

    return f'{padded_fn} {" ".join(flags)}'


# ---------------------------------------------------------------------------
# Rename / Delete operations
# ---------------------------------------------------------------------------

def rename_song(
    project_root: str,
    old_constant: str,
    new_constant: str,
) -> str:
    """Rename a song's constant and all associated files/references.

    Updates songs.h, song_table.inc, midi.cfg, and renames the .s file.
    Returns the new label on success, raises ValueError on failure.
    """
    data = load_song_table(project_root)
    entry = data.by_constant(old_constant)
    if entry is None:
        raise ValueError(f"Song '{old_constant}' not found in song table")

    # Derive new label from new constant (lowercase)
    new_label = new_constant.lower()
    old_label = entry.label

    midi_dir = os.path.join(project_root, 'sound', 'songs', 'midi')
    old_s = os.path.join(midi_dir, f'{old_label}.s')
    new_s = os.path.join(midi_dir, f'{new_label}.s')

    # ── Compute + VALIDATE the renamed .s BEFORE changing ANY project state ──
    # The stem rewrite is regex-based; a botched rewrite (e.g. a leftover old
    # stem that breaks the `.word <name>_grp` voicegroup pointer) must NOT be
    # committed alongside config changes that already point at the new name —
    # that leaves the project inconsistent and non-building. Validate the
    # rewritten content first; if it's bad, abort with NOTHING changed.
    rewritten_content = None
    if os.path.isfile(old_s):
        with open(old_s, 'r', encoding='utf-8') as f:
            content = f.read()

        # Rewrite EVERY internal stem (public label AND the equate stem, which
        # can differ on an imported file). Anchor at a word start and allow a
        # trailing `_suffix`: a bare `\b<stem>\b` misses `<stem>_grp`/`<stem>_1`
        # because `_` is a word char (no boundary) — that's what left orphaned
        # `<oldstem>_*` garbage after a rename and blanked the voicegroup.
        import re as _re
        stems = {old_label}
        em = _re.search(r'^\s*\.equ\s+(\w+)_grp\s*,', content, _re.MULTILINE)
        if em:
            stems.add(em.group(1))
        stems.discard(new_label)
        stems.discard('')
        for stem in sorted(stems, key=len, reverse=True):
            content = _re.sub(r'\b' + _re.escape(stem) + r'(?=_|\b)',
                              new_label, content)

        from core.sound.song_validator import validate_s_text
        verrs = validate_s_text(content, new_label)
        if verrs:
            raise ValueError(
                "Rename blocked — the renamed .s would be invalid and nothing "
                "was changed:\n  - " + "\n  - ".join(verrs))
        rewritten_content = content

    # ── Commit: update the entry + rewrite the three config files ──
    entry.constant = new_constant
    entry.label = new_label

    # Update midi filename
    old_midi = entry.midi_filename or (old_label + '.mid')
    entry.midi_filename = new_label + '.mid'

    # Write all three config files
    write_songs_h(project_root, data)
    write_song_table(project_root, data)
    write_midi_cfg(project_root, data, removed_midi_files={old_midi})
    data.rebuild_indices()

    # Write the validated .s under the new name, remove the old one.
    if rewritten_content is not None:
        with open(new_s, 'w', encoding='utf-8', newline='\n') as f:
            f.write(rewritten_content)
        if old_s != new_s and os.path.isfile(old_s):
            os.remove(old_s)

    # Rename the companion .mid file if it exists.
    # CRITICAL: Make's audio rule infers the .s target from the .mid filename.
    # If the .mid keeps its old name, every build will try to assemble a .s
    # that no longer exists at that path, producing:
    #   "can't open sound/songs/midi/<old_label>.s for reading"
    # Also clean up any stale compiled .o under build/*/sound/songs/midi/
    # baked from the old .mid name so the linker doesn't pull a dead object.
    old_mid = os.path.join(midi_dir, old_midi)
    new_mid = os.path.join(midi_dir, entry.midi_filename)
    if os.path.isfile(old_mid) and old_mid != new_mid:
        try:
            # Refuse to silently destroy an existing populated .mid at
            # the destination. The earlier `os.remove(new_mid)`
            # unconditional delete caused the
            # mus_theme_overture_full.mid corruption — a rename moved
            # one song's .mid over another's, the build then read the
            # surviving .mid and produced a wrong .s. If new_mid exists
            # with non-stub content (>30 bytes — placeholders are 26),
            # bail out with a ValueError so the caller (and ultimately
            # the user via the rename dialog) gets a chance to back up
            # before retrying. Stub-overwriting-stub is fine; that's
            # just normal rename housekeeping.
            if os.path.isfile(new_mid):
                try:
                    target_size = os.path.getsize(new_mid)
                except OSError:
                    target_size = 0
                if target_size > 30:
                    raise ValueError(
                        f"Refusing to overwrite '{entry.midi_filename}' "
                        f"during rename — destination .mid already "
                        f"contains {target_size} bytes of data and "
                        f"would be destroyed. Back up or delete that "
                        f"file manually before retrying the rename."
                    )
                os.remove(new_mid)
            os.rename(old_mid, new_mid)
        except ValueError:
            raise  # surface the guard up to the caller
        except OSError:
            # Non-fatal: the rename will surface as a build error and the
            # user can retry. Better than crashing the rename action.
            pass

    # Sweep stale .o objects compiled from the old name out of build/.
    build_root = os.path.join(project_root, 'build')
    if os.path.isdir(build_root):
        old_o_name = f'{old_label}.o'
        for sub in os.listdir(build_root):
            stale_o = os.path.join(build_root, sub, 'sound', 'songs', 'midi', old_o_name)
            if os.path.isfile(stale_o):
                try:
                    os.remove(stale_o)
                except OSError:
                    pass

    return new_label


def delete_song(
    project_root: str,
    constant: str,
) -> None:
    """Delete a song from the project.

    Removes from songs.h, song_table.inc, midi.cfg, and deletes the .s file.
    Re-indexes all remaining songs so there are no gaps.
    """
    data = load_song_table(project_root)
    entry = data.by_constant(constant)
    if entry is None:
        raise ValueError(f"Song '{constant}' not found in song table")

    label = entry.label
    deleted_midi = entry.midi_filename or (label + '.mid')

    # Remove the entry
    data.entries.remove(entry)

    # Re-index all remaining entries (no gaps allowed)
    for i, e in enumerate(data.entries):
        e.index = i

    # Write all three config files. allow_shrink=True: a delete legitimately
    # removes one entry, so the shrink guard must not block it.
    write_songs_h(project_root, data, allow_shrink=True)
    write_song_table(project_root, data, allow_shrink=True)
    write_midi_cfg(project_root, data, removed_midi_files={deleted_midi})
    data.rebuild_indices()

    # Delete the .s file and .mid file
    midi_dir = os.path.join(project_root, 'sound', 'songs', 'midi')
    for ext in ('.s', '.mid'):
        path = os.path.join(midi_dir, f'{label}{ext}')
        if os.path.isfile(path):
            os.remove(path)

    # Clean up build artifacts (.o files) if they exist
    for build_dir_name in ('build/firered_modern', 'build/firered'):
        obj_path = os.path.join(
            project_root, build_dir_name, 'sound', 'songs', 'midi',
            f'{label}.o')
        if os.path.isfile(obj_path):
            os.remove(obj_path)


def cleanup_orphaned_songs(project_root: str) -> list[str]:
    """Find and remove orphaned song registrations AND stray MIDI files.

    Two kinds of cleanup:

    1. **Orphaned registrations** — a MUS_* entry in song_table.inc / songs.h /
       midi.cfg whose .s assembly file is missing on disk.  Removes from all
       three config files and re-indexes.

    2. **Stray MIDI files** — .mid files in the midi directory whose stem
       doesn't match any registered song label.  These are leftovers from
       imports that used the original filename instead of the label name.
       The Makefile's wildcard picks them up and tries to build from them,
       causing "can't open .s for reading" errors.  Deleted silently.

    Returns a list of names describing what was cleaned up.
    """
    data = load_song_table(project_root)
    midi_dir = os.path.join(project_root, 'sound', 'songs', 'midi')
    cleaned: list[str] = []

    # ── 1. Orphaned registrations (MUS_* with no .s file) ─────────────
    orphans: list[SongEntry] = []
    for entry in data.entries:
        if not entry.constant.startswith('MUS_'):
            continue
        if entry.constant == 'MUS_DUMMY':
            continue
        s_path = os.path.join(midi_dir, f'{entry.label}.s')
        if not os.path.isfile(s_path):
            orphans.append(entry)

    if orphans:
        removed_midis = set()
        for orphan in orphans:
            cleaned.append(orphan.constant)
            removed_midis.add(orphan.midi_filename or (orphan.label + '.mid'))
            data.entries.remove(orphan)

        # Re-index remaining entries (no gaps)
        for i, e in enumerate(data.entries):
            e.index = i

        # Rewrite all three config files. allow_shrink=True: cleanup
        # intentionally removes confirmed-orphan entries.
        write_songs_h(project_root, data, allow_shrink=True)
        write_song_table(project_root, data, allow_shrink=True)
        write_midi_cfg(project_root, data, removed_midi_files=removed_midis)
        data.rebuild_indices()

        # Clean up orphaned .mid files and build artifacts
        for orphan in orphans:
            mid_path = os.path.join(midi_dir, f'{orphan.label}.mid')
            if os.path.isfile(mid_path):
                os.remove(mid_path)
            for build_dir_name in ('build/firered_modern', 'build/firered'):
                obj_path = os.path.join(
                    project_root, build_dir_name, 'sound', 'songs', 'midi',
                    f'{orphan.label}.o')
                if os.path.isfile(obj_path):
                    os.remove(obj_path)

    # ── 2. Stray .mid files (not matching any registered song label) ──
    # NOTE: known_labels comes from song_table.inc, which does NOT include
    # all SE_ entries that exist only in midi.cfg.  Only delete a .mid file
    # if it also has NO entry in midi.cfg (check both sources).
    known_labels = {e.label for e in data.entries}
    cfg_labels: set[str] = set()
    existing_cfg = _parse_midi_cfg(os.path.join(midi_dir, 'midi.cfg'))
    for midi_file in existing_cfg:
        cfg_labels.add(midi_file[:-4] if midi_file.endswith('.mid') else midi_file)

    if os.path.isdir(midi_dir):
        for fn in os.listdir(midi_dir):
            if not fn.endswith('.mid'):
                continue
            stem = fn[:-4]  # strip '.mid'
            if stem not in known_labels and stem not in cfg_labels:
                stray_path = os.path.join(midi_dir, fn)
                try:
                    os.remove(stray_path)
                    cleaned.append(f'stray:{fn}')
                except OSError:
                    pass

    return cleaned


def find_song_references(project_root: str, constant: str) -> list[str]:
    """Search for references to a song constant in the project source.

    Returns a list of file paths that reference the constant.
    Helps the user understand what will break if they delete a song.

    Skips auto-generated .inc files (they contain a "DO NOT MODIFY" header
    and are rebuilt from .json source files during make).  Searches .json
    files so that Porymap-style map headers are checked too.
    """
    refs = []
    search_dirs = ['src', 'data', 'include']

    for search_dir in search_dirs:
        dir_path = os.path.join(project_root, search_dir)
        if not os.path.isdir(dir_path):
            continue
        for root, dirs, files in os.walk(dir_path):
            for fn in files:
                if not fn.endswith(('.c', '.h', '.inc', '.s', '.json')):
                    continue
                fpath = os.path.join(root, fn)
                # Skip songs.h itself
                if fpath.endswith(os.path.join('constants', 'songs.h')):
                    continue
                try:
                    with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                    # Skip auto-generated .inc files — the real source of
                    # truth is the .json file they're generated from.
                    if fn.endswith('.inc') and 'DO NOT MODIFY' in content[:200]:
                        continue
                    if constant in content:
                        rel = os.path.relpath(fpath, project_root)
                        refs.append(rel)
                except OSError:
                    pass

    return refs
