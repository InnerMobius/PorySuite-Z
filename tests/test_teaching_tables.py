"""Machines and tutor moves: any number of them, stored either way, and an
edit changes only what was edited (core/teaching.py, core/machine_editor.py,
core/move_distribution.py).

Every project is a copy: vanilla's fixed 58 machines in packed macros, and a
project with 90 machines and 40 tutor moves built from lists.
"""
import difflib
import json
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import _species_json_helpers as H  # noqa: E402
import _teaching_helpers as T  # noqa: E402
from core import machine_editor as me  # noqa: E402
from core import move_distribution as md  # noqa: E402
from core import species_json as sj  # noqa: E402
from core import teaching as tt  # noqa: E402

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="needs the vanilla reference tree")
TM_H = "src/data/pokemon/tmhm_learnsets.h"
TUTOR_H = "src/data/pokemon/tutor_learnsets.h"


@pytest.fixture(params=["vanilla", "listed"])
def root(request, tmp_path):
    make = {"vanilla": H.make_project, "listed": T.make_listed_project}
    return make[request.param](tmp_path / "proj")


@pytest.fixture
def listed(tmp_path):
    return T.make_listed_project(tmp_path / "proj")


def _changed(before, after):
    return sorted(k.replace("\\", "/") for k in before.keys() | after.keys()
                  if before.get(k) != after.get(k))


def _lines(old, new):
    return [x for x in difflib.unified_diff(
        old.splitlines(), new.splitlines(), lineterm="", n=0)
        if x[0] in "+-" and x[:3] not in ("+++", "---")]


def _type(_move):
    return "TYPE_FIRE"


# ── reading ───────────────────────────────────────────────────────────────

def test_counts_come_from_the_project(root):
    t = tt.load_teaching(root)
    want = (58, 15) if t.machine_list_style == "array" else (
        T.MACHINES, T.TUTORS)
    assert (len(t.machines), len(t.tutor_moves)) == want
    assert all(m.item_id for m in t.machines)


def test_machines_past_the_second_word_are_read_right(listed):
    t = tt.load_teaching(listed)
    assert [e["value"] for e in t.machine_entries(T.EDGES)] == list(
        T.EDGE_CODES)
    assert len(t.machine_entries(T.ALL)) == T.MACHINES
    assert len(t.tutor_entries(T.ALL)) == T.TUTORS
    assert sorted(["TM100", "TM99", "HM01", "TM9"],
                  key=tt.machine_sort_key) == ["TM9", "TM99", "TM100", "HM01"]


# ── writing ───────────────────────────────────────────────────────────────

def test_rewriting_what_is_there_changes_no_byte(root):
    t = tt.load_teaching(root)
    text, _d, refused = t.rewrite_machines(
        {sp: t.machine_entries(sp) for sp in t.machine_table.rows})
    assert text == T._get(root, TM_H) and not refused
    text, _d, refused = t.rewrite_tutors(
        {sp: t.tutor_entries(sp) for sp in t.tutor_table.rows})
    assert text == T._get(root, TUTOR_H) and not refused


def test_save_with_no_edit_changes_nothing(root):
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    before = H.tree_hashes(root)
    H.run_save(w, MW)
    assert w._write_failures == []
    assert H.tree_hashes(root) == before


def test_save_writes_only_the_edited_species(root):
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    before = H.tree_hashes(root)
    old = T._get(root, TM_H)
    teach = tt.load_teaching(root)
    last = teach.machines[-1]
    sm = m.data["pokemon_moves"].data["species_moves"]
    sp = "SPECIES_CATERPIE"
    assert not teach.machine_entries(sp)
    sm[sp] = [*(sm.get(sp) or []), {"move": last.move, "method":
                                    last.code[:2], "value": last.code}]
    H.run_save(w, MW)
    assert w._write_failures == []
    diff = _changed(before, H.tree_hashes(root))
    assert [d for d in diff if d.endswith(".h")] == [TM_H]
    got = tt.load_teaching(root)
    assert [e["value"] for e in got.machine_entries(sp)] == [last.code]
    for other in teach.machine_table.rows:
        if other != sp:
            assert got.machine_table.value_text(other) == \
                teach.machine_table.value_text(other)
    assert len(_lines(old, T._get(root, TM_H))) <= 4


def test_a_list_the_editor_cannot_write_is_kept_and_reported(root):
    """A row holding something unknown is refused, never rewritten."""
    path = os.path.join(root, *TM_H.split("/"))
    text = tt.read_source(path)
    t = tt.load_teaching(root)
    row = t.machine_table.rows[T.EDGES]
    odd = "CUSTOM_ROW(1, 2)"
    T._put(root, TM_H, text[:row.start] + odd + text[row.end:])
    t = tt.load_teaching(root)
    first = t.machines[0]
    new, done, refused = t.rewrite_machines({T.EDGES: [
        {"move": first.move, "method": "TM", "value": first.code}]})
    assert refused == [T.EDGES] and not done and odd in new


def test_a_cache_older_than_the_tables_follows_them(listed):
    """Old code: the stored lists were shown although the project's tables
    had changed since, and a Save could write them back."""
    m = H.load_manager(listed)
    m.data["pokemon_moves"].save()
    t = tt.load_teaching(listed)
    text, _d, _r = t.rewrite_machines({T.EDGES: []})
    T._put(listed, TM_H, text)
    cache = os.path.join(listed, "src", "data", "moves.json")
    assert os.path.isfile(cache)
    os.utime(cache)                                   # looks up to date
    m = H.load_manager(listed)
    got = m.data["pokemon_moves"].data["species_moves"][T.EDGES]
    assert not [e for e in got if e["method"] in ("TM", "HM")]
    assert [e for e in got if e["method"] == "LEVEL"]


# ── JSON ──────────────────────────────────────────────────────────────────

def test_json_round_trip_keeps_every_machine_and_tutor_move(listed):
    m = H.load_manager(listed)
    w, MW = H.save_window(listed, m)
    before = H.tree_hashes(listed)
    doc = json.loads(sj.dumps(sj.export_species(m, listed)))
    entry = doc["species"][T.ALL]
    assert len(entry["tm_hm_moves"]) == T.MACHINES
    assert len(entry["tutor_moves"]) == T.TUTORS
    plan = sj.plan_import(m, listed, doc)
    assert plan.ok and plan.changes == [], [p.text() for p in plan.errors]
    # Another species gets the whole list, through Save, and back.
    doc["species"]["SPECIES_CATERPIE"]["tm_hm_moves"] = entry["tm_hm_moves"]
    doc["species"]["SPECIES_CATERPIE"]["tutor_moves"] = entry["tutor_moves"]
    plan = sj.plan_import(m, listed, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, listed, plan) == ["SPECIES_CATERPIE"]
    H.run_save(w, MW)
    assert w._write_failures == []
    assert {d for d in _changed(before, H.tree_hashes(listed))
            if d.endswith(".h")} == {TM_H, TUTOR_H}
    t = tt.load_teaching(listed)
    assert t.machine_entries("SPECIES_CATERPIE") == t.machine_entries(T.ALL)
    assert t.tutor_entries("SPECIES_CATERPIE") == t.tutor_entries(T.ALL)


# ── machine assignments ───────────────────────────────────────────────────

def _free_move(root):
    t = tt.load_teaching(root)
    return next(m for m in ("MOVE_EMBER", "MOVE_POUND", "MOVE_SPLASH",
                            "MOVE_GUST", "MOVE_TAIL_WHIP")
                if not t.machine_for_move(m))


@pytest.mark.parametrize("keep", [True, False])
def test_another_move_changes_only_that_machine(root, tmp_path, keep):
    move = _free_move(root)
    # What a machine's item says about its move.
    with open(os.path.join(H.pm.VANILLA, "src", "move_descriptions.c"),
              encoding="utf-8", newline="") as f:
        T._put(root, "src/move_descriptions.c", f.read())
    old = tt.load_teaching(root)
    before = H.tree_hashes(root)
    plan = me.plan_change(root, "TM24", move, keep, _type)
    assert H.tree_hashes(root) == before              # planning writes nothing
    items = json.loads(T._get(root, "src/data/items.json"))["items"]
    me.apply_plan(plan, str(tmp_path / "bk"))
    new = tt.load_teaching(root)
    assert new.machine("TM24").move == move
    assert [m.move for m in new.machines if m.code != "TM24"] == [
        m.move for m in old.machines if m.code != "TM24"]
    for sp in old.machine_table.rows:
        want = [e["value"] for e in old.machine_entries(sp)
                if keep or e["value"] != "TM24"]
        assert [e["value"] for e in new.machine_entries(sp)] == want
    after = json.loads(T._get(root, "src/data/items.json"))["items"]
    diff = [(a, b) for a, b in zip(items, after) if a != b]
    assert len(items) == len(after) and len(diff) == 1
    assert {k for k in diff[0][0] if diff[0][0][k] != diff[0][1][k]} == {
        "moveId", "description_english"}
    # The backup holds what was there.
    for path in plan.files:
        rel = os.path.relpath(path, root)
        import hashlib
        with open(tmp_path / "bk" / rel, "rb") as f:
            assert hashlib.sha256(f.read()).hexdigest() == before[rel]


def test_a_move_has_one_machine(root):
    t = tt.load_teaching(root)
    with pytest.raises(me.MachineEditError, match="already teaches"):
        me.plan_change(root, "TM01", t.machine("TM02").move, True)
    with pytest.raises(me.MachineEditError, match="not a move"):
        me.plan_change(root, "TM01", "MOVE_NOT_THERE", True)


def test_a_fixed_layout_says_why_it_cannot_grow(tmp_path):
    root = H.make_project(tmp_path / "proj")
    t = tt.load_teaching(root)
    assert "fixed number of machines (58)" in me.can_add(t)
    with pytest.raises(me.MachineEditError):
        me.plan_add(root, "MOVE_EMBER")
    with pytest.raises(me.MachineEditError):
        me.plan_remove(root, "HM08")


def test_add_then_remove_gives_the_same_project_back(listed, tmp_path):
    before = H.tree_hashes(listed)
    me.apply_plan(me.plan_add(listed, _free_move(listed), _type),
                  str(tmp_path / "bk"))
    t = tt.load_teaching(listed)
    assert len(t.machines) == T.MACHINES + 1
    assert t.machines[-1].item_id == t.machines[-2].item_id + 1
    me.apply_plan(me.plan_remove(listed, t.machines[-1].code),
                  str(tmp_path / "bk2"))
    diff = _changed(before, H.tree_hashes(listed))
    assert diff in ([], ["include/constants/items.h"])   # a blank line
    assert len(tt.load_teaching(listed).machines) == T.MACHINES


def test_add_stops_when_the_bag_is_full_and_a_used_machine_stays(
        listed, tmp_path):
    for i, mv in enumerate(("MOVE_EMBER", "MOVE_POUND", "MOVE_GUST",
                            "MOVE_TAIL_WHIP", "MOVE_SPLASH", "MOVE_GROWL",
                            "MOVE_LEER", "MOVE_SING")):
        if len(tt.load_teaching(listed).machines) == T.ROOM:
            break
        if not tt.load_teaching(listed).machine_for_move(mv):
            me.apply_plan(me.plan_add(listed, mv), str(tmp_path / f"b{i}"))
    t = tt.load_teaching(listed)
    assert "save file" in me.can_add(t)
    T._put(listed, "src/uses.c", f"int x = {t.machines[-1].item};\n")
    with pytest.raises(me.MachineEditError, match="src/uses.c"):
        me.plan_remove(listed, t.machines[-1].code)
    with pytest.raises(me.MachineEditError, match="Only the last"):
        me.plan_remove(listed, "TM03")


def test_a_failed_write_puts_every_file_back(root, tmp_path, monkeypatch):
    plan = me.plan_change(root, "TM24", _free_move(root), False, _type)
    before = H.tree_hashes(root)
    real, calls = tt.write_source, []

    def breaks(path, text):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(path, text)
    monkeypatch.setattr(tt, "write_source", breaks)
    with pytest.raises(OSError):
        me.apply_plan(plan, str(tmp_path / "bk"))
    assert H.tree_hashes(root) == before


# ── move distribution ─────────────────────────────────────────────────────

def _rows(root, sources=None):
    m = H.load_manager(root)
    pm = m.data["pokemon_moves"].data
    return m, {r.move: r for r in md.build_rows(
        pm["moves"], pm["species_moves"], tt.load_teaching(root), sources,
        md.move_numbers(root), lambda mv: mv[5:].title(),
        lambda mv: ("", "", ""))}


def test_distribution_counts_match_the_tables(root):
    m, rows = _rows(root)
    sm = m.data["pokemon_moves"].data["species_moves"]
    t = tt.load_teaching(root)
    for mv in ("MOVE_TOXIC", "MOVE_THUNDERBOLT", t.machines[-1].move,
               t.tutor_moves[-1], "MOVE_SPLASH"):
        want = {}
        for sp, entries in sm.items():
            if md._playable(sp):
                for e in entries:
                    if e["move"] == mv:
                        want.setdefault(e["method"].replace("HM", "TM"),
                                        set()).add(sp)
        r = rows[mv]
        assert set(r.level_up) == want.get("LEVEL", set())
        assert set(r.machine_species) == want.get("TM", set())
        assert set(r.tutor_species) == want.get("TUTOR", set())
        assert set(r.egg_species) == want.get("EGG", set())
        assert r.species == set().union(*want.values()) if want \
            else not r.species
    assert rows["MOVE_POUND"].number == 1
    assert sum(bool(r.machines) for r in rows.values()) == len(t.machines)


def test_no_species_and_no_teacher_are_different_answers(listed):
    t = tt.load_teaching(listed)
    text, _d, _r = t.rewrite_machines({
        sp: [e for e in t.machine_entries(sp) if e["value"] != "TM90"]
        for sp in t.machine_table.rows})
    T._put(listed, TM_H, text)
    _m, rows = _rows(listed, md.Sources())
    last = rows[t.machines[-1].move]
    assert last.machines == ["TM90"] and not last.machine_species
    assert md.NO_TEACHER not in last.status
    assert md.MACHINE_NOWHERE in last.status
    splash = rows["MOVE_SPLASH"]
    if not splash.machines and not splash.is_tutor_move:
        assert md.NO_TEACHER in splash.status and splash.level_up
        assert md.NO_SPECIES not in splash.status


def test_where_vanilla_hands_things_out(vanilla_mirror):
    root = str(H.pm.VANILLA)
    t = tt.load_teaching(root)
    s = md.find_sources(root, t)
    assert s.machines["TM39"] == ["PewterCity_Gym"]
    assert "Route4" in s.tutors["MOVE_MEGA_PUNCH"]
    assert set(t.tutor_moves) <= set(s.tutors)
    assert s.special["MOVE_BLAST_BURN"] == ["SPECIES_CHARIZARD"]
    assert s.tutors["MOVE_BLAST_BURN"]


def test_a_move_list_does_not_run_on_into_the_next(tmp_path):
    """Two lists in a row: the tutor using the first one teaches only that one.
    A script that ends without leaving does run on into the next."""
    (tmp_path / "data" / "scripts").mkdir(parents=True)
    T._put(str(tmp_path), "data/scripts/teachers.inc",
           "Route1_EventScript_Teacher::\n\tlock\n\tteachlist Moves_First\n"
           "\nTeacher_Goodbye::\n\trelease\n\tend\n\n\t.align 1\n"
           "Moves_First::\n\t.2byte MOVETUTOR_COUNTER\n\t.2byte 0xFFFF\n"
           "\n\t.align 1\nMoves_Second::\n\t.2byte MOVETUTOR_MIMIC\n")
    b = md._blocks(str(tmp_path))
    assert b["Moves_First"][2] == ""
    assert b["Teacher_Goodbye"][2] == ""
    assert b["Route1_EventScript_Teacher"][2] == "Teacher_Goodbye"


def test_reports_hold_every_row(root):
    _m, rows = _rows(root)
    import csv
    import io
    got = list(csv.reader(io.StringIO(md.to_csv(rows.values(), str))))
    assert len(got) == len(rows) + 1
    doc = json.loads(md.to_json(rows.values()))
    assert [r["move"] for r in doc["moves"]] == list(rows)
    assert all(r["unique_species"] == len(
        {*r["level_up"], *r["tm_hm_species"], *r["tutor_species"],
         *r["egg_species"]}) for r in doc["moves"])


def test_a_new_form_learns_what_its_base_learns(root):
    """The rows a new form is created with: the base's own, in the project's
    style, and that style's empty row when the base learns nothing."""
    from core import append_species as A
    with open(os.path.join(H.pm.VANILLA, "src", "pokemon_icon.c"),
              encoding="utf-8", newline="") as f:
        T._put(root, "src/pokemon_icon.c", f.read())
    t = tt.load_teaching(root)
    fields = t.machine_table.style == tt.FIELDS
    got = A._parse_base(root, T.EDGES)
    assert got["tutor"] == t.tutor_table.value_text(T.EDGES)
    assert got["machines"] == t.machine_table.value_text(T.EDGES)
    learnt = t.machine_entries(T.EDGES)
    assert learnt and all(
        re.search(rf"(?:\b|_){e['move'][len('MOVE_'):]}\b", got["machines"])
        for e in learnt)
    none = "SPECIES_CATERPIE"
    assert t.machine_entries(none) == []
    assert "".join(A._parse_base(root, none)["machines"].split()) == (
        "{}" if fields else "TMHM_LEARNSET(0)")


# ── the stored move list follows the project ──────────────────────────────

def _touch_later(root, rel):
    """Make *rel* newer than the stored list, as an edit outside does."""
    cache = os.path.join(root, "src", "data", "moves.json")
    later = os.path.getmtime(cache) + 10
    os.utime(os.path.join(root, *rel.split("/")), (later, later))


def test_a_move_changed_outside_the_editor_is_seen_on_opening(tmp_path):
    """Old code: moves.json was returned as it was, however old, so moves
    added by a pull or a patch stayed unknown until F5."""
    root = H.make_project(tmp_path / "proj")
    m = H.load_manager(root)
    pm = m.data["pokemon_moves"].data
    learnt = {sp: [e for e in es if e["method"] in ("LEVEL", "EGG")]
              for sp, es in pm["species_moves"].items()}
    cache = json.loads(T._get(root, "src/data/moves.json"))
    del cache["moves"]["MOVE_POUND"]
    cache["my_notes"] = {"kept": 1}
    cache["moves"]["MOVE_EMBER"]["my_tag"] = "kept"
    T._put(root, "src/data/moves.json", json.dumps(cache))
    _touch_later(root, "src/data/battle_moves.h")
    now = H.load_manager(root).data["pokemon_moves"].data
    assert now["moves"]["MOVE_POUND"]["power"] == 40
    assert now["my_notes"] == {"kept": 1}
    assert now["moves"]["MOVE_EMBER"]["my_tag"] == "kept"
    assert {sp: [e for e in es if e["method"] in ("LEVEL", "EGG")]
            for sp, es in now["species_moves"].items()} == learnt


def test_sources_it_cannot_read_never_empty_the_stored_list(tmp_path):
    root = H.make_project(tmp_path / "proj")
    before = H.load_manager(root).data["pokemon_moves"].data
    T._put(root, "src/data/pokemon/level_up_learnsets.h",
           "#include \"another_layout.h\"\n")
    _touch_later(root, "src/data/pokemon/level_up_learnsets.h")
    after = H.load_manager(root).data["pokemon_moves"].data
    assert after["species_moves"] == before["species_moves"]
    assert after["moves"].keys() == before["moves"].keys()
