"""Trainer editor "Add battle dialogue…" for a trainer no map battles yet.

ADDED 2026-12-18. A trainer that no map battled showed only "No battle dialogue found", with no way to
add any from the trainer editor. The new button picks a map and a person on it who has no script, takes
the words, and has EVENTide give that person its existing Trainer template (no second way of building
a battle). Everything is written by the normal Save.

What must hold, and is checked here on a COPY of the read-only reference's Route1 (in tmp_path):
- only the new script block and the three new texts are added; every other byte of scripts.inc and
  text.inc stays as it was, and map.json changes only the chosen person's script pointer;
- a label already used on the map is never overwritten: the new texts get a number instead;
- a person who already runs a script is refused, and so is loading another map while EVENTide holds
  unsaved changes there; both leave everything as it was;
- the words typed in the Trainer editor are the ones saved, and an edit made afterwards in the
  Dialogue tab reaches the file too.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
import ui.trainers_tab_widget as ttw  # noqa: E402

_APP = QApplication.instance() or QApplication([])

REFERENCE = Path(r"C:\GBA\READONLYREFERENCE\pokefirered")
BEN, OTHER = "TRAINER_YOUNGSTER_BEN", "TRAINER_LASS_JANICE"
WORDS = {"intro": "Hey! You there!$", "defeat": "Aww, I lost.$", "post": "Train harder!$"}
NEW_PERSON = {"type": "object", "graphics_id": "OBJ_EVENT_GFX_YOUNGSTER", "x": 7, "y": 9,
              "elevation": 3, "movement_type": "MOVEMENT_TYPE_FACE_DOWN",
              "movement_range_x": 0, "movement_range_y": 0,
              "trainer_type": "TRAINER_TYPE_NONE", "trainer_sight_or_berry_tree_id": "0",
              "script": "0x0", "flag": "0"}


class _StubMW:
    def __init__(self):
        self.modified = False

    def log_message(self, *a, **k):
        pass

    def isWindowModified(self):
        return self.modified

    def setWindowModified(self, value=True, *a):
        self.modified = bool(value)


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def game(tmp_path, monkeypatch):
    if not (REFERENCE / "data/maps/Route1/map.json").is_file():
        pytest.skip("needs the vanilla FireRed reference tree")
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: None),
                            raising=False)
    monkeypatch.setattr(eet, "_ALL_SCRIPTS", {})
    root = tmp_path / "game"
    for name in ("Route1", "Route2"):
        shutil.copytree(REFERENCE / "data/maps" / name, root / "data/maps" / name)
    # A person with no script yet, appended to the copy's people.
    mj = root / "data/maps/Route1/map.json"
    data = json.loads(mj.read_text(encoding="utf-8"))
    data["object_events"].append(dict(NEW_PERSON))
    # A scriptless tree is a field object, never offered as a person.
    data["object_events"].append(dict(NEW_PERSON, graphics_id="OBJ_EVENT_GFX_CUT_TREE", script="NULL"))
    mj.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
    (root / "asm/macros").mkdir(parents=True)
    (root / "asm/macros/event.inc").write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding="utf-8")
    (root / "data/scripts").mkdir(parents=True)
    (root / "include/constants").mkdir(parents=True)
    (root / "include/constants/opponents.h").write_text(
        f"#define {BEN} 1\n#define {OTHER} 2\n", encoding="utf-8")
    (root / "src/data").mkdir(parents=True)
    (root / "src/data/trainer_parties.h").write_text("", encoding="utf-8")
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    ev = eet.EventEditorTab(_StubMW())
    ev._root_dir = root
    return root, ev, len(data["object_events"]) - 2


def _add(ev, person, texts=WORDS, where="Route1"):
    return ev.add_trainer_battle_to_person(where, person, BEN, dict(texts))


def test_only_scriptless_people_are_offered(game):
    root, ev, person = game
    assert [i for i, _ in ttw._people_without_script(str(root), "Route1")] == [person]
    assert ttw._maps_open_for_battles(str(root)) == ["Route1"]
    ok, msg = _add(ev, person + 1)
    assert not ok and "not a person" in msg


def test_battle_adds_only_its_own_lines(game):
    root, ev, person = game
    before = _tree(root)
    ok, msg = _add(ev, person)
    assert ok, msg
    ev._on_save()
    after = _tree(root)
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    assert changed == ["data/maps/Route1/map.json", "data/maps/Route1/scripts.inc",
                       "data/maps/Route1/text.inc"]

    script = ev._objects[person]["script"]
    scripts = after["data/maps/Route1/scripts.inc"].decode()
    assert scripts.startswith(before["data/maps/Route1/scripts.inc"].decode().rstrip("\n"))
    tail = scripts[len(before["data/maps/Route1/scripts.inc"].decode().rstrip("\n")):]
    assert [ln.strip() for ln in tail.splitlines() if ln.strip()] == [
        f"{script}::",
        f"trainerbattle_single {BEN}, Route1_Text_BenIntro, Route1_Text_BenDefeat",
        "msgbox Route1_Text_BenPostBattle, MSGBOX_AUTOCLOSE",
        "end"]

    from eventide.backend.eventide_utils import parse_text_inc
    text = after["data/maps/Route1/text.inc"].decode()
    assert text.startswith(before["data/maps/Route1/text.inc"].decode().rstrip("\n"))
    got = parse_text_inc(root / "data/maps/Route1/text.inc")
    assert {k: got[k] for k in ("Route1_Text_BenIntro", "Route1_Text_BenDefeat",
                                "Route1_Text_BenPostBattle")} == {
        "Route1_Text_BenIntro": WORDS["intro"], "Route1_Text_BenDefeat": WORDS["defeat"],
        "Route1_Text_BenPostBattle": WORDS["post"]}

    old = json.loads(before["data/maps/Route1/map.json"])
    new = json.loads(after["data/maps/Route1/map.json"])
    old["object_events"][person]["script"] = script
    assert new == old, "map.json may change only the chosen person's script"
    raw = before["data/maps/Route1/map.json"]
    assert raw.count(b'"script": "0x0"') == 1
    assert after["data/maps/Route1/map.json"] == raw.replace(
        b'"script": "0x0"', f'"script": "{script}"'.encode()), "and keep its other bytes"


def test_a_used_label_is_never_overwritten(game):
    root, ev, person = game
    path = root / "data/maps/Route1/text.inc"
    path.write_bytes(path.read_bytes() + b'\nRoute1_Text_BenIntro::\n    .string "Mine.$"\n')
    before = path.read_bytes()
    ok, msg = _add(ev, person)
    assert ok, msg
    ev._on_save()
    after = path.read_bytes()
    assert after.startswith(before.rstrip(b"\n"))
    from eventide.backend.eventide_utils import parse_text_inc
    got = parse_text_inc(path)
    assert got["Route1_Text_BenIntro"] == "Mine.$"
    assert got["Route1_Text_Ben2Intro"] == WORDS["intro"]


def test_a_person_with_a_script_is_refused(game):
    root, ev, _person = game
    before = _tree(root)
    ok, msg = _add(ev, 0)  # the mart clerk runs Route1_EventScript_MartClerk
    assert not ok and "already runs" in msg
    assert ev._objects[0]["script"] == "Route1_EventScript_MartClerk"
    assert not ev._mw.modified
    ev._on_save()
    assert _tree(root) == before


def test_unsaved_changes_on_another_map_are_never_dropped(game):
    root, ev, person = game
    ev._load_map(root / "data/maps/Route2")
    ev._mw.modified = True
    ok, msg = _add(ev, person)
    assert not ok and "unsaved changes" in msg
    assert ev._map_dir.name == "Route2"


def test_trainer_editor_flow(game):
    root, ev, person = game
    tab = ttw.TrainersTabWidget()
    tab.load({c: {"trainerName": f'_("{c.rsplit("_", 1)[1]}")',
                  "party": "NO_ITEM_DEFAULT_MOVES(sParty_X)"} for c in (BEN, OTHER)},
             str(root))

    def select(const):
        for i in range(tab._list.count()):
            if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
                tab._list.setCurrentRow(i)
                return
        raise AssertionError(const)

    select(BEN)
    panel = tab._detail_panel
    row = tab._list.currentItem()
    NO_MAP = ttw._TrainerListDelegate._NO_MAP_ROLE
    assert not panel._add_battle_btn.isHidden(), "offered for a trainer on no map"
    assert row.data(NO_MAP), "the list row carries the NOT ON A MAP tag"
    assert not panel._no_map_tag.isHidden(), "and so does the header"
    assert not panel._move_battle_btn.isEnabled(), "nothing to move"

    ok, msg = _add(ev, person)
    assert ok, msg
    tab.battle_dialogue_added(BEN, True, msg)
    assert panel._add_battle_btn.isHidden(), "not offered once a map battles it"
    assert not row.data(NO_MAP) and panel._no_map_tag.isHidden()
    # The battle is only in EVENTide's memory: the mover reads the files.
    assert not panel._move_battle_btn.isEnabled(), "saved first, then moved"
    box = panel._dialogue_edits[("Route1", "defeat")]
    assert box.get_inc_text() == WORDS["defeat"]

    # An edit in the Dialogue tab before Save reaches the file.
    box._edit.setPlainText("Changed my mind.")
    saved, problems = tab.save_dialogue_edits()
    assert problems == []
    ev._on_save()
    from eventide.backend.eventide_utils import parse_text_inc
    got = parse_text_inc(root / "data/maps/Route1/text.inc")
    assert got["Route1_Text_BenDefeat"] == "Changed my mind.$"
    assert got["Route1_Text_BenIntro"] == WORDS["intro"]
    panel._populate_dialogue_tab(BEN)
    assert panel._move_battle_btn.isEnabled(), "a saved battle can be moved"


def test_which_trainers_a_map_battles():
    """Read-only, on the reference: every battle form counts, other
    mentions (a defeated-flag list, goto_if_not_defeated) do not."""
    assert ttw._battled_in(
        "\ttrainerbattle_single TRAINER_A, X_Intro, X_Defeat\n"
        "\ttrainerbattle_earlyrival TRAINER_NONE, 0, X, Y\n"
        "\ttrainerbattle TRAINER_BATTLE_DOUBLE, TRAINER_B, 0, X, Y, Z\n"
        "\tsettrainerflag TRAINER_C\n"
        "\tgoto_if_not_defeated TRAINER_D, Somewhere\n") == {"TRAINER_A", "TRAINER_B"}
    if not (REFERENCE / "data/maps").is_dir():
        pytest.skip("needs the vanilla FireRed reference tree")
    battled = ttw._battled_trainers(str(REFERENCE))
    assert {"TRAINER_BURGLAR_RAMON", "TRAINER_YOUNGSTER_BEN"} <= battled
