"""PROTECTED MUSIC ARCHITECTURE — contract tests.

PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY WITHOUT
EXPLICIT PROJECT-OWNER AUTHORIZATION.

This file guards PorySuite-Z's music architecture, described in docs/MUSIC_ARCHITECTURE.md. The
project owner put that system under protection on 2026-12-04, after a data-preservation audit
disabled the integrity sweep's .mid generation for assembly-only songs (other MIDI tools, PoryDAW in
particular, need that .mid).

**If a test here fails, the code change is presumed wrong until the owner says otherwise.** Do not
change an expectation to fit new behaviour, do not skip, xfail or weaken a test, and do not replace a
real-behaviour test with mocks. Read docs/MUSIC_ARCHITECTURE.md, find the change that broke the
contract, and report it to the owner.

Two parts:

1. Behaviour. Each test builds a throwaway project from the read-only vanilla FireRed reference
   (never a real project) and checks one contract from docs/MUSIC_ARCHITECTURE.md (Cn = contract n).
   Contracts with deep existing coverage are guarded through the protected test files listed in
   PROTECTED_TEST_FILES (git pulls and real make runs: test_song_sync.py; per-song build rules:
   test_audio_rule_compat.py and test_midi_cfg_freshness.py; Song Build Protection:
   test_song_guard.py; in-place .mid editing: test_midi_patch.py; Piano Roll saves:
   test_piano_roll_safe_save.py and the test_preserve_round*_songs.py files).
2. Safeguards. The architecture document, the PROTECTED MUSIC BEHAVIOR warnings above every function
   in tests/music_protected_manifest.json, the protected test files, and the instruction section.
   These are structural checks, not a whole-file hash lock: code may change with the owner's
   authorization, as long as the warnings, the document and the tests move with it.
"""
from __future__ import annotations

import ast
import inspect
import json
import os
import re
import shutil
import sys
import time

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core"), os.path.dirname(os.path.abspath(__file__))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
REF_MIDI = os.path.join(REF, "sound", "songs", "midi")
DOC = os.path.join(ROOT_DIR, "docs", "MUSIC_ARCHITECTURE.md")
MANIFEST = os.path.join(ROOT_DIR, "tests", "music_protected_manifest.json")
MARK = "PROTECTED MUSIC BEHAVIOR"

HOW_TO_READ_A_FAILURE = (
    "\n\nPROTECTED MUSIC ARCHITECTURE: this failure means protected music behaviour or one of its "
    "safeguards changed. The change is presumed wrong until the project owner says otherwise. "
    "Read docs/MUSIC_ARCHITECTURE.md, find what broke the contract, and report it to the owner. "
    "Do NOT edit this test, its expectations, the manifest or the warnings to make it pass.")

# PorySuite's 26-byte placeholder: a header and one empty track.
PLACEHOLDER = (b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x18"
               b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00")


def _mid2agb():
    from core.sound.song_compiler import find_mid2agb
    return find_mid2agb(os.path.join(ROOT_DIR, "pokefirered"))


def _have_reference():
    return os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and bool(_mid2agb())


needs_reference = pytest.mark.skipif(
    not _have_reference(), reason="needs the read-only vanilla reference and a built mid2agb")


# ---------------------------------------------------------------------------------------------
# Throwaway projects
# ---------------------------------------------------------------------------------------------

def _project(tmp_path, rules=None):
    """A throwaway project: vanilla midi.cfg and mid2agb. rules: None (no build files, so the
    build rule is UNKNOWN), "vanilla" (the reference's own Makefile and audio_rules.mk)."""
    root = tmp_path / "game"
    midi = root / "sound" / "songs" / "midi"
    midi.mkdir(parents=True)
    tools = root / "tools" / "mid2agb"
    tools.mkdir(parents=True)
    shutil.copy2(_mid2agb(), tools)
    shutil.copy2(os.path.join(REF_MIDI, "midi.cfg"), midi)
    if rules == "vanilla":
        for name in ("Makefile", "audio_rules.mk"):
            shutil.copy2(os.path.join(REF, name), root / name)
    return str(root), str(midi)


def _vanilla_mid(label):
    with open(os.path.join(REF_MIDI, label + ".mid"), "rb") as fh:
        return fh.read()


def _build_s(root, label, mid_bytes):
    from core.sound.safe_song_save import render_s_with_mid2agb
    return render_s_with_mid2agb(root, label, mid_bytes)


def _write(path, data: bytes):
    with open(path, "wb") as fh:
        fh.write(data)


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


def _state(paths):
    return [(_read(p), os.stat(p).st_mtime_ns) if os.path.exists(p) else None for p in paths]


def _s_only_song(root, midi, label, *, own_lines=False, mid=PLACEHOLDER):
    """A song whose music exists only in its .s (vanilla music built by mid2agb), beside a
    placeholder .mid (or none when mid is None). own_lines adds lines mid2agb never writes."""
    text = _build_s(root, label, _vanilla_mid(label))
    if own_lines:
        lines = text.split("\n")
        i = next(k for k, l in enumerate(lines) if l.startswith(label + "_1:"))
        lines[i + 1:i + 1] = ["@ custom comment", "\t.equ\tCUSTOM_MARK, 3", "custom_marker:"]
        text = "\n".join(lines)
    s_path = os.path.join(midi, label + ".s")
    _write(s_path, text.encode("latin-1"))
    mid_path = os.path.join(midi, label + ".mid")
    if mid is not None:
        _write(mid_path, mid)
    return s_path, mid_path, text


# ---------------------------------------------------------------------------------------------
# 1. Source priority (docs §1, C1-C3)
# ---------------------------------------------------------------------------------------------

@needs_reference
def test_which_file_is_a_songs_source_is_unchanged(tmp_path):
    """C1-C3: a placeholder is <= 30 bytes or silent; an unreadable .mid counts as REAL music;
    a song is PorySuite-written only when a placeholder sits beside a .s that plays notes."""
    from core.sound.midi_ownership import is_placeholder_mid, is_porysuite_written
    root, midi = _project(tmp_path)
    s_path, mid_path, _ = _s_only_song(root, midi, "mus_poke_center")
    assert is_placeholder_mid(mid_path), HOW_TO_READ_A_FAILURE
    assert is_porysuite_written(s_path, mid_path), HOW_TO_READ_A_FAILURE
    assert is_placeholder_mid(os.path.join(midi, "missing.mid")), HOW_TO_READ_A_FAILURE
    _write(mid_path, _vanilla_mid("mus_poke_center"))
    assert not is_placeholder_mid(mid_path), HOW_TO_READ_A_FAILURE
    assert not is_porysuite_written(s_path, mid_path), HOW_TO_READ_A_FAILURE
    _write(mid_path, b"MThd" + b"\x7f" * 60)          # unreadable: treated as real
    assert not is_placeholder_mid(mid_path), HOW_TO_READ_A_FAILURE
    silent = os.path.join(midi, "mus_dummy.s")
    _write(silent, b"\t.include \"MPlayDef.s\"\n")
    _write(os.path.join(midi, "mus_dummy.mid"), PLACEHOLDER)
    assert not is_porysuite_written(silent, os.path.join(midi, "mus_dummy.mid")), \
        HOW_TO_READ_A_FAILURE


def test_ledger_answer_for_unknown_songs_stays_a_required_keyword():
    """C75: every caller must decide what 'no record' means; there is no default."""
    from core.sound.midi_ownership import is_external_edit
    p = inspect.signature(is_external_edit).parameters["when_unknown"]
    assert p.kind is inspect.Parameter.KEYWORD_ONLY, HOW_TO_READ_A_FAILURE
    assert p.default is inspect.Parameter.empty, HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 2. The integrity sweep (docs §2, §17; C5-C9, C78)
# ---------------------------------------------------------------------------------------------

@needs_reference
@pytest.mark.parametrize("own_lines", [False, True])
@pytest.mark.parametrize("mid", ["placeholder", "missing"])
def test_sweep_gives_every_s_only_song_a_usable_mid_and_never_writes_the_s(tmp_path, own_lines, mid):
    """C5, C6, C78 — INTENTIONAL AND PERMANENT (owner, 2026-12-04). Every .s-only song that plays
    notes gets a real .mid, whatever other lines its .s holds, so other MIDI tools (PoryDAW) can
    open it. The .mid is usable: mid2agb builds it back into the same music. The .s is untouched."""
    from core.sound.song_integrity import run_sweep
    from core.sound.song_sync import music_key
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path, mid_path, text = _s_only_song(
        root, midi, label, own_lines=own_lines, mid=PLACEHOLDER if mid == "placeholder" else None)
    before = _state([s_path])
    report = run_sweep(root, [label])
    assert report.regenerated == [label], (
        "the integrity sweep no longer renders a .mid for an assembly-only song" + HOW_TO_READ_A_FAILURE)
    rendered = _read(mid_path)
    assert len(rendered) > len(PLACEHOLDER), HOW_TO_READ_A_FAILURE
    assert _state([s_path]) == before, "the sweep wrote the .s" + HOW_TO_READ_A_FAILURE
    plain = _build_s(root, label, _vanilla_mid(label))
    assert music_key(_build_s(root, label, rendered), label) == music_key(plain, label), (
        "the rendered .mid does not build back into the song's music" + HOW_TO_READ_A_FAILURE)


@needs_reference
def test_sweep_never_replaces_a_mid_that_holds_other_music(tmp_path):
    """C7: a real .mid holding different music (a composer's or another tool's) is left alone."""
    from core.sound.song_integrity import run_sweep
    root, midi = _project(tmp_path)
    s_path, mid_path, _ = _s_only_song(root, midi, "mus_poke_center")
    _write(mid_path, _vanilla_mid("mus_cycling"))
    before = _state([s_path, mid_path])
    report = run_sweep(root, ["mus_poke_center"])
    assert _state([s_path, mid_path]) == before, HOW_TO_READ_A_FAILURE
    assert "mus_poke_center" in report.skipped_real_mid, HOW_TO_READ_A_FAILURE


def _render_with_other_tempo(s_path, mid_path, factor):
    import mido
    from core.sound.midi_exporter import song_to_midi
    from core.sound.song_parser import parse_song_file
    mf = song_to_midi(parse_song_file(s_path))
    changed = 0
    for track in mf.tracks:
        for msg in track:
            if msg.type == "set_tempo":
                msg.tempo = int(msg.tempo * factor)
                changed += 1
    assert changed
    mf.save(mid_path)
    assert isinstance(mf, mido.MidiFile)


@needs_reference
def test_sweep_tempo_refresh_only_rewrites_a_mid_porysuite_wrote(tmp_path):
    """C7: same notes, different tempo. A .mid PorySuite has no record of writing keeps its
    tempo (it may be a composer's change); only a .mid the ledger says PorySuite wrote is
    refreshed from the .s."""
    from core.sound.midi_ownership import record_own_write
    from core.sound.song_integrity import run_sweep
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path, mid_path, _ = _s_only_song(root, midi, label)
    _render_with_other_tempo(s_path, mid_path, 0.8)
    before = _state([s_path, mid_path])
    report = run_sweep(root, [label])
    assert _state([s_path, mid_path]) == before, (
        "the sweep rewrote a .mid it has no record of writing" + HOW_TO_READ_A_FAILURE)
    assert label in report.skipped_real_mid, HOW_TO_READ_A_FAILURE
    record_own_write(root, label)
    s_before = _state([s_path])
    report = run_sweep(root, [label])
    assert report.refreshed_stale == [label], HOW_TO_READ_A_FAILURE
    assert _state([s_path]) == s_before, HOW_TO_READ_A_FAILURE


@needs_reference
def test_sweep_skips_a_silent_s_and_leaves_its_mid(tmp_path):
    """C8: a .s with no notes is skipped; its .mid is not touched."""
    from core.sound.song_integrity import run_sweep
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, "mus_dummy.s")
    mid_path = os.path.join(midi, "mus_dummy.mid")
    _write(s_path, b"\t.include \"MPlayDef.s\"\n\t.section .rodata\n")
    _write(mid_path, PLACEHOLDER)
    before = _state([s_path, mid_path])
    report = run_sweep(root, ["mus_dummy"])
    assert "mus_dummy" not in report.regenerated, HOW_TO_READ_A_FAILURE
    assert _state([s_path, mid_path]) == before, HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 3. Refresh from MIDI and external MIDI editing (docs §11, §16; C49-C51)
# ---------------------------------------------------------------------------------------------

@needs_reference
def test_refresh_from_midi_rebuilds_only_the_s_and_backs_it_up(tmp_path):
    """C49-C51: a .mid changed by another program (no ledger record) is 'midi_changed'.
    Refresh rebuilds the .s from it, exactly as the build would; the .mid and midi.cfg are never
    written and the .mid's time never moves."""
    from core.sound.midi_refresh import midi_sync_status, refresh_from_midi
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, label + ".s")
    mid_path = os.path.join(midi, label + ".mid")
    cfg = os.path.join(midi, "midi.cfg")
    _write(mid_path, _vanilla_mid(label))
    old_s = _build_s(root, label, _vanilla_mid("mus_cycling")).encode("latin-1")
    _write(s_path, old_s)
    assert midi_sync_status(root, label).state == "midi_changed", HOW_TO_READ_A_FAILURE
    keep = _state([mid_path, cfg])
    refresh_from_midi(root, label)
    assert _state([mid_path, cfg]) == keep, (
        "Refresh from MIDI wrote the .mid or midi.cfg" + HOW_TO_READ_A_FAILURE)
    assert _read(s_path).decode("latin-1").replace("\r\n", "\n") == \
        _build_s(root, label, _vanilla_mid(label)).replace("\r\n", "\n"), HOW_TO_READ_A_FAILURE
    assert os.stat(s_path).st_mtime_ns > os.stat(mid_path).st_mtime_ns, HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 4. Build rules and midi.cfg (docs §6, §8, §9, §15; C25, C35, C37, C38)
# ---------------------------------------------------------------------------------------------

@needs_reference
def test_build_rule_is_read_from_the_projects_own_files(tmp_path):
    """C35, C37, C38: the stock pret rule is WHOLE_CFG, the per-song rule PER_SONG, anything else
    UNKNOWN — read from the project's own Makefile and audio_rules.mk."""
    from core.sound.midi_cfg_freshness import PER_SONG, UNKNOWN, WHOLE_CFG, audio_rule_mode
    root, _ = _project(tmp_path, rules="vanilla")
    assert audio_rule_mode(root) == WHOLE_CFG, HOW_TO_READ_A_FAILURE
    from test_midi_cfg_freshness import rules_text
    with open(os.path.join(root, "audio_rules.mk"), "w", newline="\n") as fh:
        fh.write(rules_text("per_song"))
    assert audio_rule_mode(root) == PER_SONG, HOW_TO_READ_A_FAILURE
    with open(os.path.join(root, "audio_rules.mk"), "w", newline="\n") as fh:
        fh.write("# a rule PorySuite does not recognise\n")
    assert audio_rule_mode(root) == UNKNOWN, HOW_TO_READ_A_FAILURE


@needs_reference
@pytest.mark.parametrize("rules", [None, "vanilla"])
def test_settling_midi_cfg_only_ever_moves_file_times(tmp_path, rules):
    """C25, C37: settle_midi_cfg writes only file times. Under an unrecognised build rule it
    never moves midi.cfg's time."""
    from core.sound.midi_cfg_freshness import settle_midi_cfg
    root, midi = _project(tmp_path, rules=rules)
    for label in ("mus_poke_center", "mus_cycling"):
        _write(os.path.join(midi, label + ".mid"), _vanilla_mid(label))
        _write(os.path.join(midi, label + ".s"),
               _build_s(root, label, _vanilla_mid(label)).encode("latin-1"))
    cfg = os.path.join(midi, "midi.cfg")
    t = time.time() + 100
    os.utime(cfg, (t, t))                          # midi.cfg newer than every song
    files = sorted(os.path.join(midi, f) for f in os.listdir(midi))
    contents = [_read(f) for f in files]
    settle_midi_cfg(root)
    assert [_read(f) for f in files] == contents, "settle wrote file contents" + HOW_TO_READ_A_FAILURE
    if rules is None:
        assert os.stat(cfg).st_mtime == pytest.approx(t, abs=1e-3), HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 5. Make and Make Modern (docs §7; C12, C26)
# ---------------------------------------------------------------------------------------------

def _method(tree, cls, name):
    c = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
    return next(n for n in c.body if isinstance(n, ast.FunctionDef) and n.name == name)


def _called(node):
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            out.append((n.lineno, f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")))
    return sorted(out)


def test_make_and_make_modern_run_one_song_pipeline():
    """C12, C26: both toolbar actions call _on_make, Make with [] and Make Modern with
    ["MODERN=1"]; the target reaches only the make call, so the song steps are identical. The
    sweep runs before the song check, and both run before make."""
    path = os.path.join(ROOT_DIR, "ui", "unified_mainwindow.py")
    with open(path, "rb") as fh:
        tree = ast.parse(fh.read())
    args = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "_on_make":
            args.append(ast.literal_eval(n.args[0]))
    assert args and all(a in ([], ["MODERN=1"]) for a in args), HOW_TO_READ_A_FAILURE
    assert ["MODERN=1"] in args and [] in args, HOW_TO_READ_A_FAILURE
    fn = _method(tree, "UnifiedMainWindow", "_on_make")
    uses = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "extra_args"]
    assert len(uses) == 1, ("the Make target now changes more than the make call"
                            + HOW_TO_READ_A_FAILURE)
    calls = _called(fn)
    first = {}
    for line, name in calls:
        first.setdefault(name, line)
    for name in ("run_sweep", "_prepare_song_sync", "_run_make"):
        assert name in first, f"_on_make no longer calls {name}" + HOW_TO_READ_A_FAILURE
    assert first["run_sweep"] < first["_prepare_song_sync"] < first["_run_make"], \
        HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 5b. The owner's correction of 2026-12-04 (C60, C61, C70). These pin the behaviour the owner
#     authorized after the protection review found three regressions from the preserve-unknown
#     audit. Record: BUGS.md 'PorySuite: owner-authorized music correction pass — three audit
#     regressions and protection gaps — FIXED 2026-12-04'.
# ---------------------------------------------------------------------------------------------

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


def _piano_roll(root, s_path):
    """The real Piano Roll window on a throwaway project. Its outside-change check is replaced
    by a recorder: the test asks the real stamp comparison itself, with no modal box."""
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    song = parse_song_file(s_path)
    song.file_path = s_path
    win = PianoRollWindow(song, project_root=root)
    win._check_outside_change = lambda: None
    win.asked_to_rebuild = []
    win._confirm_rebuild_losing_lines = lambda exc: win.asked_to_rebuild.append(exc) or False
    _WINDOWS.append(win)
    return win


def _bump_note(win, track):
    note = next(n for n in win._piano_roll.canvas._notes if n.get("track", 0) == track)
    note["pitch"] = min(127, note["pitch"] + 1)


def _with_comments(text, label):
    """mid2agb's .s plus a header comment and a comment in the first track."""
    lines = text.split("\n")
    i = next(k for k, l in enumerate(lines) if l.startswith(label + "_1:"))
    lines[i + 1:i + 1] = ["@ CUSTOM: a comment in the first track"]
    j = next(k for k, l in enumerate(lines) if l.startswith("\t.include"))
    lines[j + 1:j + 1] = ["@ CUSTOM header comment"]
    return "\n".join(lines)


def _outside_s_change(root, label):
    """Run the main window's REAL handler for an outside .s change (the shared folder watcher
    reports every .s write, PorySuite's own included). Returns what it did to the window."""
    pytest.importorskip("PyQt6.QtWidgets")
    import types
    from ui.unified_mainwindow import UnifiedMainWindow
    seen = types.SimpleNamespace(modified=False, log=[])
    fake = types.SimpleNamespace(
        project_info={"dir": root}, log_message=seen.log.append,
        setWindowModified=lambda flag: setattr(seen, "modified", seen.modified or bool(flag)))
    UnifiedMainWindow._on_sound_s_changed(fake, label)
    return seen


@needs_reference
@pytest.mark.parametrize("own_lines", [False, True])
def test_piano_roll_save_of_an_s_only_song_leaves_its_files_consistent(qapp, tmp_path, own_lines):
    """C60 (owner's correction, 2026-12-04). A Piano Roll save of an assembly-only song writes
    only the .s, then runs the existing one-song integrity sweep BEFORE the window records the
    files, so: the .mid the sweep renders is in place, recorded as PorySuite's own, older than the
    .s; the folder watcher's sweep that follows finds nothing to do and does not mark the window
    modified; the window does not see its own save as an outside change; Refresh from MIDI is not
    offered. The .s keeps every line the edit did not touch. REGRESSION: the audit's .s-only save
    left the placeholder, so the watcher's sweep wrote the .mid after the window's snapshot."""
    from core.sound.midi_ownership import is_external_edit, is_placeholder_mid
    from core.sound.midi_refresh import midi_sync_status
    from core.sound.song_sync import music_key
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path, mid_path, _text = _s_only_song(root, midi, label, own_lines=own_lines)
    before = _read(s_path)
    win = _piano_roll(root, s_path)
    _bump_note(win, track=1)
    win.save_to_disk()
    after = _read(s_path)
    a, b = before.split(b"\n"), after.split(b"\n")
    assert len(a) == len(b) and sum(x != y for x, y in zip(a, b)) == 1, (
        "the .s-only save no longer edits only the changed line" + HOW_TO_READ_A_FAILURE)
    assert not is_placeholder_mid(mid_path), (
        "the save left the placeholder .mid; the sweep must run before the window records the "
        "files" + HOW_TO_READ_A_FAILURE)
    assert music_key(_build_s(root, label, _read(mid_path)), label) == \
        music_key(after.decode("latin-1"), label), (
            "the rendered .mid does not hold the saved song" + HOW_TO_READ_A_FAILURE)
    assert not is_external_edit(root, label, when_unknown=True), (
        "PorySuite's own rendered .mid is not recorded as its own" + HOW_TO_READ_A_FAILURE)
    assert os.stat(mid_path).st_mtime_ns < os.stat(s_path).st_mtime_ns, HOW_TO_READ_A_FAILURE
    stamp = win._disk_stamp
    seen = _outside_s_change(root, label)
    assert not seen.modified, ("the folder watcher's sweep after a Piano Roll save marked the "
                               "window modified" + HOW_TO_READ_A_FAILURE)
    assert win._file_stamp() == stamp, ("the Piano Roll would report its own save as a change "
                                        "made outside PorySuite" + HOW_TO_READ_A_FAILURE)
    # The Piano Roll offers Refresh from MIDI only for 'midi_changed' / 'no_s' (another program
    # changed the .mid). PorySuite's own .mid must never read as that. A song whose .s holds lines
    # mid2agb never writes reads as 'conflict' against ANY render of it (the protected Refresh
    # check, C49, compares lines); that is reported to the owner, not changed here.
    state = midi_sync_status(root, label).state
    assert state not in ("midi_changed", "no_s"), (
        "PorySuite's own .mid reads as changed by another program" + HOW_TO_READ_A_FAILURE)
    if not own_lines:
        assert state == "in_sync", HOW_TO_READ_A_FAILURE
    assert _read(s_path) == after, "something rewrote the .s after the save" + HOW_TO_READ_A_FAILURE
    if own_lines:
        for custom in (b"@ custom comment", b"CUSTOM_MARK", b"custom_marker:"):
            assert custom in after, HOW_TO_READ_A_FAILURE


@needs_reference
def test_piano_roll_save_of_a_real_mid_song_rebuilds_like_a_build_and_is_not_refused(qapp, tmp_path):
    """C61 (owner's correction, 2026-12-04). A song whose real .mid holds its music saves as it
    did before the audit: the .mid is edited in place, the .s is what mid2agb builds from it, and
    the ledger records the .mid. Comments in that .s are not a reason to refuse (every build
    replaces that .s anyway). REGRESSION: the audit refused this save with 'Don't save' as the
    default and said the song 'has no .mid holding its music'."""
    from core.sound.midi_ownership import is_external_edit
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path = os.path.join(midi, label + ".s")
    mid_path = os.path.join(midi, label + ".mid")
    _write(mid_path, _vanilla_mid(label))
    _write(s_path, _with_comments(_build_s(root, label, _vanilla_mid(label)), label).encode("latin-1"))
    win = _piano_roll(root, s_path)
    _bump_note(win, track=0)                    # the track holding the comment
    win.save_to_disk()
    assert win.asked_to_rebuild == [], ("a real-.mid song's save asked to drop lines"
                                        + HOW_TO_READ_A_FAILURE)
    new_mid = _read(mid_path)
    assert new_mid != _vanilla_mid(label), "the edit is not in the .mid" + HOW_TO_READ_A_FAILURE
    assert _read(s_path).decode("latin-1").replace("\r\n", "\n") == \
        _build_s(root, label, new_mid).replace("\r\n", "\n"), (
            "the .s of a real-.mid song is no longer what mid2agb builds from its .mid"
            + HOW_TO_READ_A_FAILURE)
    assert not is_external_edit(root, label, when_unknown=True), HOW_TO_READ_A_FAILURE


def _sort_project(tmp_path, labels=("mus_net_center", "mus_poke_center")):
    """A throwaway project with the vanilla voice_groups.inc and two songs on voicegroup162,
    each .s exactly what mid2agb builds from its vanilla .mid."""
    from core.sound.voicegroup_parser import parse_voice_groups
    root, midi = _project(tmp_path)
    shutil.copy2(os.path.join(REF, "sound", "voice_groups.inc"), os.path.join(root, "sound"))
    for label in labels:
        _write(os.path.join(midi, label + ".mid"), _vanilla_mid(label))
        _write(os.path.join(midi, label + ".s"),
               _build_s(root, label, _vanilla_mid(label)).encode("latin-1"))
    vg = parse_voice_groups(os.path.join(root, "sound", "voice_groups.inc"))["voicegroup162"]
    return root, midi, vg


def _edit_mid_like_another_editor(mid_bytes):
    """What another MIDI editor (PoryDAW) does: change a note's velocity, leave instruments
    alone. (Moving only a note's start would leave its end behind, which mid2agb rejects.)"""
    import io
    import mido
    mf = mido.MidiFile(file=io.BytesIO(mid_bytes))
    msg = next(m for t in mf.tracks for m in t if m.type == "note_on" and m.velocity > 0)
    msg.velocity = msg.velocity - 20 if msg.velocity > 40 else msg.velocity + 20
    buf = io.BytesIO()
    mf.save(file=buf)
    return buf.getvalue()


def _instruments_played(s_path, names):
    from core.sound.song_parser import parse_song_file
    return [names[c.value] for t in parse_song_file(s_path).tracks for c in t.commands
            if c.cmd == "VOICE" and c.value is not None and c.value < len(names)]


@needs_reference
def test_voicegroup_sort_follows_a_midi_edited_in_another_editor(tmp_path):
    """C70 (owner's correction, 2026-12-04). After a song's .mid is edited in another MIDI
    editor, its .s is behind (song_sync: MIDI_AHEAD). The sort rebuilds that song's .s from its
    remapped .mid, as before the audit, and the edit is kept; the other song, in step, gets only
    its VOICE lines renumbered. REGRESSION: the audit refused the whole sort and blamed the .s."""
    pytest.importorskip("mido")
    from core.sound import voicegroup_sort as vs
    from core.sound.song_sync import MIDI_AHEAD, classify_project, classify_song
    root, midi, vg = _sort_project(tmp_path)
    classify_project(root)                      # PorySuite saw both songs in step (its record)
    edited, other = "mus_poke_center", "mus_net_center"
    mid_path = os.path.join(midi, edited + ".mid")
    _write(mid_path, _edit_mid_like_another_editor(_read(mid_path)))
    assert classify_song(root, edited).state == MIDI_AHEAD, HOW_TO_READ_A_FAILURE
    names = [i.friendly_name if i else "" for i in vg.instruments]
    played = {l: _instruments_played(os.path.join(midi, l + ".s"), names) for l in (edited, other)}
    other_before = _read(os.path.join(midi, other + ".s"))

    plan = vs.prepare(root, vg)                 # the real planning stage
    assert sorted(plan.songs) == sorted((edited, other)) and not plan.is_noop
    vs.apply_sort(root, vg, plan)

    after_names = [i.friendly_name if i else "" for i in vg.instruments]
    for l in (edited, other):
        assert _instruments_played(os.path.join(midi, l + ".s"), after_names) == played[l], (
            f"{l} plays different instruments after the sort" + HOW_TO_READ_A_FAILURE)
    new_mid = _read(mid_path)
    assert _read(os.path.join(midi, edited + ".s")).decode("latin-1") == \
        _build_s(root, edited, new_mid), (
            "the MIDI_AHEAD song was not rebuilt from its remapped .mid" + HOW_TO_READ_A_FAILURE)
    a = other_before.split(b"\n")
    b = _read(os.path.join(midi, other + ".s")).split(b"\n")
    assert len(a) == len(b) and all(b"VOICE" in x for x, y in zip(a, b) if x != y), (
        "the in-step song got more than its VOICE lines renumbered" + HOW_TO_READ_A_FAILURE)


@needs_reference
@pytest.mark.parametrize("case", ["both_changed", "placeholder"])
def test_voicegroup_sort_still_refuses_an_s_holding_its_own_work(tmp_path, case):
    """C70: an .s edited by hand while its .mid also changed (song_sync: CONFLICT), or a song
    whose .mid is a placeholder, still stops the whole sort before anything is written."""
    from core.sound import voicegroup_sort as vs
    from core.sound.song_sync import classify_project
    root, midi, vg = _sort_project(tmp_path)
    label = "mus_poke_center"
    s_path, mid_path = os.path.join(midi, label + ".s"), os.path.join(midi, label + ".mid")
    if case == "both_changed":
        pytest.importorskip("mido")
        classify_project(root)
        _write(mid_path, _edit_mid_like_another_editor(_read(mid_path)))
        text = _read(s_path).decode("latin-1").split("\n")
        k = next(k for k, l in enumerate(text) if "v100" in l or "v127" in l)
        text[k] = text[k].replace("v100", "v090").replace("v127", "v120")
        _write(s_path, "\n".join(text).encode("latin-1"))
    else:
        _write(mid_path, PLACEHOLDER)
    files = sorted(os.path.join(midi, f) for f in os.listdir(midi))
    before = _state(files)
    with pytest.raises(vs.VoicegroupSortRefused) as err:
        vs.prepare(root, vg)
    assert label in str(err.value) and "Nothing was changed" in str(err.value), \
        HOW_TO_READ_A_FAILURE
    assert _state(files) == before, HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 5c. Wiring of the paths found uncovered on 2026-12-04 (C5, C12, C21, C78, C70, C68-C71)
# ---------------------------------------------------------------------------------------------

def _source(rel):
    with open(os.path.join(ROOT_DIR, rel), "rb") as fh:
        return fh.read().decode("utf-8")


def _calls_named(fn, name):
    out = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            if (f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")) == name:
                out.append(n)
    return out


def _project_open_sweep_problems(source):
    """Why the Sound Editor's project load no longer sweeps every song (empty: it does)."""
    fn = _method(ast.parse(source), "SoundEditorTab", "load_project")
    calls = _calls_named(fn, "run_sweep")
    if not calls:
        return ["SoundEditorTab.load_project no longer runs the integrity sweep"]
    if not any(len(c.args) == 1 and not c.keywords for c in calls):
        return ["SoundEditorTab.load_project no longer sweeps EVERY song (labels were passed)"]
    return []


def _watcher_sweep_problems(source):
    """Why an outside .s change no longer sweeps that song (empty: it does)."""
    tree = ast.parse(source)
    problems = []
    fn = _method(tree, "UnifiedMainWindow", "_on_sound_s_changed")
    calls = _calls_named(fn, "run_sweep")
    if not calls:
        problems.append("UnifiedMainWindow._on_sound_s_changed no longer runs the integrity sweep")
    elif not any(any(k.arg == "song_labels" for k in c.keywords) or len(c.args) == 2
                 for c in calls):
        problems.append("UnifiedMainWindow._on_sound_s_changed no longer sweeps just that song")
    wired = [c for c in _calls_named(tree, "connect")
             if isinstance(c.func.value, ast.Attribute) and c.func.value.attr == "sound_s_changed"
             and c.args and isinstance(c.args[0], ast.Attribute)
             and c.args[0].attr == "_on_sound_s_changed"]
    if not wired:
        problems.append("the folder watcher's sound_s_changed signal no longer reaches "
                        "_on_sound_s_changed")
    return problems


def _remove_calls(source, cls, method, name):
    """*source* with every call to *name* inside cls.method replaced by None: a mutation."""
    fn = _method(ast.parse(source), cls, method)
    lines = source.split("\n")
    for c in sorted(_calls_named(fn, name), key=lambda c: (c.lineno, c.col_offset), reverse=True):
        assert c.lineno == c.end_lineno
        row = lines[c.lineno - 1]
        lines[c.lineno - 1] = row[:c.col_offset] + "None" + row[c.end_col_offset:]
    return "\n".join(lines)


def test_the_sweep_runs_when_the_sound_editor_opens_a_project():
    """C5, C12, C78 — INTENTIONAL AND PERMANENT (owner, 2026-12-04). Opening a project sweeps
    every song, so every .s-only song gets the .mid PoryDAW needs. The check proves it can fail:
    the same source with the sweep call removed must be reported."""
    src = _source("ui/sound_editor_tab.py")
    assert _project_open_sweep_problems(src) == [], \
        "\n".join(_project_open_sweep_problems(src)) + HOW_TO_READ_A_FAILURE
    mutated = _remove_calls(src, "SoundEditorTab", "load_project", "run_sweep")
    assert _project_open_sweep_problems(mutated), (
        "this check cannot see the project-open sweep being removed" + HOW_TO_READ_A_FAILURE)


def test_the_sweep_runs_when_the_folder_watcher_reports_an_s_change():
    """C12, C21, C78: the shared folder watcher's .s report reaches _on_sound_s_changed, which
    sweeps that one song. The check proves it can fail on a source with the call removed."""
    src = _source("ui/unified_mainwindow.py")
    assert _watcher_sweep_problems(src) == [], \
        "\n".join(_watcher_sweep_problems(src)) + HOW_TO_READ_A_FAILURE
    mutated = _remove_calls(src, "UnifiedMainWindow", "_on_sound_s_changed", "run_sweep")
    assert _watcher_sweep_problems(mutated), (
        "this check cannot see the watcher sweep being removed" + HOW_TO_READ_A_FAILURE)
    unwired = src.replace("sfw.sound_s_changed.connect(self._on_sound_s_changed)", "pass")
    assert unwired != src and _watcher_sweep_problems(unwired), HOW_TO_READ_A_FAILURE


def test_save_all_still_saves_music_through_its_own_save_paths():
    """C58, C68-C71: the Sound Editor part of Save All saves the voicegroups, the open Piano Roll
    and the song table / midi.cfg through their protected save paths."""
    fn = _method(ast.parse(_source("ui/unified_mainwindow.py")), "UnifiedMainWindow", "_on_save_all")
    owners = {(c.func.value.id if isinstance(c.func.value, ast.Name) else "")
              for c in _calls_named(fn, "save_to_disk") if isinstance(c.func, ast.Attribute)}
    assert {"vg_tab", "pr"} <= owners, HOW_TO_READ_A_FAILURE
    for name in ("write_song_table", "write_midi_cfg"):
        assert _calls_named(fn, name), f"Save All no longer calls {name}" + HOW_TO_READ_A_FAILURE


def test_the_voicegroup_tab_plans_the_sort_before_writing_and_saves_only_what_changed():
    """C68-C70: the Sort button plans (prepare) before it writes (apply_sort); the tab's save
    writes in place, passing only the voicegroups marked changed."""
    tree = ast.parse(_source("ui/voicegroups_tab.py"))
    sort = _method(tree, "VoicegroupsTab", "_on_sort_slots")
    p, a = _calls_named(sort, "prepare"), _calls_named(sort, "apply_sort")
    assert p and a and min(c.lineno for c in p) < min(c.lineno for c in a), HOW_TO_READ_A_FAILURE
    save = _method(tree, "VoicegroupsTab", "save_to_disk")
    w = _calls_named(save, "write_voicegroups_in_place")
    assert w and "_dirty_voicegroups" in ast.unparse(w[0]), HOW_TO_READ_A_FAILURE


@needs_reference
def test_s_import_renders_a_real_mid_and_dates_it_behind_the_s(qapp, tmp_path):
    """C5, C23, C78: the .s import always renders its companion .mid from the imported .s (never
    leaves a stale one), and the import's backdate dates the .s now and that .mid an hour
    earlier, moving no file's contents."""
    import types
    from core.sound.song_sync import music_key
    from ui.dialogs.midi_import_dialog import _backdate_mid
    from ui.dialogs.s_file_import_dialog import _SImportWorker
    label = "mus_poke_center"
    root, midi = _project(tmp_path)
    s_path, mid_path, text = _s_only_song(root, midi, label, mid=_vanilla_mid("mus_cycling"))
    worker = types.SimpleNamespace(_label=label, _make_placeholder_mid=lambda: PLACEHOLDER)
    _SImportWorker._create_companion_mid(worker, midi, s_path)
    assert music_key(_build_s(root, label, _read(mid_path)), label) == music_key(text, label), (
        "the import's companion .mid does not hold the imported song" + HOW_TO_READ_A_FAILURE)
    files = sorted(os.path.join(midi, f) for f in os.listdir(midi))
    contents = [_read(f) for f in files]
    _backdate_mid(s_path)
    assert [_read(f) for f in files] == contents, HOW_TO_READ_A_FAILURE
    gap = os.stat(s_path).st_mtime - os.stat(mid_path).st_mtime
    assert 3500 < gap < 3700, HOW_TO_READ_A_FAILURE


# ---------------------------------------------------------------------------------------------
# 6. Safeguards — the protection itself
# ---------------------------------------------------------------------------------------------

# The minimum protected set. The manifest may grow; it may not lose any of these, and it may not
# shrink below MIN_MANIFEST. Removing either needs the project owner's explicit authorization.
MIN_MANIFEST = 142
CORE_PROTECTED = {
    ("core/sound/song_integrity.py", "run_sweep"),
    ("core/sound/song_sync.py", "music_key"),
    ("core/sound/song_sync.py", "classify_project"),
    ("core/sound/song_sync.py", "apply_plan"),
    ("core/sound/song_sync.py", "verify_after_build"),
    ("core/sound/midi_cfg_freshness.py", "audio_rule_mode"),
    ("core/sound/midi_cfg_freshness.py", "settle_midi_cfg"),
    ("core/sound/midi_ownership.py", "is_placeholder_mid"),
    ("core/sound/midi_ownership.py", "is_porysuite_written"),
    ("core/sound/midi_ownership.py", "is_external_edit"),
    ("core/sound/midi_refresh.py", "midi_sync_status"),
    ("core/sound/midi_refresh.py", "refresh_from_midi"),
    ("core/sound/safe_song_save.py", "save_editor_song"),
    ("core/sound/safe_song_save.py", "audible_signature"),
    ("core/sound/safe_song_save.py", "render_s_with_mid2agb"),
    ("core/sound/midi_patch.py", "patch_midi"),
    ("core/sound/song_writer.py", "lock_song_timestamps"),
    ("ui/unified_mainwindow.py", "UnifiedMainWindow._on_make"),
    ("ui/unified_mainwindow.py", "UnifiedMainWindow._on_sound_s_changed"),
    ("ui/piano_roll_window.py", "PianoRollWindow.save_to_disk"),
    # Added with the owner's correction of 2026-12-04 (paths found uncovered).
    ("core/sound/safe_song_save.py", "_sync_s_only_mid"),
    ("core/sound/song_sync.py", "classify_song"),
    ("ui/sound_editor_tab.py", "SoundEditorTab.load_project"),
    ("ui/unified_mainwindow.py", "UnifiedMainWindow._on_save_all"),
    ("ui/voicegroups_tab.py", "VoicegroupsTab._on_sort_slots"),
    ("ui/voicegroups_tab.py", "VoicegroupsTab.save_to_disk"),
    ("ui/dialogs/s_file_import_dialog.py", "_SImportWorker._create_companion_mid"),
    ("ui/dialogs/midi_import_dialog.py", "_backdate_mid"),
}

# Behaviour tests that are part of the protection, with their test count on 2026-12-04 (this
# file included: the contract tests protect themselves). A file may gain tests, never lose them,
# and never gain an xfail, a pytest.mark.skip, a module-level pytest.skip or `__test__ = False`
# (a conditional skipif, importorskip or an in-test `if ...: pytest.skip` for a missing tool or
# reference is fine). The same minimums are written in docs/MUSIC_ARCHITECTURE.md ("Protected
# test baseline"), and these numbers may not go below the document's.
PROTECTED_TEST_FILES = {
    "test_song_guard.py": 44, "test_audio_rule_compat.py": 10,
    "test_preserve_round2_songs.py": 7, "test_midi_refresh.py": 4,
    "test_song_save_fidelity.py": 19, "test_midi_patch.py": 8, "test_song_sync.py": 20,
    "test_preserve_voicegroups.py": 11, "test_midi_external_edits.py": 40,
    "test_midi_cfg_freshness.py": 12, "test_sound_song_guard.py": 4,
    "test_sound_midi_cfg_mtime.py": 6, "test_preserve_round3b_songs.py": 5,
    "test_preserve_round3_songs.py": 7, "test_voicegroup_sort.py": 15,
    "test_voicegroup_backup.py": 6, "test_tie_pairing.py": 17, "test_sound_roundtrip.py": 6,
    "test_song_integrity_tempo.py": 5, "test_song_identity_survives_rebuild.py": 11,
    "test_shared_file_watcher.py": 11, "test_piano_roll_safe_save.py": 3,
    "test_music_player_constants.py": 21, "test_make_targets.py": 6,
    "test_music_architecture_contract.py": 26,
}

# Tests that pin the intentional behaviour restored on 2026-12-04, and the owner's corrections
# of the same day, by name.
PINNED_TESTS = {
    "test_preserve_round2_songs.py": ["test_integrity_sweep_renders_a_mid_for_every_s_only_song",
                                      "test_integrity_sweep_never_overwrites_a_real_mid_or_the_s",
                                      "test_edit_on_track_with_custom_lines_is_refused_and_writes_nothing",
                                      "test_rebuild_from_my_edits_backs_up_the_s_first"],
    "test_preserve_round3_songs.py": ["test_make_check_still_sees_an_s_with_unresolved_values_as_its_own",
                                      "test_legacy_rendered_mid_song_keeps_its_custom_lines"],
    "test_voicegroup_sort.py": ["test_every_song_keeps_the_instrument_it_had",
                                "test_a_whole_vanilla_voicegroup_is_planned_and_sorted"],
    "test_music_architecture_contract.py": [
        "test_sweep_gives_every_s_only_song_a_usable_mid_and_never_writes_the_s",
        "test_piano_roll_save_of_an_s_only_song_leaves_its_files_consistent",
        "test_piano_roll_save_of_a_real_mid_song_rebuilds_like_a_build_and_is_not_refused",
        "test_voicegroup_sort_follows_a_midi_edited_in_another_editor",
        "test_voicegroup_sort_still_refuses_an_s_holding_its_own_work",
        "test_the_sweep_runs_when_the_sound_editor_opens_a_project",
        "test_the_sweep_runs_when_the_folder_watcher_reports_an_s_change",
        "test_architecture_document_is_present_and_complete",
        "test_every_protected_function_keeps_its_warning",
        "test_protected_music_tests_are_still_in_force",
        "test_the_switch_off_detector_sees_every_way_to_switch_a_test_off",
        "test_the_minimums_here_match_the_documents_baseline",
        "test_repository_instructions_carry_the_music_directive",
    ],
}

DOC_REQUIRED = [
    "PROTECTED MUSIC ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION",
    "Generating a MIDI representation of a song is not destructive",
    "An intentional compile or conversion is not a data-loss bug",
    "## Contracts",
    "## Protection and safeguards",
    "### The safeguards are protected too",
    "If a protection test fails, the code change is presumed wrong until the owner says otherwise",
] + ["## %d. " % n for n in range(18)]


def _load_manifest():
    with open(MANIFEST, encoding="utf-8") as fh:
        return json.load(fh)["functions"]


def _comment_block_above(lines, index):
    out = []
    i = index - 1
    while i >= 0 and lines[i].strip().startswith("#"):
        out.append(lines[i])
        i -= 1
    return "\n".join(reversed(out))


def _find(tree, qualname):
    node = tree
    for part in qualname.split("."):
        hits = [n for n in ast.iter_child_nodes(node)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                and n.name == part]
        if len(hits) != 1:
            return None
        node = hits[0]
    return node


def test_architecture_document_is_present_and_complete():
    assert os.path.isfile(DOC), "docs/MUSIC_ARCHITECTURE.md is missing" + HOW_TO_READ_A_FAILURE
    with open(DOC, encoding="utf-8") as fh:
        text = fh.read()
    missing = [r for r in DOC_REQUIRED if r not in text]
    assert not missing, f"the architecture document lost: {missing}" + HOW_TO_READ_A_FAILURE
    contracts = text[text.index("## Contracts"):]
    numbered = {int(m) for m in re.findall(r"^(\d+)\. ", contracts, flags=re.M)}
    assert set(range(1, 81)) <= numbered, "contracts were removed" + HOW_TO_READ_A_FAILURE
    assert len(text.splitlines()) >= 900, "the architecture document shrank" + HOW_TO_READ_A_FAILURE


def test_every_protected_function_keeps_its_warning():
    entries = _load_manifest()
    keys = {(e["file"], e["qualname"]) for e in entries}
    assert len(entries) >= MIN_MANIFEST, "the protected list shrank" + HOW_TO_READ_A_FAILURE
    assert CORE_PROTECTED <= keys, (f"removed from the protected list: {CORE_PROTECTED - keys}"
                                    + HOW_TO_READ_A_FAILURE)
    problems = []
    trees = {}
    for e in entries:
        path = os.path.join(ROOT_DIR, e["file"])
        if e["file"] not in trees:
            with open(path, "rb") as fh:
                raw = fh.read()
            text = raw.decode("utf-8")
            trees[e["file"]] = (ast.parse(raw), text.replace("\r\n", "\n").split("\n"))
            head = "\n".join(trees[e["file"]][1][:20])
            if MARK not in head:
                problems.append(f"{e['file']}: the module-level warning is gone")
        tree, lines = trees[e["file"]]
        node = _find(tree, e["qualname"])
        if node is None:
            problems.append(f"{e['file']}: {e['qualname']} no longer exists (renamed or removed?)")
            continue
        first = min([node.lineno] + [d.lineno for d in node.decorator_list])
        block = _comment_block_above(lines, first - 1)
        if MARK not in block or "MUSIC_ARCHITECTURE.md" not in block:
            problems.append(f"{e['file']}: {e['qualname']} lost its {MARK} warning")
    assert not problems, "\n".join(problems) + HOW_TO_READ_A_FAILURE


def _switched_off(source):
    """Every way *source* switches a test off unconditionally. Read from the syntax tree, so a
    word in a comment or a string never counts and a bare decorator (no brackets) always does."""
    out = []
    tree = ast.parse(source)
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == "xfail":
            out.append(f"line {n.lineno}: an xfail")
        if isinstance(n, ast.Attribute) and n.attr == "skip" and (
                (isinstance(n.value, ast.Attribute) and n.value.attr == "mark")
                or (isinstance(n.value, ast.Name) and n.value.id == "mark")):
            out.append(f"line {n.lineno}: an unconditional pytest.mark.skip")
        if isinstance(n, (ast.Assign, ast.AnnAssign)):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(isinstance(t, ast.Name) and t.id == "__test__" for t in targets):
                out.append(f"line {n.lineno}: __test__ is set (collection switched off)")
    for n in tree.body:                         # a module-level, unconditional pytest.skip(...)
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and \
                isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "skip":
            out.append(f"line {n.lineno}: the whole module is skipped")
    return out


def test_the_switch_off_detector_sees_every_way_to_switch_a_test_off():
    """The detector must be able to fail: each of these switches a test off, and each is seen.
    Legitimate conditional skips for contributors without the optional resources are not."""
    off = [
        "import pytest\n@pytest.mark.skip\ndef test_a():\n    pass\n",
        "import pytest\n@pytest.mark.skip(reason='x')\ndef test_a():\n    pass\n",
        "import pytest\npytestmark = pytest.mark.skip\n",
        "import pytest\nfrom pytest import mark\n@mark.skip\ndef test_a():\n    pass\n",
        "import pytest\n@pytest.mark.xfail(strict=False)\ndef test_a():\n    pass\n",
        "import pytest\ndef test_a():\n    pytest.xfail('later')\n",
        "__test__ = False\n",
        "import pytest\npytest.skip('off', allow_module_level=True)\n",
    ]
    for source in off:
        assert _switched_off(source), f"not seen:\n{source}" + HOW_TO_READ_A_FAILURE
    fine = [
        "import pytest, os\n@pytest.mark.skipif(not os.path.isdir('x'), reason='needs x')\n"
        "def test_a():\n    pass\n",
        "import pytest\nmido = pytest.importorskip('mido')\n",
        "import pytest\ndef test_a():\n    if not find():\n        pytest.skip('needs mid2agb')\n",
        "# @pytest.mark.skip in a comment\nx = 'pytest.mark.skip and xfail in a string'\n",
    ]
    for source in fine:
        assert not _switched_off(source), f"wrongly seen:\n{source}" + HOW_TO_READ_A_FAILURE


def test_protected_music_tests_are_still_in_force():
    problems = []
    tests_dir = os.path.dirname(os.path.abspath(__file__))
    for name, minimum in PROTECTED_TEST_FILES.items():
        path = os.path.join(tests_dir, name)
        if not os.path.isfile(path):
            problems.append(f"{name} is missing")
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        count = len(re.findall(r"^\s*(?:async\s+)?def test_", text, flags=re.M))
        if count < minimum:
            problems.append(f"{name}: {count} tests, was {minimum}")
        problems += [f"{name}: {why}" for why in _switched_off(text)]
        for test in PINNED_TESTS.get(name, []):
            if not re.search(r"^def %s\(" % re.escape(test), text, flags=re.M):
                problems.append(f"{name}: {test} is gone")
    assert not problems, "\n".join(problems) + HOW_TO_READ_A_FAILURE


def test_instruction_section_is_present_when_the_instructions_exist():
    """The maintainer's CLAUDE.md lives one folder above the repository, so a plain clone has
    none; the tracked architecture document and these tests cover that case."""
    path = os.path.join(os.path.dirname(ROOT_DIR), "CLAUDE.md")
    if not os.path.isfile(path):
        pytest.skip("no CLAUDE.md above this checkout")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    assert "## PROTECTED MUSIC ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION" in text, \
        HOW_TO_READ_A_FAILURE
    assert "docs/MUSIC_ARCHITECTURE.md" in text, HOW_TO_READ_A_FAILURE


def test_the_minimums_here_match_the_documents_baseline():
    """The minimums in this file may not be lowered on their own: docs/MUSIC_ARCHITECTURE.md
    records the same baseline ("Protected test baseline"), and weakening one without the other
    fails here. Lowering both needs the owner's explicit authorization (see the document)."""
    with open(DOC, encoding="utf-8") as fh:
        text = fh.read()
    assert "### Protected test baseline" in text, HOW_TO_READ_A_FAILURE
    base = text[text.index("### Protected test baseline"):]
    m = re.search(r"^- Protected functions in the manifest: at least (\d+)\.", base, flags=re.M)
    assert m and MIN_MANIFEST >= int(m.group(1)), HOW_TO_READ_A_FAILURE
    listed = dict((n, int(c)) for n, c in
                  re.findall(r"^- `(test_\w+\.py)`: at least (\d+) tests", base, flags=re.M))
    assert listed and set(listed) <= set(PROTECTED_TEST_FILES), (
        f"the document protects files this test no longer checks: "
        f"{set(listed) - set(PROTECTED_TEST_FILES)}" + HOW_TO_READ_A_FAILURE)
    low = {n: (PROTECTED_TEST_FILES[n], c) for n, c in listed.items() if PROTECTED_TEST_FILES[n] < c}
    assert not low, f"minimums lowered below the document's: {low}" + HOW_TO_READ_A_FAILURE


def test_repository_instructions_carry_the_music_directive():
    """A fresh clone has no private parent-folder instructions; the repository's own CLAUDE.md
    must carry the protected music directive and point at the architecture document."""
    path = os.path.join(ROOT_DIR, "CLAUDE.md")
    assert os.path.isfile(path), "the repository's CLAUDE.md is missing" + HOW_TO_READ_A_FAILURE
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    assert "PROTECTED MUSIC ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION" in text, \
        HOW_TO_READ_A_FAILURE
    assert "docs/MUSIC_ARCHITECTURE.md" in text, HOW_TO_READ_A_FAILURE
    assert not re.search(r"[A-Za-z]:[\\/]", text), "machine-specific path" + HOW_TO_READ_A_FAILURE

