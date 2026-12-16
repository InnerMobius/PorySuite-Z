"""Fixed songs for the protected music tests, and one way to judge two ``.s`` files.

PROTECTED MUSIC BEHAVIOR — read docs/MUSIC_ARCHITECTURE.md ("Protection and safeguards") first.

The owner authorized this on 2026-12-15: the exporter round trip and the voicegroup sort were
checked on the songs of the game being worked on, so composing music failed PorySuite's tests.
They now run on songs that do not move:

* stock FireRed songs, from the read-only reference, each ``.s`` built from its ``.mid`` in a
  throwaway project;
* three small invented songs in tests/fixtures/music, each holding one harmless difference.

The strict check is still ``compare_s``: the same lines, in the same order. ``judge`` only
EXPLAINS a difference the strict check has already found. No strict test passes because of it.
"""
from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = os.path.join(ROOT_DIR, "pokefirered")          # only its built mid2agb is used here
REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
REF_MIDI = os.path.join(REF, "sound", "songs", "midi")
FIXTURES = os.path.join(ROOT_DIR, "tests", "fixtures", "music")
HEADER_SETTING = "fixture_header_setting"
WRITTEN_OUT = "fixture_written_out"
SILENT_EVENTS = "fixture_silent_events"


def mid2agb():
    from core.sound.song_compiler import find_mid2agb
    return find_mid2agb(GAME)


def have_reference() -> bool:
    return os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and bool(mid2agb())


def read(path) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def write(path, data: bytes) -> None:
    with open(path, "wb") as fh:
        fh.write(data)


def read_s(path) -> str:
    return read(path).decode("latin-1").replace("\r\n", "\n")


def fixture(name: str) -> str:
    return os.path.join(FIXTURES, name)


# ── Throwaway projects ──────────────────────────────────────────────────────

def empty_project(root, cfg: bytes) -> str:
    """mid2agb and a midi.cfg under *root*. Returns the song folder."""
    midi = os.path.join(str(root), "sound", "songs", "midi")
    tools = os.path.join(str(root), "tools", "mid2agb")
    os.makedirs(midi)
    os.makedirs(tools)
    shutil.copy2(mid2agb(), tools)
    write(os.path.join(midi, "midi.cfg"), cfg)
    return midi


def fixture_project(root, labels=(HEADER_SETTING, WRITTEN_OUT, SILENT_EVENTS)) -> str:
    midi = empty_project(root, read(fixture("midi.cfg")))
    for label in labels:
        write(os.path.join(midi, label + ".s"), read_s(fixture(label + ".s")).encode("latin-1"))
        write(os.path.join(midi, label + ".mid"), read(fixture(label + ".mid")))
    return midi


def vanilla_project(root, labels, voicegroup=None) -> str:
    """Stock songs, each ``.s`` what mid2agb builds from its ``.mid``. *voicegroup* ("162")
    puts them all on that one voicegroup, in this throwaway midi.cfg."""
    from core.sound.safe_song_save import render_s_with_mid2agb
    cfg = read(os.path.join(REF_MIDI, "midi.cfg")).decode("utf-8")
    if voicegroup is not None:
        lines = cfg.split("\n")
        for i, line in enumerate(lines):
            if line.split(".mid")[0] in labels:
                lines[i] = re.sub(r"-G\w+", "-G" + voicegroup, line)
        cfg = "\n".join(lines)
    midi = empty_project(root, cfg.encode("utf-8"))
    for label in labels:
        mid = read(os.path.join(REF_MIDI, label + ".mid"))
        write(os.path.join(midi, label + ".mid"), mid)
        write(os.path.join(midi, label + ".s"),
              render_s_with_mid2agb(str(root), label, mid).encode("latin-1"))
    return midi


def rebuild_from_s(root, label: str, s_path: str, export=None) -> str:
    """``.s`` -> PorySuite's render -> mid2agb -> ``.s``. Nothing is written beside *s_path*."""
    from core.sound.midi_exporter import song_to_midi
    from core.sound.safe_song_save import render_s_with_mid2agb
    from core.sound.song_parser import parse_song_file
    buf = io.BytesIO()
    (export or song_to_midi)(parse_song_file(s_path)).save(file=buf)
    return render_s_with_mid2agb(str(root), label, buf.getvalue())


def strict_difference(old: str, new: str, label: str) -> str:
    """'' when the two hold the same lines in the same order, else what differs."""
    from core.sound.safe_song_save import compare_s
    d = compare_s(old, new, label)
    return "" if d.same_length and not d.changed else d.describe()


# ── What a strict difference means ──────────────────────────────────────────

SAME = "same"                 # identical for the assembler, line for line
LAYOUT = "layout only"        # written differently, plays the same
MUSIC = "MUSIC DIFFERS"       # something heard, or something only this file holds, differs


@dataclass
class Verdict:
    kind: str
    why: list = field(default_factory=list)

    def __str__(self):
        return self.kind + (": " + "; ".join(self.why) if self.why else "")


def _header(text: str) -> dict:
    """Every header equate by kind (grp, mvl, exg, ...), whatever the song is called."""
    return {m.group(1): re.sub(r"\s+", "", m.group(2)) for m in re.finditer(
        r"^\s*\.equ\s+\w+_(\w+?)\s*,\s*([^@\n]*)", text, re.M)}


def judge(old: str, new: str, label: str) -> Verdict:
    """Are *old* and *new* the same music written differently, or different music?

    Anything that cannot be shown to be harmless counts as different music. What a song plays is
    the application's own reading of it (``audible_signature``, which the save checks and the
    Make song check use), so this is an explanation, never a substitute for the strict check.
    """
    from core.sound.safe_song_save import (audible_signature, s_only_lines, semantic_lines,
                                           signature_differences)
    from core.sound.song_parser import parse_song_file
    old, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    strict = strict_difference(old, new, label)
    if not strict:
        return Verdict(SAME)
    tmp = tempfile.mkdtemp(prefix="music_judge_")
    try:
        sigs = []
        for side, text in (("old", old), ("new", new)):
            path = os.path.join(tmp, side, label + ".s")
            os.makedirs(os.path.dirname(path))
            write(path, text.encode("latin-1"))
            song = parse_song_file(path)
            if not song.tracks:
                return Verdict(MUSIC, [f"the {side} version cannot be read as a song"])
            sigs.append(audible_signature(song, count_unresolved=True))
    except Exception as exc:
        return Verdict(MUSIC, [f"one version cannot be read as a song ({exc})"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    lost = signature_differences(*sigs)
    harmless = []
    a, b = _header(old), _header(new)
    for kind in sorted(set(a) | set(b)):
        if a.get(kind) == b.get(kind):
            continue
        what = f"header setting _{kind}: {a.get(kind)} -> {b.get(kind)}"
        if any(re.search(r"\w+_%s\b" % kind, line.split("@", 1)[0])
               and not line.lstrip().startswith(".equ")
               for text in (old, new) for line in text.split("\n")):
            lost.append(what)
        else:
            harmless.append(what + " (no line of the song uses it)")
    kept = set(semantic_lines(new, label))
    own = [t.strip() for _n, t in s_only_lines(old)
           if t.split("@", 1)[0].strip() and t.split("@", 1)[0].rstrip() not in kept]
    if own:
        lost.append("lines only this .s holds: " + ", ".join(own[:3]))
    if lost:
        return Verdict(MUSIC, lost)
    calls = [len(re.findall(r"\bPATT\b", t)) for t in (old, new)]
    if calls[0] != calls[1]:
        harmless.append(f"repeated bars stored differently ({calls[0]} -> {calls[1]} pattern calls)")
    unnumbered = [re.sub(r"(_\d+_)\d{3}\b", r"\1bar", t) for t in (old, new)]
    if unnumbered != [old, new] and not strict_difference(*unnumbered, label):
        harmless.append("repeated bars numbered differently")
    return Verdict(LAYOUT, harmless or [strict])
