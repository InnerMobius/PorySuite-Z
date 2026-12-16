"""The read-only report on a project's songs, and the judge it relies on.

PROTECTED MUSIC BEHAVIOR — read docs/MUSIC_ARCHITECTURE.md ("Protection and safeguards") first.

The judge tells music written differently from music that changed. It must never call a real loss
"layout only", so most of this file takes music out of a song, one piece at a time, and requires
it to be noticed.
"""
import os
import re
import sys
import warnings

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(_HERE), os.path.join(os.path.dirname(_HERE), "core"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _music_fixtures as MF  # noqa: E402
import live_music_report as LR  # noqa: E402

needs_mid2agb = pytest.mark.skipif(not MF.mid2agb(), reason="needs a built mid2agb")


def _once(pattern, new):
    """Change the first line that matches, which must exist."""
    def change(text):
        out, n = re.subn(pattern, new, text, count=1, flags=re.M)
        assert n == 1 and out != text, f"{pattern!r} is not in the fixture"
        return out
    return change


# One real loss or change each, made in a fixture's .s.
REAL_CHANGES = {
    "a note lost": _once(r"^\t\.byte\t\tN10   , Gn3 , v100\n", ""),
    "a note's pitch": _once(r"N10   , Gn3 , v100", "N10   , An3 , v100"),
    "a note's loudness": _once(r"Bn3 , v088", "Bn3 , v092"),
    "a note's length": _once(r"N10   , Gn3", "N08   , Gn3"),
    "a pause": _once(r"^\t\.byte\tW12\n", "\t.byte\tW11\n"),
    "a held note's end": _once(r"^\t\.byte\t\tEOT.*\n", ""),
    "an instrument": _once(r"VOICE , 48", "VOICE , 49"),
    "a volume change": _once(r"\t84\*|VOL   , 84\*", "VOL   , 80*"),
    "the vibrato": _once(r"MOD   , 6", "MOD   , 5"),
    "the vibrato speed": _once(r"^\t\.byte\t\tLFOS  , 44\n", ""),
    "the bend range": _once(r"^\t\.byte\t\tBENDR , 12\n", ""),
    "a bend": _once(r"BEND  , c_v\+8", "BEND  , c_v+4"),
    "the stereo position": _once(r"PAN   , c_v-24", "PAN   , c_v+24"),
    "the echo": _once(r"^\t\.byte\t\tXCMD  , xIECV , 12\n\t\.byte\t\t        xIECL , 8\n", ""),
    "a later tempo": _once(r"TEMPO , 96\*", "TEMPO , 98*"),
    "the loop": _once(r"^\t\.byte\tGOTO\n\t \.word\t\w+\n", ""),
    "a repeated bar": _once(r"^\t\.byte\tPATT\n\t \.word\t\w+\n", ""),
    "the song volume": _once(r"_mvl, 100", "_mvl, 90"),
    "the voicegroup": _once(r"_grp, voicegroup900", "_grp, voicegroup901"),
    "the reverb": _once(r"reverb_set\+50", "reverb_set+40"),
    "the priority": _once(r"_pri, 4", "_pri, 5"),
    "the transposition": _once(r"_key, 0", "_key, 2"),
}


@pytest.mark.parametrize("what", sorted(REAL_CHANGES))
def test_a_real_loss_is_never_called_layout(what):
    """Both ways round: music missing from either version is music."""
    label = MF.SILENT_EVENTS
    text = MF.read_s(MF.fixture(label + ".s"))
    changed = REAL_CHANGES[what](text)
    assert MF.judge(text, changed, label).kind == MF.MUSIC, what
    assert MF.judge(changed, text, label).kind == MF.MUSIC, what


@pytest.mark.parametrize("label", [MF.HEADER_SETTING, MF.WRITTEN_OUT])
def test_a_real_loss_hidden_inside_a_layout_difference_is_still_music(label):
    """The dangerous case: the files differ harmlessly AND a note is gone."""
    text = MF.read_s(MF.fixture(label + ".s"))
    built = MF.read_s(MF.fixture(label + ".expected_build.s"))
    assert MF.judge(text, built, label).kind == MF.LAYOUT
    short = REAL_CHANGES["a note lost"](built)
    verdict = MF.judge(text, short, label)
    assert verdict.kind == MF.MUSIC and "notes" in str(verdict)


def test_a_line_only_the_s_holds_is_not_layout():
    label = MF.HEADER_SETTING
    text = MF.read_s(MF.fixture(label + ".s"))
    own = text.replace("\t.align\t2\n", "\t.align\t2\n\t.equ\tmy_own_mark, 3\n", 1)
    assert own != text
    assert MF.judge(own, text, label).kind == MF.MUSIC


def test_the_three_known_differences_are_explained():
    def of(label, other):
        return MF.judge(MF.read_s(MF.fixture(label + ".s")),
                        MF.read_s(MF.fixture(label + other)), label)
    header = of(MF.HEADER_SETTING, ".expected_build.s")
    assert header.kind == MF.LAYOUT and "_exg: 0 -> 1" in str(header)
    bars = of(MF.WRITTEN_OUT, ".expected_build.s")
    assert bars.kind == MF.LAYOUT and "0 -> 3 pattern calls" in str(bars)
    silent = of(MF.SILENT_EVENTS, ".expected_render_build.s")
    assert silent.kind == MF.LAYOUT and "2 -> 3 pattern calls" in str(silent)


def test_comments_and_line_endings_are_not_a_difference():
    label = MF.SILENT_EVENTS
    text = MF.read_s(MF.fixture(label + ".s"))
    assert MF.judge(text, "@ a note to self\n" + text.replace("\n", "\r\n"), label).kind == MF.SAME


@needs_mid2agb
def test_the_report_sorts_layout_from_music_and_writes_nothing(tmp_path):
    """On a throwaway project: the three known differences, a song whose .mid was edited and not
    built yet, one with no .s, one with no music in its .mid, and one nobody can read."""
    root = tmp_path / "game"
    midi = MF.fixture_project(root)
    cfg = os.path.join(midi, "midi.cfg")
    flags = "-E -R50 -G900 -V100"
    names = ("composing", "unbuilt", "s_only", "broken")
    MF.write(cfg, MF.read(cfg) + "".join(f"{n}.mid: {flags}\n" for n in names).encode())
    text = MF.read_s(MF.fixture(MF.HEADER_SETTING + ".s")).replace(MF.HEADER_SETTING, "composing")
    MF.write(os.path.join(midi, "composing.s"), REAL_CHANGES["a note lost"](text).encode())
    for n in ("composing", "unbuilt"):
        MF.write(os.path.join(midi, n + ".mid"), MF.read(MF.fixture(MF.HEADER_SETTING + ".mid")))
    MF.write(os.path.join(midi, "s_only.s"), text.replace("composing", "s_only").encode())
    MF.write(os.path.join(midi, "s_only.mid"), b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x00\x18"
                                               b"MTrk\x00\x00\x00\x04\x00\xff\x2f\x00")
    MF.write(os.path.join(midi, "broken.s"), b"\xff\xfe not a song")
    MF.write(os.path.join(midi, "broken.mid"), b"MThd" + b"\x7f" * 60)

    def state():
        return {os.path.join(r, f): (MF.read(os.path.join(r, f)),
                                     os.stat(os.path.join(r, f)).st_mtime_ns)
                for r, _d, fs in os.walk(root) for f in fs}
    before = state()
    by_label = {r.label: r for r in LR.report(str(root))}
    assert state() == before, "the report changed a file or a file time"

    for label in (MF.HEADER_SETTING, MF.WRITTEN_OUT, MF.SILENT_EVENTS):
        assert not by_label[label].music_differs and not by_label[label].quiet, label
    assert by_label[MF.SILENT_EVENTS].verdicts[LR.FROM_MID].kind == MF.SAME
    assert by_label["composing"].verdicts[LR.FROM_MID].kind == MF.MUSIC
    assert by_label["unbuilt"].notes and not by_label["unbuilt"].verdicts
    assert "only in the .s" in by_label["s_only"].notes[0]
    assert LR.FROM_MID not in by_label["s_only"].verdicts
    assert by_label["broken"].notes or by_label["broken"].music_differs
    said = "\n".join(LR.summary(list(by_label.values())))
    assert said.index("DIFFERENT MUSIC") < said.index("composing: ") < said.index("plays the same")


#: The songs the two strict tests read before 2026-12-15, and the voicegroup one of them sorted.
WATCHED = ("mus_kakariko", "mus_castle_town", "mus_title", "mus_faron_woods", "mus_lostwoods",
           "mus_vs_gigalakitu", "mus_cycling", "mus_berry_pick", "mus_level_up",
           "mus_rs_vs_trainer", "se_note_a", "se_card_flip", "se_m_sing", "mus_silph", "se_door")
WATCHED_VOICEGROUP = "voicegroup013"


@needs_mid2agb
@pytest.mark.skipif(not os.path.isfile(os.path.join(LR.song_folder(MF.GAME), "midi.cfg")),
                    reason="needs the pokefirered project")
def test_the_projects_own_songs_are_reported_never_failed():
    """What the two strict tests used to say about the project's songs, as a pytest warning.
    Composing is not a PorySuite failure: whatever the songs hold, this passes."""
    from core.sound.voicegroup_sort import songs_using
    labels = sorted(set(WATCHED) | set(songs_using(MF.GAME, WATCHED_VOICEGROUP)))
    reports = LR.report(MF.GAME, labels)
    assert [r.label for r in reports] == labels
    if not all(r.quiet for r in reports):
        warnings.warn("live songs (information only)\n" + "\n".join(LR.summary(reports)))
