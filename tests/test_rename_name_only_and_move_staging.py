"""Two rename paths that used to do far more than was asked.

1. POKEMON, NAME ONLY (2026-11-30)
----------------------------------
Changing only a Pokemon's capitalisation, spacing or punctuation through the
Rename window ran the whole rename against the species itself: "Apply
Rename?", a "renamed X to X" history entry, the species moved to the end of
two cache files, a full project reload, and — for a species whose graphics
symbol is not the CamelCase of its name — that symbol rewritten across the
source. It is now a name-only change: the name goes into the editor's data
and is staged; Save writes the name and nothing else.

2. MOVES, CONSTANT RENAME (2026-11-30)
--------------------------------------
Renaming a move's constant re-keyed the move in memory at once, while the
game files kept the old constant until the last step of Save. The writers
that run in between look moves up by what is on disk, found "no data" for
the renamed slot, and Save wrote ``[MOVE_NEW] = {0}`` over the move's battle
data and appended a second description entry. The handler also replaced the
move data container with a flat copy, so every other tab saw 0 moves and
unsaved learnset edits were dropped. A constant rename is now STAGED: memory
keeps the old constant, every file is written under it, the rename step at
the end of Save converts them all together, and the reload shows the result.

Sections 5 and 6 run the REAL handler, the REAL Moves editor, the REAL data
manager and writers and the REAL rename service together on a miniature
project. An earlier test of this handler used a plain dict as the project
data and passed while the app was broken — the real manager hands out COPIES,
which is exactly what the bug turned on. Do not swap the real objects here
for stand-ins.

Every test was run against the pre-fix code first and watched fail, except
those marked "Guard", which pin behaviour that was already right, and the
"never merged" description test, which says so itself.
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

from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QDialog, QLineEdit, QTreeWidget, QTreeWidgetItem, QWidget,
)

_app = QApplication.instance() or QApplication([])

from ui.custom_widgets.rename_dialog import RenameDialog  # noqa: E402


# ════════════════════════════════════════════════════════════════════════════
# shared helpers
# ════════════════════════════════════════════════════════════════════════════

def _w(root, rel, text, newline="\n"):
    path = os.path.join(str(root), *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    return path


def _r(root, rel):
    with io.open(os.path.join(str(root), *rel.split("/")), encoding="utf-8",
                 newline="") as f:
        return f.read()


def _rb(root, rel):
    with open(os.path.join(str(root), *rel.split("/")), "rb") as f:
        return f.read()


def _tokens_left(root, token):
    """Every file under *root* still holding *token* as a whole word (the
    rename history is the one place the old name is supposed to stay)."""
    pat = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(token) + r"(?![A-Za-z0-9_])")
    hits = {}
    for dp, _dn, fn in os.walk(str(root)):
        for name in fn:
            if name == "rename_history.json":
                continue
            path = os.path.join(dp, name)
            try:
                with io.open(path, encoding="utf-8") as f:
                    n = len(pat.findall(f.read()))
            except (UnicodeDecodeError, OSError):
                continue
            if n:
                hits[os.path.relpath(path, str(root)).replace("\\", "/")] = n
    return hits


def _service(root):
    """The real rename service, pointed at a throwaway project."""
    from core.refactor_service import RefactorService

    class _Util:
        def repo_root(self):
            return str(root)

    s = RefactorService.__new__(RefactorService)
    s.util = _Util()
    s.pending = []
    s.history = {}
    s.history_path = os.path.join(str(root), "src", "data",
                                  "rename_history.json")
    s._logger = None
    s._changed_files = set()
    s._front_sym_cache = None
    return s


def _bind(win, *names):
    """Give a stand-in window the REAL MainWindow methods it needs.

    A method the window class does not have is skipped rather than raising:
    against older code the handler must then run its OWN path and fail these
    tests on what it did, not on a missing helper.
    """
    import ui.mainwindow as mw
    for name in names:
        fn = getattr(mw.MainWindow, name, None)
        if fn is not None:
            setattr(win, name, (lambda f: lambda *a, **k: f(win, *a, **k))(fn))
    return win


@pytest.fixture
def prompts(monkeypatch):
    """Record every message box a handler shows; answer Yes."""
    import ui.mainwindow as mw
    seen = []

    def _maybe(**k):
        seen.append(k.get("title"))
        return mw.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(mw, "maybe_exec", _maybe)
    monkeypatch.setattr(mw.QMessageBox, "information",
                        staticmethod(lambda *a, **k: seen.append("info")))
    monkeypatch.setattr(mw.QMessageBox, "warning",
                        staticmethod(lambda *a, **k: seen.append(
                            "warning: " + str(a[2]))))
    return seen


def _user(monkeypatch, name=None, suffix=None, accept=True, seen=None):
    """Stand in for the person at the Rename window."""
    def _exec(dlg):
        if seen is not None:
            seen["opened"] = (dlg.display_edit.text(), dlg.get_values()[1])
        if name is not None:
            dlg.display_edit.setText(name)
        if suffix is not None:
            dlg.suffix_edit.setText(suffix)
            dlg.suffix_edit.textEdited.emit(suffix)   # what a keystroke sends
        return (QDialog.DialogCode.Accepted if accept
                else QDialog.DialogCode.Rejected)
    monkeypatch.setattr(RenameDialog, "exec", _exec)


@contextlib.contextmanager
def _quiet():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        yield buf


# ════════════════════════════════════════════════════════════════════════════
# 1. Pokemon: the handler chooses the name-only path
# ════════════════════════════════════════════════════════════════════════════

class _SpeciesService:
    def __init__(self):
        self.renames = []
        self.names = []

    def preview_patch_plan(self, old, new, display):
        return [("src/data/evolutions.json", 0, old, new)]

    def _build_patch_plan(self, old, new, display):
        return {"files": [], "count": 0}

    def queue_species_rename(self, old, new, display, plan=None):
        self.renames.append((old, new, display))

    def queue_species_name(self, const, display):
        self.names.append((const, display))

    def staged_rename(self, kind, old):
        return None

    def staged_op(self, kind, old):
        return None


def _species_window(names, on_screen=None):
    svc = _SpeciesService()
    memory = {}
    tree = QTreeWidget()
    for const, name in names.items():
        tree.addTopLevelItem(QTreeWidgetItem([name or const, const]))
    win = QWidget()
    win.source_data = types.SimpleNamespace(
        refactor_service=svc,
        get_species_info=lambda sp, key, form=None: names.get(sp),
        set_species_display_name=lambda sp, d: memory.__setitem__(sp, d))
    win.ui = types.SimpleNamespace(tree_pokemon=tree, species_name=QLineEdit())
    win.previous_selected_species = on_screen
    win.previous_selected_form = None
    if on_screen:
        win.ui.species_name.setText(names.get(on_screen) or "")
    win.marked = []
    win._mark_list_item_dirty = (
        lambda widget, dirty, **k: win.marked.append(
            (dirty, k.get("match_value"))))
    win.sectionDirtyChanged = types.SimpleNamespace(
        emit=lambda *a: win.marked.append(a))
    _bind(win, "_relabel_evo_species", "_show_species_name", "_apply_species_name_only",
          "_staged_rename_for", "_cancel_staged_rename")
    return win, svc, memory


def _row(win, const):
    tree = win.ui.tree_pokemon
    for i in range(tree.topLevelItemCount()):
        if tree.topLevelItem(i).text(1) == const:
            return tree.topLevelItem(i).text(0)
    raise AssertionError(const)


@pytest.mark.parametrize("const,old_name,typed", [
    ("SPECIES_BULBASAUR", "BULBASAUR", "Bulbasaur"),      # capitalisation
    ("SPECIES_MR_MIME", "MR. MIME", "Mr. Mime"),          # capitalisation
    ("SPECIES_MR_MIME", "MR. MIME", "Mr Mime"),           # punctuation
    ("SPECIES_MR_MIME", "MR. MIME", "MRMIME"),            # spacing
    ("SPECIES_BULBASAUR", "Heartleaf", "HEARTLEAF"),      # name != constant
])
def test_a_cosmetic_pokemon_name_change_is_name_only(monkeypatch, prompts,
                                                     const, old_name, typed):
    from ui.mainwindow import MainWindow
    win, svc, memory = _species_window({const: old_name}, on_screen=const)
    _user(monkeypatch, name=typed)
    MainWindow.rename_entity(win, species=const)

    assert svc.renames == [], (
        f"a name-only change ran the full rename: {svc.renames}")
    assert svc.names == [(const, typed)]
    assert memory == {const: typed}, "the editor's data must hold the name now"
    assert prompts == ["Name Updated"], prompts
    assert _row(win, const) == typed
    assert win.ui.species_name.text() == typed
    assert win.isWindowModified()
    assert win.marked == [(True, const), ("species", True)], (
        "the species row and the Pokemon section must show an unsaved change")


def test_a_name_only_change_never_touches_another_species_on_screen(
        monkeypatch, prompts):
    """Tools > Rename lets you pick any species. The Name box and the selected
    row belong to whatever is on screen — Save reads that box back for THAT
    species, so writing the renamed one's name into it would rename both."""
    from ui.mainwindow import MainWindow
    names = {"SPECIES_BULBASAUR": "BULBASAUR", "SPECIES_IVYSAUR": "IVYSAUR"}
    win, svc, memory = _species_window(names, on_screen="SPECIES_IVYSAUR")
    win.ui.tree_pokemon.setCurrentItem(win.ui.tree_pokemon.topLevelItem(1))
    _user(monkeypatch, name="Bulbasaur")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")

    assert svc.names == [("SPECIES_BULBASAUR", "Bulbasaur")]
    assert win.ui.species_name.text() == "IVYSAUR"
    assert _row(win, "SPECIES_IVYSAUR") == "IVYSAUR"
    assert _row(win, "SPECIES_BULBASAUR") == "Bulbasaur"


def test_guard_a_new_pokemon_name_is_still_a_full_rename(monkeypatch, prompts):
    from ui.mainwindow import MainWindow
    win, svc, memory = _species_window({"SPECIES_BULBASAUR": "BULBASAUR"})
    _user(monkeypatch, name="Leafcub")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")
    assert svc.renames == [("SPECIES_BULBASAUR", "SPECIES_LEAFCUB", "Leafcub")]
    assert svc.names == []
    assert "Apply Rename?" in prompts


def test_guard_a_different_name_with_the_constant_kept_is_still_a_full_rename(
        monkeypatch, prompts):
    """Not cosmetic: the new name derives a different constant, and the user
    typed the old constant back by hand. The full operation is what makes the
    species' graphics symbols follow its name, so it stays."""
    from ui.mainwindow import MainWindow
    win, svc, memory = _species_window({"SPECIES_BULBASAUR": "BULBASAUR"})
    _user(monkeypatch, name="Leafcub", suffix="BULBASAUR")
    MainWindow.rename_entity(win, species="SPECIES_BULBASAUR")
    assert svc.renames == [("SPECIES_BULBASAUR", "SPECIES_BULBASAUR",
                            "Leafcub")]
    assert svc.names == []


# ════════════════════════════════════════════════════════════════════════════
# 2. Pokemon: what Save writes for a name-only change
# ════════════════════════════════════════════════════════════════════════════

_SPECIES_JSON = {
    "SPECIES_NONE": {"name": "NONE", "species_info": {"speciesName": "NONE"}},
    "SPECIES_TEST": {"name": "TEST", "dex_num": 1,
                     "species_info": {"speciesName": "TEST", "baseHP": 45}},
    "SPECIES_OTHER": {
        "name": "OTHER", "dex_num": 2,
        "species_info": {"speciesName": "OTHER", "baseHP": 60},
        "forms": {"SPECIES_OTHER_ALT": {
            "name": "OTHER", "species_info": {"speciesName": "OTHER"}}}},
    "SPECIES_LAST": {"name": "LAST", "species_info": {"speciesName": "LAST"}},
}


@pytest.fixture
def species_project(tmp_path):
    root = tmp_path / "proj"
    _w(root, "src/data/text/species_names.h",
       "const u8 gSpeciesNames[][POKEMON_NAME_LENGTH + 1] = {\n"
       '    [SPECIES_NONE] = _("NONE"),\n'
       '    [SPECIES_TEST] = _("TEST"),\n'
       '    [SPECIES_OTHER] = _("OTHER"),\n'
       '    [SPECIES_OTHER_ALT] = _("OTHER"),\n'
       '    [SPECIES_LAST] = _("LAST"),\n'
       "};\n")
    _w(root, "src/data/species.json",
       json.dumps(_SPECIES_JSON, indent=4) + "\n")
    _w(root, "src/data/evolutions.json", json.dumps(
        {"SPECIES_TEST": [{"targetSpecies": "SPECIES_OTHER"}],
         "SPECIES_OTHER": []}, indent=4) + "\n")
    # A graphics symbol that is NOT the CamelCase of the species' name — the
    # shape that made the old path rewrite symbols for a capitalisation fix.
    _w(root, "src/data/pokemon_graphics/front_pic_table.h",
       "    SPECIES_SPRITE(TEST, gMonFrontPic_Tset),\n")
    _w(root, "src/graphics.c",
       "const u32 gMonFrontPic_Tset[] = INCBIN_U32(\"graphics/pokemon/test/front.4bpp.lz\");\n"
       "static const u16 x = SPECIES_TEST;\n")
    return root


def _snapshot(root):
    out = {}
    for dp, _dn, fn in os.walk(str(root)):
        for name in fn:
            path = os.path.join(dp, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, str(root)).replace("\\", "/")] = f.read()
    return out


def test_save_writes_the_name_and_nothing_else(species_project):
    svc = _service(species_project)
    before = _snapshot(species_project)
    svc.queue_species_name("SPECIES_TEST", "Test")
    applied = svc.apply_pending()

    after = _snapshot(species_project)
    changed = sorted(k for k in after if before.get(k) != after[k])
    assert changed == ["src/data/species.json",
                       "src/data/text/species_names.h"], changed
    assert sorted(set(after) - set(before)) == [], (
        "a name-only change must not create files (no rename history)")
    assert applied == [], (
        "a name-only change is not an applied RENAME — reporting it makes "
        "the app log 'Renamed X -> X' and reload the whole project")
    assert svc.history == {}

    assert '[SPECIES_TEST] = _("Test"),' in _r(species_project,
                                               "src/data/text/species_names.h")
    data = json.loads(_r(species_project, "src/data/species.json"))
    assert list(data) == list(_SPECIES_JSON), "the cache was re-ordered"
    assert data["SPECIES_TEST"]["name"] == "Test"
    assert data["SPECIES_TEST"]["species_info"]["speciesName"] == "Test"
    assert data["SPECIES_TEST"]["species_info"]["baseHP"] == 45
    # ...and the file kept its own formatting: only the two name lines moved.
    old_lines = before["src/data/species.json"].decode().splitlines()
    new_lines = after["src/data/species.json"].decode().splitlines()
    assert len(old_lines) == len(new_lines)
    assert sum(a != b for a, b in zip(old_lines, new_lines)) == 2


def test_a_name_the_editor_already_saved_costs_nothing(species_project):
    """In the app the editor's own save has written species.json by the time
    the staged name is applied. The cache must then be left alone."""
    data = json.loads(_r(species_project, "src/data/species.json"))
    data["SPECIES_TEST"]["name"] = "Test"
    data["SPECIES_TEST"]["species_info"]["speciesName"] = "Test"
    path = _w(species_project, "src/data/species.json",
              json.dumps(data, indent=4) + "\n")
    stamp = (os.stat(path).st_mtime_ns, _rb(species_project,
                                            "src/data/species.json"))
    svc = _service(species_project)
    svc.queue_species_name("SPECIES_TEST", "Test")
    svc.apply_pending()
    assert (os.stat(path).st_mtime_ns,
            _rb(species_project, "src/data/species.json")) == stamp


def test_a_forms_name_is_set_inside_its_parent_too(species_project):
    svc = _service(species_project)
    svc.queue_species_name("SPECIES_OTHER_ALT", "Other")
    svc.apply_pending()
    data = json.loads(_r(species_project, "src/data/species.json"))
    form = data["SPECIES_OTHER"]["forms"]["SPECIES_OTHER_ALT"]
    assert (form["name"], form["species_info"]["speciesName"]) == ("Other",
                                                                   "Other")
    assert data["SPECIES_OTHER"]["name"] == "OTHER"
    names = _r(species_project, "src/data/text/species_names.h")
    assert '[SPECIES_OTHER_ALT] = _("Other"),' in names
    assert '[SPECIES_OTHER] = _("OTHER"),' in names


def test_staging_a_name_twice_keeps_the_latest(species_project):
    svc = _service(species_project)
    svc.queue_species_name("SPECIES_TEST", "Test")
    svc.queue_species_name("SPECIES_TEST", "TeSt")
    assert [(p["op"], p["display"]) for p in svc.pending] == [
        ("set_species_name", "TeSt")]


def test_a_staged_name_is_not_counted_as_a_staged_rename(species_project):
    """Save skips its Pokedex-order step while a rename is staged (the
    project is about to be reloaded). A name-only change must not trigger
    that: it would silently hold back a dex reorder made in the same
    session."""
    svc = _service(species_project)
    assert svc.staged_rename_count() == 0
    svc.queue_species_name("SPECIES_TEST", "Test")
    assert svc.staged_rename_count() == 0
    svc.queue_species_rename("SPECIES_OTHER", "SPECIES_NEWMON", "NEWMON")
    assert svc.staged_rename_count() == 1


def test_a_name_staged_on_top_of_a_rename_joins_that_rename(species_project):
    """The species is about to change constant. A second operation aimed at
    the old constant would find nothing, so the staged rename takes the newer
    name instead."""
    svc = _service(species_project)
    svc.queue_species_rename("SPECIES_TEST", "SPECIES_NEWMON", "NEWMON")
    svc.queue_species_name("SPECIES_TEST", "Newmon")
    assert [(p["op"], p["old"], p["new"], p["display"])
            for p in svc.pending] == [
        ("rename_species", "SPECIES_TEST", "SPECIES_NEWMON", "Newmon")]
    edits = [e["after"] for f in svc.pending[0]["plan"]["files"]
             for e in f["edits"]]
    assert any('_("Newmon")' in e for e in edits), edits


def test_guard_the_full_rename_still_writes_its_name(species_project):
    """Guard: the name writer is shared with the full rename and must still
    set a name that differs, in both files."""
    svc = _service(species_project)
    svc._force_species_display_name("SPECIES_TEST", "Tested")
    data = json.loads(_r(species_project, "src/data/species.json"))
    assert data["SPECIES_TEST"]["name"] == "Tested"
    assert data["SPECIES_TEST"]["species_info"]["speciesName"] == "Tested"
    assert list(data) == list(_SPECIES_JSON)
    assert '[SPECIES_TEST] = _("Tested"),' in _r(
        species_project, "src/data/text/species_names.h")


def test_the_name_writer_keeps_the_cache_files_own_formatting(species_project):
    """It used to re-indent the whole cache on every write."""
    svc = _service(species_project)
    svc._force_species_display_name("SPECIES_TEST", "Tested")
    assert _r(species_project, "src/data/species.json").startswith('{\n    "')
    assert _r(species_project, "src/data/species.json").endswith("}\n")


# ════════════════════════════════════════════════════════════════════════════
# 3. Pokemon: the editor's own data
# ════════════════════════════════════════════════════════════════════════════

def test_the_manager_sets_a_name_everywhere_it_is_held():
    from core.pokemon_data import PokemonDataManager
    data = json.loads(json.dumps(_SPECIES_JSON))
    mgr = types.SimpleNamespace(
        data={"species_data": types.SimpleNamespace(data=data)})

    assert PokemonDataManager.set_species_display_name(
        mgr, "SPECIES_TEST", "Test") is True
    assert data["SPECIES_TEST"]["name"] == "Test"
    assert data["SPECIES_TEST"]["species_info"] == {"speciesName": "Test",
                                                    "baseHP": 45}
    assert list(data) == list(_SPECIES_JSON)

    assert PokemonDataManager.set_species_display_name(
        mgr, "SPECIES_OTHER_ALT", "Other") is True
    form = data["SPECIES_OTHER"]["forms"]["SPECIES_OTHER_ALT"]
    assert (form["name"], form["species_info"]["speciesName"]) == ("Other",
                                                                   "Other")
    assert data["SPECIES_OTHER"]["name"] == "OTHER"

    assert PokemonDataManager.set_species_display_name(
        mgr, "SPECIES_NOPE", "x") is False
    assert "SPECIES_NOPE" not in data


# ════════════════════════════════════════════════════════════════════════════
# 4. Moves: the rename step on its own
# ════════════════════════════════════════════════════════════════════════════

_MOVES = [  # constant, id, name, power, pp, type, description symbol, text
    ("MOVE_POUND", 1, "POUND", 40, 35, "TYPE_NORMAL", "Pound",
     "A physical attack."),
    ("MOVE_KARATE_CHOP", 2, "KARATE CHOP", 50, 25, "TYPE_FIGHTING",
     "KarateChop", "A sharp chop."),
    # A sibling whose name CONTAINS another move's name: must never be hit.
    ("MOVE_POUNDER", 3, "POUNDER", 60, 20, "TYPE_NORMAL", "Pounder",
     "Pounds harder."),
    ("MOVE_SCRATCH", 4, "SCRATCH", 40, 35, "TYPE_NORMAL", "Scratch",
     "Scratches the foe."),
]


def _make_moves_project(root):
    """A miniature project in the vanilla file formats, small enough to read
    but real enough for the real data manager, writers and rename sweep."""
    _w(root, "include/constants/species.h",
       "#define SPECIES_NONE 0\n#define SPECIES_TEST 1\n"
       "#define SPECIES_OTHER 2\n#define SPECIES_EGG 3\n"
       "#define NUM_SPECIES SPECIES_EGG\n")
    _w(root, "include/constants/moves.h",
       "#define MOVE_NONE 0\n"
       + "".join(f"#define {c} {i}\n" for c, i, *_ in _MOVES)
       + f"#define MOVES_COUNT {len(_MOVES) + 1}\n")
    blocks = [
        "    [MOVE_NONE] =\n    {\n        .effect = EFFECT_HIT,\n"
        "        .power = 0,\n        .type = TYPE_NORMAL,\n"
        "        .accuracy = 0,\n        .pp = 0,\n"
        "        .secondaryEffectChance = 0,\n"
        "        .target = MOVE_TARGET_SELECTED,\n        .priority = 0,\n"
        "        .flags = 0,\n    },\n"]
    for c, _i, _name, power, pp, typ, _sym, _desc in _MOVES:
        blocks.append(
            f"    [{c}] =\n    {{\n        .effect = EFFECT_HIT,\n"
            f"        .power = {power},\n        .type = {typ},\n"
            f"        .accuracy = 100,\n        .pp = {pp},\n"
            f"        .secondaryEffectChance = 0,\n"
            f"        .target = MOVE_TARGET_SELECTED,\n"
            f"        .priority = 0,\n"
            f"        .flags = FLAG_MAKES_CONTACT | FLAG_PROTECT_AFFECTED,\n"
            f"    }},\n")
    _w(root, "src/data/battle_moves.h",
       "const struct BattleMove gBattleMoves[MOVES_COUNT] =\n{\n"
       + "\n".join(blocks) + "};\n")
    _w(root, "src/data/text/move_names.h",
       "const u8 gMoveNames[MOVES_COUNT][MOVE_NAME_LENGTH + 1] =\n{\n"
       '    [MOVE_NONE] = _("-"),\n'
       + "".join(f'    [{c}] = _("{name}"),\n' for c, _i, name, *_ in _MOVES)
       + "};\n")
    _w(root, "src/move_descriptions.c",
       "".join(f'const u8 gMoveDescription_{sym}[] = _("{desc}");\n'
               for *_x, sym, desc in _MOVES)
       + "\nconst u8 *const gMoveDescriptionPointers[] = {\n"
       + "".join(f"    [{m[0]} - 1] = gMoveDescription_{m[6]},\n"
                 for m in _MOVES)
       + "};\n")
    _w(root, "src/data/pokemon/level_up_learnset_pointers.h",
       "const u16 *const gLevelUpLearnsets[NUM_SPECIES] =\n{\n"
       "    [SPECIES_TEST] = sTestLevelUpLearnset,\n"
       "    [SPECIES_OTHER] = sOtherLevelUpLearnset,\n};\n")
    _w(root, "src/data/pokemon/level_up_learnsets.h",
       "static const u16 sTestLevelUpLearnset[] = {\n"
       "    LEVEL_UP_MOVE(1, MOVE_POUND),\n"
       "    LEVEL_UP_MOVE(5, MOVE_KARATE_CHOP),\n    LEVEL_UP_END\n};\n\n"
       "static const u16 sOtherLevelUpLearnset[] = {\n"
       "    LEVEL_UP_MOVE(3, MOVE_POUND),\n"
       "    LEVEL_UP_MOVE(9, MOVE_POUNDER),\n    LEVEL_UP_END\n};\n")
    _w(root, "src/data/pokemon/tmhm_learnsets.h",
       "const u32 gTMHMLearnsets[][2] = {\n};\n")
    _w(root, "src/data/pokemon/tutor_learnsets.h",
       "const u16 sTutorLearnsets[] = {\n};\n")
    _w(root, "src/data/pokemon/egg_moves.h",
       "const u16 gEggMoves[] = {\n    egg_moves(TEST,\n        MOVE_POUND,\n"
       "        MOVE_SCRATCH),\n\n    EGG_MOVES_TERMINATOR\n};\n")
    _w(root, "src/data/pokemon/species_info.h",
       "const struct SpeciesInfo gSpeciesInfo[] =\n{\n"
       + "".join(
           f"    [{s}] =\n    {{\n        .baseHP = 1,\n"
           f"        .types = {{TYPE_NORMAL, TYPE_NORMAL}},\n"
           f"        .abilities = {{ABILITY_NONE, ABILITY_NONE}},\n    }},\n"
           for s in ("SPECIES_NONE", "SPECIES_TEST", "SPECIES_OTHER"))
       + "};\n")
    _w(root, "src/data/text/species_names.h",
       "const u8 gSpeciesNames[][POKEMON_NAME_LENGTH + 1] = {\n"
       '    [SPECIES_NONE] = _("NONE"),\n    [SPECIES_TEST] = _("TEST"),\n'
       '    [SPECIES_OTHER] = _("OTHER"),\n};\n')
    _w(root, "src/battle_util.c",
       "void f(u16 move)\n{\n"
       "    if (move == MOVE_POUND || move == MOVE_POUNDER)\n        return;\n"
       "    if (move == MOVE_KARATE_CHOP)\n        return;\n}\n")
    _w(root, "data/battle_scripts_1.s",
       "\tjumpifmove MOVE_POUND, BattleScript_X\n"
       "\tjumpifmove MOVE_POUNDER, BattleScript_Y\n")
    return str(root)


def _moves_json(root):
    """What the app's own cache looks like, written by hand so the service
    tests do not need the data manager."""
    data = {
        "moves": {"MOVE_NONE": {"id": 0, "name": "-"}},
        "move_descriptions": {},
        "constants": {},
        "species_moves": {
            "SPECIES_TEST": [
                {"move": "MOVE_POUND", "method": "LEVEL", "value": 1},
                {"move": "MOVE_KARATE_CHOP", "method": "LEVEL", "value": 5}],
            "SPECIES_OTHER": [
                {"move": "MOVE_POUND", "method": "LEVEL", "value": 3},
                {"move": "MOVE_POUNDER", "method": "LEVEL", "value": 9}],
        },
    }
    for c, i, name, power, pp, typ, _sym, desc in _MOVES:
        data["moves"][c] = {"id": i, "name": name, "power": power, "pp": pp,
                            "type": typ}
        data["move_descriptions"][c] = desc
    _w(root, "src/data/moves.json", json.dumps(data, indent=4) + "\n")
    return data


@pytest.fixture
def moves_project(tmp_path):
    root = tmp_path / "proj"
    _make_moves_project(root)
    return root


def _apply_move_rename(root, old, new, display):
    svc = _service(root)
    svc.rename_move(old, new, display)
    return svc, svc.apply_pending()


def test_the_rename_step_reaches_the_moves_cache(moves_project):
    """moves.json is skipped by the project sweep on purpose, and the step
    that was supposed to cover it did nothing on that file's shape."""
    original = _moves_json(moves_project)
    _apply_move_rename(moves_project, "MOVE_POUND", "MOVE_HEARTSLAP",
                       "Heart Slap")
    data = json.loads(_r(moves_project, "src/data/moves.json"))

    assert list(data) == ["moves", "move_descriptions", "constants",
                          "species_moves"]
    assert list(data["moves"]) == [
        ("MOVE_HEARTSLAP" if k == "MOVE_POUND" else k)
        for k in original["moves"]], "the move must keep its place"
    assert data["moves"]["MOVE_HEARTSLAP"]["power"] == 40
    assert data["move_descriptions"]["MOVE_HEARTSLAP"] == "A physical attack."
    assert "MOVE_POUND" not in data["move_descriptions"]
    taught = [e["move"] for es in data["species_moves"].values() for e in es]
    assert taught == ["MOVE_HEARTSLAP", "MOVE_KARATE_CHOP", "MOVE_HEARTSLAP",
                      "MOVE_POUNDER"]
    # the sibling that merely contains the old name is untouched everywhere
    assert data["moves"]["MOVE_POUNDER"]["power"] == 60
    assert _tokens_left(moves_project, "MOVE_POUND") == {}
    assert _tokens_left(moves_project, "MOVE_POUNDER")


def test_the_rename_step_renames_the_description_variable(moves_project):
    """The moves writer finds a description by a variable name derived from
    the constant. Left behind, the next move save cannot find it and appends
    a second variable and a second pointer line for the same move."""
    _moves_json(moves_project)
    _apply_move_rename(moves_project, "MOVE_KARATE_CHOP", "MOVE_SKY_CHOP",
                       "Sky Chop")
    text = _r(moves_project, "src/move_descriptions.c")
    assert 'const u8 gMoveDescription_SkyChop[] = _("A sharp chop.");' in text
    assert "    [MOVE_SKY_CHOP - 1] = gMoveDescription_SkyChop," in text
    assert "gMoveDescription_KarateChop" not in text
    assert 'const u8 gMoveDescription_Pounder[] = _("Pounds harder.");' in text


def test_the_description_variable_is_never_merged_into_an_existing_one(
        moves_project):
    """Renaming POUND to a constant whose description variable already exists
    must not point two moves at one text. (Older code passes this only
    because it never renamed the variable at all.)"""
    _moves_json(moves_project)
    text = _r(moves_project, "src/move_descriptions.c")
    _w(moves_project, "src/move_descriptions.c",
       'const u8 gMoveDescription_Slap[] = _("Unused text.");\n' + text)
    _apply_move_rename(moves_project, "MOVE_POUND", "MOVE_SLAP", "Slap")
    text = _r(moves_project, "src/move_descriptions.c")
    assert 'const u8 gMoveDescription_Pound[] = _("A physical attack.");' in text
    assert "    [MOVE_SLAP - 1] = gMoveDescription_Pound," in text
    assert text.count("gMoveDescription_Slap[]") == 1


def test_a_project_without_move_descriptions_still_renames(moves_project):
    _moves_json(moves_project)
    os.remove(os.path.join(str(moves_project), "src", "move_descriptions.c"))
    svc, applied = _apply_move_rename(moves_project, "MOVE_POUND",
                                      "MOVE_HEARTSLAP", "Heart Slap")
    assert [(a["old"], a["new"]) for a in applied] == [
        ("MOVE_POUND", "MOVE_HEARTSLAP")]
    assert _tokens_left(moves_project, "MOVE_POUND") == {}


def test_renaming_a_move_twice_before_saving_keeps_the_later_choice(
        moves_project):
    """The Moves editor keeps the old constant until Save, so both renames
    arrive with the same starting constant."""
    _moves_json(moves_project)
    svc = _service(moves_project)
    svc.rename_move("MOVE_POUND", "MOVE_HEARTSLAP", "Heart Slap")
    svc.rename_move("MOVE_POUND", "MOVE_PALM", "Palm")
    svc.rename_move("MOVE_SCRATCH", "MOVE_CLAW", "Claw")
    assert [(p["old"], p["new"]) for p in svc.pending] == [
        ("MOVE_POUND", "MOVE_PALM"), ("MOVE_SCRATCH", "MOVE_CLAW")]
    svc.apply_pending()
    assert _tokens_left(moves_project, "MOVE_HEARTSLAP") == {}
    assert '[MOVE_PALM] = _("Palm"),' in _r(moves_project,
                                            "src/data/text/move_names.h")


# ════════════════════════════════════════════════════════════════════════════
# 5. Moves: the real handler, editor, data manager and writers together
# ════════════════════════════════════════════════════════════════════════════

def _open_moves(root):
    """The real data manager on the project, with the real Moves editor loaded
    the way the app loads it."""
    import ui.mainwindow as mw
    from core import create_data_manager
    from ui.moves_tab_widget import MovesTabWidget

    with _quiet():
        mgr = create_data_manager({"dir": str(root), "project_name": "mini"})
    win = QWidget()
    win.source_data = mgr
    win.project_info = {"dir": str(root), "project_name": "mini"}
    win._loading_depth = 0
    win._loading_guard = lambda: contextlib.nullcontext()
    win.ui = types.SimpleNamespace(moves_widget=MovesTabWidget())
    win._log_save_diag = lambda *a, **k: None
    win._stable_default = mw.MainWindow._stable_default
    win.edited = []
    win._on_move_edited = lambda: win.edited.append(
        win.ui.moves_widget._current_move)
    win.ui.moves_widget.data_changed.connect(win._on_move_edited)
    _bind(win, "_extract_move_animations", "_plugin_data_unchanged",
          "_capture_plugin_signatures", "load_moves_defs_table",
          "save_moves_defs_table", "_write_moves_headers",
          "_staged_rename_for", "_cancel_staged_rename")
    with _quiet():
        win.load_moves_defs_table()
    win._capture_plugin_signatures()
    win.edited.clear()
    return mgr, win


def _save(mgr, win):
    """The move-relevant steps of File > Save, in the app's order."""
    pm = mgr.data["pokemon_moves"]
    with _quiet():
        win.save_moves_defs_table()        # the editor -> the project data
        pm.save()                          # "Writing JSON data"
        win._write_moves_headers()         # learnset headers
        pm._skip_parse_to_c = True         # the plugin pass, flagged as the
        try:                               # app flags it
            pm.parse_to_c_code()
        finally:
            pm._skip_parse_to_c = False
        return mgr.refactor_service.apply_pending() or []   # "Applying renames"


def _rename(monkeypatch, win, const, name=None, suffix=None):
    import ui.mainwindow as mw
    win.ui.moves_widget._select_move(const)
    _user(monkeypatch, name=name, suffix=suffix)
    with _quiet() as out:
        mw.MainWindow._on_move_rename(win, const)
    win.handler_output = out.getvalue()


def _block(text, const):
    m = re.search(r"\[" + re.escape(const) + r"\]\s*=\s*(\{0\}|\s*\{.*?\n    \})",
                  text, re.S)
    return " ".join(m.group(0).split()) if m else None


def _learnset_refs(mgr):
    sm = mgr.data["pokemon_moves"].data.get("species_moves") or {}
    return sorted(e.get("move") for es in sm.values() for e in es)


def test_a_staged_move_rename_leaves_the_project_data_whole(
        monkeypatch, prompts, moves_project):
    """Right after the Rename window, before any Save."""
    mgr, win = _open_moves(moves_project)
    container = mgr.data["pokemon_moves"].data
    refs = _learnset_refs(mgr)
    assert "MOVE_POUND" in refs, "the fixture must have a learnset to protect"

    _rename(monkeypatch, win, "MOVE_POUND", name="Heart Slap")

    assert "Traceback" not in win.handler_output, win.handler_output
    assert prompts == ["Rename Queued"]
    assert [(p["old"], p["new"], p["display"])
            for p in mgr.refactor_service.pending] == [
        ("MOVE_POUND", "MOVE_HEARTSLAP", "")], (
        "no name travels with the staged rename: the editor's save writes it")
    # the project data: same container, same shape, every move still there
    assert mgr.data["pokemon_moves"].data is container
    assert list(container) == ["moves", "move_descriptions", "constants",
                               "species_moves"]
    seen = mgr.get_pokemon_moves()
    assert len(seen) == len(_MOVES) + 1, "other tabs lost sight of the moves"
    assert "MOVE_POUND" in seen and "MOVE_HEARTSLAP" not in seen
    assert _learnset_refs(mgr) == refs
    # the Moves editor: still keyed by the constant the files use
    editor = win.ui.moves_widget
    assert "MOVE_POUND" in editor.get_moves_data()
    assert "MOVE_HEARTSLAP" not in editor.get_moves_data()
    assert editor._current_move == "MOVE_POUND"
    assert editor.get_moves_data()["MOVE_POUND"]["name"] == "Heart Slap"
    assert editor.has_unsaved_changes()
    assert "MOVE_POUND" in win.edited, "the row must be marked as unsaved"
    assert win.isWindowModified()


def test_a_move_constant_rename_keeps_the_moves_data_through_save(
        monkeypatch, prompts, moves_project):
    """THE regression: Save used to leave `[MOVE_HEARTSLAP] = {0}` in
    battle_moves.h and two description pointers for the move."""
    mgr, win = _open_moves(moves_project)
    _rename(monkeypatch, win, "MOVE_POUND", name="Heart Slap")
    applied = _save(mgr, win)
    assert [(a["old"], a["new"]) for a in applied] == [
        ("MOVE_POUND", "MOVE_HEARTSLAP")]

    battle = _r(moves_project, "src/data/battle_moves.h")
    block = _block(battle, "MOVE_HEARTSLAP")
    assert block and "{0}" not in block, block
    for field in (".power = 40,", ".pp = 35,", ".type = TYPE_NORMAL,",
                  ".accuracy = 100,",
                  ".flags = FLAG_MAKES_CONTACT | FLAG_PROTECT_AFFECTED,"):
        assert field in block, (field, block)
    designators = re.findall(r"^    \[(MOVE_\w+)\]", battle, re.M)
    assert designators == ["MOVE_NONE", "MOVE_HEARTSLAP", "MOVE_KARATE_CHOP",
                           "MOVE_POUNDER", "MOVE_SCRATCH"]
    assert ".power = 60," in _block(battle, "MOVE_POUNDER")

    assert _r(moves_project, "include/constants/moves.h").splitlines()[:3] == [
        "#define MOVE_NONE 0", "#define MOVE_HEARTSLAP 1",
        "#define MOVE_KARATE_CHOP 2"]
    assert '[MOVE_HEARTSLAP] = _("Heart Slap"),' in _r(
        moves_project, "src/data/text/move_names.h")

    descs = _r(moves_project, "src/move_descriptions.c")
    pointers = re.findall(r"\[(MOVE_\w+) - 1\] = (\w+),", descs)
    assert pointers == [("MOVE_HEARTSLAP", "gMoveDescription_Heartslap"),
                        ("MOVE_KARATE_CHOP", "gMoveDescription_KarateChop"),
                        ("MOVE_POUNDER", "gMoveDescription_Pounder"),
                        ("MOVE_SCRATCH", "gMoveDescription_Scratch")]
    variables = re.findall(r"^const u8 (gMoveDescription_\w+)\[\]", descs, re.M)
    assert len(variables) == len(set(variables)) == 4, variables
    assert 'gMoveDescription_Heartslap[] = _("A physical attack.");' in descs

    cache = json.loads(_r(moves_project, "src/data/moves.json"))
    assert list(cache) == ["moves", "move_descriptions", "constants",
                           "species_moves"], "moves.json lost its shape"
    assert "MOVE_HEARTSLAP" in cache["moves"]
    assert _tokens_left(moves_project, "MOVE_POUND") == {}
    assert "MOVE_HEARTSLAP" in _r(moves_project,
                                  "src/data/pokemon/level_up_learnsets.h")
    assert "MOVE_HEARTSLAP" in _r(moves_project, "src/battle_util.c")
    assert "MOVE_POUNDER" in _r(moves_project, "src/battle_util.c")


def test_after_save_and_reload_everything_points_at_the_new_constant(
        monkeypatch, prompts, moves_project):
    mgr, win = _open_moves(moves_project)
    refs = _learnset_refs(mgr)
    _rename(monkeypatch, win, "MOVE_POUND", name="Heart Slap")
    _save(mgr, win)

    mgr2, win2 = _open_moves(moves_project)       # what the app's reload does
    seen = mgr2.get_pokemon_moves()
    assert len(seen) == len(_MOVES) + 1
    assert "MOVE_POUND" not in seen
    move = seen["MOVE_HEARTSLAP"]
    assert (move["name"], int(move["power"]), int(move["pp"]),
            move["type"]) == ("Heart Slap", 40, 35, "TYPE_NORMAL")
    assert mgr2.get_move_description("MOVE_HEARTSLAP") == "A physical attack."
    assert _learnset_refs(mgr2) == sorted(
        "MOVE_HEARTSLAP" if r == "MOVE_POUND" else r for r in refs)
    editor = win2.ui.moves_widget
    assert "MOVE_HEARTSLAP" in editor.get_moves_data()
    assert not editor.has_unsaved_changes()
    assert mgr2.refactor_service.pending == []

    # the Rename window on the reloaded project shows the saved state
    seen_dialog = {}
    import ui.mainwindow as mw
    _user(monkeypatch, accept=False, seen=seen_dialog)
    mw.MainWindow._on_move_rename(win2, "MOVE_HEARTSLAP")
    assert seen_dialog["opened"] == ("Heart Slap", "MOVE_HEARTSLAP")


def test_a_later_move_save_after_a_rename_adds_no_duplicates(
        monkeypatch, prompts, moves_project):
    """The description variable follows the constant, so an ordinary move
    edit after the rename still finds this move's text."""
    mgr, win = _open_moves(moves_project)
    _rename(monkeypatch, win, "MOVE_KARATE_CHOP", name="Sky Chop",
            suffix="SKY_CHOP")
    _save(mgr, win)

    mgr2, win2 = _open_moves(moves_project)
    editor = win2.ui.moves_widget
    editor._select_move("MOVE_SCRATCH")
    editor._moves_data["MOVE_SCRATCH"]["power"] = 41
    editor._any_edit_since_load = True
    _save(mgr2, win2)

    descs = _r(moves_project, "src/move_descriptions.c")
    moves_pointed = re.findall(r"\[(MOVE_\w+) - 1\] =", descs)
    assert sorted(moves_pointed) == sorted(set(moves_pointed)), moves_pointed
    variables = re.findall(r"^const u8 (gMoveDescription_\w+)\[\]", descs, re.M)
    assert len(variables) == len(set(variables)) == 4, variables
    battle = _r(moves_project, "src/data/battle_moves.h")
    assert ".power = 41," in _block(battle, "MOVE_SCRATCH")
    assert ".power = 50," in _block(battle, "MOVE_SKY_CHOP")


def test_a_constant_only_move_rename_keeps_the_name(
        monkeypatch, prompts, moves_project):
    mgr, win = _open_moves(moves_project)
    _rename(monkeypatch, win, "MOVE_POUND", suffix="PALM_STRIKE")
    assert win.ui.moves_widget.get_moves_data()["MOVE_POUND"]["name"] == "POUND"
    assert "MOVE_POUND" in win.edited
    _save(mgr, win)
    assert '[MOVE_PALM_STRIKE] = _("POUND"),' in _r(
        moves_project, "src/data/text/move_names.h")
    assert ".power = 40," in _block(
        _r(moves_project, "src/data/battle_moves.h"), "MOVE_PALM_STRIKE")
    assert "gMoveDescription_PalmStrike" in _r(moves_project,
                                               "src/move_descriptions.c")


def test_an_unsaved_learnset_edit_survives_a_move_rename(
        monkeypatch, prompts, moves_project):
    """The handler used to throw the learnsets away with the rest of the
    container, so an edit made before the rename never reached Save."""
    mgr, win = _open_moves(moves_project)
    learnsets = mgr.data["pokemon_moves"].data["species_moves"]
    species = next(iter(learnsets))
    learnsets[species] = list(learnsets[species]) + [
        {"move": "MOVE_SCRATCH", "method": "LEVEL", "value": 77}]

    _rename(monkeypatch, win, "MOVE_POUND", name="Heart Slap")
    kept = mgr.data["pokemon_moves"].data.get("species_moves", {})
    assert any(e.get("value") == 77 for e in kept.get(species, [])), (
        "the unsaved learnset edit was dropped by the rename")
    _save(mgr, win)
    cache = json.loads(_r(moves_project, "src/data/moves.json"))
    assert any(str(e.get("value")) == "77"
               for e in cache["species_moves"][species])


def test_a_name_only_move_change_is_always_written_by_save(
        monkeypatch, prompts, moves_project):
    """The handler used to write the name into the editor's data behind its
    back, without telling the editor it had an unsaved change. Save skips the
    Moves flush for an untouched editor, so the name reached the files only
    when loading the move's detail panel happened to mark the editor dirty by
    itself. It now goes through the editor's own set_move_name."""
    mgr, win = _open_moves(moves_project)
    _rename(monkeypatch, win, "MOVE_KARATE_CHOP", name="Karate Chop")
    assert prompts == ["Name Updated"]
    assert mgr.refactor_service.pending == []
    assert win.ui.moves_widget.has_unsaved_changes()
    _save(mgr, win)
    assert '[MOVE_KARATE_CHOP] = _("Karate Chop"),' in _r(
        moves_project, "src/data/text/move_names.h")
    assert ".power = 50," in _block(
        _r(moves_project, "src/data/battle_moves.h"), "MOVE_KARATE_CHOP")


def test_a_name_only_move_change_marks_its_row_unsaved(
        monkeypatch, prompts, moves_project):
    """The handler used to write into the editor's data behind its back, so
    the Moves tab never learned that the move had an unsaved change."""
    mgr, win = _open_moves(moves_project)
    _rename(monkeypatch, win, "MOVE_KARATE_CHOP", name="Karate Chop")
    assert "MOVE_KARATE_CHOP" in win.edited


# ════════════════════════════════════════════════════════════════════════════
# 6. Pokemon name-only, with the real data manager
# ════════════════════════════════════════════════════════════════════════════

def test_a_pokemon_name_only_change_end_to_end(monkeypatch, prompts,
                                               moves_project):
    import ui.mainwindow as mw
    from core import create_data_manager
    with _quiet():
        mgr = create_data_manager({"dir": str(moves_project),
                                   "project_name": "mini"})
    assert mgr.get_species_info("SPECIES_TEST", "speciesName") == "TEST"
    order = list(mgr.data["species_data"].data)

    tree = QTreeWidget()
    tree.addTopLevelItem(QTreeWidgetItem(["TEST", "SPECIES_TEST"]))
    win = QWidget()
    win.source_data = mgr
    win.ui = types.SimpleNamespace(tree_pokemon=tree, species_name=QLineEdit())
    win.previous_selected_species = "SPECIES_TEST"
    win.previous_selected_form = None
    win.ui.species_name.setText("TEST")
    win._mark_list_item_dirty = lambda *a, **k: None
    win.sectionDirtyChanged = types.SimpleNamespace(emit=lambda *a: None)
    _bind(win, "_relabel_evo_species", "_show_species_name", "_apply_species_name_only",
          "_staged_rename_for", "_cancel_staged_rename")

    _user(monkeypatch, name="Test")
    mw.MainWindow.rename_entity(win, species="SPECIES_TEST")

    assert prompts == ["Name Updated"]
    assert mgr.get_species_info("SPECIES_TEST", "speciesName") == "Test"
    assert mgr.get_species_data("SPECIES_TEST", "name") == "Test"
    assert tree.topLevelItem(0).text(0) == "Test"
    assert win.ui.species_name.text() == "Test"
    assert [p["op"] for p in mgr.refactor_service.pending] == [
        "set_species_name"]

    with _quiet():
        mgr.data["species_data"].save()               # the editor's own save
        applied = mgr.refactor_service.apply_pending() or []
    assert applied == []
    assert '[SPECIES_TEST] = _("Test"),' in _r(
        moves_project, "src/data/text/species_names.h")
    assert not os.path.exists(os.path.join(
        str(moves_project), "src", "data", "rename_history.json"))
    assert list(json.loads(_r(moves_project, "src/data/species.json"))) == order

    with _quiet():
        again = create_data_manager({"dir": str(moves_project),
                                     "project_name": "mini"})
    assert again.get_species_info("SPECIES_TEST", "speciesName") == "Test"
    assert again.get_species_data("SPECIES_TEST", "name") == "Test"
