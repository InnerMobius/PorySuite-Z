"""Report how the open project's songs compare with what their files build. Read-only.

    python tests/live_music_report.py                   every song
    python tests/live_music_report.py mus_title ...     only these

A song lives in two files, a ``.mid`` and a ``.s``. While somebody is composing, the two can
differ for good reasons, so nothing here is a test failure and nothing here is a repair. It only
says which differences are layout and which are music.

It never writes into the project: the files are read once, copied to a temp folder, and everything
runs there. It moves no file times, adds no record lines and does not touch PorySuite's records.
"""
from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass, field

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(_HERE), os.path.join(os.path.dirname(_HERE), "core"), _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _music_fixtures as MF  # noqa: E402

FROM_MID = "what its .mid builds"
FROM_S = "what PorySuite's render of its .s builds"


@dataclass
class SongReport:
    label: str
    verdicts: dict = field(default_factory=dict)      # FROM_MID / FROM_S -> MF.Verdict
    notes: list = field(default_factory=list)

    @property
    def music_differs(self) -> bool:
        return any(v.kind == MF.MUSIC for v in self.verdicts.values())

    @property
    def quiet(self) -> bool:
        return not self.notes and all(v.kind == MF.SAME for v in self.verdicts.values())

    def lines(self) -> list:
        out = [f"{self.label}: {n}" for n in self.notes]
        out += [f"{self.label}: its .s against {how}: {v}"
                for how, v in self.verdicts.items() if v.kind != MF.SAME]
        return out


def song_folder(project_root: str) -> str:
    return os.path.join(project_root, "sound", "songs", "midi")


def song_labels(project_root: str) -> list:
    d = song_folder(project_root)
    return sorted({os.path.splitext(f)[0] for f in os.listdir(d) if f.endswith((".s", ".mid"))})


def report(project_root: str, labels=None) -> list:
    """A SongReport for each of *labels* (default: every song). Anything that goes wrong with one
    song becomes a note on that song; this never raises because of what a song holds."""
    from core.sound.midi_ownership import is_placeholder_mid
    from core.sound.safe_song_save import render_s_with_mid2agb
    src = song_folder(project_root)
    out = []
    with tempfile.TemporaryDirectory(prefix="music_report_") as tmp:
        root = os.path.join(tmp, "game")
        midi = MF.empty_project(root, MF.read(os.path.join(src, "midi.cfg")))
        for label in (song_labels(project_root) if labels is None else labels):
            rep = SongReport(label)
            out.append(rep)
            here = {}
            for ext in (".s", ".mid"):
                path = os.path.join(src, label + ext)
                if os.path.isfile(path):
                    here[ext] = os.path.join(midi, label + ext)
                    MF.write(here[ext], MF.read(path))
            if ".s" not in here:
                rep.notes.append("has no .s yet (the next build writes it)")
                continue
            text = MF.read_s(here[".s"])
            if ".mid" not in here or is_placeholder_mid(here[".mid"]):
                rep.notes.append("its music is only in the .s")
                here.pop(".mid", None)
            for how in ((FROM_MID, FROM_S) if ".mid" in here else (FROM_S,)):
                try:
                    built = (render_s_with_mid2agb(root, label, MF.read(here[".mid"]))
                             if how == FROM_MID else MF.rebuild_from_s(root, label, here[".s"]))
                    rep.verdicts[how] = MF.judge(text, built, label)
                except Exception as exc:
                    rep.notes.append(f"could not be compared with {how}: {exc}")
    return out


def summary(reports: list) -> list:
    """The report as lines of text: music first, then layout, then the count."""
    out = []
    for title, pick in (("The .mid and .s hold DIFFERENT MUSIC (normal while composing):",
                         lambda r: r.music_differs),
                        ("Written differently, plays the same:",
                         lambda r: not r.music_differs and not r.quiet and r.verdicts),
                        ("Not compared:", lambda r: not r.verdicts)):
        rows = [line for r in reports if pick(r) for line in r.lines()]
        if rows:
            out += [title] + ["  " + line for line in rows]
    out.append(f"{len(reports)} song(s) read, {sum(r.quiet for r in reports)} with nothing to "
               f"report. Nothing was changed.")
    return out


def main(argv) -> int:
    if not MF.mid2agb() or not os.path.isfile(os.path.join(song_folder(MF.GAME), "midi.cfg")):
        print("needs the pokefirered project with a built tools/mid2agb")
        return 2
    print("\n".join(summary(report(MF.GAME, argv or None))))
    return 0                    # a difference is information, never an error


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="music_report_state_") as _state:
        os.environ["PORYSUITE_STATE_DIR"] = _state      # no logs or caches beside the app
        _code = main(sys.argv[1:])
        import logging
        logging.shutdown()
    sys.exit(_code)
