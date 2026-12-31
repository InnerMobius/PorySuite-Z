"""Opening a rename dialog must never change the constant.

WHAT WAS WRONG (2026-11-30)
---------------------------
The Species / Move / Ability rename dialogs let the display name drive the
constant. The dialog was prefilled with the current name AFTER the current
constant, and prefilling fired the same "name changed" handler as typing — so
the constant box was immediately overwritten with a constant derived from the
name. The derivation removes spaces, so for any multi-word name the dialog
OPENED proposing a different constant:

    MOVE_KARATE_CHOP     named "KARATE CHOP"  ->  MOVE_KARATECHOP
    ABILITY_SPEED_BOOST  named "SPEED BOOST"  ->  ABILITY_SPEEDBOOST
    SPECIES_MR_MIME      named "MR. MIME"     ->  SPECIES_MRMIME

Opening it to fix a name's capitalisation and pressing OK also queued a
project-wide constant rename nobody typed.

THE RULE NOW
------------
The constant follows the name only when the name's DERIVATION changes from
what it was when the dialog opened. So:

* opening the dialog changes nothing;
* a capitalisation / spacing / punctuation edit changes nothing but the name;
* typing a genuinely different name still drives the constant, as designed;
* typing the original name back restores the original constant;
* editing the constant box by hand still switches auto-follow off.

Every test here was run against the pre-fix code first and watched fail,
except the ones marked as guards for behaviour that was already right.
"""
import contextlib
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
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QListWidget, QListWidgetItem, QWidget,
)

_app = QApplication.instance() or QApplication([])

from ui.custom_widgets.rename_dialog import RenameDialog  # noqa: E402


def _opened(prefix, etype, const, name):
    d = RenameDialog(None, prefix=prefix, entity_type=etype, show_display=True)
    d.set_old_constant(const)
    d.set_display_name(name)
    return d


# ════════════════════════════════════════════════════════════════════════════
# 1. the dialog
# ════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("prefix,etype,const,name", [
    ("MOVE_", "Move", "MOVE_KARATE_CHOP", "KARATE CHOP"),
    ("ABILITY_", "Ability", "ABILITY_SPEED_BOOST", "SPEED BOOST"),
    ("SPECIES_", "Species", "SPECIES_MR_MIME", "MR. MIME"),
    ("SPECIES_", "Species", "SPECIES_NIDORAN_F", "NIDORAN♀"),
    # the name was changed elsewhere and no longer resembles the constant
    ("MOVE_", "Move", "MOVE_POUND", "Heart Slap"),
    ("MOVE_", "Move", "MOVE_POUND", "POUND"),
])
def test_opening_never_changes_the_constant(prefix, etype, const, name):
    d = _opened(prefix, etype, const, name)
    old, new, display = d.get_values()
    assert new == const, f"just opening the dialog proposed {new} for {const}"
    assert display == name


@pytest.mark.parametrize("typed", [
    "Karate Chop", "karate chop", "Karate  Chop", "KarateChop", "Karate-Chop",
])
def test_a_cosmetic_name_edit_keeps_the_constant(typed):
    d = _opened("MOVE_", "Move", "MOVE_KARATE_CHOP", "KARATE CHOP")
    d.display_edit.setText(typed)
    assert d.get_values() == ("MOVE_KARATE_CHOP", "MOVE_KARATE_CHOP", typed)


def test_a_real_rename_still_drives_the_constant():
    d = _opened("MOVE_", "Move", "MOVE_KARATE_CHOP", "KARATE CHOP")
    d.display_edit.setText("Dragon Kick")
    assert d.get_values()[1] == "MOVE_DRAGONKICK"


def test_typing_the_original_name_back_restores_the_constant():
    d = _opened("MOVE_", "Move", "MOVE_KARATE_CHOP", "KARATE CHOP")
    d.display_edit.setText("Dragon Kick")
    d.display_edit.setText("Karate Chop")
    assert d.get_values()[1] == "MOVE_KARATE_CHOP"


def test_a_name_that_differs_from_its_constant_behaves_the_same():
    """Constant and name already disagree (the name was edited elsewhere). The
    constant stays put until the name really changes."""
    d = _opened("MOVE_", "Move", "MOVE_POUND", "Heart Slap")
    d.display_edit.setText("HEART SLAP")
    assert d.get_values()[1] == "MOVE_POUND"
    d.display_edit.setText("Heart Punch")
    assert d.get_values()[1] == "MOVE_HEARTPUNCH"


def test_editing_the_constant_by_hand_switches_follow_off():
    """Guard: this already worked."""
    d = _opened("MOVE_", "Move", "MOVE_KARATE_CHOP", "KARATE CHOP")
    d.suffix_edit.setText("DRAGON_KICK")
    d.suffix_edit.textEdited.emit("DRAGON_KICK")     # what a keystroke sends
    d.display_edit.setText("Something Else")
    assert d.get_values()[1] == "MOVE_DRAGON_KICK"


def test_a_dialog_that_was_never_prefilled_still_derives():
    """Guard: with no starting name there is nothing to protect, so the
    constant follows the name from the first keystroke, as before."""
    d = RenameDialog(None, prefix="SPECIES_", entity_type="Species",
                     show_display=True)
    d.set_old_constant("SPECIES_SEEL")
    d.display_edit.setText("Snow Pup")
    assert d.get_values()[1] == "SPECIES_SNOWPUP"


# ════════════════════════════════════════════════════════════════════════════
# 2. the real Move rename handler, driven on a stand-in window
# ════════════════════════════════════════════════════════════════════════════

class _MovesWidget:
    """Just enough of the Moves editor for the handler under test."""

    def __init__(self, moves):
        self._moves_data = moves
        self._list = QListWidget()
        self._rebuild_list()

    def save_current(self):
        pass

    def get_moves_data(self):
        return self._moves_data

    def set_move_name(self, const, name):
        """The one thing the handler may change in the editor: the name."""
        self._moves_data[const]["name"] = name
        self._rebuild_list()
        return True

    def _rebuild_list(self):
        self._list.clear()
        for const, info in self._moves_data.items():
            row = QListWidgetItem(info.get("name", const))
            row.setData(Qt.ItemDataRole.UserRole, const)
            self._list.addItem(row)


class _Service:
    def __init__(self):
        self.queued = []

    def staged_rename(self, kind, old):
        return None

    def preview_session(self):
        return contextlib.nullcontext()

    def rename_move(self, old, new, display_name="", preview=False):
        if not preview:
            self.queued.append((old, new, display_name))
        return []


def _move_window(monkeypatch):
    import ui.mainwindow as mw
    monkeypatch.setattr(mw, "maybe_exec", lambda **k: None)
    moves = {"MOVE_KARATE_CHOP": {"name": "KARATE CHOP"},
             "MOVE_POUND": {"name": "POUND"}}
    svc = _Service()
    win = QWidget()
    win.source_data = types.SimpleNamespace(
        refactor_service=svc,
        get_pokemon_moves=lambda: moves,
        data={"pokemon_moves": types.SimpleNamespace(data=moves)})
    win.ui = types.SimpleNamespace(moves_widget=_MovesWidget(moves))
    win._on_move_edited = lambda: None
    # The handler reads the project's move-name length limit. An empty temp
    # folder has no headers, so the stock limit applies.
    import tempfile
    win.project_info = {"dir": tempfile.gettempdir()}
    import ui.mainwindow as _mw
    for _helper in ("_staged_rename_for", "_cancel_staged_rename"):
        _fn = getattr(_mw.MainWindow, _helper, None)
        if _fn is not None:
            setattr(win, _helper,
                    (lambda f: lambda *a, **k: f(win, *a, **k))(_fn))
    return mw.MainWindow, win, moves, svc


def _user(monkeypatch, name):
    def _exec(dlg):
        dlg.display_edit.setText(name)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(RenameDialog, "exec", _exec)


def test_fixing_a_moves_capitalisation_does_not_rename_its_constant(
        monkeypatch):
    MainWindow, win, moves, svc = _move_window(monkeypatch)
    _user(monkeypatch, "Karate Chop")
    MainWindow._on_move_rename(win, "MOVE_KARATE_CHOP")

    assert not svc.queued, (
        f"a capitalisation fix queued a project-wide constant rename: "
        f"{svc.queued}")
    assert "MOVE_KARATE_CHOP" in moves
    assert moves["MOVE_KARATE_CHOP"]["name"] == "Karate Chop"


def test_a_real_move_rename_still_queues_the_constant(monkeypatch):
    """Guard: the designed behaviour survives."""
    MainWindow, win, moves, svc = _move_window(monkeypatch)
    _user(monkeypatch, "Dragon Kick")
    MainWindow._on_move_rename(win, "MOVE_KARATE_CHOP")
    # No name travels with the staged rename: the name is ordinary data,
    # written by the Moves editor's own save.
    assert svc.queued == [("MOVE_KARATE_CHOP", "MOVE_DRAGONKICK", "")]
    assert moves["MOVE_KARATE_CHOP"]["name"] == "Dragon Kick"


# ════════════════════════════════════════════════════════════════════════════
# 3. the real Pokemon rename handler: OK with nothing changed does nothing
# ════════════════════════════════════════════════════════════════════════════
#
# WHAT WAS WRONG (found 2026-11-30, older than that day's dialog fix). The
# Pokemon handler had no "nothing changed" exit. Opening Rename and pressing
# OK without typing asked "Apply Rename?" and queued a rename of the species
# to ITSELF. On Save that added an X -> X history entry, moved the entry to
# the end of species.json / evolutions.json, reloaded the project, and — for
# a species whose graphics symbol is not the CamelCase of its name — renamed
# that symbol across the source (gMonFrontPic_Mrmime -> gMonFrontPic_MrMime).
# The Move and Ability handlers already returned early in this case.

class _SpeciesService:
    """Records what the Pokemon handler asks the rename service to do."""

    def __init__(self):
        self.queued = []
        self.names = []
        self.previews = 0

    def queue_species_name(self, const, display):
        self.names.append((const, display))

    def staged_rename(self, kind, old):
        return None

    def staged_op(self, kind, old):
        return None

    def preview_patch_plan(self, old, new, display):
        self.previews += 1
        # The real one reports the species' cache keys even when nothing
        # differs, which is why the handler never reached "No occurrences".
        return [("src/data/evolutions.json", 0, old, new)]

    def _build_patch_plan(self, old, new, display):
        return {"files": [], "count": 0}

    def queue_species_rename(self, old, new, display, plan=None):
        self.queued.append((old, new, display))


def _species_window(monkeypatch, names):
    import ui.mainwindow as mw
    from PyQt6.QtWidgets import QLineEdit, QTreeWidget
    asked = []

    def _maybe(**k):
        asked.append(k.get("title"))
        return mw.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(mw, "maybe_exec", _maybe)
    monkeypatch.setattr(mw.QMessageBox, "information",
                        staticmethod(lambda *a, **k: asked.append("info")))
    svc = _SpeciesService()
    win = QWidget()
    win.source_data = types.SimpleNamespace(
        refactor_service=svc,
        get_species_info=lambda sp, key, form=None: names.get(sp),
        set_species_display_name=lambda sp, d: names.__setitem__(sp, d))
    win.ui = types.SimpleNamespace(tree_pokemon=QTreeWidget(),
                                   species_name=QLineEdit())
    win._mark_list_item_dirty = lambda *a, **k: None
    win.sectionDirtyChanged = types.SimpleNamespace(emit=lambda *a: None)
    for helper in ("_relabel_evo_species", "_show_species_name", "_apply_species_name_only",
                   "_staged_rename_for", "_cancel_staged_rename"):
        fn = getattr(mw.MainWindow, helper, None)
        if fn is not None:
            setattr(win, helper,
                    (lambda f: lambda *a, **k: f(win, *a, **k))(fn))
    return mw.MainWindow, win, svc, asked


def _species_user(monkeypatch, name=None, suffix=None):
    """Press OK, optionally after typing a name and/or a constant."""
    def _exec(dlg):
        if name is not None:
            dlg.display_edit.setText(name)
        if suffix is not None:
            dlg.suffix_edit.setText(suffix)
            dlg.suffix_edit.textEdited.emit(suffix)   # what a keystroke sends
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(RenameDialog, "exec", _exec)


@pytest.mark.parametrize("const,name", [
    ("SPECIES_BULBASAUR", "BULBASAUR"),
    ("SPECIES_MR_MIME", "MR. MIME"),          # symbol casing differs from name
    ("SPECIES_BULBASAUR", "Heartleaf"),       # name and constant disagree
    ("SPECIES_MR_MIME", None),                # no stored name: fallback prefill
])
def test_pokemon_ok_with_nothing_changed_does_nothing(monkeypatch, const,
                                                      name):
    MainWindow, win, svc, asked = _species_window(monkeypatch, {const: name})
    _species_user(monkeypatch)
    win.setWindowModified(False)
    MainWindow.rename_entity(win, species=const)

    assert not svc.queued, (
        f"pressing OK without typing queued a rename: {svc.queued}")
    assert not asked, f"pressing OK without typing asked: {asked}"
    assert not win.isWindowModified()
    assert win.ui.species_name.text() == "", (
        "an untouched rename must not write into the editor's Name box")


def test_pokemon_new_name_still_generates_and_queues_the_constant(monkeypatch):
    """Guard: the designed behaviour survives the early exit."""
    MainWindow, win, svc, asked = _species_window(
        monkeypatch, {"SPECIES_BULBASAUR": "BULBASAUR"})
    _species_user(monkeypatch, name="Leafcub")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")
    assert svc.queued == [("SPECIES_BULBASAUR", "SPECIES_LEAFCUB", "Leafcub")]
    assert "Apply Rename?" in asked


def test_pokemon_capitalisation_only_is_still_applied(monkeypatch):
    """A name-only change is a real change and must not be swallowed by the
    early exit. Since the same day it is applied as a NAME change — staged
    with queue_species_name — instead of a rename of the species to itself;
    tests/test_rename_name_only_and_move_staging.py covers what that writes."""
    names = {"SPECIES_BULBASAUR": "BULBASAUR"}
    MainWindow, win, svc, asked = _species_window(monkeypatch, names)
    _species_user(monkeypatch, name="Bulbasaur")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")
    assert svc.names == [("SPECIES_BULBASAUR", "Bulbasaur")]
    assert svc.queued == []
    assert names["SPECIES_BULBASAUR"] == "Bulbasaur"
    assert asked == ["Name Updated"]


def test_pokemon_hand_typed_constant_only_is_still_applied(monkeypatch):
    """Guard: changing only the constant is a real change too."""
    MainWindow, win, svc, asked = _species_window(
        monkeypatch, {"SPECIES_BULBASAUR": "BULBASAUR"})
    _species_user(monkeypatch, suffix="SPROUT_ONE")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")
    assert svc.queued == [("SPECIES_BULBASAUR", "SPECIES_SPROUT_ONE",
                           "BULBASAUR")]
