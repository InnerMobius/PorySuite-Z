"""Battle texts are shown and saved wherever they are defined.

THE BUG (2026-12-16). "Move battle to another map" leaves a defeat text behind when a rematch script
still uses it. The Trainer editor and EVENTide read only the battle's new map, so the box vanished
from one and was empty in the other, and words typed into the empty one were dropped on Save.

Two more losses in the Trainer editor, found on the way: clicking another trainer before saving threw
away dialogue edits, and Save wrote every box on screen, changed or not, putting old words back over
an edit made elsewhere.

Vanilla-style names on an invented project in tmp_path.
"""
from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace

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
from eventide.backend.trainer_mover import TrainerMover  # noqa: E402

_APP = QApplication.instance() or QApplication([])

EDDIE, GARY = "TRAINER_JUGGLER_EDDIE", "TRAINER_HIKER_GARY"
NEW, OLD = "data/maps/Route1", "data/maps/Route11"
DEFEAT = "Route11_Text_EddieDefeat"
REMATCH_INTRO = "Route11_Text_EddieRematchIntro"


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _npc(script):
    return {"graphics_id": "OBJ_EVENT_GFX_ROCKER", "x": 3, "y": 4, "elevation": 3,
            "movement_type": "MOVEMENT_TYPE_FACE_UP", "movement_range_x": 1,
            "movement_range_y": 1, "trainer_type": "TRAINER_TYPE_NORMAL",
            "trainer_sight_or_berry_tree_id": "3", "script": script, "flag": "0"}


@pytest.fixture
def game(tmp_path, monkeypatch):
    """Eddie's battle, already moved from Route11 to Route1 by the real mover."""
    for name in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(
            lambda *a, **k: QMessageBox.StandardButton.Yes), raising=False)
    monkeypatch.setattr(eet, "_ALL_SCRIPTS", {})
    root = tmp_path / "game"
    for name, npcs in (("Route1", []), ("Route11", [_npc("Route11_EventScript_Eddie")])):
        _write(root / "data/maps" / name / "map.json", json.dumps(
            {"id": "MAP_" + name.upper(), "name": name, "object_events": npcs,
             "warp_events": [], "coord_events": [], "bg_events": []}, indent=2) + "\n")
        _write(root / "data/maps" / name / "scripts.inc", f"{name}_MapScripts::\n\t.byte 0\n")
    _write(root / NEW / "text.inc", 'Route1_Text_Sign::\n    .string "ROUTE 1$"\n')
    _write(root / OLD / "text.inc",
           'Route11_Text_EddieIntro::\n    .string "Watch me juggle!$"\n\n'
           f'{DEFEAT}::\n    .string "Dropped it!$"\n\n'
           'Route11_Text_EddiePostBattle::\n    .string "I need practice.$"\n')
    _write(root / "data/text/trainers.inc", f'{REMATCH_INTRO}::\n    .string "Again!$"\n')
    _write(root / "data/scripts/trainers.inc",
           'Route11_EventScript_Eddie::\n'
           f'\ttrainerbattle_single {EDDIE}, Route11_Text_EddieIntro, {DEFEAT}\n'
           '\tspecialvar VAR_RESULT, ShouldTryRematchBattle\n'
           '\tgoto_if_eq VAR_RESULT, TRUE, Route11_EventScript_EddieRematch\n'
           '\tmsgbox Route11_Text_EddiePostBattle, MSGBOX_AUTOCLOSE\n\tend\n\n'
           'Route11_EventScript_EddieRematch::\n'
           f'\ttrainerbattle_rematch {EDDIE}, {REMATCH_INTRO}, {DEFEAT}\n'
           '\tmsgbox Route11_Text_EddiePostBattle, MSGBOX_AUTOCLOSE\n\tend\n')
    _write(root / "data/event_scripts.s", "".join(
        f'\t.include "data/maps/{m}/{k}.inc"\n' for k in ("scripts", "text")
        for m in ("Route1", "Route11")))
    _write(root / "src/data/trainer_parties.h", "")
    _write(root / "include/constants/opponents.h",
           f"#define {EDDIE} 1\n#define {GARY} 2\n")
    assert TrainerMover(str(root)).move(EDDIE, "Route11", "Route1")["ok"]
    assert DEFEAT in (root / NEW / "scripts.inc").read_text()
    assert DEFEAT + "::" in (root / OLD / "text.inc").read_text(), "the move left it behind"
    return root


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def _changed(before, root):
    after = _tree(root)
    return sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))


# ── Trainer editor ──────────────────────────────────────────────────────────

@pytest.fixture
def trainers(game):
    tab = ttw.TrainersTabWidget()
    tab.load({c: {"trainerName": f'_("{c[-4:]}")', "party": "NO_ITEM_DEFAULT_MOVES(sParty_X)"}
              for c in (EDDIE, GARY)}, str(game))
    _select(tab, EDDIE)
    return tab, game


def _select(tab, const):
    for i in range(tab._list.count()):
        if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(const)


def _box(tab, kind, where="Route1"):
    return tab._detail_panel._dialogue_edits[(where, kind)]


def _save(tab):
    """The real Save step for this editor. Returns the problems it reports."""
    import mainwindow as mw
    problems = []
    data = SimpleNamespace(data={})
    mw.MainWindow._save_trainers_editor(SimpleNamespace(
        source_data=SimpleNamespace(data={"pokemon_trainers": data}),
        trainers_editor=tab, project_info={"dir": tab._project_root},
        log=lambda *_: None, _record_flush_errors=lambda who, errs: problems.extend(errs)))
    return problems


def test_every_text_of_a_moved_battle_is_shown(trainers):
    tab, _root = trainers
    assert {k: _box(tab, k).get_display_text() for k in ("intro", "defeat", "post")} == {
        "intro": "Watch me juggle!", "defeat": "Dropped it!", "post": "I need practice."}


def test_an_edit_goes_to_the_file_that_defines_the_text(trainers):
    tab, root = trainers
    before = _tree(root)
    _box(tab, "defeat")._edit.setPlainText("You're a star!")
    assert _save(tab) == []
    assert _changed(before, root) == [OLD + "/text.inc"]
    assert (root / OLD / "text.inc").read_bytes() == before[OLD + "/text.inc"].replace(
        b"Dropped it!", b"You're a star!")


def test_looking_and_saving_changes_nothing(trainers):
    tab, root = trainers
    before = _tree(root)
    _select(tab, GARY)
    _select(tab, EDDIE)
    assert _save(tab) == []
    assert _changed(before, root) == []


def test_an_edit_survives_clicking_another_trainer(trainers):
    tab, root = trainers
    _box(tab, "defeat")._edit.setPlainText("Kept!")
    _select(tab, GARY)
    _select(tab, EDDIE)
    assert _box(tab, "defeat").get_display_text() == "Kept!"
    _select(tab, GARY)
    assert _save(tab) == []
    assert "Kept!$" in (root / OLD / "text.inc").read_text()


def test_an_untouched_box_never_overwrites_a_newer_text(trainers):
    tab, root = trainers
    new, old = root / NEW / "text.inc", root / OLD / "text.inc"
    new.write_bytes(new.read_bytes().replace(b"Watch me juggle!", b"Edited elsewhere"))
    _box(tab, "defeat")._edit.setPlainText("New defeat")
    assert _save(tab) == []
    assert "Edited elsewhere" in new.read_text()
    assert "New defeat$" in old.read_text()


def test_a_text_that_cannot_be_saved_is_reported_and_kept(trainers):
    tab, root = trainers
    path = root / OLD / "text.inc"
    _box(tab, "defeat")._edit.setPlainText("Do not lose me")
    good = path.read_bytes()
    path.write_bytes(good.replace(DEFEAT.encode(), b"Route11_Text_Other"))
    assert any(DEFEAT in p for p in _save(tab))
    path.write_bytes(good)
    assert _save(tab) == []
    assert "Do not lose me$" in path.read_text()


def test_a_battle_still_in_the_shared_file_shows_all_three(game):
    """The stock layout, before any move."""
    (game / NEW / "scripts.inc").write_text("Route1_MapScripts::\n\t.byte 0\n")
    path = game / OLD / "text.inc"
    path.write_text('Route11_Text_EddieIntro::\n    .string "Hi$"\n' + path.read_text())
    shared = game / "data/scripts/trainers.inc"
    shared.write_text(
        'Route11_EventScript_Eddie::\n'
        f'\ttrainerbattle_single {EDDIE}, Route11_Text_EddieIntro, {DEFEAT}\n'
        '\tmsgbox Route11_Text_EddiePostBattle, MSGBOX_AUTOCLOSE\n\tend\n' + shared.read_text())
    tab = ttw.TrainersTabWidget()
    tab.load({EDDIE: {"trainerName": '_("ED")', "party": ""}}, str(game))
    assert set(tab._detail_panel._dialogue_edits) == {
        ("Route11", k) for k in ("intro", "defeat", "post")}


@pytest.mark.parametrize("script, want", [
    ("A::\n\ttrainerbattle_single T_ONE_2, X, Y\n\ttrainerbattle_single T_ONE, I, D\n",
     {"intro": "I", "defeat": "D"}),
    ("A::\n\ttrainerbattle_no_intro T_ONE, D\n\tmsgbox P\n", {"defeat": "D", "post": "P"}),
    ("A::\n\ttrainerbattle_earlyrival T_ONE, FLAGS, D, V\n", {"defeat": "D"}),
    ("A::\n\tmsgbox Before\n\ttrainerbattle_single T_ONE, I, D, After, NO_MUSIC\n\tend\n"
     "After::\n\tmsgbox P, MSGBOX_NPC\n", {"intro": "I", "defeat": "D", "post": "P"}),
    ("A::\n\ttrainerbattle_rematch T_ONE, I, D\n", {}),
])
def test_reading_a_battles_texts(script, want):
    assert ttw._battle_text_labels(script, "T_ONE")[1] == want


# ── EVENTide ────────────────────────────────────────────────────────────────

class _MW:
    def __init__(self, root):
        self.project_dir, self.said = str(root), []

    def log_message(self, text, *a, **k):
        self.said.append(text)

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


def _open(root, folder, script):
    tab = eet.EventEditorTab(_MW(root))
    tab._root_dir = root
    tab._load_map(root / "data/maps" / folder)
    i = next(i for i, o in enumerate(tab._objects) if o.get("script") == script)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab


def _battle_widget(tab, kind="trainerbattle_single"):
    cmds = tab._objects[tab._current_obj_idx]["_pages"][0]["commands"]
    cmd = next(c for c in cmds if c and c[0] == kind)
    trainer, intro, defeat = [a.strip() for a in cmd[1].split(",")][:3]
    return eet._TrainerBattleWidget(kind, trainer, intro, defeat)


def test_eventide_shows_the_text_left_on_the_old_map(game):
    tab = _open(game, "Route1", "Route1_EventScript_Eddie")
    assert not tab._objects[tab._current_obj_idx].get("_raw_mode")
    w = _battle_widget(tab)
    assert "Dropped it!" in w._defeat_edit.get_display_text()


def test_eventide_untouched_save_changes_nothing(game):
    tab = _open(game, "Route1", "Route1_EventScript_Eddie")
    _battle_widget(tab)
    before = _tree(game)
    tab._on_save()
    assert _changed(before, game) == []


def test_eventide_edit_goes_back_to_the_old_map(game):
    tab = _open(game, "Route1", "Route1_EventScript_Eddie")
    before = _tree(game)
    w = _battle_widget(tab)
    w._defeat_edit._edit.setPlainText("You're a star!")
    tab._mark_dirty()
    tab._on_save()
    assert _changed(before, game) == [OLD + "/text.inc"]
    assert "You're a star!" in (game / OLD / "text.inc").read_text()


@pytest.mark.parametrize("label, owner", [
    (REMATCH_INTRO, "data/text/trainers.inc"),        # a project-wide text
    ("Route1_Text_BrandNew", NEW + "/text.inc"),      # defined nowhere yet
])
def test_eventide_text_under_another_label_is_saved(game, label, owner):
    tab = _open(game, "Route1", "Route1_EventScript_Eddie")
    before = _tree(game)
    w = _battle_widget(tab)
    w.defeat_combo.setCurrentText(label)
    w._defeat_edit._edit.setPlainText("Typed here")
    page = tab._objects[tab._current_obj_idx]["_pages"][0]
    page["commands"] = [w.to_tuple() if c and c[0] == "trainerbattle_single" else c
                        for c in page["commands"]]
    tab._display_object(tab._current_obj_idx)
    tab._loading = False
    tab._mark_dirty()
    tab._on_save()
    assert _changed(before, game) == sorted([NEW + "/scripts.inc", owner])
    text = (game / owner).read_text()
    assert text.count(label + "::") == 1 and "Typed here" in text


def test_saving_both_editors_keeps_the_newest_words(game, monkeypatch):
    """Save All writes the Trainer editor first, then EVENTide, which holds its own copy. Answering
    "save anyway" to its changed-on-disk question must not bring the old words back."""
    monkeypatch.setattr(eet.EventEditorTab, "_confirm_overwrite_external", lambda *_: True)
    ev = _open(game, "Route1", "Route1_EventScript_Eddie")
    tab = ttw.TrainersTabWidget()
    tab.load({EDDIE: {"trainerName": '_("ED")', "party": ""}}, str(game))
    for kind in ("intro", "defeat"):
        _box(tab, kind)._edit.setPlainText(f"Newest {kind}")
    assert _save(tab) == []
    ev._mark_dirty()
    ev._on_save()
    assert "Newest intro$" in (game / NEW / "text.inc").read_text()
    assert "Newest defeat$" in (game / OLD / "text.inc").read_text()
