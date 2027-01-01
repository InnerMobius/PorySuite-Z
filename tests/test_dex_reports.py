"""Dex Overview and Reports: the species table, the comparison of two exports
and the trainers' automatic movesets, on a copy of the vanilla reference.
Looking at any of it changes neither the project nor the editor's data."""
import copy
import csv
import io
import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QComboBox, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import _species_json_helpers as H  # noqa: E402
from core import dex_overview as dx  # noqa: E402
from core import species_compare as sc  # noqa: E402
from core import species_json as sj  # noqa: E402
from core import trainer_impact as ti  # noqa: E402
from ui.dialogs import dex_reports_dialog as drd  # noqa: E402
from ui.trainers_tab_widget import (  # noqa: E402
    TrainersTabWidget, _parse_trainer_parties)

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="needs the vanilla reference tree")
BULBA, MEW, PIDGEY = "SPECIES_BULBASAUR", "SPECIES_MEW", "SPECIES_PIDGEY"


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("dexrep") / "proj")
    return root, H.load_manager(root)


@pytest.fixture(scope="module")
def _doc(project):
    root, m = project
    return json.loads(sj.dumps(sj.export_species(m, root)))


@pytest.fixture
def doc(_doc):
    return copy.deepcopy(_doc)


def _rows(doc):
    return {r.species: r for r in dx.build_rows(doc)}


# ── overview ────────────────────────────────────────────────────────────────

def test_every_species_has_a_row_with_the_documents_own_figures(doc):
    rows = _rows(doc)
    assert list(rows) == list(doc["species"])
    r, rec = rows[BULBA], doc["species"][BULBA]
    assert (r.number, r.total) == (1, rec["derived"]["base_stat_total"])
    assert r.types == ["Grass", "Poison"]
    assert r.level_up == len(rec["level_up_moves"])
    assert r.machines == len(rec["tm_hm_moves"])
    assert r.last_level == max(e["level"] for e in rec["level_up_moves"])
    assert r.stab == 3 and len(r.attack_types) == 2     # Grass and Normal
    assert r.innates is None        # vanilla has none: not "zero innates"
    assert not r.placeholder


def test_marks_say_what_is_missing_or_copied(doc):
    sp = doc["species"]
    sp[BULBA].update(types=["TYPE_NONE", "TYPE_NONE"],
                     abilities=["ABILITY_NONE", "ABILITY_NONE"],
                     level_up_moves=[], tm_hm_moves=[], tutor_moves=[])
    sp[PIDGEY]["base_stats"] = copy.deepcopy(sp[MEW]["base_stats"])
    sp[PIDGEY]["level_up_moves"] = copy.deepcopy(sp[MEW]["level_up_moves"])
    sp[PIDGEY]["pokedex_entry"]["description"] = \
        sp[MEW]["pokedex_entry"]["description"].replace("\n", "  ")
    rows = _rows(doc)
    assert set(rows[BULBA].marks) == {
        dx.NO_TYPES, dx.NO_ABILITY, dx.NO_LEVEL_MOVES, dx.NO_MACHINES}
    assert {dx.SAME_STATS, dx.SAME_MOVES, dx.SAME_DEX_TEXT} <= set(
        rows[PIDGEY].marks)
    assert doc["species"][MEW]["identity"]["name"] in rows[
        PIDGEY].marks[dx.SAME_MOVES]
    assert rows[PIDGEY].placeholder and rows[MEW].placeholder


def test_a_shared_list_inside_one_family_is_no_mark(doc):
    sp = doc["species"]
    sp["SPECIES_IVYSAUR"]["level_up_moves"] = copy.deepcopy(
        sp[BULBA]["level_up_moves"])
    rows = _rows(doc)
    assert dx.SAME_MOVES not in rows[BULBA].marks
    assert dx.SAME_MOVES not in rows["SPECIES_IVYSAUR"].marks


def test_a_group_the_document_lacks_stays_blank(doc):
    rec = doc["species"][BULBA]
    for g in ("base_stats", "types", "abilities", "level_up_moves",
              "tm_hm_moves", "pokedex_entry"):
        rec.pop(g)
    r = _rows(doc)[BULBA]
    assert (r.total, r.level_up, r.machines) == (None, None, None)
    assert not r.marks
    line = next(row for row in csv.DictReader(io.StringIO(dx.to_csv([r]))))
    assert line["HP"] == line["Level-up"] == line["Total"] == ""


def test_unknown_values_are_shown_not_dropped(doc):
    doc["species"][BULBA]["types"] = ["TYPE_MADE_UP", "TYPE_NONE"]
    doc["species"][BULBA]["innates"] = ["ABILITY_MADE_UP"]
    r = _rows(doc)[BULBA]
    assert r.types == ["Made Up"] and r.innates == ["Made Up"]
    out = json.loads(dx.to_json([r]))["species"][0]
    assert out["constant"] == BULBA and out["innates"] == ["Made Up"]


# ── comparison ──────────────────────────────────────────────────────────────

def _change(result, const):
    return next(c for c in result.species if c.species == const)


def test_a_document_compared_with_itself_has_no_changes(doc):
    r = sc.compare(doc, copy.deepcopy(doc))
    assert not r.species and not r.tables


def test_each_kind_of_change_is_reported_once(doc):
    new = copy.deepcopy(doc)
    rec = new["species"][BULBA]
    rec["base_stats"]["baseHP"] += 5
    rec["types"] = ["TYPE_GRASS", "TYPE_FIRE"]
    first = rec["level_up_moves"][0]
    first["level"] += 1                                 # moved
    gone = rec["level_up_moves"].pop()                  # removed
    rec["level_up_moves"].append({"level": 50, "move": "MOVE_SURF"})  # added
    rec["a_project_group"] = {"x": 1}                   # unknown group
    r = sc.compare(doc, new)
    assert [c.species for c in r.species] == [BULBA]
    got = {(d.group, d.what, d.before, d.after)
           for d in _change(r, BULBA).differences}
    hp = doc["species"][BULBA]["base_stats"]["baseHP"]
    name = (lambda m: dx.display_name(doc["reference"]["moves"], m, "MOVE_"))
    assert got == {
        ("base_stats", "baseHP", str(hp), str(hp + 5)),
        ("types", "", "Grass, Poison", "Grass, Fire"),
        ("level_up_moves", name(first["move"]), "level 1", "level 2"),
        ("level_up_moves", "", f"{name(gone['move'])} (level "
                               f"{gone['level']})", ""),
        ("level_up_moves", "", "", f"{name('MOVE_SURF')} (level 50)"),
        ("a_project_group", "", "(not there)", '{"x": 1}'),
    }


def test_added_removed_and_renamed_species(doc):
    new = copy.deepcopy(doc)
    sp = new["species"]
    sp.pop(MEW)
    sp["SPECIES_EXTRA"] = copy.deepcopy(sp[PIDGEY])
    sp["SPECIES_EXTRA"]["identity"].update(
        constant="SPECIES_EXTRA", species_id=9999, name="EXTRA")
    sp["SPECIES_SEEDLING"] = sp.pop(BULBA)              # same number
    r = sc.compare(doc, new)
    kinds = {c.species: (c.kind, c.was) for c in r.species}
    assert kinds[MEW] == (sc.REMOVED, "")
    assert kinds["SPECIES_EXTRA"] == (sc.ADDED, "")
    assert kinds["SPECIES_SEEDLING"] == (sc.RENAMED, BULBA)
    assert "SPECIES_SEEDLING" in sc.to_csv(r)
    assert BULBA in sc.to_markdown(r)
    assert len(json.loads(sc.to_json(r))["species"]) == len(r.species)


def test_changes_to_the_moves_themselves_are_listed_apart(doc):
    new = copy.deepcopy(doc)
    new["reference"]["moves"]["MOVE_TACKLE"]["power"] = 99
    r = sc.compare(doc, new)
    assert not r.species
    assert [(c.species, [(d.what, d.after) for d in c.differences])
            for c in r.tables] == [("MOVE_TACKLE", [("power", "99")])]


def test_a_partial_export_only_says_what_it_can(project, doc):
    root, m = project
    part = json.loads(sj.dumps(sj.export_species(m, root, [BULBA])))
    assert not sc.compare(part, {**doc, "species": {
        BULBA: doc["species"][BULBA]}}).species


@pytest.mark.parametrize("bad", [[], {}, {"schema": "other", "species": {}},
                                 {"schema": sj.SCHEMA_ID}])
def test_other_files_are_refused(doc, bad):
    assert sc.check_documents(bad)
    with pytest.raises(ValueError):
        sc.compare(bad, doc)


# ── trainers ────────────────────────────────────────────────────────────────

def test_automatic_moves_follow_the_games_rule():
    learn = [(1, "A"), (1, "B"), (5, "C"), (7, "A"), (9, "D"), (12, "E"),
             (20, "F"), (15, "G")]
    assert ti.automatic_moves(learn, 1) == ["A", "B"]
    assert ti.automatic_moves(learn, 9) == ["A", "B", "C", "D"]
    assert ti.automatic_moves(learn, 12) == ["B", "C", "D", "E"]
    # The walk stops at the first move above the level, sorted or not.
    assert ti.automatic_moves(learn, 15) == ["B", "C", "D", "E"]
    assert ti.automatic_moves(learn, 12, slots=2) == ["D", "E"]


def _trainers(root):
    text = open(os.path.join(root, "src", "data", "trainers.h"),
                encoding="utf-8").read()
    return {m.group(1): {"party": m.group(2)} for m in re.finditer(
        r"\[(TRAINER_\w+)\]\s*=\s*\{.*?\.party\s*=\s*([^\n]+?),?\n", text,
        re.S)}


def test_only_trainers_with_the_edited_species_change(project, doc):
    root, _m = project
    trainers, parties = _trainers(root), _parse_trainer_parties(root)
    before = ti.learnsets_from_document(doc)
    after = {**before, PIDGEY: [(1, "MOVE_SURF")] + before[PIDGEY]}
    rep = ti.analyse(before, after, trainers, parties)
    assert rep.trainers > 500 and rep.own_moves and not rep.problems
    assert rep.changed and {m.species for m in rep.changed} == {PIDGEY}
    # Every one that did not change had more than four moves by then.
    still = [m for m in rep.members if m.species == PIDGEY and not m.changed]
    assert all("MOVE_SURF" not in m.after for m in still)
    assert all(m.gained == ["MOVE_SURF"] for m in rep.changed)
    assert not ti.analyse(before, before, trainers, parties).changed


def test_what_cannot_be_worked_out_is_said_not_guessed():
    parties = {"sParty_A": {"members": [
        {"species": "SPECIES_X", "lvl": "BASE + 2"},
        {"species": "SPECIES_Y", "lvl": "5"},
        {"species": "SPECIES_X", "lvl": "5", "moves": ["MOVE_A"]},
        {"species": "SPECIES_X", "lvl": "5", "iv": "0"}]}}
    trainers = {"TRAINER_NONE": {}, "TRAINER_A": {"party": "M(sParty_A)"},
                "TRAINER_B": {"party": "M(sParty_Gone)"}}
    learn = {"SPECIES_X": [(1, "MOVE_A")]}
    rep = ti.analyse(learn, {"SPECIES_X": [(1, "MOVE_B")]}, trainers, parties)
    assert [bool(m.problem) for m in rep.members] == [True, True, False]
    assert [m.slot for m in rep.changed] == [4] and rep.own_moves == 1
    assert rep.missing_parties == ["TRAINER_B"]
    text = ti.to_csv(rep.members, str, str)
    assert "BASE + 2" in text and text.count("\nTRAINER_A,") == 3


# ── the window ──────────────────────────────────────────────────────────────

@pytest.fixture
def window(project, doc):
    root, _m = project
    old = copy.deepcopy(doc)
    old["species"][PIDGEY]["level_up_moves"].insert(
        0, {"level": 1, "move": "MOVE_SURF"})
    opened = []
    d = drd.DexReportsDialog(None, lambda: {
        "document": doc, "trainers": _trainers(root),
        "saved_learnsets": ti.learnsets_from_document(old),
        "parties": _parse_trainer_parties(root),
        "trainer_name": lambda c: c, "slots": ti.moves_per_mon(root),
    }, opened.append)
    return d, doc, old, opened


def test_the_overview_sorts_by_number_and_filters(window):
    d, doc, _old, opened = window
    page = d.overview
    titles = [c[0] for c in dx.COLUMNS]
    assert page.table.rowCount() == len(doc["species"])
    assert page.table.isColumnHidden(titles.index("Innates"))
    page.table.horizontalHeader().sectionClicked.emit(titles.index("HP"))
    hp = [r.stats["hp"] for r in page.shown() if r.stats]
    assert hp == sorted(hp)
    page.type.setCurrentIndex(page.type.findText("Dragon"))
    assert page.shown() and all("Dragon" in r.types for r in page.shown())
    page.search.setText("dratini")
    assert [r.species for r in page.shown()] == ["SPECIES_DRATINI"]
    row = next(r for r in range(page.table.rowCount())
               if not page.table.isRowHidden(r))
    page.table.cellDoubleClicked.emit(row, 0)
    assert opened == ["SPECIES_DRATINI"]


def test_comparing_with_a_file_through_the_window(window, tmp_path,
                                                  monkeypatch):
    d, _doc, old, _opened = window
    page = d.changes
    path = tmp_path / "old.json"
    path.write_text(json.dumps(old), encoding="utf-8")
    assert page.before.load_file(str(path))
    page.compare()
    assert [c.species for c in page.result.species] == [PIDGEY]
    assert page.tree.topLevelItemCount() == 1
    page.search.setText("no such thing")
    assert page.tree.topLevelItem(0).isHidden()
    out = tmp_path / "report.md"
    monkeypatch.setattr(drd.project_file_dialogs, "get_save_file_name",
                        lambda *a, **k: str(out))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    page._export("md")
    assert "SURF" in out.read_text(encoding="utf-8").upper()
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a))
    path.write_text("{}", encoding="utf-8")
    assert not page.before.load_file(str(path)) and warned


def test_the_trainer_page_starts_from_the_saved_project(window):
    d, _doc, _old, _opened = window
    page = d.trainer_page
    shown = [page.report.members[i] for i in drd._shown(page.table)]
    assert {id(m) for m in shown} == {id(m) for m in page.report.changed}
    assert shown and {m.species for m in shown} == {PIDGEY}
    page.show_only.setCurrentIndex(page.show_only.findData("all"))
    assert len(drd._shown(page.table)) == len(page.report.members)


def test_closed_lists_ignore_the_wheel(window):
    from PyQt6.QtCore import QPoint, QPointF
    from PyQt6.QtGui import QWheelEvent
    combos = window[0].findChildren(QComboBox)
    assert len(combos) >= 8
    for c in combos:
        before = c.currentIndex()
        QApplication.sendEvent(c, QWheelEvent(
            QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase, False))
        assert c.currentIndex() == before


def test_looking_changes_neither_the_data_nor_the_files(project, monkeypatch):
    """Through the editor's own loader, on a project with an unsaved edit."""
    import types
    import ui.mainwindow as mw
    root, m = project
    files, data = H.tree_hashes(root), H.data_snapshot(m)
    # The trainers page was never opened, so its editor is still empty.
    editor = TrainersTabWidget()
    w = types.SimpleNamespace(
        project_info={"dir": root, "name": "proj"}, source_data=m,
        _flush_species_page_for_json=lambda: None,
        trainers_editor=editor)
    w._stable_default = mw.MainWindow._stable_default
    mw.MainWindow._capture_plugin_signatures(w)
    d = drd.DexReportsDialog(None, lambda: mw.MainWindow._dex_report_data(w),
                             lambda sp: None)
    assert not d.trainer_page.report.changed
    assert d.trainer_page.report.automatic > 100
    got = mw.MainWindow._dex_report_data(w)
    assert got["trainer_name"]("TRAINER_LEADER_BROCK") == "BROCK"
    # Filled, the editor itself is asked, with its unsaved edits.
    editor._project_root = root
    editor._trainers = {"TRAINER_LEADER_BROCK": {"trainerName": '_("ROCKY")'}}
    got = mw.MainWindow._dex_report_data(w)
    assert list(got["trainers"]) == ["TRAINER_LEADER_BROCK"]
    assert got["trainer_name"]("TRAINER_LEADER_BROCK") == "ROCKY"
    editor._project_root = ""
    # An unsaved learnset edit shows up against the last save.
    store = m.data["pokemon_moves"].data["species_moves"]
    kept = copy.deepcopy(store[PIDGEY])
    try:
        for e in store[PIDGEY]:
            if e["method"] == "LEVEL":
                e["move"] = "MOVE_SURF"
        d.reload()
        assert d.trainer_page.report.changed
    finally:
        store[PIDGEY] = kept
    assert H.data_snapshot(m) == data
    assert H.tree_hashes(root) == files
