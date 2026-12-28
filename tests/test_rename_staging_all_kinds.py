"""Every constant rename is STAGED until Save, and a staged rename can be
cancelled on its own (2026-11-30).

WHY
---
File > Save writes the game's headers first and applies renames last. A
handler that re-keyed its editor or the project data when the Rename window
closed therefore left Save's writers looking for a constant that was not on
disk yet:

* Moves — the renamed move's battle data was written as ``{0}`` (fixed
  earlier the same day; tests/test_rename_name_only_and_move_staging.py).
* Items — the icon table is written by constant, so Save reported "item icons
  could not be written"; and nothing renamed the item inside the OTHER cache
  files (evolution items, held items, trainer bags), so the next ordinary
  save regenerated a header naming a constant that no longer existed.
* Trainers — the editor was reloaded, discarding other unsaved trainer edits,
  and the trainer's cache entry kept naming the old party symbol.
* Abilities — the editor reported "nothing to save" as soon as its detail
  panel was flushed, so a renamed ability's new name (and ANY ability edit
  followed by a click on another ability) never reached the game files.

Now no handler re-keys anything. The editors and the project data keep the
old constant; the rename waits in the rename service; Save writes every file
under the old constant and one step converts them all, caches included.

A staged rename is shown when Rename is opened on the entry again, and can be
cancelled there. Cancelling drops that one staged rename: no file is touched
and no other unsaved edit is discarded.

Tests marked "Guard" pin behaviour that was already right; the rest were run
against the pre-change code and watched fail.
"""
import contextlib
import io
import json
import os
import re
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QLineEdit, QTreeWidget, QTreeWidgetItem, QWidget,
)

_app = QApplication.instance() or QApplication([])

from ui.custom_widgets.rename_dialog import RenameDialog  # noqa: E402

# The item / trainer / move harnesses already exist; reuse them rather than
# grow a second copy. (The fixtures are imported for pytest to find.)
from tests.test_rename_sets_the_name import (  # noqa: E402,F401
    project, quiet, _item_window, _select, _read_items, _trainers,
    _trainer_window, _select_trainer,
)
from tests.test_rename_name_only_and_move_staging import (  # noqa: E402,F401
    moves_project, prompts, species_project, _open_moves, _save, _block,
    _r, _w, _service, _bind, _tokens_left, _SPECIES_JSON,
)

# What the Rename window returns when "Cancel the staged rename" is pressed.
# Older code has no such button; the literal keeps these tests runnable
# against it (they then fail on behaviour, not on an import).
CANCEL_STAGED = getattr(RenameDialog, "CANCEL_STAGED", 2)


def _dialog(monkeypatch, *, name=None, suffix=None, result="ok", seen=None):
    """Stand in for the person at the Rename window. *result* is "ok",
    "cancel" (the ordinary Cancel button) or "unstage" (Cancel the staged
    rename)."""
    def _exec(dlg):
        if seen is not None:
            seen["name"] = dlg.display_edit.text() if dlg.display_edit else None
            seen["constant"] = dlg.get_values()[1]
            seen["staged_shown"] = getattr(dlg, "_staged_box", None) is not None
        if name is not None:
            dlg.display_edit.setText(name)
        if suffix is not None:
            dlg.suffix_edit.setText(suffix)
            dlg.suffix_edit.textEdited.emit(suffix)
        return {"ok": QDialog.DialogCode.Accepted,
                "cancel": QDialog.DialogCode.Rejected,
                "unstage": CANCEL_STAGED}[result]
    monkeypatch.setattr(RenameDialog, "exec", _exec)


@contextlib.contextmanager
def _quiet():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        yield buf


# ════════════════════════════════════════════════════════════════════════════
# 1. the Rename window
# ════════════════════════════════════════════════════════════════════════════

def _staged_dialog(**kw):
    d = RenameDialog(None, prefix="MOVE_", entity_type="Move",
                     show_display=True, **kw)
    d.set_old_constant("MOVE_POUND")
    d.set_staged_rename("MOVE_HEARTSLAP")
    d.set_display_name("Heart Slap")
    return d


def test_the_window_opens_on_the_staged_constant_and_names_it():
    d = _staged_dialog()
    assert d.get_values() == ("MOVE_POUND", "MOVE_HEARTSLAP", "Heart Slap"), (
        "OK without typing must keep what is already staged")
    assert "MOVE_POUND" in d._staged_label.text()
    assert "MOVE_HEARTSLAP" in d._staged_label.text()


def test_the_cancel_button_closes_with_its_own_result():
    d = _staged_dialog()
    d.cancel_staged_button.click()
    assert d.result() == RenameDialog.CANCEL_STAGED
    assert RenameDialog.CANCEL_STAGED not in (
        int(QDialog.DialogCode.Accepted.value),
        int(QDialog.DialogCode.Rejected.value))


def test_a_cosmetic_name_edit_keeps_the_staged_constant():
    d = _staged_dialog()
    d.display_edit.setText("HEART SLAP")
    assert d.get_values()[1] == "MOVE_HEARTSLAP"
    d.display_edit.setText("Palm Strike")
    assert d.get_values()[1] == "MOVE_PALMSTRIKE"
    d.display_edit.setText("Heart Slap")
    assert d.get_values()[1] == "MOVE_HEARTSLAP"


def test_guard_a_window_with_nothing_staged_has_no_cancel_button():
    d = RenameDialog(None, prefix="MOVE_", entity_type="Move",
                     show_display=True)
    d.set_old_constant("MOVE_POUND")
    d.set_display_name("POUND")
    assert getattr(d, "_staged_box", None) is None
    assert d.get_values()[1] == "MOVE_POUND"


# ════════════════════════════════════════════════════════════════════════════
# 2. the rename service: staging
# ════════════════════════════════════════════════════════════════════════════

def _write_caches(root):
    """The app's own cache files, naming one item, one ability and one trainer
    from several places — and a sibling of each that must never be touched."""
    _w(root, "src/data/evolutions.json", json.dumps({
        "SPECIES_TEST": [{"method": "EVO_ITEM", "param": "ITEM_LETTER",
                          "targetSpecies": "SPECIES_OTHER"}],
        "SPECIES_OTHER": [{"method": "EVO_ITEM", "param": "ITEM_LETTER_CASE",
                           "targetSpecies": "SPECIES_TEST"}],
    }, indent=4) + "\n")
    _w(root, "src/data/species.json", json.dumps({
        "SPECIES_TEST": {"name": "TEST", "species_info": {
            "itemRare": "ITEM_LETTER",
            "abilities": ["ABILITY_STENCH", "ABILITY_NONE"]}},
        "SPECIES_OTHER": {"name": "OTHER", "species_info": {
            "itemRare": "ITEM_NONE",
            "abilities": ["ABILITY_STENCHY", "ABILITY_STENCH"]}},
    }, indent=4) + "\n")
    _w(root, "src/data/trainers.json", json.dumps({
        "TRAINER_NONE": {"trainerName": '_("")', "party": "NULL"},
        "TRAINER_LEADER_BROCK": {
            "trainerName": '_("BROCK")',
            "items": "{ITEM_LETTER, ITEM_LETTER_CASE}",
            "party": "NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrock)"},
        "TRAINER_LEADER_BROCKLEY": {
            "trainerName": '_("BROCKLEY")', "items": "{}",
            "party": "NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrockley)"},
    }, indent=4) + "\n")
    _w(root, "src/data/abilities.json", json.dumps({
        "ABILITY_NONE": {"name": "NONE", "id": 0},
        "ABILITY_STENCH": {"name": "STENCH", "id": 1},
        "ABILITY_STENCHY": {"name": "STENCHY", "id": 2},
    }, indent=4) + "\n")
    _w(root, "include/constants/opponents.h",
       "#define TRAINER_NONE 0\n#define TRAINER_LEADER_BROCK 1\n"
       "#define TRAINER_LEADER_BROCKLEY 2\n")
    _w(root, "src/data/trainer_parties.h",
       "static const struct TrainerMonNoItemDefaultMoves sParty_LeaderBrock[] = {\n};\n"
       "static const struct TrainerMonNoItemDefaultMoves sParty_LeaderBrockley[] = {\n};\n")
    _w(root, "src/data/trainers.h",
       "    [TRAINER_LEADER_BROCK] = {\n"
       "        .party = NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrock),\n    },\n"
       "    [TRAINER_LEADER_BROCKLEY] = {\n"
       "        .party = NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrockley),\n    },\n")
    _w(root, "include/constants/abilities.h",
       "#define ABILITY_NONE 0\n#define ABILITY_STENCH 1\n"
       "#define ABILITY_STENCHY 2\n#define ABILITIES_COUNT 3\n")
    _w(root, "src/data/text/abilities.h",
       'static const u8 sNoneDescription[] = _("No special ability.");\n'
       'static const u8 sStenchDescription[] = _("Helps repel wild ones.");\n'
       'static const u8 sStenchyDescription[] = _("Smells a little.");\n\n'
       "const u8 *const gAbilityDescriptionPointers[ABILITIES_COUNT] =\n{\n"
       "    [ABILITY_NONE] = sNoneDescription,\n"
       "    [ABILITY_STENCH] = sStenchDescription,\n"
       "    [ABILITY_STENCHY] = sStenchyDescription,\n};\n\n"
       "const u8 gAbilityNames[ABILITIES_COUNT][ABILITY_NAME_LENGTH + 1] =\n{\n"
       '    [ABILITY_NONE] = _("-------"),\n'
       '    [ABILITY_STENCH] = _("STENCH"),\n'
       '    [ABILITY_STENCHY] = _("STENCHY"),\n};\n')
    _w(root, "src/battle_util.c",
       "    if (ability == ABILITY_STENCH || ability == ABILITY_STENCHY)\n")
    return root


def _only_these_lines_changed(before: str, after: str, old: str, new: str):
    """The file is the same text with *old* swapped for *new* as a whole
    word — same order, same formatting, nothing else."""
    pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(old) + r"(?![A-Za-z0-9_])")
    assert after == pat.sub(new, before)
    assert after != before


@pytest.fixture
def cache_project(project):
    return _write_caches(project)


def test_every_kind_of_rename_can_be_staged_found_and_dropped(cache_project):
    svc = _service(cache_project)
    svc.rename_item("ITEM_LETTER", "ITEM_NOTE", "")
    svc.rename_ability("ABILITY_STENCH", "ABILITY_REEK", "")
    svc.rename_trainer("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY")
    svc.rename_move("MOVE_POUND", "MOVE_PALM", "")
    svc.queue_species_rename("SPECIES_TEST", "SPECIES_NEWMON", "Newmon")

    assert svc.staged_rename("item", "ITEM_LETTER") == "ITEM_NOTE"
    assert svc.staged_rename("ability", "ABILITY_STENCH") == "ABILITY_REEK"
    assert svc.staged_rename("trainer", "TRAINER_LEADER_BROCK") == \
        "TRAINER_LEADER_ROCKY"
    assert svc.staged_rename("move", "MOVE_POUND") == "MOVE_PALM"
    assert svc.staged_rename("species", "SPECIES_TEST") == "SPECIES_NEWMON"
    assert svc.staged_rename("item", "ITEM_POTION") is None
    assert svc.staged_rename_count() == 5

    assert svc.unstage_rename("ability", "ABILITY_STENCH") is True
    assert svc.unstage_rename("ability", "ABILITY_STENCH") is False
    assert svc.staged_rename("ability", "ABILITY_STENCH") is None
    assert [p["op"] for p in svc.pending] == [
        "rename_item", "rename_trainer", "rename_move", "rename_species"], (
        "dropping one staged rename must leave the others alone")


@pytest.mark.parametrize("kind,first,second", [
    ("item", ("ITEM_LETTER", "ITEM_NOTE", ""), ("ITEM_LETTER", "ITEM_MEMO", "")),
    ("ability", ("ABILITY_STENCH", "ABILITY_REEK", ""),
     ("ABILITY_STENCH", "ABILITY_PONG", "")),
    ("trainer", ("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY"),
     ("TRAINER_LEADER_BROCK", "TRAINER_LEADER_STONE")),
])
def test_staging_the_same_entry_again_replaces_the_earlier_choice(
        cache_project, kind, first, second):
    svc = _service(cache_project)
    fn = getattr(svc, "rename_" + kind)
    fn(*first)
    fn(*second)
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        (second[0], second[1])]


def test_staging_a_trainer_rename_writes_nothing(cache_project):
    """It used to apply EVERY staged rename to the files on the spot."""
    svc = _service(cache_project)
    svc.rename_item("ITEM_LETTER", "ITEM_NOTE", "")
    before = {rel: _r(cache_project, rel) for rel in (
        "include/constants/opponents.h", "src/data/trainers.json",
        "src/data/items.json", "include/constants/items.h")}
    svc.rename_trainer("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY")
    assert {rel: _r(cache_project, rel) for rel in before} == before
    assert len(svc.pending) == 2


# ════════════════════════════════════════════════════════════════════════════
# 3. the rename step reaches the cache files, in place
# ════════════════════════════════════════════════════════════════════════════

def test_an_item_rename_reaches_every_cache_that_names_the_item(cache_project):
    """Left stale, the next ordinary save regenerated evolution.h and
    trainers.h from these files with a constant that no longer existed."""
    before = {rel: _r(cache_project, rel) for rel in (
        "src/data/evolutions.json", "src/data/species.json",
        "src/data/trainers.json")}
    svc = _service(cache_project)
    svc.rename_item("ITEM_LETTER", "ITEM_NOTE", "")
    svc.apply_pending()
    for rel, text in before.items():
        _only_these_lines_changed(text, _r(cache_project, rel),
                                  "ITEM_LETTER", "ITEM_NOTE")
    assert _tokens_left(cache_project, "ITEM_LETTER") == {}
    assert "ITEM_LETTER_CASE" in _r(cache_project, "src/data/evolutions.json")
    assert _read_items(cache_project)[4]["itemId"] == "ITEM_NOTE"


def test_an_ability_rename_reaches_the_species_cache(cache_project):
    before = _r(cache_project, "src/data/species.json")
    svc = _service(cache_project)
    svc.rename_ability("ABILITY_STENCH", "ABILITY_REEK", "")
    svc.apply_pending()
    _only_these_lines_changed(before, _r(cache_project, "src/data/species.json"),
                              "ABILITY_STENCH", "ABILITY_REEK")
    assert _tokens_left(cache_project, "ABILITY_STENCH") == {}
    text = _r(cache_project, "src/data/text/abilities.h")
    assert "    [ABILITY_REEK] = sReekDescription," in text
    assert 'static const u8 sReekDescription[] = _("Helps repel wild ones.");' \
        in text
    assert "    [ABILITY_STENCHY] = sStenchyDescription," in text
    assert "#define ABILITY_REEK 1" in _r(cache_project,
                                          "include/constants/abilities.h")


def test_a_trainer_rename_takes_its_party_symbol_with_it_in_the_cache(
        cache_project):
    """trainers.json kept `sParty_LeaderBrock` in the renamed trainer's
    `party` field while trainer_parties.h was renamed to the new symbol."""
    svc = _service(cache_project)
    svc.rename_trainer("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY")
    applied = svc.apply_pending()
    assert [(a["old"], a["new"]) for a in applied] == [
        ("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY")]
    cache = json.loads(_r(cache_project, "src/data/trainers.json"))
    assert cache["TRAINER_LEADER_ROCKY"]["party"] == \
        "NO_ITEM_DEFAULT_MOVES(sParty_LeaderRocky)"
    assert cache["TRAINER_LEADER_BROCKLEY"]["party"] == \
        "NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrockley)"
    parties = _r(cache_project, "src/data/trainer_parties.h")
    assert "sParty_LeaderRocky[]" in parties
    assert "sParty_LeaderBrockley[]" in parties
    used = set(re.findall(r"sParty_\w+", _r(cache_project,
                                           "src/data/trainers.json")))
    defined = set(re.findall(r"(sParty_\w+)\[\]", parties))
    assert used <= defined, f"undefined party symbols: {used - defined}"
    assert _tokens_left(cache_project, "TRAINER_LEADER_BROCK") == {}
    assert _tokens_left(cache_project, "sParty_LeaderBrock") == {}


# ════════════════════════════════════════════════════════════════════════════
# 4. items: staged, shown, cancelled
# ════════════════════════════════════════════════════════════════════════════

def _stage_item(monkeypatch, project, tmp_path):
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _dialog(monkeypatch, name="Note", suffix="QUEST_NOTE")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("ITEM_LETTER", "ITEM_QUEST_NOTE")]
    return MainWindow, win, tab, model, svc


def test_reopening_rename_shows_the_staged_item_constant(project, tmp_path,
                                                         monkeypatch, quiet):
    MainWindow, win, tab, model, svc = _stage_item(monkeypatch, project,
                                                   tmp_path)
    seen = {}
    _dialog(monkeypatch, seen=seen)                    # OK, nothing typed
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert seen == {"name": "Note", "constant": "ITEM_QUEST_NOTE",
                    "staged_shown": True}
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("ITEM_LETTER", "ITEM_QUEST_NOTE")], "OK untouched must change nothing"


def test_cancelling_a_staged_item_rename_keeps_every_other_edit(
        project, tmp_path, monkeypatch, quiet):
    before = _read_items(project)
    MainWindow, win, tab, model, svc = _stage_item(monkeypatch, project,
                                                   tmp_path)
    # an unrelated unsaved edit, made the ordinary way
    _select(tab, "ITEM_POTION")
    assert tab.set_item_name("ITEM_POTION", "RedHeart")
    _select(tab, "ITEM_LETTER")

    _dialog(monkeypatch, result="unstage")
    MainWindow._on_item_rename(win, "ITEM_LETTER")

    assert svc.pending == []
    assert any(k.get("title") == "Staged Rename Cancelled"
               for k in quiet["info"])
    data = tab.collect_all()
    assert data["ITEM_LETTER"]["english"] == "Note", (
        "cancelling the constant rename must not undo the new name")
    assert data["ITEM_POTION"]["english"] == "RedHeart", (
        "cancelling a staged rename discarded an unrelated unsaved edit")

    win.save_items_table()
    model.save()
    assert svc.apply_pending() == []
    after = _read_items(project)
    assert [e["itemId"] for e in after] == [e["itemId"] for e in before]
    assert (after[4]["english"], after[1]["english"]) == ("Note", "RedHeart")
    assert "ITEM_LETTER" in _r(project, "src/shop.c")
    assert not os.path.exists(os.path.join(str(tmp_path), "history.json"))


def test_typing_the_original_item_constant_back_cancels_the_rename(
        project, tmp_path, monkeypatch, quiet):
    MainWindow, win, tab, model, svc = _stage_item(monkeypatch, project,
                                                   tmp_path)
    _dialog(monkeypatch, suffix="LETTER")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert svc.pending == []
    assert tab.collect_all()["ITEM_LETTER"]["english"] == "Note"


def test_choosing_another_item_constant_replaces_the_staged_one(
        project, tmp_path, monkeypatch, quiet):
    MainWindow, win, tab, model, svc = _stage_item(monkeypatch, project,
                                                   tmp_path)
    _dialog(monkeypatch, suffix="MEMO")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("ITEM_LETTER", "ITEM_MEMO")]


def test_a_name_typed_after_staging_is_not_overwritten_by_the_rename(
        project, tmp_path, monkeypatch, quiet):
    """The staged rename used to carry the name it was made with, and applied
    it at Save — over a newer name typed in the Name box in between."""
    MainWindow, win, tab, model, svc = _stage_item(monkeypatch, project,
                                                   tmp_path)
    assert tab.set_item_name("ITEM_LETTER", "Memo")       # typed afterwards
    win.save_items_table()
    model.save()
    svc.apply_pending()
    after = _read_items(project)
    assert (after[4]["itemId"], after[4]["english"]) == ("ITEM_QUEST_NOTE",
                                                         "Memo")


# ════════════════════════════════════════════════════════════════════════════
# 5. trainers: staged, no reload, cancelled
# ════════════════════════════════════════════════════════════════════════════

def test_a_staged_trainer_rename_keeps_other_unsaved_trainer_edits(
        project, tmp_path, monkeypatch, quiet):
    """The handler used to reload the whole Trainers editor from the project
    data, which threw away every trainer edit the editor had not flushed."""
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_GRUNT_ONE")
    assert tab.set_trainer_name("TRAINER_GRUNT_ONE", "Gruff")
    _select_trainer(tab, "TRAINER_LEADER_BROCK")

    _dialog(monkeypatch, suffix="LEADER_ROCKY")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")

    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("TRAINER_LEADER_BROCK", "TRAINER_LEADER_ROCKY")]
    assert calls["reload"] == 0, "the Trainers editor was reloaded"
    flushed = tab.flush()
    assert flushed["TRAINER_GRUNT_ONE"]["trainerName"] == '_("Gruff")'
    assert "TRAINER_LEADER_BROCK" in flushed
    assert "TRAINER_LEADER_ROCKY" not in flushed


def test_cancelling_a_staged_trainer_rename(project, tmp_path, monkeypatch,
                                            quiet):
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    _dialog(monkeypatch, name="Rocky", suffix="LEADER_ROCKY")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")

    seen = {}
    _dialog(monkeypatch, result="unstage", seen=seen)
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")
    assert seen == {"name": "Rocky", "constant": "TRAINER_LEADER_ROCKY",
                    "staged_shown": True}
    assert svc.pending == []
    assert tab.flush()["TRAINER_LEADER_BROCK"]["trainerName"] == '_("Rocky")'
    assert calls["reload"] == 0


def test_a_trainer_cannot_be_renamed_onto_an_existing_trainer(
        project, tmp_path, monkeypatch, quiet):
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    _dialog(monkeypatch, suffix="GRUNT_ONE")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")
    assert svc.pending == [] and quiet["warn"]


# ════════════════════════════════════════════════════════════════════════════
# 6. abilities: the real editor, the real writers, the real rename step
# ════════════════════════════════════════════════════════════════════════════

class _AbilitySource:
    """The slice of the data manager the ability paths use. Unlike moves,
    ``get_pokemon_abilities`` really does hand out the live dict, so a plain
    dict is a faithful stand-in here."""

    def __init__(self, root, abilities):
        self.data = {}
        self._abilities = abilities
        from tests.test_rename_name_only_and_move_staging import _service
        self.refactor_service = _service(root)

    def get_pokemon_abilities(self):
        return self._abilities

    def get_pokemon_data(self):
        return {}

    def get_ability_data(self, const, key):
        return self._abilities.get(const, {}).get(key)

    def set_ability_data(self, const, key, value):
        self._abilities.setdefault(const, {})[key] = value


def _open_abilities(root):
    import ui.mainwindow as mw
    from ui.abilities_tab_widget import AbilitiesTabWidget
    # Constants and ids from the header; names and descriptions are added by
    # the app's own loader below. Reading them from disk each time is what
    # makes a second _open_abilities() a real "reload".
    abilities = {}
    for const, value in re.findall(
            r"#define\s+(ABILITY_\w+)\s+(\d+)",
            _r(root, "include/constants/abilities.h")):
        abilities[const] = {"name": const[len("ABILITY_"):], "id": int(value)}
    win = QWidget()
    win.source_data = _AbilitySource(root, abilities)
    win.project_info = {"dir": str(root)}
    win.local_util = types.SimpleNamespace(repo_root=lambda: str(root))
    win._loading_depth = 0
    win._loading_guard = lambda: contextlib.nullcontext()
    win.abilities_tab = AbilitiesTabWidget()
    win._enrich_abilities_from_text = mw.MainWindow._enrich_abilities_from_text
    win._refresh_ability_combos = lambda: None
    win.log = lambda *a, **k: None
    win.edited = []
    win._on_ability_edited = lambda: win.edited.append(
        win.abilities_tab._current_ability)
    win.abilities_tab.data_changed.connect(win._on_ability_edited)
    _bind(win, "load_abilities_editor", "save_abilities_editor",
          "_write_abilities_constants", "_write_abilities_text",
          "_staged_rename_for", "_cancel_staged_rename",
          "_record_flush_errors")
    with _quiet():
        win.load_abilities_editor()
    win.edited.clear()
    return win


def _pick(tab, const):
    for i in range(tab._list.count()):
        if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(const)


def _save_abilities(win):
    """The ability steps of File > Save, in the app's order."""
    with _quiet():
        win.save_abilities_editor()
        return win.source_data.refactor_service.apply_pending() or []


def _rename_ability(monkeypatch, win, const, **kw):
    import ui.mainwindow as mw
    _pick(win.abilities_tab, const)
    _dialog(monkeypatch, **kw)
    mw.MainWindow._on_ability_rename(win, const)


def test_an_ability_edit_survives_clicking_another_ability(cache_project):
    """Not a rename at all — the root of the ability rename bug. The editor
    said "nothing to save" once its detail panel had been flushed, so Save
    skipped the abilities files."""
    win = _open_abilities(cache_project)
    tab = win.abilities_tab
    _pick(tab, "ABILITY_STENCH")
    tab._detail.edit_desc.setPlainText("Smells new.")
    _pick(tab, "ABILITY_STENCHY")                    # flushes the panel
    assert tab.has_unsaved_changes(), (
        "the editor forgot it had an unsaved ability edit")
    _save_abilities(win)
    assert 'sStenchDescription[] = _("Smells new.");' in _r(
        cache_project, "src/data/text/abilities.h")


def test_a_name_only_ability_change_reaches_the_game_files(
        cache_project, monkeypatch, prompts):
    win = _open_abilities(cache_project)
    _rename_ability(monkeypatch, win, "ABILITY_STENCH", name="Stench")
    assert prompts == ["Name Updated"]
    assert win.source_data.refactor_service.pending == []
    assert win.abilities_tab.has_unsaved_changes()
    assert "ABILITY_STENCH" in win.edited
    _save_abilities(win)
    text = _r(cache_project, "src/data/text/abilities.h")
    assert '    [ABILITY_STENCH] = _("Stench"),' in text
    assert '    [ABILITY_STENCHY] = _("STENCHY"),' in text


def test_a_staged_ability_rename_rekeys_nothing_in_memory(
        cache_project, monkeypatch, prompts):
    win = _open_abilities(cache_project)
    tab = win.abilities_tab
    _rename_ability(monkeypatch, win, "ABILITY_STENCH", name="Reek")
    svc = win.source_data.refactor_service
    assert prompts == ["Rename Queued"]
    assert [(p["old"], p["new"], p["display"]) for p in svc.pending] == [
        ("ABILITY_STENCH", "ABILITY_REEK", "")]
    assert "ABILITY_STENCH" in tab.get_abilities_data()
    assert "ABILITY_REEK" not in tab.get_abilities_data()
    assert "ABILITY_STENCH" in win.source_data.get_pokemon_abilities()
    assert "ABILITY_REEK" not in win.source_data.get_pokemon_abilities()
    assert tab._current_ability == "ABILITY_STENCH"
    assert tab.get_abilities_data()["ABILITY_STENCH"]["display_name"] == "Reek"


def test_an_ability_constant_rename_through_save(cache_project, monkeypatch,
                                                 prompts):
    win = _open_abilities(cache_project)
    tab = win.abilities_tab
    _pick(tab, "ABILITY_STENCH")
    tab._detail.edit_desc.setPlainText("Smells new.")   # edited, then renamed
    _rename_ability(monkeypatch, win, "ABILITY_STENCH", name="Reek")
    applied = _save_abilities(win)

    assert [(a["old"], a["new"]) for a in applied] == [
        ("ABILITY_STENCH", "ABILITY_REEK")]
    text = _r(cache_project, "src/data/text/abilities.h")
    assert 'static const u8 sReekDescription[] = _("Smells new.");' in text, (
        "the description edit made before the rename was lost")
    assert "    [ABILITY_REEK] = sReekDescription," in text
    assert '    [ABILITY_REEK] = _("Reek"),' in text
    assert "sStenchDescription" not in text
    assert "sStenchyDescription" in text
    names = re.findall(r"^    \[(ABILITY_\w+)\] = _\(", text, re.M)
    assert names == ["ABILITY_NONE", "ABILITY_REEK", "ABILITY_STENCHY"]
    consts = _r(cache_project, "include/constants/abilities.h")
    assert re.search(r"#define\s+ABILITY_REEK\s+1\b", consts)
    assert re.search(r"#define\s+ABILITY_STENCHY\s+2\b", consts)
    assert _tokens_left(cache_project, "ABILITY_STENCH") == {}
    assert "ABILITY_REEK || ability == ABILITY_STENCHY" in _r(
        cache_project, "src/battle_util.c")
    species = json.loads(_r(cache_project, "src/data/species.json"))
    assert species["SPECIES_TEST"]["species_info"]["abilities"] == [
        "ABILITY_REEK", "ABILITY_NONE"]

    again = _open_abilities(cache_project)             # what the reload sees
    data = again.abilities_tab.get_abilities_data()
    assert sorted(data) == ["ABILITY_NONE", "ABILITY_REEK", "ABILITY_STENCHY"]
    assert (data["ABILITY_REEK"]["display_name"],
            data["ABILITY_REEK"]["description"],
            data["ABILITY_REEK"]["id"]) == ("Reek", "Smells new.", 1)


def test_cancelling_a_staged_ability_rename_keeps_every_other_edit(
        cache_project, monkeypatch, prompts):
    win = _open_abilities(cache_project)
    tab = win.abilities_tab
    _pick(tab, "ABILITY_STENCHY")
    tab._detail.edit_desc.setPlainText("Other edit.")
    _rename_ability(monkeypatch, win, "ABILITY_STENCH", name="Reek")

    seen = {}
    _rename_ability(monkeypatch, win, "ABILITY_STENCH", result="unstage",
                    seen=seen)
    assert seen == {"name": "Reek", "constant": "ABILITY_REEK",
                    "staged_shown": True}
    assert win.source_data.refactor_service.pending == []
    assert "Staged Rename Cancelled" in prompts

    assert _save_abilities(win) == []
    text = _r(cache_project, "src/data/text/abilities.h")
    assert '    [ABILITY_STENCH] = _("Reek"),' in text       # the name stays
    assert 'sStenchyDescription[] = _("Other edit.");' in text
    assert "ABILITY_REEK" not in text
    assert re.search(r"#define\s+ABILITY_STENCH\s+1\b",
                     _r(cache_project, "include/constants/abilities.h"))


# ════════════════════════════════════════════════════════════════════════════
# 7. moves: cancelling, with the real data manager
# ════════════════════════════════════════════════════════════════════════════

def test_cancelling_a_staged_move_rename_keeps_every_other_edit(
        monkeypatch, prompts, moves_project):
    import ui.mainwindow as mw
    mgr, win = _open_moves(moves_project)
    editor = win.ui.moves_widget
    editor._select_move("MOVE_POUND")
    _dialog(monkeypatch, name="Heart Slap")
    mw.MainWindow._on_move_rename(win, "MOVE_POUND")
    assert [(p["old"], p["new"]) for p in mgr.refactor_service.pending] == [
        ("MOVE_POUND", "MOVE_HEARTSLAP")]

    editor._select_move("MOVE_SCRATCH")              # an unrelated edit
    editor._moves_data["MOVE_SCRATCH"]["power"] = 41
    editor._any_edit_since_load = True
    editor._select_move("MOVE_POUND")

    seen = {}
    _dialog(monkeypatch, result="unstage", seen=seen)
    mw.MainWindow._on_move_rename(win, "MOVE_POUND")
    assert seen == {"name": "Heart Slap", "constant": "MOVE_HEARTSLAP",
                    "staged_shown": True}
    assert mgr.refactor_service.pending == []

    assert _save(mgr, win) == []
    battle = _r(moves_project, "src/data/battle_moves.h")
    assert ".power = 40," in _block(battle, "MOVE_POUND")
    assert ".power = 41," in _block(battle, "MOVE_SCRATCH")
    assert "MOVE_HEARTSLAP" not in battle
    assert '[MOVE_POUND] = _("Heart Slap"),' in _r(
        moves_project, "src/data/text/move_names.h")
    assert "#define MOVE_POUND 1" in _r(moves_project,
                                        "include/constants/moves.h")


def test_reopening_rename_on_a_move_shows_the_name_set_this_session(
        monkeypatch, prompts, moves_project):
    """The window used to read the name from the project data, which does not
    have a name changed this session until Save."""
    import ui.mainwindow as mw
    mgr, win = _open_moves(moves_project)
    win.ui.moves_widget._select_move("MOVE_KARATE_CHOP")
    _dialog(monkeypatch, name="Karate Chop")
    mw.MainWindow._on_move_rename(win, "MOVE_KARATE_CHOP")
    seen = {}
    _dialog(monkeypatch, result="cancel", seen=seen)
    mw.MainWindow._on_move_rename(win, "MOVE_KARATE_CHOP")
    assert (seen["name"], seen["constant"]) == ("Karate Chop",
                                                "MOVE_KARATE_CHOP")


# ════════════════════════════════════════════════════════════════════════════
# 8. Pokemon: Tools > Rename, and cancelling
# ════════════════════════════════════════════════════════════════════════════

def _species_window(root, on_screen):
    """A stand-in Pokemon tab with three species listed and one on screen,
    over the REAL rename service."""
    names = {k: v["name"] for k, v in _SPECIES_JSON.items()}
    memory = dict(names)
    tree = QTreeWidget()
    for const in ("SPECIES_TEST", "SPECIES_OTHER", "SPECIES_LAST"):
        tree.addTopLevelItem(QTreeWidgetItem([names[const], const]))
    win = QWidget()
    win.source_data = types.SimpleNamespace(
        refactor_service=_service(root),
        get_species_info=lambda sp, key, form=None: memory.get(sp),
        set_species_display_name=lambda sp, d: memory.__setitem__(sp, d))
    win.ui = types.SimpleNamespace(tree_pokemon=tree, species_name=QLineEdit())
    win.previous_selected_species = on_screen
    win.previous_selected_form = None
    win.ui.species_name.setText(names[on_screen])
    for i in range(tree.topLevelItemCount()):
        if tree.topLevelItem(i).text(1) == on_screen:
            tree.setCurrentItem(tree.topLevelItem(i))
    win._mark_list_item_dirty = lambda *a, **k: None
    win.sectionDirtyChanged = types.SimpleNamespace(emit=lambda *a: None)
    _bind(win, "_relabel_evo_species", "_show_species_name", "_apply_species_name_only",
          "_staged_rename_for", "_cancel_staged_rename")
    return win


def _rows(win):
    tree = win.ui.tree_pokemon
    return {tree.topLevelItem(i).text(1): tree.topLevelItem(i).text(0)
            for i in range(tree.topLevelItemCount())}


def _answer(monkeypatch, apply_rename):
    """Answer the "Apply Rename?" question; record every prompt."""
    import ui.mainwindow as mw
    seen = []

    def _maybe(**k):
        seen.append(k.get("title"))
        if k.get("title") == "Apply Rename?" and not apply_rename:
            return mw.QMessageBox.StandardButton.No
        return mw.QMessageBox.StandardButton.Yes
    monkeypatch.setattr(mw, "maybe_exec", _maybe)
    return seen


def test_renaming_another_pokemon_leaves_the_one_on_screen_alone(
        species_project, monkeypatch):
    """Tools > Rename lets you pick any species. The handler wrote the new
    name into the Name box and the selected row whichever species they
    belonged to; Save reads the Name box back for the species on screen, so
    the one being looked at was renamed too."""
    from ui.mainwindow import MainWindow
    win = _species_window(species_project, on_screen="SPECIES_OTHER")
    _answer(monkeypatch, apply_rename=True)
    _dialog(monkeypatch, name="Newmon")
    MainWindow.rename_entity(win, species="SPECIES_TEST")

    svc = win.source_data.refactor_service
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("SPECIES_TEST", "SPECIES_NEWMON")]
    assert win.ui.species_name.text() == "OTHER", (
        "the Name box of the species on screen was overwritten")
    assert _rows(win) == {"SPECIES_TEST": "Newmon", "SPECIES_OTHER": "OTHER",
                          "SPECIES_LAST": "LAST"}


def test_answering_no_to_apply_rename_changes_nothing(species_project,
                                                      monkeypatch):
    """The new name used to go on screen BEFORE the question, so "No" still
    left it in the Name box for Save to pick up."""
    from ui.mainwindow import MainWindow
    win = _species_window(species_project, on_screen="SPECIES_TEST")
    seen = _answer(monkeypatch, apply_rename=False)
    _dialog(monkeypatch, name="Newmon")
    MainWindow.rename_entity(win, species="SPECIES_TEST")

    assert seen == ["Apply Rename?"]
    assert win.source_data.refactor_service.pending == []
    assert win.ui.species_name.text() == "TEST"
    assert _rows(win)["SPECIES_TEST"] == "TEST"


def test_guard_renaming_the_pokemon_on_screen_shows_its_new_name(
        species_project, monkeypatch):
    from ui.mainwindow import MainWindow
    win = _species_window(species_project, on_screen="SPECIES_TEST")
    _answer(monkeypatch, apply_rename=True)
    _dialog(monkeypatch, name="Newmon")
    MainWindow.rename_entity(win, species="SPECIES_TEST")
    assert win.ui.species_name.text() == "Newmon"
    assert _rows(win)["SPECIES_TEST"] == "Newmon"


def test_cancelling_a_staged_pokemon_rename_puts_its_name_back(
        species_project, monkeypatch):
    from ui.mainwindow import MainWindow
    win = _species_window(species_project, on_screen="SPECIES_TEST")
    prompts_seen = _answer(monkeypatch, apply_rename=True)
    _dialog(monkeypatch, name="Newmon")
    MainWindow.rename_entity(win, species="SPECIES_TEST")

    seen = {}
    _dialog(monkeypatch, result="unstage", seen=seen)
    MainWindow.rename_entity(win, species="SPECIES_TEST")
    assert seen == {"name": "Newmon", "constant": "SPECIES_NEWMON",
                    "staged_shown": True}
    assert win.source_data.refactor_service.pending == []
    assert "Staged Rename Cancelled" in prompts_seen
    assert win.ui.species_name.text() == "TEST", (
        "the staged name was left in the Name box, where Save would read it")
    assert _rows(win)["SPECIES_TEST"] == "TEST"

    before = {rel: _r(species_project, rel) for rel in (
        "src/data/text/species_names.h", "src/data/species.json",
        "src/graphics.c")}
    assert win.source_data.refactor_service.apply_pending() == []
    assert {rel: _r(species_project, rel) for rel in before} == before


def test_reopening_a_staged_pokemon_rename_and_pressing_ok_changes_nothing(
        species_project, monkeypatch):
    """Guard: OK without typing never stacked a second rename."""
    from ui.mainwindow import MainWindow
    win = _species_window(species_project, on_screen="SPECIES_TEST")
    prompts_seen = _answer(monkeypatch, apply_rename=True)
    _dialog(monkeypatch, name="Newmon")
    MainWindow.rename_entity(win, species="SPECIES_TEST")
    del prompts_seen[:]
    _dialog(monkeypatch)                                # OK, nothing typed
    MainWindow.rename_entity(win, species="SPECIES_TEST")
    svc = win.source_data.refactor_service
    assert prompts_seen == []
    assert [(p["old"], p["new"], p["display"]) for p in svc.pending] == [
        ("SPECIES_TEST", "SPECIES_NEWMON", "Newmon")]
