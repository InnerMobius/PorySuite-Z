"""Saving must keep the project data the editor did not change.

Audit of 2026-12-04 ("destructive saves"). Every test here runs a REAL save
function of the app on a copy of the read-only vanilla reference (or on a
small hand-made project) inside the test's temp folder, changes ONE thing (or
nothing), saves, and compares the files / data with what was there before.

Covered:
  M1  species_info.h writer   — only the edited species' changed fields
  M2  learnset header writer  — only edited species; #if blocks kept or refused
  M3  learnset tabs save      — untouched tabs keep their stored entries
  M4  species page save       — values a widget cannot show are kept
  M5  Pokedex detail panel    — viewing an entry changes nothing
  M6  starter page flush      — untouched starters keep their values
  M7  abilities writers       — patched in place, comments/aliases kept
  M9  move detail panel       — custom type/target/PP kept
  M11 project.json            — unknown keys kept
  M12 save-before-close       — a failed header write is not "saved"

Each test was checked against the pre-fix code: it fails there (the reason
is noted per test) and passes now.
"""
import contextlib
import json
import os
import re
import shutil
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QHBoxLayout, QDoubleSpinBox, QLineEdit, QListWidget,
    QListWidgetItem, QSlider, QSpinBox, QTableWidget, QTextEdit, QTreeWidget, QTreeWidgetItem,
)

_APP = QApplication.instance() or QApplication([])

import _project_mirror as pm  # noqa: E402
import ui.mainwindow as mw  # noqa: E402

MW = mw.MainWindow

needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason="needs the vanilla reference tree")


# ── shared helpers ────────────────────────────────────────────────────────────

def _copy(root, rel, newline=None):
    """Copy one vanilla file into the sandbox; optionally convert to CRLF."""
    dst = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(os.path.join(pm.VANILLA, rel), dst)
    if newline == "\r\n":
        with open(dst, "rb") as f:
            data = f.read().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        with open(dst, "wb") as f:
            f.write(data)
    return dst


def _read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _changed_lines(before, after):
    a, b = before.splitlines(True), after.splitlines(True)
    assert len(a) == len(b), "line count changed"
    return [(x, y) for x, y in zip(a, b) if x != y]


class _Plugin:
    def __init__(self, data):
        self.data = data


def _baseline(plugin):
    """What `_capture_plugin_signatures` stores after a load."""
    plugin._load_signature = json.dumps(plugin.data, sort_keys=True,
                                        default=MW._stable_default)


def _window(root, **plugins):
    """A stand-in window with the REAL save helpers the writers call."""
    w = types.SimpleNamespace()
    w.project_info = {"dir": str(root)}
    w.source_data = types.SimpleNamespace(
        data={k: _Plugin(v) for k, v in plugins.items()},
        get_ability_by_id=lambda i: None)
    for p in w.source_data.data.values():
        _baseline(p)
    w._write_failures = []
    w._log_save_diag = lambda *a, **k: None
    w._stable_default = MW._stable_default
    w._plugin_data_unchanged = lambda key: MW._plugin_data_unchanged(w, key)
    return w


# ── M1: species_info.h ────────────────────────────────────────────────────────

_GENDER = {"MON_MALE": 0, "MON_FEMALE": 254, "MON_GENDERLESS": 255}


def _gender_as_extracted(v):
    """The extractor's reading (core/pokemon_data_extractor.py)."""
    m = re.search(r"PERCENT_FEMALE\(\s*([0-9.]+)\s*\)", v)
    return int(float(m.group(1)) * 255 / 100) if m else _GENDER[v]


def _parse_species(text):
    """species_info.h -> {SPECIES_X: {"species_info": {...}}}, the shape the
    extractor produces for the fields the writer handles."""
    out = {}
    text = text.replace("\r\n", "\n")
    for m in re.finditer(r"^    \[(SPECIES_\w+)\] =\n    \{\n(.*?)\n    \},",
                         text, re.S | re.M):
        info = {}
        for fm in re.finditer(r"\.(\w+) = (.+?),(?:[ \t]*//.*)?$", m.group(2), re.M):
            k, v = fm.group(1), fm.group(2).strip()
            if v.startswith("{"):
                info[k] = [x.strip() for x in v.strip("{}").split(",")]
            elif k == "genderRatio":
                info[k] = _gender_as_extracted(v)
            elif v.isdigit():
                info[k] = int(v)
            else:
                info[k] = v
        out[m.group(1)] = {"species_info": info}
    for m in re.finditer(r"^    \[(SPECIES_\w+)\] = (\w+),", text, re.M):
        out[m.group(1)] = {"species_info": {"baseHP": 50}}
    return out


@needs_vanilla
def test_species_edit_changes_only_that_field(tmp_path):
    """Old code: every species' genderRatio was re-spelled from the stored
    number (PERCENT_FEMALE(50) -> PERCENT_FEMALE(50.2) etc.), so one edit
    changed hundreds of lines and the compiled ratios of ~280 species."""
    path = _copy(tmp_path, "src/data/pokemon/species_info.h")
    before = _read(path)
    w = _window(tmp_path, species_data=_parse_species(before))
    data = w.source_data.data["species_data"].data
    data["SPECIES_BULBASAUR"]["species_info"]["baseHP"] = 46

    assert MW._write_species_info_header(w) == 1
    changed = _changed_lines(before, _read(path))
    assert changed == [("        .baseHP = 45,\n", "        .baseHP = 46,\n")]
    assert w._write_failures == []


@needs_vanilla
def test_species_untouched_save_writes_nothing(tmp_path):
    path = _copy(tmp_path, "src/data/pokemon/species_info.h")
    before = _read(path)
    w = _window(tmp_path, species_data=_parse_species(before))
    # A drifted-but-equal plugin (e.g. a key re-set to the same value).
    w.source_data.data["species_data"]._load_signature = None
    MW._write_species_info_header(w)
    assert _read(path) == before, (
        "with no baseline every species is written - but each value must "
        "still be written as itself")


@needs_vanilla
def test_species_edit_keeps_comments_third_slot_crlf_and_macro_entries(tmp_path):
    """Old code: the whole line was replaced (comment gone), abilities were
    rebuilt as two slots, the file went from CRLF to LF, and the
    `[SPECIES_OLD_UNOWN_B] = OLD_UNOWN_SPECIES_INFO,` entry swallowed the
    next entries and was patched with this species' data."""
    path = _copy(tmp_path, "src/data/pokemon/species_info.h", newline="\r\n")
    text = _read(path)
    text = text.replace(
        "    [SPECIES_BULBASAUR] =\r\n    {\r\n        .baseHP = 45,\r\n",
        "    [SPECIES_BULBASAUR] =\r\n    {\r\n        .baseHP = 45, // tuned\r\n", 1)
    old_ab = "        .abilities = {ABILITY_OVERGROW, ABILITY_NONE},\r\n"
    new_ab = ("        .abilities = {ABILITY_OVERGROW, ABILITY_NONE, "
              "ABILITY_CHLOROPHYLL}, // third slot\r\n")
    assert old_ab in text
    text = text.replace(old_ab, new_ab, 1)
    _write(path, text)
    before = _read(path)

    w = _window(tmp_path, species_data=_parse_species(before))
    data = w.source_data.data["species_data"].data
    bulba = data["SPECIES_BULBASAUR"]["species_info"]
    assert bulba["abilities"] == ["ABILITY_OVERGROW", "ABILITY_NONE",
                                  "ABILITY_CHLOROPHYLL"]
    bulba["baseHP"] = 46
    bulba["abilities"] = ["ABILITY_STENCH", "ABILITY_NONE"]   # two shown slots
    data["SPECIES_OLD_UNOWN_B"]["species_info"]["baseHP"] = 99

    MW._write_species_info_header(w)
    after = _read(path)
    assert _changed_lines(before, after) == [
        ("        .baseHP = 45, // tuned\r\n", "        .baseHP = 46, // tuned\r\n"),
        (new_ab, "        .abilities = {ABILITY_STENCH, ABILITY_NONE, "
                 "ABILITY_CHLOROPHYLL}, // third slot\r\n"),
    ]
    assert after.count("\r\n") == before.count("\r\n")
    assert any("SPECIES_OLD_UNOWN_B" in f for f in w._write_failures), (
        "an edit to a macro-defined entry must be refused out loud")


@needs_vanilla
def test_an_edited_gender_ratio_reads_back_as_the_same_number(tmp_path):
    path = _copy(tmp_path, "src/data/pokemon/species_info.h")
    w = _window(tmp_path, species_data=_parse_species(_read(path)))
    info = w.source_data.data["species_data"].data["SPECIES_BULBASAUR"]["species_info"]
    for val in (127, 128, 64, 63, 191, 32, 31, 1, 253):
        info["genderRatio"] = val
        MW._write_species_info_header(w)
        _baseline(w.source_data.data["species_data"])     # as a clean save does
        got = _parse_species(_read(path))["SPECIES_BULBASAUR"]["species_info"]
        assert got["genderRatio"] == val, (val, got["genderRatio"])


# ── M2: learnset headers ──────────────────────────────────────────────────────

_LEARN_FILES = ("level_up_learnsets.h", "level_up_learnset_pointers.h",
                "tmhm_learnsets.h", "tutor_learnsets.h", "egg_moves.h")


def _species_moves(root, species):
    """The extractor's species_moves shape for a few species, read from the
    copied headers (the first array for a species with two)."""
    d = os.path.join(str(root), "src", "data", "pokemon")
    lvl = _read(os.path.join(d, "level_up_learnsets.h"))
    ptr = _read(os.path.join(d, "level_up_learnset_pointers.h"))
    tm = _read(os.path.join(d, "tmhm_learnsets.h"))
    tut = _read(os.path.join(d, "tutor_learnsets.h"))
    egg = _read(os.path.join(d, "egg_moves.h"))
    out = {}
    for sp in species:
        ents = []
        sym = re.search(r"\[" + sp + r"\]\s*=\s*(\w+)", ptr).group(1)
        body = re.search(re.escape(sym) + r"\[\]\s*=\s*\{(.*?)\};", lvl, re.S).group(1)
        for lv, mv in re.findall(r"LEVEL_UP_MOVE\(\s*(\d+),\s*(MOVE_\w+)\)", body):
            ents.append({"move": mv, "method": "LEVEL", "value": int(lv)})
        m = re.search(r"\[" + sp + r"\]\s*=\s*TMHM_LEARNSET\((.*?)\),", tm, re.S)
        for kind, base in re.findall(r"TMHM\(((?:TM|HM)\d+)_(\w+)\)", m.group(1)):
            ents.append({"move": "MOVE_" + base, "method": kind[:2], "value": kind})
        m = re.search(r"\[" + sp + r"\]\s*=\s*(.*?),", tut[tut.find("sTutorLearnsets"):], re.S)
        for mv in re.findall(r"TUTOR\((MOVE_\w+)\)", m.group(1)):
            ents.append({"move": mv, "method": "TUTOR", "value": ""})
        m = re.search(r"egg_moves\(" + sp[len("SPECIES_"):] + r",(.*?)\)", egg, re.S)
        for mv in re.findall(r"MOVE_\w+", m.group(1)) if m else []:
            ents.append({"move": mv, "method": "EGG", "value": ""})
        out[sp] = ents
    return out


@pytest.fixture
def learn_project(tmp_path):
    for f in _LEARN_FILES:
        _copy(tmp_path, "src/data/pokemon/" + f)
    return tmp_path


def _learn_texts(root):
    d = os.path.join(str(root), "src", "data", "pokemon")
    return {f: _read(os.path.join(d, f)) for f in _LEARN_FILES}


_SPECIES = ["SPECIES_BULBASAUR", "SPECIES_CHARMANDER", "SPECIES_DUGTRIO",
            "SPECIES_DEOXYS"]


@needs_vanilla
def test_learnset_edit_touches_only_the_edited_species(learn_project):
    """Old code regenerated every species it had data for: Dugtrio's
    `#if FIRERED / #elif LEAFGREEN` array lost its LeafGreen half and both
    Deoxys arrays got the same body; tutor/TM/egg entries were re-sorted."""
    before = _learn_texts(learn_project)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    lvl = [e for e in sm["SPECIES_BULBASAUR"] if e["method"] == "LEVEL"]
    lvl[-1]["value"] = 50

    assert MW._write_moves_headers(w) == 1
    after = _learn_texts(learn_project)
    for f in _LEARN_FILES:
        if f != "level_up_learnsets.h":
            assert after[f] == before[f], f
    changed = _changed_lines(before["level_up_learnsets.h"],
                             after["level_up_learnsets.h"])
    assert len(changed) == 1 and "LEVEL_UP_MOVE(50," in changed[0][1]
    assert w._write_failures == []


@needs_vanilla
def test_reordering_same_level_moves_is_written(learn_project):
    """Swapping two level-1 moves (Move Up / Move Down, 2026-12-24) changes
    the order the game teaches them in, so it must reach the header. The
    write-back used to compare learnsets order-blind and skipped it."""
    before = _learn_texts(learn_project)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    ents = sm["SPECIES_CHARMANDER"]
    i, j = [k for k, e in enumerate(ents)
            if e["method"] == "LEVEL" and e["value"] == 1][:2]
    first, second = ents[i]["move"], ents[j]["move"]
    ents[i], ents[j] = ents[j], ents[i]

    assert MW._write_moves_headers(w) == 1
    after = _learn_texts(learn_project)
    lvl = after["level_up_learnsets.h"]
    body = lvl[lvl.index("sCharmanderLevelUpLearnset"):]
    assert (body.index(f"LEVEL_UP_MOVE(1, {second})")
            < body.index(f"LEVEL_UP_MOVE(1, {first})"))
    changed = _changed_lines(before["level_up_learnsets.h"], lvl)
    assert len(changed) == 2
    for f in _LEARN_FILES:
        if f != "level_up_learnsets.h":
            assert after[f] == before[f], f


@needs_vanilla
def test_a_cleared_level_up_list_is_written(learn_project):
    """An emptied level-up list used to be skipped by the write-back without
    a word, so the game kept the old moves. It is written with TWO end
    markers: MonTryLearningNewMove steps past entry 0 before it looks for the
    end, and would walk on into the next species' list."""
    before = _learn_texts(learn_project)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    sm["SPECIES_CHARMANDER"] = [e for e in sm["SPECIES_CHARMANDER"]
                                if e["method"] != "LEVEL"]
    sm["SPECIES_NEWCOMER"] = []         # never had a list: nothing to clear
    assert MW._write_moves_headers(w) == 1
    assert w._write_failures == []
    after = _learn_texts(learn_project)
    name = "level_up_learnsets.h"
    start = before[name].index("static const u16 sCharmanderLevelUpLearnset[]")
    end = before[name].index("};", start)
    eol = "\r\n" if "\r\n" in before[name] else "\n"
    empty = eol.join(("static const u16 sCharmanderLevelUpLearnset[] = {",
                      "    LEVEL_UP_END", "    LEVEL_UP_END", ""))
    assert after[name].replace(",", "") == (
        before[name][:start] + empty + before[name][end:]).replace(",", "")
    assert "LEVEL_UP_END," + eol + "    LEVEL_UP_END" in after[name]
    for f in _LEARN_FILES:
        if f != name:
            assert after[f] == before[f], f


@needs_vanilla
def test_learnset_edit_inside_version_block_is_refused(learn_project):
    before = _learn_texts(learn_project)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    for sp in ("SPECIES_DEOXYS", "SPECIES_DUGTRIO"):
        [e for e in sm[sp] if e["method"] == "LEVEL"][-1]["value"] = 77

    assert MW._write_moves_headers(w) == -1
    assert _learn_texts(learn_project) == before
    msg = " ".join(w._write_failures)
    assert "SPECIES_DEOXYS" in msg and "SPECIES_DUGTRIO" in msg


@needs_vanilla
def test_tutor_and_egg_edits_touch_only_the_edited_species(learn_project):
    """Old code: an emptied egg list was silently not written, and every
    species with data had its tutor line rebuilt."""
    before = _learn_texts(learn_project)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    sm["SPECIES_BULBASAUR"] = [e for e in sm["SPECIES_BULBASAUR"]
                               if e["method"] != "EGG"
                               and e["move"] != "MOVE_MIMIC"]
    assert MW._write_moves_headers(w) == 2
    after = _learn_texts(learn_project)
    assert "egg_moves(BULBASAUR" not in after["egg_moves.h"]
    assert after["egg_moves.h"].replace(" ", "") .count("egg_moves(") == \
        before["egg_moves.h"].replace(" ", "").count("egg_moves(") - 1
    tut_b, tut_a = before["tutor_learnsets.h"], after["tutor_learnsets.h"]
    i, j = tut_b.index("[SPECIES_BULBASAUR]"), tut_b.index("[SPECIES_IVYSAUR]")
    k = tut_a.index("[SPECIES_IVYSAUR]")
    assert tut_a[k:] == tut_b[j:] and tut_a[:i] == tut_b[:i]
    assert "MOVE_MIMIC" not in tut_a[i:k] and "MOVE_BODY_SLAM" in tut_a[i:k]
    for f in ("level_up_learnsets.h", "tmhm_learnsets.h"):
        assert after[f] == before[f], f


@needs_vanilla
def test_tutor_move_outside_the_tutor_table_survives_an_edit(learn_project):
    """Old code: editing a species' tutor list dropped every move of that
    species that is not in sTutorMoves -- including one already written in
    the file, which the project evidently builds some other way. Now a move
    already there stays; only a NEW unlisted move is left out (it is still
    kept in the project data)."""
    path = os.path.join(str(learn_project), "src/data/pokemon/tutor_learnsets.h")
    text = _read(path)
    i = text.index("[SPECIES_BULBASAUR]", text.index("sTutorLearnsets"))
    text = text[:i] + text[i:].replace("TUTOR(MOVE_BODY_SLAM)",
                                       "TUTOR(MOVE_BODY_SLAM) | TUTOR(MOVE_POUND)", 1)
    _write(path, text)
    w = _window(learn_project,
                pokemon_moves={"species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    bulba = sm["SPECIES_BULBASAUR"]
    assert {"move": "MOVE_POUND", "method": "TUTOR", "value": ""} in bulba
    sm["SPECIES_BULBASAUR"] = [e for e in bulba if e["move"] != "MOVE_MIMIC"] + [
        {"move": "MOVE_SPLASH", "method": "TUTOR", "value": ""}]
    MW._write_moves_headers(w)
    after = _read(path)
    a = after.index("[SPECIES_BULBASAUR]", after.index("sTutorLearnsets"))
    line = after[a:after.index("[SPECIES_IVYSAUR]", a)]
    assert "TUTOR(MOVE_POUND)" in line           # old: silently dropped
    assert "MOVE_MIMIC" not in line             # the requested removal
    assert "MOVE_SPLASH" not in line            # new unlisted move: not compiled
    assert any(e["move"] == "MOVE_SPLASH" for e in sm["SPECIES_BULBASAUR"])


# ── M3: learnset tabs ─────────────────────────────────────────────────────────

_LEARNSET_METHODS = (
    "load_species_learnset_table", "save_species_learnset_table",
    "_read_learnset_tabs", "_LEARNSET_TAB_METHODS", "_refresh_learnset_option_cache",
    "_learnset_set_cell_widget", "_fill_teachable", "_filter_teachable",
    "_move_facts", "_project_move", "_TEACH_MOVE_ROLE", "_TEACH_FACTS_ROLE",
    "_attach_move_text_commit", "_select_learnset_move", "_note_unresolved_move",
    "_move_display_name", "_guard_wheel", "_tmhm_apply_filter",
    "_tutor_apply_filter", "_UNRESOLVED_MOVE_PREFIX",
    "_add_learnset_reorder", "_learnset_row_values", "_learnset_put_row_values",
    "_learnset_move_row", "_learnset_step_row", "_learnset_header_dragged",
    "_focused_row", "_attach_move_labels", "_refresh_move_notes",
)


def _learnset_window(root, moves):
    cls = type("LearnsetWin", (), {n: MW.__dict__[n] for n in _LEARNSET_METHODS
                                   if n in MW.__dict__})
    w = cls()
    store = {"species_moves": {"SPECIES_TEST": moves}}
    w.source_data = types.SimpleNamespace(
        data={"pokemon_moves": _Plugin(store)},
        get_species_moves=lambda sp: store["species_moves"].get(sp),
        set_species_moves=lambda sp, mv: store["species_moves"].__setitem__(sp, mv),
        get_pokemon_moves=lambda: {m: {"name": m[5:].title()} for m in (
            "MOVE_POUND", "MOVE_TOXIC", "MOVE_MEGA_PUNCH", "MOVE_CURSE",
            "MOVE_EMBER")})
    w.project_info = {"dir": str(root)}
    w.setWindowModified = lambda *_: None
    w._level_up_table = QTableWidget(0, 2)
    w._tmhm_table = QTableWidget(0, 6)
    w._tutor_table = QTableWidget(0, 5)
    w._egg_table = QTableWidget(0, 1)
    return w, store


def _learnset_data():
    return [
        {"move": "MOVE_POUND", "method": "LEVEL", "value": 110, "note": "custom"},
        {"move": "MOVE_TOXIC", "method": "TM", "value": "TM06", "src": "x"},
        {"move": "MOVE_MEGA_PUNCH", "method": "TUTOR", "value": ""},
        {"move": "MOVE_CUSTOM_TUTOR", "method": "TUTOR", "value": ""},
        {"move": "MOVE_CURSE", "method": "EGG", "value": "", "tag": 1},
        {"move": "MOVE_EMBER", "method": "SPECIAL", "value": "EVENT"},
    ]


@pytest.mark.parametrize("tutor_table", [True, False])
def test_viewing_a_learnset_changes_nothing(tmp_path, tutor_table):
    """Old code: level 110 came back as 100, the tutor move missing from the
    tutor table and the SPECIAL entry were dropped, and with no readable
    tutor table every tutor move was erased - all by viewing."""
    if tutor_table:
        _write(os.path.join(str(tmp_path), "src/data/pokemon/tutor_learnsets.h"),
               "static const u16 sTutorMoves[TUTOR_MOVE_COUNT] =\n{\n"
               "    [TUTOR_MOVE_MEGA_PUNCH] = MOVE_MEGA_PUNCH,\n};\n")
    w, store = _learnset_window(tmp_path, _learnset_data())
    w.load_species_learnset_table("SPECIES_TEST")
    assert w.save_species_learnset_table("SPECIES_TEST") is False
    assert store["species_moves"]["SPECIES_TEST"] == _learnset_data()


def test_editing_one_tab_keeps_the_others_and_extra_keys(tmp_path):
    w, store = _learnset_window(tmp_path, _learnset_data())
    w.load_species_learnset_table("SPECIES_TEST")
    w._level_up_table.cellWidget(0, 0).setValue(105)
    assert w.save_species_learnset_table("SPECIES_TEST") is True
    got = store["species_moves"]["SPECIES_TEST"]
    want = _learnset_data()
    want[0]["value"] = 105
    assert sorted(map(json.dumps, got)) == sorted(map(json.dumps, want))


def _level_rows(w):
    return [w._learnset_row_values(w._level_up_table, r)
            for r in range(w._level_up_table.rowCount())]


def test_moving_level_up_rows_reorders_same_level_moves_on_save(tmp_path):
    """Move Up / Move Down and dragging a row number (2026-12-24).

    Save sorts level-up moves by level, but keeps the order of moves that
    share a level, which is the order the game teaches them. A constant this
    project does not define rides along unchanged."""
    moves = [
        {"move": "MOVE_POUND", "method": "LEVEL", "value": 1},
        {"move": "MOVE_EMBER", "method": "LEVEL", "value": 1},
        {"move": "MOVE_NOT_IN_PROJECT", "method": "LEVEL", "value": 1},
        {"move": "MOVE_CURSE", "method": "LEVEL", "value": 9},
    ]
    w, store = _learnset_window(tmp_path, [dict(m) for m in moves])
    w.load_species_learnset_table("SPECIES_TEST")
    t = w._level_up_table
    # Move Up on the third row (chosen by selecting it).
    t.selectRow(2)
    w._learnset_step_row(t, -1)
    assert [r[1] for r in _level_rows(w)] == [
        "MOVE_POUND", "MOVE_NOT_IN_PROJECT", "MOVE_EMBER", "MOVE_CURSE"]
    assert {idx.row() for idx in t.selectedIndexes()} == {1}
    # Drag the last row's number to the top: the header move is undone and
    # the row's contents move instead, so the save reads screen order.
    hb = QHBoxLayout()
    w._add_learnset_reorder(t, hb, "")
    t.verticalHeader().moveSection(3, 0)
    assert t.verticalHeader().logicalIndex(0) == 0
    assert _level_rows(w) == [
        [9, "MOVE_CURSE"], [1, "MOVE_POUND"], [1, "MOVE_NOT_IN_PROJECT"],
        [1, "MOVE_EMBER"]]
    assert w.save_species_learnset_table("SPECIES_TEST") is True
    got = [e["move"] for e in store["species_moves"]["SPECIES_TEST"]]
    assert got == ["MOVE_POUND", "MOVE_NOT_IN_PROJECT", "MOVE_EMBER",
                   "MOVE_CURSE"]
    # Moving past either end does nothing.
    assert not w._learnset_move_row(t, 0, -1)
    assert not w._learnset_move_row(t, 3, 4)


# ── M4: species page ──────────────────────────────────────────────────────────

_SPECIES_METHODS = ("save_species_data", "_species_snapshot_extra_readers",
                    "_merge_evo_extras", "on_species_flag_changed")


def _species_window(info):
    cls = type("SpeciesWin", (), {n: MW.__dict__[n] for n in _SPECIES_METHODS
                                  if n in MW.__dict__})
    w = cls()
    store = {"info": info, "evos": [{"targetSpecies": "SPECIES_IVYSAUR",
                                     "method": "EVO_LEVEL", "param": 16,
                                     "extra": "kept"}]}

    def _set(sp, k, v, form=None):
        store["info"][k] = v
    w.source_data = types.SimpleNamespace(
        data={"pokedex": _Plugin({"national_dex": []})},
        get_species_info=lambda sp, k, form=None: store["info"].get(k),
        set_species_info=_set,
        get_evolutions=lambda sp: store["evos"],
        set_evolutions=lambda sp, e: store.__setitem__("evos", e))
    u = types.SimpleNamespace()
    u.species_name = QLineEdit()
    u.species_name.setMaxLength(10)
    u.species_category = QLineEdit()
    u.species_category.setMaxLength(11)
    u.species_description = QTextEdit()
    for n in ("base_hp", "base_atk", "base_def", "base_speed", "base_spatk",
              "base_spdef", "evs_hp", "evs_atk", "evs_def", "evs_speed",
              "evs_spatk", "evs_spdef", "catch_rate", "exp_yield", "egg_cycles",
              "base_friendship"):
        s = QSpinBox()
        s.setRange(0, 255)
        setattr(u, n, s)
    for n in ("type1", "type2", "ability1", "ability2", "held_item_common",
              "held_item_rare", "egg_group_1", "egg_group_2", "exp_growth_rate"):
        setattr(u, n, QComboBox())
    u.gender_ratio = QSlider()
    u.gender_ratio.setRange(0, 100)
    u.species_flags = QListWidget()
    it = QListWidgetItem("Genderless")
    it.setData(Qt.ItemDataRole.UserRole, "GENDERLESS")
    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
    it.setCheckState(Qt.CheckState.Unchecked)
    u.species_flags.addItem(it)
    u.evolutions = QTreeWidget()
    u.evolutions.setColumnCount(3)
    w.ui = u
    w._loading_depth = 0
    w._project_supports_innates = lambda: False
    w._evo_row_problem = lambda row: None
    w._evos_per_mon = lambda: 5
    w.save_species_learnset_table = lambda sp: False
    w.setWindowModified = lambda *_: None
    w.previous_selected_species = "SPECIES_TEST"
    return w, store


def _show_species(w, info):
    """Put the stored values on the page the way loading does, then take the
    load snapshot (the extra readers are the ones loading uses)."""
    u = w.ui
    u.species_name.setText(info["speciesName"])           # cut to 10 chars
    u.species_category.setText(info["categoryName"])      # cut to 11 chars
    u.species_description.setPlainText(info["description"])
    for box in (u.ability1, u.ability2):
        for c in ("ABILITY_NONE", "ABILITY_OVERGROW", "ABILITY_STENCH"):
            box.addItem(c, c)
    u.ability1.setCurrentIndex(1)
    u.ability2.setCurrentIndex(0)
    u.gender_ratio.setValue(int(round(info["genderRatio"] * 100 / 254)))
    u.base_hp.setValue(info["baseHP"])
    evo = w.source_data.get_evolutions("SPECIES_TEST")[0]
    row = QTreeWidgetItem([evo["targetSpecies"], evo["method"], str(evo["param"])])
    row.setData(0, Qt.ItemDataRole.UserRole, evo["targetSpecies"])
    row.setData(1, Qt.ItemDataRole.UserRole, evo["method"])
    u.evolutions.addTopLevelItem(row)
    # The loader's own snapshot of the plain fields (mirrors _update_data_impl)
    snap = {k: getattr(u, n).value() for k, n in (
        ("baseHP", "base_hp"), ("baseAttack", "base_atk"),
        ("baseDefense", "base_def"), ("baseSpeed", "base_speed"),
        ("baseSpAttack", "base_spatk"), ("baseSpDefense", "base_spdef"),
        ("evYield_HP", "evs_hp"), ("evYield_Attack", "evs_atk"),
        ("evYield_Defense", "evs_def"), ("evYield_Speed", "evs_speed"),
        ("evYield_SpAttack", "evs_spatk"), ("evYield_SpDefense", "evs_spdef"),
        ("catchRate", "catch_rate"), ("expYield", "exp_yield"),
        ("eggCycles", "egg_cycles"), ("friendship", "base_friendship"))}
    snap.update({
        "growthRate": u.exp_growth_rate.currentData(),
        "eggGroups": [u.egg_group_1.currentData(), u.egg_group_2.currentData()],
        "itemCommon": u.held_item_common.currentData(),
        "itemRare": u.held_item_rare.currentData(),
        "types": [u.type1.currentData(), u.type2.currentData()]})
    readers = getattr(w, "_species_snapshot_extra_readers", dict)()
    snap.update({k: r() for k, r in readers.items()})
    w._species_ui_snapshot = snap


def _species_info():
    return {"speciesName": "LONGERNAME12", "categoryName": "VERYLONGCATEGORY",
            "description": "Text.", "genderRatio": 32, "baseHP": 45,
            "abilities": ["ABILITY_OVERGROW", "ABILITY_NONE", "ABILITY_CUSTOM3"]}


def test_viewing_a_species_keeps_values_widgets_cannot_show():
    """Old code: the 12-letter name and long category were cut to the box
    limits, the gender ratio re-quantised through the percent slider and the
    third ability slot replaced - by viewing (no snapshot key for them)."""
    w, store = _species_window(_species_info())
    _show_species(w, store["info"])
    w.save_species_data("SPECIES_TEST")
    assert store["info"] == _species_info()


def test_editing_abilities_keeps_the_extra_slot_and_evolution_keys():
    w, store = _species_window(_species_info())
    _show_species(w, store["info"])
    w.ui.ability1.setCurrentIndex(w.ui.ability1.findData("ABILITY_STENCH"))
    w.save_species_data("SPECIES_TEST")
    assert store["info"]["abilities"] == ["ABILITY_STENCH", "ABILITY_NONE",
                                          "ABILITY_CUSTOM3"]
    assert store["info"]["speciesName"] == "LONGERNAME12"
    assert store["evos"][0]["extra"] == "kept"
    w.ui.evolutions.topLevelItem(0).setText(2, "18")       # edit the level
    w.save_species_data("SPECIES_TEST")
    assert store["evos"] == [{"targetSpecies": "SPECIES_IVYSAUR",
                              "method": "EVO_LEVEL", "param": 18,
                              "extra": "kept"}]


def test_loading_a_species_does_not_rewrite_its_gender_ratio():
    """Old code: loading set the Genderless tick, which ran this handler and
    re-quantised the stored ratio (128 -> 127) for every species viewed."""
    w, store = _species_window(dict(_species_info(), genderRatio=128))
    w._loading_depth = 1
    w.on_species_flag_changed(w.ui.species_flags.item(0))
    assert store["info"]["genderRatio"] == 128


# ── M5: Pokedex detail panel ──────────────────────────────────────────────────

def test_viewing_a_dex_entry_changes_nothing():
    """Old code: collect() re-derived height and both scales from the sprite
    on every flush and cut the category at 11 characters."""
    from ui.pokedex_detail_panel import PokedexDetailPanel
    panel = PokedexDetailPanel()
    entry = {"dex_constant": "NATIONAL_DEX_TEST", "dex_num": 1,
             "categoryName": "VERYLONGCATEGORY", "descriptionText": "Text.",
             "height": 7, "weight": 69, "pokemonScale": 356,
             "pokemonOffset": 17, "trainerScale": 256, "trainerOffset": 0,
             "custom": {"nested": [1, 2]}}
    panel.load_entry(dict(entry))
    assert panel.collect(dict(entry)) == entry
    panel.f_weight_lbs.setValue(20.0)
    got = panel.collect(dict(entry))
    assert got["weight"] != 69
    assert {k: v for k, v in got.items() if k != "weight"} == \
        {k: v for k, v in entry.items() if k != "weight"}


# ── M6: starters ──────────────────────────────────────────────────────────────

def test_flushing_untouched_starters_changes_nothing():
    """Old code: the custom-move box was never set from the data (its first
    entry was written back), an unknown ball became None, a level above the
    box's maximum was cut, an unknown species/item became the first entry."""
    starters = [{"species": "SPECIES_CUSTOM", "level": 120, "item": "ITEM_CUSTOM",
                 "custom_move": "MOVE_CUSTOM", "shiny_chance": 12.5,
                 "ball_item": "ITEM_CUSTOM_BALL", "extra": {"a": 1}}]
    w = types.SimpleNamespace()
    w.source_data = types.SimpleNamespace(
        get_pokemon_starters=lambda: starters,
        set_starter_data=lambda i, k, v: starters[i].__setitem__(k, v))
    u = types.SimpleNamespace()
    u.starter1_species, u.starter1_item, u.starter1_move = (QComboBox(), QComboBox(),
                                                            QComboBox())
    for box, vals in ((u.starter1_species, ("SPECIES_A", "SPECIES_B")),
                      (u.starter1_item, ("ITEM_NONE", "ITEM_POTION")),
                      (u.starter1_move, ("MOVE_NONE", "MOVE_POUND"))):
        for v in vals:
            box.addItem(v, v)
    u.starter1_level = QSpinBox()
    u.starter1_level.setRange(1, 100)
    u.starter1_level.setValue(100)
    _select = getattr(mw, "_select_or_add", None)
    if _select:
        _select(u.starter1_move, "MOVE_CUSTOM")        # the loader's call
    w.ui = u
    ball = QComboBox()
    ball.addItem("— Game Default —", None)
    ball.addItem("Poke Ball", "ITEM_POKE_BALL")
    if _select:
        _select(ball, "ITEM_CUSTOM_BALL")
    else:                                              # the old loader
        ball.setCurrentIndex(max(ball.findData("ITEM_CUSTOM_BALL"), 0))
    shiny = QDoubleSpinBox()
    shiny.setRange(0.0, 100.0)
    shiny.setDecimals(2)
    shiny.setValue(12.5)
    w._starter_shiny_spins, w._starter_ball_combos = [shiny], [ball]
    snapshot = json.loads(json.dumps(starters))
    MW._flush_starter_widgets(w)
    assert starters == snapshot
    u.starter1_level.setValue(50)
    MW._flush_starter_widgets(w)
    assert starters[0]["level"] == 50
    assert {k: v for k, v in starters[0].items() if k != "level"} == \
        {k: v for k, v in snapshot[0].items() if k != "level"}


# ── M7: abilities headers ─────────────────────────────────────────────────────

class _AbilityWin:
    _write_abilities_constants = MW.__dict__["_write_abilities_constants"]
    _write_abilities_text = MW.__dict__["_write_abilities_text"]


def _abilities(root):
    abil = {}
    for c, v in re.findall(r"#define\s+(ABILITY_\w+)\s+(\d+)",
                           _read(os.path.join(str(root), "include/constants/abilities.h"))):
        abil[c] = {"name": c[8:], "id": int(v)}
    MW._enrich_abilities_from_text(str(root), abil)
    return abil


@needs_vanilla
def test_ability_edit_patches_one_entry_in_place(tmp_path):
    """Old code regenerated both files from the editor's list: the comment,
    the alias define, the #if block and the escaped-quote name were lost
    (the name read back as "No description." / the bare constant)."""
    cpath = _copy(tmp_path, "include/constants/abilities.h")
    tpath = _copy(tmp_path, "src/data/text/abilities.h")
    c = _read(cpath).replace(
        "#define ABILITIES_COUNT 78",
        "// project note\n#define ABILITY_ALIAS ABILITY_STENCH\n"
        "#if MYGAME_EXTRA\n#define MYGAME_FLAG 1\n#endif\n"
        "#define ABILITIES_COUNT 78")
    _write(cpath, c)
    t = _read(tpath).replace('_("DRIZZLE")', '_("DRIZ\\"ZLE")')
    t = t.replace('_("Summons rain in battle.")',
                  '_("Summons \\"rain\\" in battle.")')
    _write(tpath, t)
    cb, tb = _read(cpath), _read(tpath)

    abil = _abilities(tmp_path)
    assert abil["ABILITY_DRIZZLE"]["display_name"] == 'DRIZ\\"ZLE'
    abil["ABILITY_STENCH"]["description"] = "Smells new."
    w = _AbilityWin()
    w._write_abilities_constants(str(tmp_path), abil)
    w._write_abilities_text(str(tmp_path), abil)
    assert _read(cpath) == cb
    assert _changed_lines(tb, _read(tpath)) == [(
        'static const u8 sStenchDescription[] = _("Helps repel wild POKéMON.");\n',
        'static const u8 sStenchDescription[] = _("Smells new.");\n')]


@needs_vanilla
def test_ability_add_and_delete_touch_only_their_lines(tmp_path):
    cpath = _copy(tmp_path, "include/constants/abilities.h")
    tpath = _copy(tmp_path, "src/data/text/abilities.h")
    cb, tb = _read(cpath), _read(tpath)
    abil = _abilities(tmp_path)
    abil["ABILITY_CUSTOM"] = {"name": "CUSTOM", "id": 78,
                              "display_name": "CUSTOM", "description": "New."}
    w = _AbilityWin()
    w._write_abilities_constants(str(tmp_path), abil)
    w._write_abilities_text(str(tmp_path), abil)
    c, t = _read(cpath), _read(tpath)
    assert "#define ABILITY_CUSTOM 78\n\n#define ABILITIES_COUNT 79" in c
    assert c.replace("#define ABILITY_CUSTOM 78\n", "").replace(
        "ABILITIES_COUNT 79", "ABILITIES_COUNT 78") == cb
    for line in ('static const u8 sCustomDescription[] = _("New.");\n',
                 "    [ABILITY_CUSTOM] = sCustomDescription,\n",
                 '    [ABILITY_CUSTOM] = _("CUSTOM"),\n'):
        assert t.count(line) == 1
        t = t.replace(line, "")
    assert t == tb
    del abil["ABILITY_CUSTOM"]
    w._write_abilities_constants(str(tmp_path), abil, ["ABILITY_CUSTOM"])
    w._write_abilities_text(str(tmp_path), abil, ["ABILITY_CUSTOM"])
    assert _read(tpath) == tb
    assert _read(cpath) == cb.replace("ABILITIES_COUNT 78", "ABILITIES_COUNT 79")


# ── M9: move detail panel ─────────────────────────────────────────────────────

def test_editing_a_move_keeps_values_the_panel_cannot_list():
    """Old code: TYPE_FAIRY (not in the type list) saved as TYPE_NORMAL, the
    custom target kept the previously shown move's target, PP 64 became 40."""
    from ui.moves_tab_widget import MovesTabWidget
    tab = MovesTabWidget()
    moves = {
        "MOVE_POUND": {"id": 1, "name": "POUND", "power": 40, "pp": 35,
                       "type": "TYPE_NORMAL", "target": "MOVE_TARGET_SELECTED",
                       "effect": "EFFECT_HIT", "flags": "0"},
        "MOVE_CUSTOM": {"id": 2, "name": "CUSTOM", "power": 300, "pp": 64,
                        "type": "TYPE_FAIRY", "target": "MOVE_TARGET_CUSTOM",
                        "effect": "EFFECT_HIT", "accuracy": 100,
                        "flags": "FLAG_MAKES_CONTACT | FLAG_MYGAME",
                        "extra": {"nested": True}},
    }
    tab.load_moves(json.loads(json.dumps(moves)), {})
    tab._select_move("MOVE_POUND")
    tab._select_move("MOVE_CUSTOM")
    tab._detail.f_secondary.setValue(30)
    tab.save_current()
    got = tab.get_moves_data()["MOVE_CUSTOM"]
    assert got == dict(moves["MOVE_CUSTOM"], secondaryEffectChance=30)


# ── M11: project.json ─────────────────────────────────────────────────────────

def test_project_json_keeps_unknown_keys(tmp_path, monkeypatch):
    proj = tmp_path / "proj"
    data_dir = tmp_path / "data"
    proj.mkdir()
    data_dir.mkdir()
    (data_dir / "projects.json").write_text(json.dumps({"projects": [
        {"dir": str(proj), "name": "n", "pinned": True}]}), encoding="utf-8")
    (proj / "project.json").write_text(json.dumps(
        {"name": "n", "custom_tool": {"keep": [1, 2]}}), encoding="utf-8")
    monkeypatch.setattr(mw, "get_data_dir", lambda: str(data_dir))
    w = types.SimpleNamespace(
        project_info={"dir": str(proj), "name": "n", "project_name": "p",
                      "last_opened": "x", "version": "1",
                      "plugin_identifier": "i", "plugin_version": "2",
                      "date_created": "d"},
        source_data=types.SimpleNamespace(save=lambda: None),
        _report_save_refusals=lambda r: None,
        setWindowTitle=lambda *_: None, setWindowModified=lambda *_: None)
    MW.save_data(w, parse_headers=False)
    local = json.loads((proj / "project.json").read_text(encoding="utf-8"))
    assert local["custom_tool"] == {"keep": [1, 2]}
    assert local["project_name"] == "p"
    listed = json.loads((data_dir / "projects.json").read_text(encoding="utf-8"))
    assert listed["projects"][0]["pinned"] is True


# ── M12: save before a destructive step ───────────────────────────────────────

def test_a_failed_header_write_blocks_the_destructive_step(monkeypatch):
    """Old code read only the Items channel: a header write that failed was
    reported as saved and the window closed."""
    warned = []
    monkeypatch.setattr(mw.QMessageBox, "warning",
                        staticmethod(lambda *a, **k: warned.append(a[1])))
    w = types.SimpleNamespace(
        logSignal=types.SimpleNamespace(emit=lambda *_: None))
    w._save_failures = lambda: MW._save_failures(w)

    def _save():
        w._write_failures = ["species_info.h: the file could not be written."]
    w.update_save = _save
    assert MW._save_for_destructive_action(w, "close") is False
    assert warned


@needs_vanilla
def test_a_move_number_too_high_for_the_packed_list_is_refused(learn_project):
    """FireRed packs level and move number into one value with room for move
    511. A higher number would spill into the level, so the species keeps its
    list and Save says why; another species still saves."""
    _copy(learn_project, "include/constants/pokemon.h")
    w = _window(learn_project, pokemon_moves={
        "moves": {"MOVE_LAST_FIT": {"id": 512}, "MOVE_TOO_HIGH": {"id": 513}},
        "species_moves": _species_moves(learn_project, _SPECIES)})
    sm = w.source_data.data["pokemon_moves"].data["species_moves"]
    sm["SPECIES_BULBASAUR"].append(
        {"move": "MOVE_TOO_HIGH", "method": "LEVEL", "value": 60})
    sm["SPECIES_CHARMANDER"].append(
        {"move": "MOVE_LAST_FIT", "method": "LEVEL", "value": 60})
    MW._write_moves_headers(w)
    after = _learn_texts(learn_project)["level_up_learnsets.h"]
    assert "MOVE_TOO_HIGH" not in after and "LEVEL_UP_MOVE(60, MOVE_LAST_FIT)" in after
    assert any("MOVE_TOO_HIGH" in f and "511" in f for f in w._write_failures)
