"""The Cry tab changes the one cry it was asked to change, and nothing else.

Everything runs on a small copy of the vanilla reference's sound files:

* looking at cries, and saving with nothing changed, writes nothing;
* an edit touches that cry's own file, its own path line and its own table
  row - other cries, comments, CRLF and non-UTF-8 bytes keep their bytes;
* a hand-made cry file is copied before it is replaced;
* a save that fails puts every file back and keeps the change waiting;
* any ordinary .wav can be imported, and the previewed sound and the listed
  size are exactly what the project's own converter makes.
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core import cry_data  # noqa: E402
from core.cry_codec import (  # noqa: E402
    STEPS, CryAudioError, CrySettings, EngineParams, build, dpcm_best,
    dpcm_greedy, read_wav, wav_from_float)
from core.cry_data import CRIES, PLAIN_CRIES, SOURCES, CryProject  # noqa: E402
from ui.cry_tab import _CLEAN_SS, _USE, CryTab  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

FILES = [
    "Makefile", "audio_rules.mk", "sound/cry_tables.inc",
    "sound/direct_sound_data.inc", "asm/macros/music_voice.inc", "src/m4a.c",
    "src/sound.c", "src/pokemon.c", "src/data/pokemon/cry_ids.h",
    "include/constants/species.h", "include/constants/hoenn_cries.h",
    "include/constants/sound.h",
]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "game"
    for rel in FILES:
        if os.path.isfile(os.path.join(REF, rel)):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(os.path.join(REF, rel), root / rel)
    (root / CRIES).mkdir(parents=True)
    for name in os.listdir(os.path.join(REF, CRIES)):
        if name.endswith(".wav"):
            shutil.copy(os.path.join(REF, CRIES, name), root / CRIES / name)
    return root


def snapshot(root):
    return {os.path.relpath(os.path.join(d, f), root).replace("\\", "/"):
            open(os.path.join(d, f), "rb").read()
            for d, _, fs in os.walk(root) for f in fs}


def changed(before, after):
    return {k for k in before.keys() | after.keys()
            if before.get(k) != after.get(k)}


def make_wav(path, rate=44100, channels=2, bits=16, seconds=0.5, tag=1):
    n = int(rate * seconds)
    x = 0.5 * np.sin(2 * np.pi * 440 * np.arange(n) / rate)
    x = np.repeat(x[:, None], channels, axis=1).reshape(-1)
    if tag == 3:
        raw = x.astype("<f4").tobytes()
    elif bits == 8:
        raw = (x * 127 + 128).astype(np.uint8).tobytes()
    elif bits == 24:
        v = (x * 8388607).astype("<i4")
        raw = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    else:
        raw = (x * (2 ** (bits - 1) - 1)).astype(f"<i{bits // 8}").tobytes()
    a = channels * bits // 8
    with open(path, "wb") as fh:
        fh.write(b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVEfmt "
                 + struct.pack("<IHHIIHH", 16, tag, channels, rate, rate * a,
                               a, bits)
                 + b"data" + struct.pack("<I", len(raw)) + raw)
    return str(path)


def open_tab(root, species="SPECIES_PIDGEY"):
    tab = CryTab()
    tab.load(str(root))
    tab.load_species(species)
    tab.show()
    finish(tab)
    return tab


def finish(tab):
    tab._flush_settings()
    while tab._worker.isActive():
        tab._build_next()


def use(tab, compressed, rate=None):
    i = next(i for i, s in enumerate(tab._rows) if s.compressed == compressed
             and (rate is None or s.rate == rate))
    tab._on_use_row(i)
    return tab._builds[i]


# ── reading ──

def test_stock_lookup(project):
    p = CryProject(str(project))
    assert not p.unsupported
    for s in ("BULBASAUR", "NIDORAN_F", "MR_MIME", "TREECKO", "CHIMECHO"):
        link = p.link("SPECIES_" + s)
        assert link.own and link.played == link.own, s
    assert p.link("SPECIES_OLD_UNOWN_C").own is None


def test_shifted_lookup_is_reported(project):
    path = project / "src/pokemon.c"
    text = path.read_text(encoding="utf-8")
    at = text.index("{", text.index("SpeciesToCryId(u16 species)\n{"))
    path.write_text(text[:at + 1] + "\n    if (species == SPECIES_PIDGEY - 1)"
                    " return SPECIES_RATTATA - 1;" + text[at + 1:],
                    encoding="utf-8")
    link = CryProject(str(project)).link("SPECIES_PIDGEY")
    assert (link.own, link.played) == ("Cry_Pidgey", "Cry_Rattata")


def test_unreadable_lookup_is_not_guessed(project):
    path = project / "src/pokemon.c"
    text = path.read_text(encoding="utf-8")
    at = text.index("{", text.index("SpeciesToCryId(u16 species)\n{"))
    path.write_text(text[:at + 1] + "\n    DoSomething();" + text[at + 1:],
                    encoding="utf-8")
    link = CryProject(str(project)).link("SPECIES_PIDGEY")
    assert link.problem == "unknown" and link.played is None
    assert link.own == "Cry_Pidgey"


def test_a_form_uses_the_cry_of_its_base(project):
    """An added form has no row in the cry table. The page follows the form
    tables when the game's code does, and says so when a placeholder plays."""
    def write(rel, text):
        path = project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    species_h = project / "include/constants/species.h"
    species_h.write_text(
        species_h.read_text(encoding="utf-8").replace(
            "#define NUM_SPECIES SPECIES_EGG",
            "#define NUM_SPECIES SPECIES_EGG\n"
            "#define SPECIES_PIDGEY_SKY (NUM_SPECIES + 40)\n", 1),
        encoding="utf-8")
    write("src/data/pokemon/form_species_tables.h",
          "static const u16 sPidgeyForms[] = {\n    SPECIES_PIDGEY,\n"
          "    SPECIES_PIDGEY_SKY,\n    FORM_SPECIES_END,\n};\n")
    write("src/data/pokemon/species_info.h", "".join(
        f"    [SPECIES_{s}] =\n    {{\n"
        "        .formSpeciesIdTable = sPidgeyForms,\n    },\n"
        for s in ("PIDGEY", "PIDGEY_SKY")))
    pokemon = project / "src/pokemon.c"
    stock = pokemon.read_text(encoding="utf-8")
    at = stock.index("{", stock.index("SpeciesToCryId(u16 species)\n{")) + 1

    def page(code):
        pokemon.write_text(stock[:at] + code + stock[at:], encoding="utf-8")
        link = CryProject(str(project)).link("SPECIES_PIDGEY_SKY")
        tab = open_tab(project, "SPECIES_PIDGEY_SKY")
        assert not tab._edit_box.isEnabled()
        return link, tab._warn_lbl.text()

    link, text = page("\n    if (species >= NUM_SPECIES)\n        species = "
                      "GetFormSpeciesId(species + 1, 0) - 1;\n")
    assert (link.own, link.played) == (None, "Cry_Pidgey")
    assert "form of Pidgey" in text
    own = CryProject(str(project)).link("SPECIES_PIDGEY")
    assert own.own == own.played == "Cry_Pidgey"

    for rel in ("sound/cry_tables.inc", "sound/direct_sound_data.inc"):
        write(rel, (project / rel).read_text(encoding="utf-8").replace(
            "Cry_Chimecho", "Cry_Dummy"))
    link, text = page("\n    if (species >= NUM_SPECIES)\n"
                      "        return CRY_CHIMECHO;\n")
    assert link.placeholder and "placeholder sound (Cry_Dummy)" in text


def test_each_species_shows_only_its_own_cry(project):
    tab = open_tab(project, "SPECIES_PIDGEY")
    assert "pidgey.wav" in tab._now_lbl.text()
    tab.load_species("SPECIES_OLD_UNOWN_C")
    assert ".wav" not in tab._now_lbl.text()
    assert not tab._play_now.isEnabled() and not tab._edit_box.isEnabled()


# ── saving ──

def test_looking_and_saving_untouched_writes_nothing(project):
    before = snapshot(project)
    fired = []
    tab = open_tab(project)
    tab.modified.connect(lambda: fired.append(1))
    for s in ("SPECIES_RATTATA", "SPECIES_UNOWN", "SPECIES_EGG", ""):
        tab.load_species(s)
        finish(tab)
    assert tab.flush_to_disk() == (0, [])
    assert not fired and not tab.has_unsaved_changes()
    assert snapshot(project) == before


def test_edit_changes_only_that_cry(project, tmp_path):
    inc = project / "sound/direct_sound_data.inc"
    table = project / "sound/cry_tables.inc"
    inc.write_bytes(b"@ caf\xe9 \xff\n" + inc.read_bytes())
    table.write_bytes(table.read_bytes().replace(
        b"\tcry Cry_Pidgey\n", b"\tcry Cry_Pidgey @ mine\n").replace(
        b"\n", b"\r\n"))
    before = snapshot(project)
    tab = open_tab(project)
    assert tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    b = use(tab, False)
    assert snapshot(project) == before, "nothing is written before Save"
    assert tab.flush_to_disk() == (1, [])
    after = snapshot(project)
    assert changed(before, after) == {
        "sound/direct_sound_data.inc", "sound/cry_tables.inc",
        f"{PLAIN_CRIES}/pidgey.wav", f"{SOURCES}/pidgey.wav",
        f"{SOURCES}/pidgey.json"}
    for rel, old, new in (
            ("sound/direct_sound_data.inc", b'cries/pidgey.bin"',
             b'uncompressed/cries/pidgey.bin"'),
            ("sound/cry_tables.inc", b"\tcry Cry_Pidgey @ mine\r\n",
             b"\tvoice_directsound 60, 0, Cry_Pidgey, 255, 0, 255, 0 @ mine"
             b"\r\n")):
        assert before[rel].count(old) == 1
        assert after[rel] == before[rel].replace(old, new)
    assert after[f"{PLAIN_CRIES}/pidgey.wav"] == b.wav()
    assert after[f"{SOURCES}/pidgey.wav"] == (tmp_path / "new.wav"
                                              ).read_bytes()
    # ...and back to compressed puts both lists back byte for byte.
    finish(tab)
    use(tab, True)
    assert tab.flush_to_disk() == (1, [])
    final = snapshot(project)
    for rel in ("sound/direct_sound_data.inc", "sound/cry_tables.inc"):
        assert final[rel] == before[rel]


def test_replaced_file_is_kept_once(project, tmp_path):
    old = (project / CRIES / "pidgey.wav").read_bytes()
    tab = open_tab(project)
    for n in (330, 550):
        tab.import_file(make_wav(tmp_path / f"{n}.wav", seconds=n / 1000))
        assert tab.flush_to_disk() == (1, [])
    kept = [n for n in os.listdir(project / SOURCES) if "replaced" in n]
    blobs = [(project / SOURCES / n).read_bytes() for n in sorted(kept)]
    assert blobs[0] == old
    # The second import replaced the first import's kept source: also kept.
    assert blobs[1:] == [(tmp_path / "330.wav").read_bytes()]


def test_page_says_what_is_kept(project, tmp_path):
    src = make_wav(tmp_path / "new.wav")
    size = f"{os.path.getsize(src):,} bytes"
    tab = open_tab(project)
    assert tab._kept_lbl.text().startswith("Saving a change also keeps")
    assert SOURCES not in tab._total_lbl.text()
    tab.import_file(src)
    finish(tab)
    use(tab, True, 8000)
    assert tab._kept_lbl.text().startswith("Saving a change also keeps")
    assert size in tab._kept_lbl.text()
    tab.flush_to_disk()
    tab = open_tab(project)
    assert f"{SOURCES}/pidgey.wav ({size}" in tab._kept_lbl.text()
    kept = list((project / SOURCES).glob("*.wav"))
    assert f"{len(kept)} sounds" in tab._total_lbl.text()
    # The bigger versions are still there, made from the untouched original.
    assert max(s.rate for s in tab._rows) > 8000
    assert tab._source == open(src, "rb").read()
    tab.load_species("SPECIES_RATTATA")
    assert tab._kept_lbl.text().startswith("Saving a change also keeps")


def test_source_and_settings_come_back(project, tmp_path):
    src = make_wav(tmp_path / "new.wav")
    tab = open_tab(project)
    tab.import_file(src)
    tab._gain.setValue(3.5)
    finish(tab)
    tab.flush_to_disk()
    note = project / SOURCES / "pidgey.json"
    data = json.loads(note.read_text())
    data["someone_elses_key"] = {"a": 1}
    data["settings"]["later_version"] = 7
    note.write_text(json.dumps(data))
    tab = open_tab(project)
    assert tab._source == open(src, "rb").read()
    assert tab._gain.value() == 3.5 and not tab.has_unsaved_changes()
    tab._gain.setValue(1.0)
    tab.flush_to_disk()
    data = json.loads(note.read_text())
    assert data["someone_elses_key"] == {"a": 1}
    assert data["settings"]["later_version"] == 7
    # A file changed elsewhere wins over the remembered source.
    shutil.copy(project / CRIES / "rattata.wav", project / CRIES / "pidgey.wav")
    tab = open_tab(project)
    assert tab._source == (project / CRIES / "rattata.wav").read_bytes()
    assert tab._note_lbl.text()


def test_wrong_file_link_never_overwrites_the_other_cry(project, tmp_path, monkeypatch):
    inc = project / "sound/direct_sound_data.inc"
    inc.write_bytes(inc.read_bytes().replace(b"cries/pidgey.bin",
                                             b"cries/rattata.bin"))
    before = snapshot(project)
    tab = open_tab(project)
    assert "rattata.wav" in tab._warn_lbl.text()
    assert tab._own_btn.text() == "Use pidgey.wav"
    import ui.cry_tab as mod
    monkeypatch.setattr(mod.ImportOptions, "exec",
                        lambda d: mod.QDialog.DialogCode.Accepted)
    tab._own_btn.click()
    assert tab.flush_to_disk() == (1, [])
    after = snapshot(project)
    assert after[f"{CRIES}/rattata.wav"] == before[f"{CRIES}/rattata.wav"]
    assert b"cries/pidgey.bin" in after["sound/direct_sound_data.inc"]


def test_failed_save_restores_files_and_keeps_the_change(
        project, tmp_path, monkeypatch):
    before = snapshot(project)
    tab = open_tab(project)
    tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    use(tab, False)
    real, calls = os.replace, []

    def failing(a, b):
        calls.append(b)
        if len(calls) == 3:
            raise PermissionError("in use")
        return real(a, b)

    monkeypatch.setattr(cry_data.os, "replace", failing)
    ok, errs = tab.flush_to_disk()
    monkeypatch.undo()
    assert ok == 0 and len(errs) == 1 and "SPECIES_PIDGEY" in errs[0]
    assert snapshot(project) == before
    tab.load(str(project), keep_edits=True)
    assert tab.has_unsaved_changes()
    assert tab.flush_to_disk() == (1, [])


def test_refresh_forgets_everything(project, tmp_path):
    tab = open_tab(project)
    tab.import_file(make_wav(tmp_path / "new.wav"))
    tab._gain.setValue(5)
    tab.load(str(project))
    finish(tab)
    assert not tab.has_unsaved_changes()
    assert tab._gain.value() == 0 and tab._edit_box.styleSheet() == _CLEAN_SS


def test_changes_to_two_species_stay_apart(project, tmp_path):
    tab = open_tab(project)
    tab.import_file(make_wav(tmp_path / "a.wav"))
    tab.load_species("SPECIES_RATTATA")
    finish(tab)
    assert "rattata.wav" in tab._src_lbl.text()
    tab._gain.setValue(-2)
    tab.load_species("SPECIES_PIDGEY")
    assert "a.wav" in tab._src_lbl.text()
    assert sorted(tab._edits) == ["Cry_Pidgey", "Cry_Rattata"]
    tab._on_undo()
    assert list(tab._edits) == ["Cry_Rattata"]


# ── sound ──

@pytest.mark.parametrize("kw", [
    dict(bits=8, channels=1, rate=11025), dict(bits=16), dict(bits=24),
    dict(bits=32, rate=48000), dict(bits=32, tag=3), dict(channels=6)])
def test_ordinary_wavs_import(tmp_path, kw):
    x, info = read_wav(open(make_wav(tmp_path / "x.wav", **kw), "rb").read())
    assert abs(info.seconds - 0.5) < 0.001 and abs(np.abs(x).max() - .5) < .01
    b = build(x, info.rate, CrySettings(rate=10512, compressed=False),
              EngineParams())
    assert b.noise_db > 25 and b.highs == 1.0


def test_bad_files_are_refused_and_change_nothing(project, tmp_path,
                                                  monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda *a, **k: said.append(a[-1]))
    tab = open_tab(project)
    for blob in (b"", b"ID3 not a wav", b"RIFF\0\0\0\0WAVE"):
        (tmp_path / "bad.wav").write_bytes(blob)
        with pytest.raises(CryAudioError):
            read_wav(blob)
        assert not tab.import_file(str(tmp_path / "bad.wav"))
    assert len(said) == 3 and not tab.has_unsaved_changes()


def test_best_search_beats_or_matches_the_plain_one():
    s = np.random.default_rng(1).integers(-128, 128, 1000)
    best, plain = dpcm_best(s), dpcm_greedy(s)
    assert np.square(best - s).sum() <= np.square(plain - s).sum()
    assert (dpcm_greedy(best) == best).all()


def _tool():
    for base in (REF, os.path.join(_ROOT, "pokefirered")):
        for ext in (".exe", ""):
            p = os.path.join(base, "tools", "wav2agb", "wav2agb" + ext)
            if os.path.isfile(p):
                return p
    return None


@pytest.mark.skipif(_tool() is None, reason="wav2agb is not built")
@pytest.mark.parametrize("compressed", [True, False])
@pytest.mark.parametrize("seconds", [0.1, 0.5, 0.50011])
def test_preview_and_size_match_the_real_converter(tmp_path, compressed,
                                                   seconds):
    tool = shutil.copy(_tool(), tmp_path)
    x, info = read_wav(open(make_wav(tmp_path / "x.wav", seconds=seconds),
                            "rb").read())
    b = build(x, info.rate, CrySettings(compressed=compressed),
              EngineParams())
    (tmp_path / "in.wav").write_bytes(b.wav())
    flags = ["-c", "-l", "1", "--no-pad"] if compressed else []
    subprocess.run([tool, "-b", *flags, "in.wav", "out.bin"], cwd=tmp_path,
                   check=True, capture_output=True)
    out = (tmp_path / "out.bin").read_bytes()
    assert (len(out) + 3) & ~3 == b.size
    body = out[16:]
    if not compressed:
        got = np.frombuffer(body, np.int8)[:len(b.samples)]
    else:
        vals = []
        for k in range(0, len(body), 33):
            z = body[k:k + 33]
            v = struct.unpack("b", z[:1])[0]
            vals.append(v)
            steps = [n for c in z[1:] for n in (c >> 4, c & 15)][1:]
            for n in steps:
                v += int(STEPS[n])
                vals.append(v)
        got = np.array(vals[:len(b.samples)])
    assert (got == b.samples).all()


# ── the rest of the app ──

def test_play_cry_sounds_like_the_cry_tab(project, tmp_path, monkeypatch):
    """Every Play Cry button plays what Play on the Cry tab plays, also
    after a save moved the file."""
    from ui import audio_player
    player = audio_player.AudioPlayer()
    player.set_project_root(str(project))
    heard = []
    monkeypatch.setattr(player, "play_wav_bytes", heard.append)
    monkeypatch.setattr(audio_player, "get_audio_player", lambda: player)

    def both(tab):
        heard.clear()
        assert player.play_cry("SPECIES_PIDGEY")
        tab._on_play_now()
        assert len(heard) == 2 and heard[0] == heard[1]
        return heard[0]

    tab = open_tab(project)
    first = both(tab)
    tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    use(tab, False)
    tab.flush_to_disk()
    assert (project / PLAIN_CRIES / "pidgey.wav").is_file()
    assert both(tab) != first
    assert not player.play_cry("SPECIES_NOT_THERE")


def test_the_player_gets_silence_to_lose_instead_of_sound(monkeypatch):
    """Qt stops a sound ~40 ms early, so a 91 ms cry lost its second half."""
    from ui import audio_player
    rate = 48000
    cry = np.sin(np.arange(int(rate * 0.09)) * 0.1) * 0.5
    given = []
    player = audio_player.AudioPlayer()
    monkeypatch.setattr(player, "_player", SimpleNamespace(
        stop=lambda: None, play=lambda: None,
        setSourceDevice=lambda dev, _: given.append(bytes(dev.data()))))
    player.play_wav_bytes(wav_from_float(cry, rate))
    out, info = read_wav(given[0])
    start = int(0.1 * rate)
    assert info.rate == rate
    assert np.abs(out[start:start + len(cry)] - cry).max() < 1e-3
    assert not out[:start].any() and not out[start + len(cry):].any()
    assert len(out) - start - len(cry) >= 0.2 * rate
    assert audio_player.with_room(b"not a wav") == b"not a wav"


def test_picking_a_species_plays_its_cry(tmp_path):
    """Only a pick by the user plays it, once, and only while switched on."""
    from types import SimpleNamespace
    from PyQt6.QtCore import Qt, QTimer
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import (QCheckBox, QLineEdit, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout, QWidget)
    from ui.mainwindow import MainWindow
    top = QWidget()
    tree, other = QTreeWidget(), QLineEdit()
    box = QVBoxLayout(top)
    box.addWidget(tree)
    box.addWidget(other)
    for n in "abcde":
        tree.addTopLevelItem(QTreeWidgetItem([n]))
    played = []
    win = SimpleNamespace(ui=SimpleNamespace(tree_pokemon=tree),
                          _cry_on_select=QCheckBox(),
                          _cry_select_timer=QTimer())
    win._cry_on_select.setChecked(True)
    win._cry_select_timer.setSingleShot(True)
    win._cry_select_timer.setInterval(30)
    win._cry_select_timer.timeout.connect(
        lambda: played.append(tree.currentItem().text(0)))
    tree.itemSelectionChanged.connect(
        lambda: MainWindow._on_species_picked(win))
    top.show()
    top.activateWindow()
    QTest.qWaitForWindowActive(top)

    def click(i):
        spot = tree.visualItemRect(tree.topLevelItem(i)).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=spot)

    other.setFocus()
    tree.setCurrentItem(tree.topLevelItem(4))  # the app, not the user
    QTest.qWait(80)
    assert played == []
    tree.setFocus()
    click(0)
    QTest.qWait(80)
    assert played == ["a"]
    for _ in range(3):  # a held arrow key plays only where it stops
        QTest.keyClick(tree, Qt.Key.Key_Down)
    QTest.qWait(80)
    assert played == ["a", "d"]
    win._cry_on_select.setChecked(False)
    click(1)
    QTest.qWait(80)
    assert played == ["a", "d"]
    top.close()


_WINDOW_CHILD = r"""
import os, sys
root = sys.argv[1]
sys.path[:0] = [root, os.path.join(root, "core"), os.path.join(root, "ui")]
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QTreeWidgetItem
app = QApplication([])
from ui.mainwindow import MainWindow
from eventide.mainwindow import EventideMainWindow
from ui.unified_mainwindow import UnifiedMainWindow
editor = MainWindow()
editor.update_tree_pokemon = lambda: None  # no project is open
played = []
editor._play_cry_of_current_species = lambda: played.append(
    tree.currentItem().text(0))
window = UnifiedMainWindow()
window.setup_pages(editor, EventideMainWindow())
tree = editor.ui.tree_pokemon
for n in "abc":
    tree.addTopLevelItem(QTreeWidgetItem([n]))
window.show()
window.activateWindow()
QTest.qWaitForWindowActive(window)
for i in (1, 2):
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                     pos=tree.visualItemRect(tree.topLevelItem(i)).center())
    QTest.qWait(400)
print("PLAYED", played, flush=True)
os._exit(0)
"""


def test_picking_a_species_plays_its_cry_in_the_whole_app_window():
    """The app window drops every listener of the species list when it adopts
    the editor, so the editor on its own proves nothing about this. A child
    process, because two full windows in one process are not safe."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = subprocess.run([sys.executable, "-c", _WINDOW_CHILD, root],
                         capture_output=True, text=True, timeout=180,
                         env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    assert "PLAYED ['b', 'c']" in run.stdout, run.stdout + run.stderr[-3000:]


def test_sound_editor_does_not_list_uncompressed_cries(project, tmp_path):
    from core.sound.sample_loader import load_sample_data
    tab = open_tab(project)
    tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    use(tab, False)
    tab.flush_to_disk()
    data = load_sample_data(str(project), load_pcm=False)
    assert "Cry_Pidgey" not in data.direct_sound


def test_high_sounds_kept_ignores_false_ones():
    """A 3 kHz tone cannot exist at 5 kHz; what is heard there is not it."""
    x = 0.5 * np.sin(2 * np.pi * np.array([[400], [3000]])
                     * np.arange(8000) / 13379).sum(axis=0) * 0.9
    got = [build(x, 13379, CrySettings(rate=r, compressed=False),
                 EngineParams()).highs for r in (13379, 8000, 5351)]
    assert got[0] > 0.98 and got[0] > got[1] > 0.3 and got[2] < 0.05


def test_playing_and_choosing_move_nothing(project):
    from PyQt6.QtWidgets import QWidget
    tab = open_tab(project)
    tab.resize(1100, 700)
    played = []
    tab._play = lambda *a: played.append(a)

    def look():
        _APP.processEvents()
        return [(type(w).__name__, w.geometry())
                for w in tab.findChildren(QWidget) if w.isVisible()]

    for _ in range(4):  # the resize above takes a few passes to settle
        look()
    before, texts = look(), [tab._table.item(i, 3).text()
                             for i in range(len(tab._rows))]
    tab._table.cellWidget(1, 0).click()
    assert len(played) == 1 and look() == before
    assert not tab.has_unsaved_changes()
    tab._table.cellWidget(1, _USE).click()
    assert tab.has_unsaved_changes() and look() == before
    assert texts == [tab._table.item(i, 3).text()
                     for i in range(len(tab._rows))]


def test_badge_tells_stock_cries_from_replaced_ones(project, tmp_path):
    for name in os.listdir(project / CRIES):
        assert read_wav((project / CRIES / name).read_bytes())[1].stock, name
    tab = open_tab(project, "SPECIES_ABRA")

    def shown(species):
        tab.load_species(species)
        finish(tab)
        return tab._badge.text(), tab._origin_lbl.text()

    assert shown("SPECIES_ABRA") == ("VANILLA", "FireRed's own sound, unchanged.")
    # Re-saved here from its own sound, with nothing imported.
    use(tab, False)
    assert tab.flush_to_disk() == (1, [])
    assert shown("SPECIES_ABRA") == ("MODIFIED", "Made from FireRed's own sound.")
    # Replaced by hand, outside the app, with one sound for three species.
    own = make_wav(tmp_path / "own.wav")
    for name in ("absol", "aerodactyl", "aggron"):
        shutil.copy(own, project / CRIES / f"{name}.wav")
    assert shown("SPECIES_ABSOL") == (
        "MODIFIED", "Not one of FireRed's own sounds. 2 other cries have this "
        "exact same sound.")
    # The older .wav format of the decomp has the tag too, without "agbl".
    wav = project / CRIES / "aipom.wav"
    old = wav.read_bytes()
    at = old.index(b"agbl")
    wav.write_bytes(old[:at] + old[at + 12:])
    assert shown("SPECIES_AIPOM")[0] == "VANILLA"
    tab.load_species("")
    assert tab._badge.isHidden() and tab._origin_lbl.isHidden()


@pytest.mark.parametrize("height", [520, 420, 360])
def test_clicking_a_row_never_scrolls_the_list(project, height, tmp_path):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    tab = open_tab(project)
    tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    tab.resize(1100, height)
    tab.activateWindow()
    QTest.qWait(50)
    tab._play = lambda *a: None
    table, clicked = tab._table, 0
    bar = table.verticalScrollBar()
    assert bar.maximum() > 0, "the list must need scrolling here"
    for start in (0, bar.maximum() // 2, bar.maximum()):
        for column in (0, _USE):
            for row in range(table.rowCount()):
                bar.setValue(start)
                button = table.cellWidget(row, column)
                at = button.mapTo(table.viewport(), QPoint(6, 6))
                if not table.viewport().rect().contains(at):
                    continue
                QTest.mouseClick(button, Qt.MouseButton.LeftButton,
                                 pos=QPoint(6, 6))
                _APP.processEvents()
                clicked += 1
                assert bar.value() == start, (height, start, row)
    assert clicked > 6


def test_page_fits_every_width(project):
    """Nothing is cut off sideways, and the list fills the page's width."""
    from PyQt6.QtWidgets import QScrollArea
    tab = open_tab(project)
    tab._adjust_btn.setChecked(True)
    page, table = tab.findChild(QScrollArea), tab._table
    # The test screen's letters can be far wider than the app's, so the
    # narrowest width is worked out from them: every word just fits.
    least, whole = (sum(w) for w in zip(*(
        table._widths(c) for c in range(table.columnCount()))))
    for width in (least + 80, (least + whole) // 2 + 80, whole + 80,
                  whole + 300, whole + 900):
        for height in (500, 1000):
            tab.resize(width, height)
            for _ in range(3):
                _APP.processEvents()
            assert page.horizontalScrollBar().maximum() == 0, (width, height)
            assert table.horizontalScrollBar().maximum() == 0, (width, height)
            used = sum(table.columnWidth(c)
                       for c in range(table.columnCount()))
            assert used > table.viewport().width() - 30, (width, height)
            bottom = table.horizontalHeader().height() + sum(
                table.rowHeight(r) for r in range(table.rowCount()))
            assert table.height() <= bottom + 100, (width, height)


def test_page_shows_the_front_sprite_the_info_tab_shows(project, tmp_path):
    """Same picture and colors, also after a palette edit nobody saved."""
    from PIL import Image
    from PyQt6.QtWidgets import QLabel
    from core.sprite_palette_bus import get_bus
    from ui.mainwindow import MainWindow
    red, green = (248, 0, 0), (0, 248, 0)
    sheet = Image.new("P", (64, 128), 0)
    sheet.putpalette([0, 0, 0, *red] + [0] * 42)
    sheet.paste(1, (20, 30, 50, 60))      # frame 0: 30 by 30
    sheet.paste(1, (10, 64, 60, 124))     # frame 1 must not be shown
    path = str(tmp_path / "front.png")
    sheet.save(path, transparency=0)
    tab = open_tab(project)
    tab.resize(1100, 900)
    assert not tab._sprite_lbl.isVisible()
    win = SimpleNamespace(
        cry_tab=tab, _info_front_lbl=QLabel(), _current_form_frame=0,
        project_info={"dir": str(project)}, ui=SimpleNamespace())
    win._show_front_sprite = lambda pm: MainWindow._show_front_sprite(win, pm)

    def shown():
        assert tab._sprite_lbl.isVisible()
        pm = tab._sprite_lbl.pixmap()
        assert (pm.width(), pm.height()) == (120, 120)  # art only, 4 times
        return pm.toImage().pixelColor(60, 60).getRgb()[:3]

    get_bus().clear()
    get_bus().set_pokemon_palette("SPECIES_PIDGEY", "normal",
                                  [(0, 0, 0), red] + [(0, 0, 0)] * 14)
    MainWindow._update_species_info_sprites(win, path, None, "SPECIES_PIDGEY")
    assert shown() == red
    get_bus().set_pokemon_palette("SPECIES_PIDGEY", "normal",
                                  [(0, 0, 0), green] + [(0, 0, 0)] * 14)
    MainWindow._on_sprite_palette_changed(win, "pokemon",
                                          "SPECIES_PIDGEY:normal")
    assert shown() == green
    assert not tab.has_unsaved_changes()
    MainWindow._update_species_info_sprites(win, None, None, "SPECIES_PIDGEY")
    assert not tab._sprite_lbl.isVisible()
    get_bus().clear()


def test_page_shows_what_the_last_build_made(project, tmp_path):
    """The sample rate in the game comes from the built file, and a cry
    saved since that build says it is not in the game yet."""
    wav = project / CRIES / "pidgey.wav"
    built = project / CRIES / "pidgey.bin"
    tab = open_tab(project)
    assert "Not built yet" in tab._now_lbl.text()
    assert tab._facts["Sample rate"].text() == "10,512 Hz"
    built.write_bytes(struct.pack("<HHIII", 1, 0, 10512 * 1024, 0, 1800)
                      + bytes(931))
    os.utime(wav, (1000, 1000))
    tab = open_tab(project)
    assert "last build stored it" in tab._now_lbl.text()
    assert tab._facts["Sample rate"].text() == "10,512 Hz"
    assert tab._facts["Stored as"].text() == "Compressed"
    assert tab._facts["ROM size"].text() == "948 bytes"
    assert [tab._table.item(i, 4).text() for i in range(len(tab._rows))
            ].count("In the game now") == 1
    tab.import_file(make_wav(tmp_path / "new.wav"))
    finish(tab)
    assert "In the game now" not in [tab._table.item(i, 4).text()
                                     for i in range(len(tab._rows))]
    use(tab, True, 8000)
    assert "8,000 Hz" in tab._step_lbl.text()
    os.utime(built, (2000, 2000))
    assert tab.flush_to_disk() == (1, [])
    finish(tab)
    assert tab._facts["Sample rate"].text() == "8,000 Hz"
    assert "not built yet" in tab._now_lbl.text()
    assert "still has 10,512 Hz" in tab._now_lbl.text()
    assert "Saved, not built" in [tab._table.item(i, 4).text()
                                 for i in range(len(tab._rows))]


def _quiet_wav(path, gain):
    """0.2 s silence, 0.5 s tone, 0.3 s silence."""
    rate = 22050
    tone = gain * np.sin(2 * np.pi * 440 * np.arange(rate // 2) / rate)
    x = np.concatenate([np.zeros(rate // 5), tone, np.zeros(rate * 3 // 10)])
    blob = wav_from_float(x, rate)
    path.write_bytes(blob)
    return str(path), blob


@pytest.mark.parametrize("gain", [0.05, 0.9])
def test_import_options_match_volume_and_cut_silence(
        project, tmp_path, monkeypatch, gain):
    """Through the Import button: both on by default, both off when asked,
    Cancel changes nothing, and the imported file is never altered."""
    import ui.cry_tab as mod
    from core.cry_codec import loudest
    path, blob = _quiet_wav(tmp_path / "new.wav", gain)
    # The tab opens its file dialog through ui/project_file_dialogs.py.
    from PyQt6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, "getOpenFileName",
                        lambda *a, **k: (path, ""))
    answer, seen = {}, []

    def fake_exec(dialog):
        seen.append((dialog.match.isChecked(), dialog.trim.isChecked()))
        if "tick" in answer:
            dialog.match.setChecked(answer["tick"])
            dialog.trim.setChecked(answer["tick"])
        return answer["result"]

    monkeypatch.setattr(mod.ImportOptions, "exec", fake_exec)
    tab = open_tab(project)
    before = tab._src_lbl.text()
    answer["result"] = mod.QDialog.DialogCode.Rejected
    tab._import_btn.click()
    assert not tab.has_unsaved_changes() and tab._src_lbl.text() == before

    answer["result"] = mod.QDialog.DialogCode.Accepted
    tab._import_btn.click()
    edit = tab._edits[tab._label]
    level = loudest(edit.built.preview, tab._project.engine.rate)
    assert 0.8 < level / mod.TYPICAL_LOUDNESS < 1.2
    assert 0.45 < edit.built.seconds < 0.6
    assert edit.source == blob
    assert "quieter" not in tab._src_lbl.text()

    answer["tick"] = False
    tab._import_btn.click()
    s = tab._edits[tab._label].settings
    assert (s.gain_db, s.trim_start_ms, s.trim_end_ms) == (0, 0, 0)
    tab._import_btn.click()
    assert seen == [(True, True)] * 3 + [(False, False)]


def test_a_deep_cry_is_matched_to_how_ears_hear_it():
    """A 130 Hz rumble near full volume has plenty of level and is hardly
    heard. Matching must bring it up without chopping the peaks flat."""
    from core.cry_codec import CrySettings, EngineParams, build, loudest
    import ui.cry_tab as mod
    rate, p = 13379, EngineParams()
    n = np.arange(rate) / rate
    deep = 0.45 * np.sin(2 * np.pi * 130 * n) * (1 + np.sin(2 * np.pi * 3 * n))
    plain = build(deep, rate, CrySettings(), p)
    assert loudest(plain.preview, p.rate) < 0.6 * mod.TYPICAL_LOUDNESS
    s = mod._matched(deep, rate, CrySettings())
    b = build(deep, rate, s, p)
    assert (loudest(b.preview, p.rate)
            > 1.8 * loudest(plain.preview, p.rate))
    assert 0 < b.rounded_db <= mod._MAX_ROUNDED
    assert b.size == plain.size
    assert (np.abs(b.samples) >= 127).mean() < 0.01
    # nothing is rounded while the sound still fits
    assert mod.round_off(deep) is deep


def test_cries_are_played_as_loud_as_the_game_plays_them():
    from core.cry_codec import EngineParams, for_listening
    p = EngineParams()
    heard, info = read_wav(for_listening(np.ones(4000), p))
    assert info.rate == 48000
    assert abs(heard.max() - p.scale) < 0.001 and p.scale < 0.5


def test_matching_measures_the_chosen_sample_rate():
    """Most of this sound is above what 5,351 Hz can hold, so the low
    version needs more volume than the high one."""
    from core.cry_codec import CrySettings, loudest
    import ui.cry_tab as mod
    rate = 22050
    n = np.arange(rate // 2) / rate
    x = 0.03 * np.sin(2 * np.pi * 440 * n) + 0.1 * np.sin(2 * np.pi * 4000 * n)
    high = mod._matched(x, rate, CrySettings(rate=13379))
    low = mod._matched(x, rate, CrySettings(rate=5351))
    assert low.gain_db > high.gain_db + 3
    for s in (high, low):
        y = mod.round_off(
            mod.resample(mod.prepare(x, rate, s), rate, s.rate))
        assert 0.85 < loudest(y, s.rate) / mod.TYPICAL_LOUDNESS < 1.1
