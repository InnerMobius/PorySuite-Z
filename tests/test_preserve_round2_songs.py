"""A Piano Roll save of a song whose .s is its only source keeps that .s.

A song with no .mid (or a placeholder one) holds its music only in its .s.
The editor save used to rebuild that .s entirely with mid2agb from a MIDI
render of the song, and the check before writing compared only what plays —
so every line mid2agb never writes (comments, custom labels and equates,
directives, untouched tracks' own layout) disappeared, and a .mid rendered
from the song replaced the placeholder.

Now only the tracks the edit touched are replaced, every other line stays
byte for byte, the .mid is left alone, and an edit to a track that holds such
lines is refused (nothing written) unless the owner chooses "Rebuild from my
edits", which backs the .s up first. (The integrity sweep still renders a
.mid for such a song, by design and the owner's decision of 2026-12-04; the
save recognises that .mid as a render -- see test_preserve_round3_songs.py.)

Songs are vanilla FireRed MIDIs from the read-only reference, converted with
mid2agb into a throwaway project; custom content is added by hand.
"""
from __future__ import annotations

import os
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

REF_MIDI = r"C:\GBA\READONLYREFERENCE\pokefirered\sound\songs\midi"
GAME = os.path.join(ROOT_DIR, "pokefirered")
MID2AGB = find_mid2agb(GAME)

pytestmark = pytest.mark.skipif(
    not (os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and MID2AGB),
    reason="needs the read-only vanilla reference and a built mid2agb")

# PorySuite's 26-byte placeholder: a header and one empty track.
PLACEHOLDER = (b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x18"
               b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00")


_WINDOWS: list = []


@pytest.fixture(scope="module")
def qapp():
    sys.modules.setdefault("sounddevice", types.SimpleNamespace(OutputStream=None))
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def _close_windows():
    """Close every Piano Roll a test opened, so none of its timers or
    signals fire later, inside another test file."""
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


def _vanilla_s(root, label):
    from core.sound.safe_song_save import render_s_with_mid2agb
    with open(os.path.join(REF_MIDI, label + ".mid"), "rb") as fh:
        return render_s_with_mid2agb(root, label, fh.read())


def _insert_after(lines, startswith, new):
    i = next(k for k, l in enumerate(lines) if l.startswith(startswith))
    lines[i + 1:i + 1] = new


def _s_only_song(tmp_path, label="mus_poke_center", *, crlf=False, stem=None):
    """A .s-only song: vanilla music plus custom lines in the header and in
    track 1, a placeholder .mid. *stem* renames the song's internal names
    (an imported .s often keeps its source's)."""
    root, midi = _project(tmp_path)
    text = _vanilla_s(root, label)
    if stem:
        import re
        text = re.sub(r"\b" + re.escape(label) + r"_", stem + "_", text)
    lines = text.split("\n")
    first_track = (stem or label) + "_1:"
    _insert_after(lines, first_track, [
        "@ CUSTOM: the intro answers the bridge",
        "\t.equ\tCUSTOM_INTRO_MARK, 3",
        "custom_intro_marker:",
        "\t.if 0",
        "\t.endif",
    ])
    _insert_after(lines, "\t.include", ["@ CUSTOM header comment"])
    text = "\n".join(lines)
    data = text.replace("\n", "\r\n" if crlf else "\n").encode("latin-1")
    s_path = os.path.join(midi, label + ".s")
    with open(s_path, "wb") as fh:
        fh.write(data)
    with open(os.path.join(midi, label + ".mid"), "wb") as fh:
        fh.write(PLACEHOLDER)
    return root, midi, s_path, data


def _window(root, s_path):
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    song = parse_song_file(s_path)
    song.file_path = s_path
    win = PianoRollWindow(song, project_root=root)
    # Several windows on one folder see each other's saves as outside changes;
    # that check opens a question box, which must not run in a test.
    win._check_outside_change = lambda: None
    _WINDOWS.append(win)
    return win


def _bump_first_note(win, track):
    note = next(n for n in win._piano_roll.canvas._notes if n.get("track", 0) == track)
    note["pitch"] = min(127, note["pitch"] + 1)


def _read(p):
    with open(p, "rb") as fh:
        return fh.read()


def _changed_lines(before: bytes, after: bytes):
    a, b = before.split(b"\n"), after.split(b"\n")
    assert len(a) == len(b), "the file gained or lost lines"
    return [(i, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]


@pytest.mark.parametrize("crlf,stem", [(False, None), (True, "custom_tune")])
def test_edit_on_other_track_keeps_every_other_line(qapp, tmp_path, crlf, stem):
    label = "mus_poke_center"
    root, midi, s_path, before = _s_only_song(tmp_path, label, crlf=crlf, stem=stem)
    win = _window(root, s_path)
    _bump_first_note(win, track=1)
    win.save_to_disk()
    after = _read(s_path)
    changed = _changed_lines(before, after)
    assert len(changed) == 1, changed           # exactly the edited note
    assert changed[0][1].strip().startswith(b".byte") and changed[0][2].strip().startswith(b".byte")
    for custom in (b"@ CUSTOM header comment", b"@ CUSTOM: the intro answers the bridge",
                   b"CUSTOM_INTRO_MARK", b"custom_intro_marker:", b".if 0"):
        assert custom in after
    assert (after.count(b"\r\n") == after.count(b"\n")) if crlf else b"\r" not in after
    # C60, owner's correction of 2026-12-04: the save writes only the .s, then
    # the existing one-song integrity sweep renders the .mid other MIDI tools
    # need, recorded as PorySuite's own, before the window notes the files.
    # (Until then this test said the placeholder stayed, which left the
    # folder watcher to write the .mid later and report it as an outside change.)
    from core.sound.midi_ownership import is_external_edit, is_placeholder_mid
    assert not is_placeholder_mid(os.path.join(midi, label + ".mid"))
    assert not is_external_edit(root, label, when_unknown=True)


def test_edit_on_track_with_custom_lines_is_refused_and_writes_nothing(qapp, tmp_path):
    label = "mus_poke_center"
    root, midi, s_path, before = _s_only_song(tmp_path, label)
    files = [s_path, os.path.join(midi, label + ".mid"), os.path.join(midi, "midi.cfg")]
    state = [(_read(f), os.stat(f).st_mtime_ns) for f in files]
    win = _window(root, s_path)
    asked = []
    win._confirm_rebuild_losing_lines = lambda exc: asked.append(exc) or False
    _bump_first_note(win, track=0)
    with pytest.raises(ValueError) as info:
        win.save_to_disk()
    msg = str(info.value)
    assert "NOT saved" in msg and "CUSTOM: the intro answers the bridge" in msg
    assert "Rebuild from my edits" in msg
    assert len(asked) == 1 and len(asked[0].lines) == 5
    assert state == [(_read(f), os.stat(f).st_mtime_ns) for f in files]
    assert not [f for f in os.listdir(midi) if f.endswith(".porysuite-tmp")]


def test_rebuild_from_my_edits_backs_up_the_s_first(qapp, tmp_path):
    from core.sound.safe_song_save import song_backup_dir
    label = "mus_poke_center"
    root, midi, s_path, before = _s_only_song(tmp_path, label)
    # The backup folder is PorySuite's own (shared by the whole test run, and
    # keyed by the project folder's name), so count only what THIS save adds.
    folder = song_backup_dir(root)
    existing = set(os.listdir(folder)) if os.path.isdir(folder) else set()
    win = _window(root, s_path)
    win._confirm_rebuild_losing_lines = lambda exc: True
    _bump_first_note(win, track=0)
    win.save_to_disk()
    after = _read(s_path)
    assert after != before and b"CUSTOM: the intro" not in after
    # Track 1 only was rebuilt: the header comment, outside it, is kept.
    assert b"@ CUSTOM header comment" in after
    backups = [f for f in set(os.listdir(folder)) - existing
               if f.startswith(label + "_")]
    assert len(backups) == 1
    assert _read(os.path.join(folder, backups[0])) == before


def test_save_without_edits_writes_nothing(qapp, tmp_path):
    label = "mus_poke_center"
    root, midi, s_path, before = _s_only_song(tmp_path, label)
    files = [s_path, os.path.join(midi, label + ".mid"), os.path.join(midi, "midi.cfg")]
    state = [(_read(f), os.stat(f).st_mtime_ns) for f in files]
    _window(root, s_path).save_to_disk()
    assert state == [(_read(f), os.stat(f).st_mtime_ns) for f in files]


def test_a_plain_mid2agb_s_has_no_lines_only_it_holds(tmp_path):
    """Guards against false refusals: what mid2agb writes is all known."""
    from core.sound.safe_song_save import s_only_lines
    root, _midi = _project(tmp_path)
    for label in ("mus_poke_center", "mus_cycling", "mus_rs_vs_trainer", "se_select",
                  "mus_route1"):
        assert s_only_lines(_vanilla_s(root, label)) == [], label


def test_integrity_sweep_renders_a_mid_for_every_s_only_song(tmp_path):
    """The documented design, kept by the owner's decision (2026-12-04): the
    sweep gives every .s-only song a real .mid (so other MIDI tools such as
    PoryDAW can open it), whatever lines its .s holds, and never touches the
    .s. A round-2 change that skipped songs with their own lines was put
    back."""
    from core.sound.song_integrity import run_sweep
    root, midi, s_path, before = _s_only_song(tmp_path, "mus_poke_center")
    plain = _vanilla_s(root, "mus_cycling")
    with open(os.path.join(midi, "mus_cycling.s"), "w", encoding="latin-1", newline="\n") as fh:
        fh.write(plain)
    with open(os.path.join(midi, "mus_cycling.mid"), "wb") as fh:
        fh.write(PLACEHOLDER)
    report = run_sweep(root, ["mus_poke_center", "mus_cycling"])
    assert sorted(report.regenerated) == ["mus_cycling", "mus_poke_center"]
    for label in ("mus_poke_center", "mus_cycling"):
        assert len(_read(os.path.join(midi, label + ".mid"))) > len(PLACEHOLDER)
    assert _read(s_path) == before


def test_integrity_sweep_never_overwrites_a_real_mid_or_the_s(tmp_path):
    """The restored sweep only fills in a missing / placeholder .mid. A real
    .mid that holds other music (a composer's or another tool's) is left
    alone, and the .s is never written."""
    from core.sound.song_integrity import run_sweep
    root, midi, s_path, before = _s_only_song(tmp_path, "mus_poke_center")
    with open(os.path.join(REF_MIDI, "mus_cycling.mid"), "rb") as fh:
        other = fh.read()
    mid_path = os.path.join(midi, "mus_poke_center.mid")
    with open(mid_path, "wb") as fh:
        fh.write(other)
    run_sweep(root, ["mus_poke_center"])
    assert _read(mid_path) == other
    assert _read(s_path) == before
