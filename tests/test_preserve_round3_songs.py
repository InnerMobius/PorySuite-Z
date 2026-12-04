"""Song saves keep every line of the .s they do not rebuild (round 3).

1. A song whose .mid an older integrity sweep rendered FROM its .s counted as
   built from that .mid: a Piano Roll save rebuilt the whole .s with mid2agb
   and dropped its comments (the check compares without comments), or refused
   over any other custom line. The same happened to a real .mid's song whose
   .s carried comments, and to the Sound Editor's tempo save.
2. The song reader read a symbol nothing defines as 0: a bare unknown macro
   became a phantom "volume 0" command, and a save wrote it out as one.
3. A Piano Roll BPM change rebuilt the first track, so on a song whose .s is
   its only source it was refused whenever that track held a custom line.

Vanilla FireRed MIDIs from the read-only reference, converted with mid2agb in
a throwaway project; custom content added by hand.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import types

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtWidgets")

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.sound.song_compiler import find_mid2agb  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
REF_MIDI = os.path.join(REF, "sound", "songs", "midi")
MID2AGB = find_mid2agb(os.path.join(ROOT_DIR, "pokefirered"))

pytestmark = pytest.mark.skipif(
    not (os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and MID2AGB),
    reason="needs the read-only vanilla reference and a built mid2agb")

PLACEHOLDER = (b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x18"
               b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00")
LABEL = "mus_poke_center"
_WINDOWS: list = []


@pytest.fixture(scope="module")
def qapp():
    sys.modules.setdefault("sounddevice", types.SimpleNamespace(OutputStream=None))
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    while _WINDOWS:
        win = _WINDOWS.pop()
        win._is_dirty = False
        win.close()
        win.deleteLater()
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def _project(tmp_path):
    root = tmp_path / "game"
    midi = root / "sound" / "songs" / "midi"
    midi.mkdir(parents=True)
    tools = root / "tools" / "mid2agb"
    tools.mkdir(parents=True)
    shutil.copy2(MID2AGB, tools)
    shutil.copy2(os.path.join(REF_MIDI, "midi.cfg"), midi)
    return str(root), str(midi)


def _vanilla_s(root, label=LABEL):
    from core.sound.safe_song_save import render_s_with_mid2agb
    with open(os.path.join(REF_MIDI, label + ".mid"), "rb") as fh:
        return render_s_with_mid2agb(root, label, fh.read())


def _with_custom(text, label=LABEL, *, track_lines=("@ CUSTOM: the intro answers the bridge",),
                 header_lines=("@ CUSTOM header comment",)):
    lines = text.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith(label + "_1:"))
    lines[i + 1:i + 1] = list(track_lines)
    j = next(k for k, l in enumerate(lines) if l.startswith("\t.include"))
    lines[j + 1:j + 1] = list(header_lines)
    return "\n".join(lines)


def _write(path, data):
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("latin-1"))


def _read(p):
    with open(p, "rb") as fh:
        return fh.read()


def _window(root, s_path):
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    song = parse_song_file(s_path)
    song.file_path = s_path
    win = PianoRollWindow(song, project_root=root)
    win._confirm_rebuild_losing_lines = lambda exc: False    # never a modal box
    # Several windows on one folder see each other's saves as outside changes;
    # that check opens a question box, which must not run in a test.
    win._check_outside_change = lambda: None
    _WINDOWS.append(win)
    return win


def _bump_first_note(win, track):
    note = next(n for n in win._piano_roll.canvas._notes if n.get("track", 0) == track)
    note["pitch"] = min(127, note["pitch"] + 1)


def _changed_lines(before: bytes, after: bytes):
    a, b = before.split(b"\n"), after.split(b"\n")
    assert len(a) == len(b), "the file gained or lost lines"
    return [(x, y) for x, y in zip(a, b) if x != y]


# ── 1. Legacy rendered .mid / real .mid with comments ────────────────────────

@pytest.mark.parametrize("extra", [(), ("\t.equ\tCUSTOM_INTRO_MARK, 3", "custom_marker:")])
def test_legacy_rendered_mid_song_keeps_its_custom_lines(qapp, tmp_path, extra):
    """The .mid is what an older sweep wrote (a render of the .s)."""
    from core.sound.midi_exporter import write_midi_file
    from core.sound.song_parser import parse_song_file
    root, midi = _project(tmp_path)
    text = _with_custom(_vanilla_s(root), track_lines=("@ CUSTOM: the intro answers the bridge",)
                        + extra)
    s_path = os.path.join(midi, LABEL + ".s")
    _write(s_path, text)
    write_midi_file(parse_song_file(s_path), os.path.join(midi, LABEL + ".mid"))
    before = _read(s_path)
    win = _window(root, s_path)
    _bump_first_note(win, track=1)
    win.save_to_disk()
    after = _read(s_path)
    changed = _changed_lines(before, after)
    assert len(changed) == 1 and changed[0][0].strip().startswith(b".byte"), changed
    for custom in (b"@ CUSTOM header comment", b"@ CUSTOM: the intro answers the bridge") + \
            tuple(e.encode() for e in extra):
        assert custom in after


def test_real_mid_song_with_comments_saves_like_a_build(qapp, tmp_path):
    """A genuine .mid; its .s is what mid2agb builds plus hand comments.

    C61, owner's correction of 2026-12-04: a song whose real .mid holds its
    music saves as it did before the audit. The .mid is edited in place and the
    .s is what mid2agb builds from it, exactly as every build would make it, so
    comments in that .s are not kept and are never a reason to refuse. (Until
    then this test required the comments to be kept, which made the save refuse
    whenever the edited track held one.)"""
    from core.sound.safe_song_save import render_s_with_mid2agb
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, LABEL + ".s")
    _write(s_path, _with_custom(_vanilla_s(root)))
    shutil.copy2(os.path.join(REF_MIDI, LABEL + ".mid"), midi)
    mid_before = _read(os.path.join(midi, LABEL + ".mid"))
    win = _window(root, s_path)
    asked = []
    win._confirm_rebuild_losing_lines = lambda exc: asked.append(exc) or False
    _bump_first_note(win, track=0)              # the track holding a comment
    win.save_to_disk()
    assert asked == []
    new_mid = _read(os.path.join(midi, LABEL + ".mid"))
    assert new_mid != mid_before                                     # the edit is in the .mid
    assert _read(s_path).decode("latin-1") == render_s_with_mid2agb(root, LABEL, new_mid)


def test_sound_editor_tempo_save_keeps_comments(tmp_path):
    from core.sound.safe_song_save import save_song_tempo
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, LABEL + ".s")
    _write(s_path, _with_custom(_vanilla_s(root)))
    shutil.copy2(os.path.join(REF_MIDI, LABEL + ".mid"), midi)
    before = _read(s_path)
    assert save_song_tempo(root, LABEL, 150).changed
    after = _read(s_path)
    changed = _changed_lines(before, after)
    assert changed and all(b"TEMPO" in a and b"TEMPO" in b for a, b in changed)
    assert b"@ CUSTOM header comment" in after
    assert b"@ CUSTOM: the intro answers the bridge" in after


# ── 2. Unknown symbols are never read as 0 ───────────────────────────────────

def _unknown_symbol_song(tmp_path):
    root, midi = _project(tmp_path)
    (tmp_path / "game" / "sound" / "MPlayDef.s").write_text(
        "\t.equ\tCUSTOM_LOUD, 100\t@ a project constant\n", encoding="utf-8")
    text = _with_custom(_vanilla_s(root), track_lines=(
        "\t.set\tCUSTOM_PAN, 70",
        "\t.byte\tPAN   , CUSTOM_PAN",
        "\t.byte\tVOL   , CUSTOM_LOUD*mus_poke_center_mvl/mxv",
        "\t.byte\tCUSTOM_FANFARE_MACRO",
        "\t.byte\tVOL   , CUSTOM_LEVEL",
    ), header_lines=())
    s_path = os.path.join(midi, LABEL + ".s")
    _write(s_path, text)
    _write(os.path.join(midi, LABEL + ".mid"), PLACEHOLDER)
    return root, midi, s_path


def test_unknown_symbols_are_kept_unresolved_not_zero(tmp_path):
    from core.sound.song_parser import parse_song_file, UNRESOLVED
    _root, _midi, s_path = _unknown_symbol_song(tmp_path)
    song = parse_song_file(s_path)
    cmds = song.tracks[0].commands
    unresolved = [c.sub for c in cmds if c.cmd == UNRESOLVED]
    assert unresolved == ["CUSTOM_FANFARE_MACRO", "VOL , CUSTOM_LEVEL"]
    pans = [c.value for c in cmds if c.cmd == "PAN" and c.raw_line.endswith("CUSTOM_PAN")]
    assert pans == [70]                              # .set in the file
    vols = [c.value for c in cmds if c.cmd == "VOL" and "CUSTOM_LOUD" in c.raw_line]
    assert vols == [int(100 * song.master_volume / 127)]   # the project's MPlayDef.s
    assert not [c for c in cmds if c.cmd == "VOL" and c.value == 0]


def test_unknown_symbols_survive_a_save_or_refuse(qapp, tmp_path):
    root, midi, s_path = _unknown_symbol_song(tmp_path)
    before = _read(s_path)
    win = _window(root, s_path)
    _bump_first_note(win, track=1)           # another track: kept byte for byte
    win.save_to_disk()
    after = _read(s_path)
    assert len(_changed_lines(before, after)) == 1
    assert b"\t.byte\tCUSTOM_FANFARE_MACRO" in after and b"VOL   , CUSTOM_LEVEL" in after
    assert not re.search(rb"VOL\s*,\s*0\b", after)

    win2 = _window(root, s_path)
    win2._confirm_rebuild_losing_lines = lambda exc: False
    _bump_first_note(win2, track=0)          # the track holding them: refused
    with pytest.raises(ValueError) as info:
        win2.save_to_disk()
    assert "CUSTOM_FANFARE_MACRO" in str(info.value)
    assert _read(s_path) == after

    # Even a rebuild the owner allows never writes them as a volume of 0
    # (the old reader turned both into "VOL , 0" commands).
    win3 = _window(root, s_path)
    win3._confirm_rebuild_losing_lines = lambda exc: True
    _bump_first_note(win3, track=0)
    win3.save_to_disk()
    rebuilt = _read(s_path)
    assert rebuilt != after
    assert not re.search(rb"VOL\s*,\s*0\b", rebuilt)


# ── 3. BPM change on an .s-only song ─────────────────────────────────────────

def test_bpm_change_patches_the_tempo_in_place(qapp, tmp_path):
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, LABEL + ".s")
    _write(s_path, _with_custom(_vanilla_s(root), track_lines=(
        "@ CUSTOM: the intro answers the bridge", "custom_marker:")).replace("\n", "\r\n"))
    _write(os.path.join(midi, LABEL + ".mid"), PLACEHOLDER)
    before = _read(s_path)
    win = _window(root, s_path)
    win._on_bpm_changed(150)
    win.save_to_disk()
    after = _read(s_path)
    changed = _changed_lines(before, after)
    assert changed == [(b"\t.byte\tTEMPO , 116*mus_poke_center_tbs/2\r",
                        b"\t.byte\tTEMPO , 150*mus_poke_center_tbs/2\r")]
    # C60, owner's correction of 2026-12-04: after the .s-only save the existing
    # one-song integrity sweep gives the song its rendered .mid (recorded as
    # PorySuite's own); it is no longer left as the placeholder.
    from core.sound.midi_ownership import is_external_edit, is_placeholder_mid
    assert not is_placeholder_mid(os.path.join(midi, LABEL + ".mid"))
    assert not is_external_edit(root, LABEL, when_unknown=True)


def test_make_check_still_sees_an_s_with_unresolved_values_as_its_own(tmp_path):
    """The Make button's song check (song_sync.music_key) compares what an .s
    plays. Before the reader kept unresolved values it read them as 0, so an
    .s holding one never matched a build of its .mid and Make kept it. Values
    kept as UNRESOLVED must still make the .s differ -- otherwise Make would
    see it as rebuildable and replace it from the .mid."""
    from core.sound.song_sync import music_key
    _root, _midi, s_path = _unknown_symbol_song(tmp_path)
    with open(s_path, encoding="latin-1") as fh:
        text = fh.read()
    without = "\n".join(l for l in text.split("\n")
                        if "CUSTOM_FANFARE_MACRO" not in l and "CUSTOM_LEVEL" not in l)
    a, b = music_key(text, LABEL), music_key(without, LABEL)
    assert a is not None and b is not None and a != b
