"""Voicegroup sorts and editor saves keep what the .s and midi.cfg hold (round 3b).

1. Sorting a voicegroup renumbers every song on it through its .mid. The sort
   used to write each song's .s as a fresh mid2agb build, so its comments and
   its own .equ lines were lost. Now only the lines the renumbering changes
   are written; a song that cannot follow the sort stops it, is named in the
   refusal, and nothing is written.
2. A song header value the .s names by a symbol nothing defines shows in the
   editor as a default. An editor save wrote that default into midi.cfg
   (``-V096`` became ``-V127``) although nobody edited it.

Vanilla FireRed MIDIs from the read-only reference, converted with mid2agb in
a throwaway project; custom content added by hand.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.sound.song_compiler import find_mid2agb  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
REF_MIDI = os.path.join(REF, "sound", "songs", "midi")
MID2AGB = find_mid2agb(os.path.join(ROOT_DIR, "pokefirered"))

pytestmark = pytest.mark.skipif(
    not (os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and MID2AGB),
    reason="needs the read-only vanilla reference and a built mid2agb")

LABEL = "mus_poke_center"           # -G162 in vanilla midi.cfg
OTHER = "mus_custom_tune"           # a second song on the same voicegroup
PLACEHOLDER = (b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x18"
               b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00")
CUSTOM = ("@ CUSTOM: the intro answers the bridge", "\t.equ\tCUSTOM_INTRO_MARK, 3")


def _project(tmp_path):
    root = tmp_path / "game"
    midi = root / "sound" / "songs" / "midi"
    midi.mkdir(parents=True)
    tools = root / "tools" / "mid2agb"
    tools.mkdir(parents=True)
    shutil.copy2(MID2AGB, tools)
    cfg = open(os.path.join(REF_MIDI, "midi.cfg"), "rb").read()
    cfg += f"{OTHER}.mid:           -E -R50 -G162 -V096\n".encode()
    (midi / "midi.cfg").write_bytes(cfg)
    return str(root), str(midi)


def _read(p):
    with open(p, "rb") as fh:
        return fh.read()


def _write(path, data):
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("latin-1"))


def _song(root, midi, label, *, custom=True, edit_a_note=False):
    """*label*.mid (vanilla poke center) and its .s as mid2agb builds it, plus
    hand-added lines mid2agb never writes."""
    from core.sound.safe_song_save import render_s_with_mid2agb
    mid = _read(os.path.join(REF_MIDI, LABEL + ".mid"))
    _write(os.path.join(midi, label + ".mid"), mid)
    lines = render_s_with_mid2agb(root, label, mid).split("\n")
    if custom:
        i = next(k for k, l in enumerate(lines) if l.startswith(label + "_1:"))
        lines[i + 1:i + 1] = list(CUSTOM)
    if edit_a_note:          # changed by hand after the build
        k = next(k for k, l in enumerate(lines) if "N12" in l or "N24" in l)
        lines[k] = lines[k].replace("v100", "v099").replace("v127", "v126") + " @ edited"
    s_path = os.path.join(midi, label + ".s")
    _write(s_path, "\n".join(lines))
    return s_path


class _Slot:
    """One instrument slot; only its name matters to the sort."""

    def __init__(self, name, slot_index):
        self.friendly_name = name
        self.slot_index = slot_index
        self.is_filler = False


class _Group:
    def __init__(self, names):
        self.name = "voicegroup162"
        self.instruments = [_Slot(n, i) for i, n in enumerate(names)]


def _voices(s_path):
    from core.sound.song_parser import parse_song_file
    return sorted({c.value for t in parse_song_file(s_path).tracks
                   for c in t.commands if c.cmd == "VOICE" and c.value is not None})


@pytest.fixture
def sorter(monkeypatch):
    from core.sound import voicegroup_sort as vs
    monkeypatch.setattr(vs, "keysplits_into", lambda root, name: [])
    return vs


# ── 1. The sort keeps every line it does not renumber ───────────────────────

def test_sort_keeps_comments_and_custom_equ(tmp_path, sorter):
    root, midi = _project(tmp_path)
    s_path = _song(root, midi, LABEL)
    used = _voices(s_path)
    size = max(used) + 2
    # Names descend, so the sort reverses the group: every used slot moves.
    group = _Group([f"Instrument {size - i:03d}" for i in range(size)])
    names_before = [s.friendly_name for s in group.instruments]
    before = _read(s_path)

    plan = sorter.prepare(root, group)
    assert plan.songs == [LABEL] and not plan.is_noop
    sorter.apply_sort(root, group, plan)

    after = _read(s_path)
    for line in CUSTOM:
        assert line.encode() in after, f"the sort dropped {line!r}"
    a, b = before.split(b"\n"), after.split(b"\n")
    assert len(a) == len(b), "the sort added or removed lines"
    changed = [(x, y) for x, y in zip(a, b) if x != y]
    assert changed and all(b"VOICE" in x and b"VOICE" in y for x, y in changed), changed
    # Same instruments, new numbers.
    names_after = [s.friendly_name for s in group.instruments]
    assert [names_after[v] for v in _voices(s_path)] == sorted(
        names_before[v] for v in used)


def test_a_song_that_cannot_follow_stops_the_sort_and_is_named(tmp_path, sorter):
    root, midi = _project(tmp_path)
    s_ok = _song(root, midi, LABEL)
    s_bad = _song(root, midi, OTHER, edit_a_note=True)       # out of step with its .mid
    size = max(_voices(s_ok)) + 2
    group = _Group([f"Instrument {size - i:03d}" for i in range(size)])
    files = {p: _read(p) for p in (s_ok, s_bad, s_ok[:-2] + ".mid", s_bad[:-2] + ".mid")}

    with pytest.raises(sorter.VoicegroupSortRefused) as err:
        sorter.prepare(root, group)
    said = str(err.value)
    assert OTHER in said and LABEL not in said and "Nothing was changed" in said
    assert all(_read(p) == data for p, data in files.items())


def test_a_song_whose_instrument_would_pass_slot_127_is_named(tmp_path, sorter):
    root, midi = _project(tmp_path)
    s_path = _song(root, midi, LABEL)
    used = _voices(s_path)
    # 140 slots; the lowest one the song plays sorts last, to slot 139.
    names = ["Instrument A"] * 140
    names[used[0]] = "Zither"
    group = _Group(names)
    files = {p: _read(p) for p in (s_path, s_path[:-2] + ".mid")}
    with pytest.raises(sorter.VoicegroupSortRefused) as err:
        sorter.prepare(root, group)
    said = str(err.value)
    assert LABEL in said and "127" in said and "Nothing was changed" in said
    assert all(_read(p) == data for p, data in files.items())


# ── 2. An unknown header value keeps midi.cfg's own flag ─────────────────────

_WINDOWS: list = []


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    import types
    from PyQt6.QtWidgets import QApplication
    sys.modules.setdefault("sounddevice", types.SimpleNamespace(OutputStream=None))
    app = QApplication.instance() or QApplication(sys.argv)
    yield app
    while _WINDOWS:
        win = _WINDOWS.pop()
        win._is_dirty = False
        win.close()
        win.deleteLater()
    app.processEvents()


def test_unknown_header_value_keeps_midi_cfg_flag(qapp, tmp_path):
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    root, midi = _project(tmp_path)
    s_path = _song(root, midi, LABEL, custom=False)
    text = _read(s_path).decode("latin-1")
    known = f"\t.equ\t{LABEL}_mvl, 96"
    assert known in text
    _write(s_path, text.replace(known, f"\t.equ\t{LABEL}_mvl, CUSTOM_VOL"))
    # The .s is the song's only source. (With a real .mid this .s no longer
    # matches its build, and the save is refused before midi.cfg is reached.)
    _write(os.path.join(midi, LABEL + ".mid"), PLACEHOLDER)
    cfg_path = os.path.join(midi, "midi.cfg")
    cfg_before = _read(cfg_path)
    assert b"mus_poke_center.mid:           -E -R50 -G162 -V096" in cfg_before

    song = parse_song_file(s_path)
    assert "mvl" in song.unresolved_header
    song.file_path = s_path
    win = PianoRollWindow(song, project_root=root)
    win._confirm_rebuild_losing_lines = lambda exc: True     # never a modal box
    win._check_outside_change = lambda: None
    _WINDOWS.append(win)
    # One note edit; nothing in the header touched.
    note = next(n for n in win._piano_roll.canvas._notes if n.get("track", 0) == 1)
    note["pitch"] = min(127, note["pitch"] + 1)
    s_before = _read(s_path)
    win.save_to_disk()

    assert _read(s_path) != s_before, "the note edit was not saved"
    line = [l for l in _read(cfg_path).split(b"\n") if l.startswith(LABEL.encode() + b".mid:")]
    assert line == [b"mus_poke_center.mid:           -E -R50 -G162 -V096\r"], line
    assert _read(cfg_path) == cfg_before, "midi.cfg was rewritten"


def test_unknown_header_flag_kept_as_written_when_another_flag_changes(qapp, tmp_path):
    """The user changes the reverb; the unknown volume keeps its own -V90."""
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    root, midi = _project(tmp_path)
    s_path = _song(root, midi, LABEL, custom=False)
    text = _read(s_path).decode("latin-1")
    _write(s_path, text.replace(f"\t.equ\t{LABEL}_mvl, 96", f"\t.equ\t{LABEL}_mvl, CUSTOM_VOL"))
    _write(os.path.join(midi, LABEL + ".mid"), PLACEHOLDER)
    cfg_path = os.path.join(midi, "midi.cfg")
    cfg = _read(cfg_path).replace(b"-G162 -V096\r\nmus_poke_flute", b"-G162 -V90\r\nmus_poke_flute")
    assert b"-G162 -V90\r\n" in cfg
    _write(cfg_path, cfg)

    song = parse_song_file(s_path)
    song.file_path = s_path
    song.reverb = 30
    win = PianoRollWindow(song, project_root=root)
    win._confirm_rebuild_losing_lines = lambda exc: True
    win._check_outside_change = lambda: None
    _WINDOWS.append(win)
    note = next(n for n in win._piano_roll.canvas._notes if n.get("track", 0) == 1)
    note["pitch"] = min(127, note["pitch"] + 1)
    win.save_to_disk()

    line = [l for l in _read(cfg_path).split(b"\n") if l.startswith(LABEL.encode() + b".mid:")]
    assert len(line) == 1 and sorted(line[0].split(b":", 1)[1].split()) == sorted(
        [b"-E", b"-R30", b"-G162", b"-V90"]), line
    others = [l for l in _read(cfg_path).split(b"\n") if not l.startswith(LABEL.encode())]
    assert others == [l for l in cfg.split(b"\n") if not l.startswith(LABEL.encode())]
