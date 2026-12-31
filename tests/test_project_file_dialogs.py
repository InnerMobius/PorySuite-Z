"""ui/project_file_dialogs.py: project file dialogs start in the open project
(or the folder last used there for the same purpose), never in the
application folder, and the memory is kept per project."""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PyQt6.QtWidgets import QFileDialog  # noqa: E402

from ui import project_file_dialogs as pfd  # noqa: E402


@pytest.fixture
def projects(tmp_path, monkeypatch):
    a, b = tmp_path / "game_a", tmp_path / "game_b"
    for p in (a, b):
        p.mkdir()
    monkeypatch.setattr(pfd, "_current_root", "")
    return str(a), str(b), tmp_path


def _capture(monkeypatch, name, result):
    seen = []

    def fake(*args, **kw):
        seen.append(args[2])
        return result
    monkeypatch.setattr(QFileDialog, name, staticmethod(fake))
    return seen


def test_no_project_starts_at_home_never_the_app_folder(projects):
    assert pfd.start_dir("anything") == os.path.expanduser("~")
    assert os.path.abspath(pfd.start_dir("anything")) != _ROOT


def test_first_use_starts_in_the_project_root(projects, monkeypatch):
    a, _b, _t = projects
    pfd.set_current_project(a)
    seen = _capture(monkeypatch, "getSaveFileName", ("", ""))
    pfd.get_save_file_name(None, "t", "species_json", "x.json")
    assert seen == [os.path.join(a, "x.json")]


def test_folder_is_remembered_per_project_and_purpose(projects, monkeypatch):
    a, b, tmp = projects
    elsewhere = tmp / "exports"
    elsewhere.mkdir()
    pfd.set_current_project(a)
    _capture(monkeypatch, "getOpenFileName",
             (str(elsewhere / "f.json"), ""))
    assert pfd.get_open_file_name(None, "t", "species_json") == \
        str(elsewhere / "f.json")
    assert pfd.start_dir("species_json") == str(elsewhere)
    assert pfd.start_dir("cry_wav") == a          # other purpose: untouched
    pfd.set_current_project(b)
    assert pfd.start_dir("species_json") == b     # other project: untouched
    assert pfd.start_dir("species_json", root=a) == str(elsewhere)


def test_cancel_remembers_nothing(projects, monkeypatch):
    a, _b, _t = projects
    pfd.set_current_project(a)
    _capture(monkeypatch, "getOpenFileName", ("", ""))
    assert pfd.get_open_file_name(None, "t", "p") == ""
    assert pfd.start_dir("p") == a


def test_a_vanished_folder_falls_back_to_the_project(projects, monkeypatch):
    a, _b, tmp = projects
    gone = tmp / "gone"
    gone.mkdir()
    pfd.set_current_project(a)
    pfd.remember("p", str(gone / "x.pal"))
    gone.rmdir()
    assert pfd.start_dir("p") == a


def test_directory_and_multi_file_pickers_remember(projects, monkeypatch):
    a, _b, tmp = projects
    pfd.set_current_project(a)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a_, **k: str(tmp)))
    assert pfd.get_existing_directory(None, "t", "dirs") == str(tmp)
    assert pfd.start_dir("dirs") == str(tmp)
    sub = tmp / "frames"
    sub.mkdir()
    _capture(monkeypatch, "getOpenFileNames",
             ([str(sub / "1.png"), str(sub / "2.png")], ""))
    assert len(pfd.get_open_file_names(None, "t", "frames")) == 2
    assert pfd.start_dir("frames") == str(sub)


def test_song_export_starts_in_the_project_and_copies_unchanged(
        projects, monkeypatch):
    """The Sound Editor's .s export only gained a start folder: the copied
    file is byte-identical to the song (music handling is unchanged)."""
    from PyQt6.QtWidgets import QApplication, QMessageBox
    QApplication.instance() or QApplication([])
    from ui.sound_editor_tab import SoundEditorTab
    a, _b, tmp = projects
    midi = os.path.join(a, "sound", "songs", "midi")
    os.makedirs(midi)
    body = b"\t.include \"MPlayDef.s\"\r\n@ any bytes\r\n"
    with open(os.path.join(midi, "mus_route1.s"), "wb") as fh:
        fh.write(body)
    dest = str(tmp / "out.s")
    seen = _capture(monkeypatch, "getSaveFileName", (dest, ""))
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name,
                            staticmethod(lambda *a_, **k: None))

    class _Entry:
        label = "mus_route1"

    class _Tab:
        _project_root = a

    SoundEditorTab._export_song(_Tab(), _Entry())
    assert seen == [os.path.join(os.path.abspath(a), "mus_route1.s")]
    with open(dest, "rb") as fh:
        assert fh.read() == body
    assert pfd.start_dir("song_s_export", root=a) == str(tmp)
