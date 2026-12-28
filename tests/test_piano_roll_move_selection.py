"""Piano Roll: dragging a selection moves it as one block, and no note is lost.

Regression for "select every note and drag them earlier to remove the silence at the start, and
some notes disappear". The canvas clamped each note to tick 0 ON ITS OWN, so a drag that went
further left than the selection's first note piled the leading notes onto tick 0 (identical notes
stacked on top of each other, a quick pickup turned into a chord) while the rest kept moving.
Now the delta is limited for the whole block: its earliest note stops at tick 0 (and its
lowest / highest note at pitch 0 / 127), and every note moves by the same amount.

The drag goes through the canvas's real mouse handlers. Songs are vanilla FireRed songs from the
read-only reference, built into a throwaway project in the test's temp folder.
"""
import os
import shutil
import sys
import types

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

REF_MIDI = os.path.join(r"C:\GBA\READONLYREFERENCE\pokefirered", "sound", "songs", "midi")


def _mid2agb():
    from core.sound.song_compiler import find_mid2agb
    return find_mid2agb(os.path.join(ROOT_DIR, "pokefirered"))


needs_reference = pytest.mark.skipif(
    not (os.path.isfile(os.path.join(REF_MIDI, "midi.cfg")) and _mid2agb()),
    reason="needs the read-only vanilla reference and a built mid2agb")

_WINDOWS: list = []


@pytest.fixture
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QMessageBox
    sys.modules.setdefault("sounddevice", types.SimpleNamespace(OutputStream=None))
    app = QApplication.instance() or QApplication(sys.argv)
    saved = QMessageBox.warning, QMessageBox.question, QMessageBox.information
    warnings: list = []
    QMessageBox.warning = staticmethod(lambda parent, title, text, *a, **k: warnings.append(text))
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    app.warnings = warnings
    yield app
    QMessageBox.warning, QMessageBox.question, QMessageBox.information = saved
    while _WINDOWS:
        win = _WINDOWS.pop()
        win._is_dirty = False
        win.close()
        win.deleteLater()
    app.processEvents()


def _song_window(tmp_path, label):
    """The real Piano Roll window on vanilla *label*, its .mid copied from the reference and its .s
    built by mid2agb, in a throwaway project."""
    from core.sound.safe_song_save import render_s_with_mid2agb
    root = tmp_path / "game"
    midi = root / "sound" / "songs" / "midi"
    midi.mkdir(parents=True)
    (root / "tools" / "mid2agb").mkdir(parents=True)
    shutil.copy2(_mid2agb(), root / "tools" / "mid2agb")
    shutil.copy2(os.path.join(REF_MIDI, "midi.cfg"), midi)
    with open(os.path.join(REF_MIDI, label + ".mid"), "rb") as fh:
        mid = fh.read()
    (midi / (label + ".mid")).write_bytes(mid)
    s_path = str(midi / (label + ".s"))
    with open(s_path, "wb") as fh:
        fh.write(render_s_with_mid2agb(str(root), label, mid).encode("latin-1"))
    return _open(str(root), s_path)


def _open(root, s_path):
    from core.sound.song_parser import parse_song_file
    from ui.piano_roll_window import PianoRollWindow
    song = parse_song_file(s_path)
    song.file_path = s_path
    win = PianoRollWindow(song, project_root=root)
    win._check_outside_change = lambda: None
    _WINDOWS.append(win)
    return win


def _notes(canvas):
    return sorted((n["track"], n["tick"], n["pitch"], n["duration"], n.get("velocity"))
                  for n in canvas.get_notes())


def _drag_selection(canvas, grab, ticks=0, rows=0):
    """Press on note index *grab*, move the mouse *ticks* left/right and *rows* up/down, release:
    the user's drag, through the canvas's own mouse handlers."""
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent

    def event(kind, pos, buttons):
        return QMouseEvent(kind, pos, pos, Qt.MouseButton.LeftButton, buttons,
                           Qt.KeyboardModifier.NoModifier)

    canvas.set_zoom(10.0, canvas.zoom_y())      # wide enough that the press is on the body,
    rect = canvas._note_rect(canvas._notes[grab])   # not on the right-edge resize handle
    assert rect.width() > 2 * 6, "the grabbed note is too narrow to drag by its body"
    start = QPointF(rect.left() + 1, rect.center().y())
    end = QPointF(start.x() + ticks * canvas._tick_width * canvas._zoom_x,
                  start.y() - rows * canvas._note_height * canvas._zoom_y)
    held = Qt.MouseButton.LeftButton
    canvas.mousePressEvent(event(QEvent.Type.MouseButtonPress, start, held))
    canvas.mouseMoveEvent(event(QEvent.Type.MouseMove, end, held))
    canvas.mouseReleaseEvent(event(QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton))


def _latest(canvas):
    """Index of a note that starts last, so a drag to the left has room to overshoot."""
    return max(range(len(canvas._notes)), key=lambda i: canvas._notes[i]["tick"])


@needs_reference
def test_dragging_every_note_past_the_start_keeps_every_note_of_the_victory_theme(qapp, tmp_path):
    """The reported song. Its tracks start at different times (ticks 8 to 104). Select all, then
    drag far past the start: the block stops when its first note reaches tick 0, and every note of
    every track keeps its pitch, length, velocity and its distance from every other note.
    REGRESSION: the old per-note clamp stacked 46 identical notes on tick 0 and moved the notes
    before the grabbed one by less than the rest."""
    win = _song_window(tmp_path, "mus_victory_trainer")
    canvas = win._piano_roll.canvas
    before = _notes(canvas)
    first = min(n[1] for n in before)
    assert first > 0 and len({n[0] for n in before}) > 1, "the song no longer starts with silence"

    canvas.select_all()
    _drag_selection(canvas, _latest(canvas), ticks=-(first + 2000))

    after = _notes(canvas)
    assert len(after) == len(before)
    assert after == sorted((tr, t - first, p, d, v) for tr, t, p, d, v in before), (
        "moving the whole selection did not move every note by the same amount")
    assert win.has_unsaved_changes()


@needs_reference
def test_dragging_a_selection_up_past_the_top_keeps_its_intervals(qapp, tmp_path):
    """The same rule for pitch: the block stops when its highest note reaches 127."""
    win = _song_window(tmp_path, "mus_victory_trainer")
    canvas = win._piano_roll.canvas
    before = _notes(canvas)
    room = 127 - max(n[2] for n in before)
    canvas.set_snap("Free")     # snap lines the grabbed note's start up with the grid; not tested here
    canvas.select_all()
    _drag_selection(canvas, 0, rows=room + 60)
    assert _notes(canvas) == sorted((tr, t, p + room, d, v) for tr, t, p, d, v in before)


@needs_reference
def test_moving_a_whole_song_earlier_saves_and_reopens_with_every_note(qapp, tmp_path):
    """Select all in a multi-track song with silence at the start, drag past the start, Save,
    reopen: every note is there, earlier by exactly the length of the silence."""
    label = "mus_caught_intro"
    win = _song_window(tmp_path, label)
    canvas = win._piano_roll.canvas
    before = _notes(canvas)
    first = min(n[1] for n in before)
    assert first > 0 and len({n[0] for n in before}) > 1, "the song no longer starts with silence"
    expected = sorted((tr, t - first, p, d, v) for tr, t, p, d, v in before)

    canvas.select_all()
    _drag_selection(canvas, _latest(canvas), ticks=-(first + 500))
    assert _notes(canvas) == expected

    del qapp.warnings[:]
    win._btn_save.click()
    assert qapp.warnings == [], qapp.warnings
    assert not win.has_unsaved_changes(), "the save did not complete"

    reopened = _open(win._project_root, win._song.file_path)
    assert _notes(reopened._piano_roll.canvas) == expected
