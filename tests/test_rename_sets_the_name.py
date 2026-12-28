"""The Rename button on the Items and Trainers screens must rename the THING —
its in-game name as well as its constant — and must never damage the item table
doing it.

WHAT WAS WRONG (2026-11-30)
---------------------------
* The Item and Trainer rename dialogs had no Name box. Renaming an item only
  changed its constant; the in-game name had to be fixed separately in the
  editor's own Name field. Moves, Abilities and Species already had the box.
* Saving an item CONSTANT rename moved the item to the END of items.json and
  shifted every later item onto the wrong data. items.json is positional: an
  item's place in the list IS its index in the game's item table. The saver
  rebuilt the list from the load-time order, saw the old constant missing from
  the editing data, dropped that slot and appended the new constant at the end.
* The rename service's own items.json step did nothing at all: it was written
  for a file keyed by constant, and items.json is {"items": [...]}.
* Item (and move) renames were never reported as applied, so the post-save
  "Renamed: X -> Y" line and the project reload were skipped.

WHAT MUST NOT BREAK
-------------------
* Opening the Item or Trainer rename dialog and pressing OK changes NOTHING.
  The Name box does not drive the constant there (it would turn
  ITEM_SAFARI_BALL into ITEM_SAFARIBALL the moment the dialog opened).
* A stored name is never truncated by the dialog, however long it is.
* An emptied Name box never blanks an item's name.
* A trainer whose name is deliberately blank keeps it blank when only its
  constant is renamed.
* A capitalisation-only change (LETTER -> Letter) is a real change.
* The renamed item keeps its slot; every other slot holds what it held before.
* In the Species / Move / Ability dialogs a new name still drives the constant.

Every test here was run against the pre-fix code first and watched fail.
"""
import io
import json
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

_app = QApplication.instance() or QApplication([])

from ui.custom_widgets.rename_dialog import RenameDialog  # noqa: E402


# ════════════════════════════════════════════════════════════════════════════
# helpers
# ════════════════════════════════════════════════════════════════════════════

_FILLER = {"english": "????????", "itemId": "ITEM_NONE", "price": 0,
           "description_english": "?????", "pocket": "POCKET_ITEMS"}


def _item(const, name, price=10):
    return {"english": name, "itemId": const, "price": price,
            "description_english": "desc", "pocket": "POCKET_ITEMS"}


def _items_payload():
    """A small positional table with duplicate filler slots, like the real one."""
    return {"items": [
        dict(_FILLER),
        _item("ITEM_POTION", "RecoveryHeart", 300),
        _item("ITEM_SAFARI_BALL", "SAFARI BALL", 0),
        dict(_FILLER),
        _item("ITEM_LETTER", "LETTER", 0),
        _item("ITEM_EON_TICKET", "EON TICKET", 0),
        dict(_FILLER),
        _item("ITEM_POKEBLOCK_CASE", "{POKEBLOCK} CASE", 0),
        _item("ITEM_LAST", "Last Thing", 5),
    ]}


_CHARMAP = "\n".join(
    [f"'{c}' = BB" for c in
     "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"]
    + ["' ' = 00", "POKEBLOCK = 55 56 57 58 59", ""])


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "src" / "data").mkdir(parents=True)
    (root / "include" / "constants").mkdir(parents=True)
    (root / "data" / "maps" / "TestMap").mkdir(parents=True)
    (root / "charmap.txt").write_text(_CHARMAP, encoding="utf-8")
    (root / "include" / "constants" / "items.h").write_text(
        "#define ITEM_NONE 0\n#define ITEM_POTION 1\n#define ITEM_SAFARI_BALL 2\n"
        "#define ITEM_LETTER 4\n#define ITEM_EON_TICKET 5\n"
        "#define ITEM_POKEBLOCK_CASE 7\n#define ITEM_LAST 8\n"
        "#define ITEMS_COUNT 9\n", encoding="utf-8")
    (root / "include" / "constants" / "global.h").write_text(
        "#define ITEM_NAME_LENGTH 14\n", encoding="utf-8")
    (root / "src" / "data" / "items.json").write_text(
        json.dumps(_items_payload(), indent=2) + "\n", encoding="utf-8",
        newline="\n")
    (root / "src" / "shop.c").write_text(
        "static const u16 sMart[] = { ITEM_LETTER, ITEM_POTION };\n",
        encoding="utf-8")
    (root / "data" / "maps" / "TestMap" / "scripts.inc").write_text(
        "\tgiveitem ITEM_LETTER, 1\n", encoding="utf-8")
    return root


def _read_items(root):
    with io.open(os.path.join(str(root), "src", "data", "items.json"),
                 encoding="utf-8") as f:
        return json.load(f)["items"]


def _service(root, tmp_path):
    from core.refactor_service import RefactorService

    class _Util:
        def repo_root(self):
            return str(root)

    s = RefactorService.__new__(RefactorService)
    s.util = _Util()
    s.pending = []
    s.history = {}
    s.history_path = str(tmp_path / "history.json")
    s._logger = None
    return s


def _items_model(root):
    """A real PokemonItems on the throwaway project (same harness shape as
    tests/test_items_roundtrip.py)."""
    from core.pokemon_data import PokemonItems

    class _LU:
        def repo_root(self):
            return str(root)

    with io.open(os.path.join(str(root), "src", "data", "items.json"),
                 encoding="utf-8") as f:
        data = json.load(f)
    obj = PokemonItems.__new__(PokemonItems)
    obj.project_info = {"dir": str(root)}
    obj.DATA_FILE = "items.json"
    obj.data = data
    obj._items_full_order = None
    obj.original_data = None
    obj.pending_changes = False
    obj.local_util = _LU()
    obj._synchronise_header_target = lambda: None
    obj._ensure_map()
    obj.original_data = json.loads(json.dumps(obj.data))
    return obj


class _Source:
    def __init__(self, model=None, svc=None, trainers=None):
        self.data = {}
        if model is not None:
            self.data["pokemon_items"] = model
        if trainers is not None:
            self.data["pokemon_trainers"] = types.SimpleNamespace(data=trainers)
        self.refactor_service = svc

    def get_pokemon_items(self):
        return self.data["pokemon_items"].data

    def get_pokemon_trainers(self):
        return self.data["pokemon_trainers"].data


def _script_dialog(monkeypatch, *, name=None, suffix=None, accept=True,
                   seen=None):
    """Stand in for the user: when the handler opens the rename dialog, type
    *name* into the Name box and *suffix* into the constant box, then press OK
    (or Cancel). ``None`` means "do not touch that box"."""
    def _exec(dlg):
        if seen is not None:
            seen["dialog"] = dlg
            seen["opened_name"] = (dlg.display_edit.text()
                                   if dlg.display_edit is not None else None)
            seen["opened_const"] = dlg.get_values()[1]
        if name is not None:
            dlg.display_edit.setText(name)
        if suffix is not None:
            dlg.suffix_edit.setText(suffix)
        return (QDialog.DialogCode.Accepted if accept
                else QDialog.DialogCode.Rejected)
    # Patch the class the app will import when it opens the dialog, not the
    # one this module imported at collection time: an earlier test in a full
    # run can reload the module, and patching the stale class left the app
    # opening a real modal that waited forever on the offscreen platform.
    from ui.custom_widgets.rename_dialog import RenameDialog as _current
    monkeypatch.setattr(_current, "exec", _exec)


def _window(**attrs):
    """A real QWidget standing in for the main window (the rename dialog needs
    a genuine parent), carrying only what the handler under test touches."""
    from PyQt6.QtWidgets import QWidget
    win = QWidget()
    import ui.mainwindow as _mw
    for _helper in ("_staged_rename_for", "_cancel_staged_rename"):
        _fn = getattr(_mw.MainWindow, _helper, None)
        if _fn is not None:
            setattr(win, _helper,
                    (lambda f: lambda *a, **k: f(win, *a, **k))(_fn))
    for k, v in attrs.items():
        setattr(win, k, v)
    return win


@pytest.fixture
def quiet(monkeypatch):
    """Silence the handler's message boxes and record them."""
    import ui.mainwindow as mw
    shown = {"info": [], "warn": []}
    monkeypatch.setattr(mw, "maybe_exec",
                        lambda **k: shown["info"].append(k))
    monkeypatch.setattr(mw.QMessageBox, "warning",
                        staticmethod(lambda *a, **k: shown["warn"].append(a)))
    return shown


# ════════════════════════════════════════════════════════════════════════════
# 1. the dialog
# ════════════════════════════════════════════════════════════════════════════

def _independent_dialog(prefix="ITEM_", etype="Item", **kw):
    return RenameDialog(None, prefix=prefix, entity_type=etype,
                        show_display=True, name_drives_constant=False, **kw)


@pytest.mark.parametrize("prefix,etype,const,name", [
    ("ITEM_", "Item", "ITEM_SAFARI_BALL", "SAFARI BALL"),
    ("ITEM_", "Item", "ITEM_POTION", "RecoveryHeart"),
    ("TRAINER_", "Trainer", "TRAINER_LEADER_BROCK", "BROCK"),
    ("TRAINER_", "Trainer", "TRAINER_AQUA_GRUNT_M", ""),
])
def test_opening_the_dialog_changes_nothing(prefix, etype, const, name):
    d = _independent_dialog(prefix, etype)
    d.set_old_constant(const)
    d.set_display_name(name)
    old, new, display = d.get_values()
    assert new == const, (
        f"just opening the rename dialog proposed {new} for {const}")
    assert display == name


def test_typing_a_name_does_not_move_the_constant():
    d = _independent_dialog()
    d.set_old_constant("ITEM_POTION")
    d.set_display_name("RecoveryHeart")
    d.display_edit.setText("Red Potion")
    assert d.get_values()[1] == "ITEM_POTION"
    assert d.get_values()[2] == "Red Potion"


def test_a_stored_name_is_never_truncated_by_the_dialog():
    # 16 characters but 10 bytes: fits the engine, exceeds a character cap.
    d = _independent_dialog(display_limit=13,
                            display_measure=lambda t: 10)
    d.set_old_constant("ITEM_POKEBLOCK_CASE")
    d.set_display_name("{POKEBLOCK} CASE")
    assert d.display_edit.text() == "{POKEBLOCK} CASE"

    # ...and with a plain character cap (trainers), an existing over-long
    # name must still load whole rather than be cut by setMaxLength.
    t = _independent_dialog("TRAINER_", "Trainer", display_limit=11)
    t.set_old_constant("TRAINER_X")
    t.set_display_name("ABCDEFGHIJKLMNOP")
    assert t.display_edit.text() == "ABCDEFGHIJKLMNOP"


def test_an_over_limit_name_cannot_be_accepted():
    d = _independent_dialog(display_limit=13,
                            display_measure=lambda t: len(t))
    d.set_old_constant("ITEM_LETTER")
    d.set_display_name("Letter")
    ok = d.ok_button
    assert ok.isEnabled()
    d.display_edit.setText("A Name Far Too Long")
    assert not ok.isEnabled(), "an over-limit name must not be acceptable"
    d.display_edit.setText("Letter")
    assert ok.isEnabled()


def test_an_unmeasurable_name_is_never_refused():
    d = _independent_dialog(display_limit=13,
                            display_measure=lambda t: None)
    d.set_old_constant("ITEM_LETTER")
    d.set_display_name("{MY_CUSTOM_CODE} thing that is long")
    assert d.ok_button.isEnabled()


def test_species_dialog_still_lets_the_name_drive_the_constant():
    """The three existing callers pass no new arguments and must not change."""
    d = RenameDialog(None, prefix="SPECIES_", entity_type="Species",
                     show_display=True)
    d.set_old_constant("SPECIES_SEEL")
    d.set_display_name("Seel")
    d.display_edit.setText("Snow Pup")
    assert d.get_values() == ("SPECIES_SEEL", "SPECIES_SNOWPUP", "Snow Pup")


# ════════════════════════════════════════════════════════════════════════════
# 2. the Items editor
# ════════════════════════════════════════════════════════════════════════════

def _items_tab(root):
    from ui.items_tab_widget import ItemsTabWidget
    tab = ItemsTabWidget()
    model = _items_model(root)
    tab.load_items(model.data, project_path=str(root))
    return tab, model


def _select(tab, const):
    for i in range(tab._list.count()):
        if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(f"{const} is not in the list")


def test_items_editor_reports_and_sets_a_name(project):
    tab, _model = _items_tab(project)
    _select(tab, "ITEM_LETTER")
    assert tab.item_name("ITEM_LETTER") == "LETTER"

    fired = []
    tab.item_modified.connect(lambda: fired.append(1))
    assert tab.set_item_name("ITEM_LETTER", "Letter") is True

    data = tab.collect_all()
    assert data["ITEM_LETTER"]["english"] == "Letter"
    assert fired, "setting the name must take the ordinary edited/dirty path"
    row = [tab._list.item(i) for i in range(tab._list.count())
           if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == "ITEM_LETTER"]
    assert row and row[0].text() == "Letter", "the list row must show the name"
    assert data["ITEM_POTION"]["english"] == "RecoveryHeart"


def test_items_editor_refuses_an_over_limit_name(project):
    tab, _model = _items_tab(project)
    _select(tab, "ITEM_LETTER")
    assert tab.set_item_name("ITEM_LETTER", "A Name Far Too Long") is False
    assert tab.collect_all()["ITEM_LETTER"]["english"] == "LETTER"


def test_items_editor_exposes_the_projects_name_limit(project):
    tab, _model = _items_tab(project)
    measure, cap = tab.item_name_limit()
    assert cap == 13                       # ITEM_NAME_LENGTH 14, minus EOS
    assert measure("{POKEBLOCK} CASE") == 10
    assert measure("{NOT_IN_CHARMAP}") is None


# ════════════════════════════════════════════════════════════════════════════
# 3. the item table keeps its order
# ════════════════════════════════════════════════════════════════════════════

def test_a_staged_item_rename_rekeys_nothing_in_memory(project, tmp_path,
                                                       monkeypatch, quiet):
    """An item's constant is STAGED: the editor and the project data keep the
    old constant until Save. Re-keying them first is what shifted the item
    table, and what made the icon writer look for a constant that was not on
    disk yet."""
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    keys_before = list(model.data)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, name="Quest Note", suffix="QUEST_NOTE")
    MainWindow._on_item_rename(win, "ITEM_LETTER")

    assert [(p["op"], p["old"], p["new"], p["display"]) for p in svc.pending] \
        == [("rename_item", "ITEM_LETTER", "ITEM_QUEST_NOTE", "")], (
        "the staged rename carries no name: the editor's own save writes it")
    assert list(model.data) == keys_before
    data = tab.collect_all()
    assert "ITEM_LETTER" in data and "ITEM_QUEST_NOTE" not in data
    assert data["ITEM_LETTER"]["english"] == "Quest Note"
    assert tab._current == "ITEM_LETTER"
    assert marks["edited"] >= 1, "the row must be marked as unsaved"


# ════════════════════════════════════════════════════════════════════════════
# 4. the real main-window handler, driven on a stub
# ════════════════════════════════════════════════════════════════════════════

def _item_window(project, tmp_path):
    from ui.mainwindow import MainWindow
    tab, model = _items_tab(project)
    svc = _service(project, tmp_path)
    marks = {"modified": 0, "edited": 0}
    win = _window(
        source_data=_Source(model=model, svc=svc),
        items_editor=tab,
        setWindowModified=lambda v: marks.__setitem__(
            "modified", marks["modified"] + 1),
        _on_item_edited=lambda: marks.__setitem__(
            "edited", marks["edited"] + 1),
    )
    win.save_items_table = lambda: MainWindow.save_items_table(win)
    return MainWindow, win, tab, model, svc, marks


def test_item_rename_dialog_opens_with_the_real_name(project, tmp_path,
                                                     monkeypatch, quiet):
    MainWindow, win, tab, _m, _s, _ = _item_window(project, tmp_path)
    _select(tab, "ITEM_POTION")
    seen = {}
    _script_dialog(monkeypatch, accept=False, seen=seen)
    MainWindow._on_item_rename(win, "ITEM_POTION")
    assert seen["opened_name"] == "RecoveryHeart", (
        "the Item rename dialog must show a Name box holding the current name")
    assert seen["opened_const"] == "ITEM_POTION"


def test_item_rename_capitalisation_only(project, tmp_path, monkeypatch, quiet):
    """LETTER -> Letter with the constant untouched: the reported case."""
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, name="Letter")
    MainWindow._on_item_rename(win, "ITEM_LETTER")

    assert tab.collect_all()["ITEM_LETTER"]["english"] == "Letter"
    assert not svc.pending, "a name-only change must not queue a code rename"
    assert not quiet["warn"]

    win.save_items_table()
    model.save()
    after = _read_items(project)
    assert after[4]["itemId"] == "ITEM_LETTER"
    assert after[4]["english"] == "Letter"


def test_item_rename_constant_and_name_together(project, tmp_path,
                                                monkeypatch, quiet):
    before = _read_items(project)
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, name="Quest Note", suffix="QUEST_NOTE")
    MainWindow._on_item_rename(win, "ITEM_LETTER")

    ops = [p for p in svc.pending if p.get("op") == "rename_item"]
    assert len(ops) == 1 and ops[0]["new"] == "ITEM_QUEST_NOTE"
    data = tab.collect_all()
    assert data["ITEM_LETTER"]["english"] == "Quest Note"
    assert marks["modified"] >= 1

    # what File -> Save does, in order: editor -> data -> items.json -> renames
    win.save_items_table()
    model.save()
    applied = svc.apply_pending()
    after = _read_items(project)

    assert after[4]["itemId"] == "ITEM_QUEST_NOTE", (
        "the renamed item left its slot — the item table is shifted")
    assert after[4]["english"] == "Quest Note"
    for i, (b, a) in enumerate(zip(before, after)):
        if i != 4:
            assert a == b, f"slot {i} changed: {b['itemId']} -> {a['itemId']}"
    assert len(after) == len(before)
    assert "ITEM_QUEST_NOTE" in (project / "src" / "shop.c").read_text(
        encoding="utf-8")
    assert [o.get("op") for o in applied] == ["rename_item"], (
        "an applied item rename must be reported, or the save screen skips "
        "its 'Renamed:' line and the project reload")


def test_item_rename_constant_only_keeps_the_name(project, tmp_path,
                                                  monkeypatch, quiet):
    MainWindow, win, tab, model, svc, _ = _item_window(project, tmp_path)
    _select(tab, "ITEM_POTION")
    _script_dialog(monkeypatch, suffix="RED_POTION")
    MainWindow._on_item_rename(win, "ITEM_POTION")
    assert tab.collect_all()["ITEM_POTION"]["english"] == "RecoveryHeart"
    win.save_items_table()
    model.save()
    svc.apply_pending()
    after = _read_items(project)
    assert (after[1]["itemId"], after[1]["english"]) == ("ITEM_RED_POTION",
                                                         "RecoveryHeart")


def test_item_constant_rename_through_the_button_keeps_every_slot(
        project, tmp_path, monkeypatch, quiet):
    """The slot-shift bug, through the real button path with no name change:
    before the fix the saver dropped the renamed item's slot and appended it
    at the end, moving every later item onto the wrong data."""
    before = _read_items(project)
    MainWindow, win, tab, model, svc, _ = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, suffix="QUEST_NOTE")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    win.save_items_table()
    model.save()
    svc.apply_pending()
    after = _read_items(project)
    assert [e["itemId"] for e in after] == [
        "ITEM_QUEST_NOTE" if e["itemId"] == "ITEM_LETTER" else e["itemId"]
        for e in before], "the item table changed order"
    assert after[4]["english"] == "LETTER"


def test_item_rename_to_an_existing_constant_is_refused(project, tmp_path,
                                                        monkeypatch, quiet):
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, suffix="POTION")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert "ITEM_LETTER" in tab.collect_all()
    assert not svc.pending and quiet["warn"]


def test_item_rename_emptied_name_box_keeps_the_name(project, tmp_path,
                                                     monkeypatch, quiet):
    MainWindow, win, tab, model, svc, _ = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, name="", suffix="QUEST_NOTE")
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert tab.collect_all()["ITEM_LETTER"]["english"] == "LETTER", (
        "an emptied Name box must never blank an item's name")
    win.save_items_table()
    model.save()
    svc.apply_pending()
    after = _read_items(project)
    assert (after[4]["itemId"], after[4]["english"]) == ("ITEM_QUEST_NOTE",
                                                         "LETTER")


def test_item_rename_cancel_changes_nothing(project, tmp_path, monkeypatch,
                                            quiet):
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_LETTER")
    _script_dialog(monkeypatch, name="Letter", suffix="X", accept=False)
    MainWindow._on_item_rename(win, "ITEM_LETTER")
    assert tab.collect_all()["ITEM_LETTER"]["english"] == "LETTER"
    assert not svc.pending and marks["modified"] == 0


def test_item_rename_ok_without_typing_changes_nothing(project, tmp_path,
                                                       monkeypatch, quiet):
    MainWindow, win, tab, model, svc, marks = _item_window(project, tmp_path)
    _select(tab, "ITEM_SAFARI_BALL")
    _script_dialog(monkeypatch)
    MainWindow._on_item_rename(win, "ITEM_SAFARI_BALL")
    assert "ITEM_SAFARI_BALL" in tab.collect_all()
    assert not svc.pending and marks["modified"] == 0


# ════════════════════════════════════════════════════════════════════════════
# 5. the rename service on its own
# ════════════════════════════════════════════════════════════════════════════

def test_service_renames_the_item_in_items_json_in_place(project, tmp_path):
    before = _read_items(project)
    svc = _service(project, tmp_path)
    svc.rename_item("ITEM_LETTER", "ITEM_QUEST_NOTE", display_name="Quest Note")
    applied = svc.apply_pending()
    after = _read_items(project)

    assert after[4]["itemId"] == "ITEM_QUEST_NOTE"
    assert after[4]["english"] == "Quest Note"
    for i, (b, a) in enumerate(zip(before, after)):
        if i != 4:
            assert a == b
    assert len(after) == len(before)
    assert [o.get("op") for o in applied] == ["rename_item"]


def test_service_never_blanks_a_name(project, tmp_path):
    svc = _service(project, tmp_path)
    svc.rename_item("ITEM_LETTER", "ITEM_QUEST_NOTE", display_name="")
    svc.apply_pending()
    after = _read_items(project)
    assert after[4]["itemId"] == "ITEM_QUEST_NOTE"
    assert after[4]["english"] == "LETTER"


def test_service_keeps_the_files_own_formatting(project, tmp_path):
    path = project / "src" / "data" / "items.json"
    payload = _items_payload()
    payload["items"][1]["english"] = "Poké Heart"      # literal UTF-8
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")
    svc = _service(project, tmp_path)
    svc.rename_item("ITEM_LETTER", "ITEM_QUEST_NOTE", display_name="Note")
    svc.apply_pending()
    raw = path.read_bytes().decode("utf-8")
    assert "Poké Heart" in raw, "literal non-ASCII text was escaped"
    assert raw.endswith("\n") and not raw.endswith("\n\n")
    assert '\n  "items": [' in raw, "the indent width changed"


def test_an_applied_move_rename_is_reported(project, tmp_path):
    (project / "src" / "data" / "moves.json").write_text(json.dumps({
        "moves": {"MOVE_POUND": {"id": 1, "name": "POUND"}},
        "move_descriptions": {}, "constants": {}, "species_moves": {},
    }), encoding="utf-8")
    (project / "src" / "battle.c").write_text("u16 m = MOVE_POUND;\n",
                                              encoding="utf-8")
    svc = _service(project, tmp_path)
    svc.rename_move("MOVE_POUND", "MOVE_SLAP", display_name="Slap")
    applied = svc.apply_pending()
    assert [o.get("op") for o in applied] == ["rename_move"]


# ════════════════════════════════════════════════════════════════════════════
# 6. trainers
# ════════════════════════════════════════════════════════════════════════════

def _trainers():
    return {
        "TRAINER_NONE": {"trainerClass": "TRAINER_CLASS_NONE",
                         "trainerName": '_("")', "party": "NULL"},
        "TRAINER_LEADER_BROCK": {
            "trainerClass": "TRAINER_CLASS_LEADER", "trainerName": '_("BROCK")',
            "trainerPic": "TRAINER_PIC_BROCK", "items": "{}",
            "doubleBattle": "FALSE", "aiFlags": "AI_SCRIPT_CHECK_BAD_MOVE",
            "party": "NO_ITEM_DEFAULT_MOVES(sParty_LeaderBrock)"},
        "TRAINER_GRUNT_ONE": {
            "trainerClass": "TRAINER_CLASS_GRUNT", "trainerName": '_("")',
            "trainerPic": "TRAINER_PIC_GRUNT", "items": "{}",
            "doubleBattle": "FALSE", "aiFlags": "AI_SCRIPT_CHECK_BAD_MOVE",
            "party": "NO_ITEM_DEFAULT_MOVES(sParty_GruntOne)"},
    }


def _trainers_tab(project, trainers):
    from ui.trainers_tab_widget import TrainersTabWidget
    tab = TrainersTabWidget()
    tab.load(trainers, str(project))
    return tab


def _select_trainer(tab, const):
    for i in range(tab._list.count()):
        if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(f"{const} is not in the trainer list")


def test_trainers_editor_reports_and_sets_a_name(project):
    trainers = _trainers()
    tab = _trainers_tab(project, trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    assert tab.trainer_name("TRAINER_LEADER_BROCK") == "BROCK"
    assert tab.trainer_name("TRAINER_GRUNT_ONE") == ""

    fired = []
    tab.changed.connect(lambda: fired.append(1))
    assert tab.set_trainer_name("TRAINER_LEADER_BROCK", "Brock") is True
    assert tab.flush()["TRAINER_LEADER_BROCK"]["trainerName"] == '_("Brock")'
    assert fired, "setting the name must take the ordinary edited/dirty path"
    assert tab.trainer_name_limit() == 11


def _trainer_window(project, tmp_path, trainers):
    from ui.mainwindow import MainWindow
    tab = _trainers_tab(project, trainers)
    svc = _service(project, tmp_path)
    calls = {"reload": 0, "modified": 0, "edited": 0}

    def _reload():
        calls["reload"] += 1
        tab.load(win.source_data.get_pokemon_trainers(), str(project))

    win = _window(
        source_data=_Source(svc=svc, trainers=trainers),
        trainers_editor=tab,
        setWindowModified=lambda v: calls.__setitem__(
            "modified", calls["modified"] + 1),
        _on_trainer_edited=lambda: calls.__setitem__(
            "edited", calls["edited"] + 1),
        sectionDirtyChanged=types.SimpleNamespace(
            emit=lambda *a: calls.setdefault("section", []).append(a)),
        _load_trainers_editor=_reload,
    )
    return MainWindow, win, tab, svc, calls


def test_trainer_rename_dialog_opens_with_the_real_name(project, tmp_path,
                                                        monkeypatch, quiet):
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    seen = {}
    _script_dialog(monkeypatch, accept=False, seen=seen)
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")
    assert seen["opened_name"] == "BROCK"
    assert seen["opened_const"] == "TRAINER_LEADER_BROCK", (
        "the trainer's name must never drive its constant")


def test_trainer_rename_name_only(project, tmp_path, monkeypatch, quiet):
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    _script_dialog(monkeypatch, name="Brock")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")

    assert tab.flush()["TRAINER_LEADER_BROCK"]["trainerName"] == '_("Brock")'
    assert not svc.pending, "a name-only change must not queue a code rename"
    assert calls["reload"] == 0, (
        "a name-only change must not reload the editor (that drops other "
        "unsaved edits)")


def test_trainer_rename_constant_and_name_together(project, tmp_path,
                                                   monkeypatch, quiet):
    """A trainer's constant is STAGED. The editor is not reloaded (that threw
    away other unsaved trainer edits) and nothing is re-keyed in memory."""
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    _script_dialog(monkeypatch, name="Rocky", suffix="LEADER_ROCKY")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")

    ops = [p for p in svc.pending if p.get("op") == "rename_trainer"]
    assert len(ops) == 1 and ops[0]["new"] == "TRAINER_LEADER_ROCKY"
    assert ops[0]["old_party"] == "sParty_LeaderBrock"
    assert ops[0]["new_party"] == "sParty_LeaderRocky"
    data = win.source_data.get_pokemon_trainers()
    assert "TRAINER_LEADER_BROCK" in data
    assert "TRAINER_LEADER_ROCKY" not in data
    assert calls["reload"] == 0, "a staged rename must not reload the editor"
    assert tab.trainer_name("TRAINER_LEADER_BROCK") == "Rocky"
    assert tab.flush()["TRAINER_LEADER_BROCK"]["trainerName"] == '_("Rocky")'


def test_a_blank_trainer_name_stays_blank(project, tmp_path, monkeypatch,
                                          quiet):
    """Grunts are nameless on purpose. Renaming the constant must not invent
    a name for them."""
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_GRUNT_ONE")
    _script_dialog(monkeypatch, suffix="GRUNT_TWO")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_GRUNT_ONE")
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("TRAINER_GRUNT_ONE", "TRAINER_GRUNT_TWO")]
    assert tab.flush()["TRAINER_GRUNT_ONE"]["trainerName"] == '_("")'


def test_trainer_name_with_a_quote_is_refused(project, tmp_path, monkeypatch,
                                              quiet):
    trainers = _trainers()
    MainWindow, win, tab, svc, calls = _trainer_window(project, tmp_path,
                                                       trainers)
    _select_trainer(tab, "TRAINER_LEADER_BROCK")
    _script_dialog(monkeypatch, name='Br"ock', suffix="LEADER_ROCKY")
    MainWindow._on_trainer_rename_from_panel(win, "TRAINER_LEADER_BROCK")
    data = win.source_data.get_pokemon_trainers()
    assert "TRAINER_LEADER_BROCK" in data and not svc.pending
    assert data["TRAINER_LEADER_BROCK"]["trainerName"] == '_("BROCK")'
    assert quiet["warn"], "the user must be told why nothing happened"


# ════════════════════════════════════════════════════════════════════════════
# 7. the saver itself refuses to scramble the item table
# ════════════════════════════════════════════════════════════════════════════
#
# Sections 3-5 prove today's rename is right. This section is the backstop for
# tomorrow's: whatever code path re-keys the items mapping the wrong way, the
# saver notices that an EXISTING slot would hold a different item and refuses
# to write, exactly as it already refuses to write a shrunken table.

def _pop_style_rename(model, old, new):
    """The pre-2026-11-30 way of renaming: re-key the editing dict only. To the
    saver this is "delete one item, append another"."""
    model.data[new] = model.data.pop(old)


def test_saver_refuses_a_write_that_would_shift_the_table(project):
    path = project / "src" / "data" / "items.json"
    on_disk = path.read_bytes()
    model = _items_model(project)
    _pop_style_rename(model, "ITEM_LETTER", "ITEM_QUEST_NOTE")

    problem = model.pending_write_problem()
    assert problem, "a slot-shifting write must be reported before it happens"
    assert "ITEM_LETTER" in problem and "ITEM_EON_TICKET" in problem, problem

    model.save()
    assert path.read_bytes() == on_disk, (
        "a slot-shifting items.json was written to disk")


def test_saver_allows_ordinary_work(project):
    """Guard: an edit and a brand-new item are both fine."""
    model = _items_model(project)
    assert model.pending_write_problem() is None            # nothing changed

    model.data["ITEM_POTION"]["price"] = 999                # plain edit
    assert model.pending_write_problem() is None

    model.data["ITEM_BRAND_NEW"] = {"english": "New", "price": 1,
                                    "description_english": "d",
                                    "pocket": "POCKET_ITEMS"}
    assert model.pending_write_problem() is None            # appended item

    model.save()
    after = _read_items(project)
    assert [e["itemId"] for e in after] == [
        "ITEM_NONE", "ITEM_POTION", "ITEM_SAFARI_BALL", "ITEM_NONE",
        "ITEM_LETTER", "ITEM_EON_TICKET", "ITEM_NONE",
        "ITEM_POKEBLOCK_CASE", "ITEM_LAST", "ITEM_BRAND_NEW"]
    assert after[1]["price"] == 999


def test_save_reports_a_table_shift_to_the_user(project, tmp_path):
    """The main window's item flush puts the problem where Save All reads it,
    so the user gets "Some changes were NOT saved" instead of silence."""
    from ui.mainwindow import MainWindow
    tab, model = _items_tab(project)
    logged = []
    win = _window(
        source_data=_Source(model=model),
        items_editor=tab,
        logSignal=types.SimpleNamespace(emit=logged.append),
    )
    win.save_items_table = lambda: MainWindow.save_items_table(win)

    assert MainWindow._flush_items_for_save(win) is True    # clean to start

    # Re-key the editor's record behind the item table's back — what a wrong
    # code path would do. (The editor has no method for it any more: an item
    # constant is staged and renamed on disk at the end of Save.)
    _select(tab, "ITEM_LETTER")
    record = tab._items.pop("ITEM_LETTER")
    record["itemId"] = "ITEM_QUEST_NOTE"
    tab._items["ITEM_QUEST_NOTE"] = record
    tab._order[tab._order.index("ITEM_LETTER")] = "ITEM_QUEST_NOTE"
    tab._current = "ITEM_QUEST_NOTE"

    assert MainWindow._flush_items_for_save(win) is False
    assert win._item_save_errors, "the shift was not reported"
    assert "ITEM_LETTER" in " ".join(win._item_save_errors)
