"""The .s import validator ignores assembler comments (owner-authorized fix,
2026-12-04).

A song exported from a project with Song Build Protection carries PorySuite's
own record on line 1, ``@ song-guard v1 mid=... s=... flags: ...``. The
velocity check read that comment's ``v1`` as a two-digit-short velocity and
refused every such song in "Replace with .s File". These tests pin:

  * the song-guard v1 stamp passes validation;
  * velocity-like text inside comments (``@`` line/inline, ``/* */``, ``#``)
    is ignored;
  * a genuinely malformed velocity command is still rejected, including one
    followed by an inline comment;
  * valid velocity commands are still accepted;
  * a stamped song exported by the Sound Editor and re-imported over another
    song with the real import worker succeeds.

Everything runs in this test's temp folder; the only project files read come
from the read-only reference, copied first.
"""

import hashlib
import os
import shutil
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.sound.song_validator import validate_s_text, validate_s_file  # noqa: E402
from core.sound.song_guard import stamp_line, parse_stamp  # noqa: E402

try:
    from PyQt6.QtWidgets import QApplication
    _QT_OK = True
except Exception:  # pragma: no cover
    _QT_OK = False

_REF = r"C:\GBA\READONLYREFERENCE\pokefirered"


def _song(label: str, vg: str = "voicegroup157", body: str = "",
          velocity: str = "v100") -> str:
    """A small, valid M4A song in mid2agb's layout."""
    return (
        '\t.include "MPlayDef.s"\n\n'
        f'\t.equ\t{label}_grp, {vg}\n'
        f'\t.equ\t{label}_pri, 0\n'
        f'\t.equ\t{label}_rev, reverb_set+50\n'
        f'\t.equ\t{label}_mvl, 100\n'
        f'\t.equ\t{label}_key, 0\n'
        f'\t.equ\t{label}_tbs, 1\n\n'
        '\t.section .rodata\n'
        f'\t.global\t{label}\n'
        '\t.align\t2\n\n'
        '@**************** Track 1 (Midi-Chn.1) ****************@\n\n'
        f'{label}_1:\n'
        f'\t.byte\tKEYSH , {label}_key+0\n'
        '@ 000   ----------------------------------------\n'
        f'\t.byte\tTEMPO , 100*{label}_tbs/2\n'
        '\t.byte\t\tVOICE , 0\n'
        f'\t.byte\t\tVOL   , 100*{label}_mvl/mxv\n'
        f'\t.byte\t\tN07   , Gn3 , {velocity}\n'
        '\t.byte\tW08\n'
        '\t.byte\t\tN07   , An3 , v064\n'
        '\t.byte\tW08\n'
        f'{body}'
        '\t.byte\tFINE\n\n'
        '@******************************************************@\n'
        '\t.align\t2\n\n'
        f'{label}:\n'
        '\t.byte\t1\t@ NumTrks\n'
        '\t.byte\t0\t@ NumBlks\n'
        f'\t.byte\t{label}_pri\t@ Priority\n'
        f'\t.byte\t{label}_rev\t@ Reverb.\n\n'
        f'\t.word\t{label}_grp\n\n'
        f'\t.word\t{label}_1\n\n'
        '\t.end\n'
    )


def _stamped(label: str, **kw) -> str:
    body = _song(label, **kw)
    sha = hashlib.sha1(b"stand-in mid").hexdigest()
    return stamp_line(sha, "-", "-E -G157 -R50 -V100") + "\n" + body


def _velocity_errors(text: str, label: str) -> list[str]:
    return [e for e in validate_s_text(text, label) if "velocity" in e]


# ── The stamp ───────────────────────────────────────────────────────────────

def test_song_guard_v1_stamp_passes_validation():
    text = _stamped("mus_test")
    assert parse_stamp(text.encode()) is not None, "test must use the real stamp"
    assert text.startswith("@ song-guard v1 ")
    assert validate_s_text(text, "mus_test") == []


def test_stamp_line_is_left_unchanged_by_validation():
    text = _stamped("mus_test")
    before = text
    validate_s_text(text, "mus_test")
    assert text == before


# ── Comments ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("comment", [
    "@ v1 velocity notes v53 v7\n",                         # whole-line @
    "\t.byte\tW04\t@ was v53 before the fix\n",             # inline @
    "\t.byte\tW04\t/* v53 */\n",                            # inline block
    "/* block comment\n   v1 v22 v9\n*/\n",                 # multi-line block
    "# v12 preprocessor-style line comment\n",              # leading #
])
def test_velocity_like_text_in_comments_is_ignored(comment):
    text = _song("mus_test", body=comment)
    assert _velocity_errors(text, "mus_test") == []


# ── Real velocities ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["v53", "v1", "v0064"])
def test_malformed_velocity_command_still_rejected(bad):
    errs = _velocity_errors(_song("mus_test", velocity=bad), "mus_test")
    assert len(errs) == 1 and f"'{bad}'" in errs[0]


def test_malformed_velocity_before_an_inline_comment_still_rejected():
    body = "\t.byte\t\tN07   , Cn3 , v53\t@ v100 in a comment\n"
    errs = _velocity_errors(_song("mus_test", body=body), "mus_test")
    assert len(errs) == 1 and "'v53'" in errs[0]


def test_malformed_velocity_after_a_closed_block_comment_still_rejected():
    body = "\t.byte\t/* v100 */ N07 , Cn3 , v9\n"
    errs = _velocity_errors(_song("mus_test", body=body), "mus_test")
    assert len(errs) == 1 and "'v9'" in errs[0]


def test_malformed_velocity_in_a_stamped_song_still_rejected():
    errs = _velocity_errors(_stamped("mus_test", velocity="v53"), "mus_test")
    assert len(errs) == 1 and "'v53'" in errs[0] and "line 1" not in errs[0]


@pytest.mark.parametrize("good", ["v000", "v001", "v064", "v100", "v127"])
def test_valid_velocity_commands_accepted(good):
    body = f"\t.byte\t\tN07   , Cn3 , {good}\t@ inline note\n"
    assert validate_s_text(_song("mus_test", body=body, velocity=good),
                           "mus_test") == []


def test_at_sign_inside_a_quoted_string_is_not_a_comment():
    text = _song("mus_test").replace(
        '.include "MPlayDef.s"', '.include "MPlay@Def.s"  @ v1')
    assert _velocity_errors(text, "mus_test") == []
    # The quoted part is still code: a velocity after the string is checked.
    text2 = _song("mus_test").replace(
        '.include "MPlayDef.s"', '.include "a@b" ; .byte v5')
    assert any("'v5'" in e for e in _velocity_errors(text2, "mus_test"))


# ── Export from the Sound Editor, re-import with the real worker ────────────

def _mini_project(root: str) -> None:
    """A temp project holding just what the .s import reads, copied from the
    read-only reference (never written there)."""
    snd = os.path.join(root, "sound")
    midi = os.path.join(snd, "songs", "midi")
    os.makedirs(midi)
    for name in ("MPlayDef.s", "voice_groups.inc", "keysplit_tables.inc"):
        src = os.path.join(_REF, "sound", name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(snd, name))
    for name in ("midi.cfg", "mus_vs_wild.mid"):
        shutil.copyfile(os.path.join(_REF, "sound", "songs", "midi", name),
                        os.path.join(midi, name))


@pytest.mark.skipif(not _QT_OK, reason="PyQt6 unavailable")
@pytest.mark.skipif(not os.path.isdir(_REF), reason="needs the read-only reference")
def test_export_and_reimport_of_a_stamped_song_succeeds(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    from ui.sound_editor_tab import SoundEditorTab
    from ui.dialogs.s_file_import_dialog import _SImportWorker

    proj = str(tmp_path / "project")
    _mini_project(proj)
    midi = os.path.join(proj, "sound", "songs", "midi")

    # The project's own stamped song, and the song it will replace.
    src_label = "mus_route1"
    with open(os.path.join(midi, src_label + ".s"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write(_stamped(src_label))
    vs_wild_before = _song("mus_vs_wild", velocity="v090")
    with open(os.path.join(midi, "mus_vs_wild.s"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write(vs_wild_before)

    # 1. Export through the Sound Editor's own Export .s File code.
    out_dir = tmp_path / "exported"
    out_dir.mkdir()
    exported = str(out_dir / (src_label + ".s"))
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (exported, "")))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: None))

    class _Entry:
        label = src_label

    class _Tab:
        _project_root = proj

    SoundEditorTab._export_song(_Tab(), _Entry())
    with open(exported, encoding="utf-8") as f:
        exported_text = f.read()
    assert exported_text.startswith("@ song-guard v1 "), "export kept the stamp"
    assert validate_s_file(exported, proj) == []

    # 2. Re-import it over Vs Wild with the real import worker (replace mode).
    w = _SImportWorker(proj, exported, "MUS_VS_WILD", "mus_vs_wild", 1,
                       "voicegroup157", "voicegroup157", 50, 100, 0,
                       overwrite=True, skip_registration=True)
    res = []
    w.finished.connect(lambda ok, path, err: res.append((ok, path, err)))
    w.run()

    assert res, "worker reported nothing"
    ok, path, err = res[0]
    assert ok, f"re-import refused: {err}"
    with open(os.path.join(midi, "mus_vs_wild.s"), encoding="utf-8") as f:
        new_text = f.read()
    assert new_text != vs_wild_before, "Vs Wild was not replaced"
    assert "mus_vs_wild_grp" in new_text and "mus_route1" not in new_text
