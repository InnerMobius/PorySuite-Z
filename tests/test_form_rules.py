"""Form rules and new forms, whatever the project's form engine looks like.

What these guard, all found while the Forms tab was taught the extra fields a
project may put into ``struct FormChange``:

* a species that was renamed keeps the form tables of its old name; its rules
  were not found and a save wrote a second table;
* an unknown target, parameter or further field was shown as the first choice
  and saved as that;
* a typed parameter (a percentage) was saved as 0;
* a new form lost the base's machines, was named after a shared placeholder
  picture, and a failure half way left the project with half a form;
* PorySuite's own engine code was put into a project that has another one.

Copies of the read-only vanilla reference and synthetic text only.
"""
import os
import re
import shutil
import sys

import pytest

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import append_species as A                      # noqa: E402
from core import form_change_patch as F                   # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
pytestmark = pytest.mark.skipif(not os.path.isdir(REF), reason="no vanilla reference")

_STRUCT = ("struct FormChange\n{\n"
           "    u16 method;\n    u16 targetSpecies;\n    u16 param;\n"
           "    u16 ability;     // ABILITY_NONE: any\n"
           "    /* only from */ u16 fromSpecies;\n"
           "    u8 minLevel:7;\n"
           "};\n\n")


def _text(root, *rel):
    with open(os.path.join(root, *rel), encoding="utf-8") as f:
        return f.read()


def _put(root, text, *rel):
    path = os.path.join(root, *rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _snapshot(root):
    out = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as f:
                out[os.path.relpath(path, root)] = f.read()
    return out


@pytest.fixture
def project(tmp_path):
    """The part of a vanilla project that forms touch."""
    root = str(tmp_path / "proj")
    for rel in ("include", "src/data/pokemon", "src/data/pokemon_graphics"):
        shutil.copytree(os.path.join(REF, rel), os.path.join(root, rel))
    for rel in ("src/pokemon.c", "src/pokemon_icon.c", "src/decompress.c",
                "src/party_menu.c", "src/graphics.c", "src/menu2.c", "src/data/party_menu.h",
                "src/data/graphics/pokemon.h", "src/data/text/species_names.h"):
        if os.path.isfile(os.path.join(REF, rel)):
            dst = os.path.join(root, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(os.path.join(REF, rel), dst)
    for who in ("bulbasaur", "ivysaur", "question_mark"):
        shutil.copytree(os.path.join(REF, "graphics/pokemon", who),
                        os.path.join(root, "graphics/pokemon", who))
    return root


@pytest.fixture
def form_project(project):
    from core.form_system_patch import apply_form_system
    apply_form_system(project)
    return project


_STATS = dict(baseHP=1, baseAttack=2, baseDefense=3, baseSpeed=4,
              baseSpAttack=5, baseSpDefense=6)


# ------------------------------------------------------------- new forms


def test_new_form_learns_what_its_base_learns(form_project):
    form = A.create_form(form_project, "SPECIES_BULBASAUR", "TEST", _STATS,
                         own_image=True, own_palette=True)
    from core.teaching import load_teaching
    teach = load_teaching(form_project)
    for table in (teach.machine_table, teach.tutor_table):
        norm = lambda c: re.sub(r"\s+", " ", table.value_text(c))
        assert norm(form) == norm("SPECIES_BULBASAUR")
        assert len(norm(form)) > 12
    folder = os.path.join(form_project, "graphics", "pokemon", "bulbasaur_test")
    assert {"front.png", "back.png", "icon.png", "normal.pal", "shiny.pal"} <= set(
        os.listdir(folder))


def test_new_form_hovers_and_is_deleted_without_a_trace(form_project):
    where = ("src", "data", "pokemon_graphics", "enemy_mon_elevation.h")
    t = _text(form_project, *where)
    _put(form_project, t.replace("{\n", "{\n    [SPECIES_BULBASAUR] = 7,\n", 1), *where)
    _with_rules(form_project)
    # create once and delete, so that the one-time changes are in the snapshot
    for _ in range(2):
        before = _snapshot(form_project)
        form = A.create_form(form_project, "SPECIES_BULBASAUR", "TEST", _STATS)
        assert f"[{form}] = 7," in _text(form_project, *where)
        offsets = dict(re.findall(r"\[(SPECIES_\w+)\s*- 1\]\s*=\s*(\{[^}]*\})",
                                  _text(form_project, "src", "menu2.c")))
        assert offsets[form] == offsets["SPECIES_BULBASAUR"]
        A.delete_form(form_project, form)
    assert _snapshot(form_project) == before


def test_failure_half_way_leaves_nothing_behind(form_project, monkeypatch):
    before = _snapshot(form_project)

    def broken(*_a):
        raise RuntimeError("stopped")
    monkeypatch.setattr(A, "widen_gameplay_tables", broken)
    with pytest.raises(RuntimeError, match="stopped"):
        A.create_form(form_project, "SPECIES_BULBASAUR", "TEST", _STATS,
                      own_image=True, own_palette=True)
    assert _snapshot(form_project) == before
    assert not os.path.isdir(os.path.join(
        form_project, "graphics", "pokemon", "bulbasaur_test"))


def test_form_of_a_species_with_a_placeholder_picture(form_project):
    """Two species that show the question mark: each form gets its own name."""
    for rel, macro, pic in (
            ("front_pic_table.h", "SPECIES_SPRITE", "gMonFrontPic_"),
            ("back_pic_table.h", "SPECIES_SPRITE", "gMonBackPic_"),
            ("palette_table.h", "SPECIES_PAL", "gMonPalette_"),
            ("shiny_palette_table.h", "SPECIES_SHINY_PAL", "gMonShinyPalette_")):
        where = ("src", "data", "pokemon_graphics", rel)
        t = _text(form_project, *where)
        for who, sym in (("BULBASAUR", "Bulbasaur"), ("IVYSAUR", "Ivysaur")):
            new = t.replace(f"{macro}({who}, {pic}{sym})",
                            f"{macro}({who}, {pic}CircledQuestionMark)")
            assert new != t
            t = new
        _put(form_project, t, *where)
    a = A.create_form(form_project, "SPECIES_BULBASAUR", "TEST", _STATS,
                      own_image=True, own_palette=True)
    b = A.create_form(form_project, "SPECIES_IVYSAUR", "TEST", _STATS,
                      own_image=True, own_palette=True)
    graphics = _text(form_project, "src", "data", "graphics", "pokemon.h")
    assert graphics.count("gMonPalette_BulbasaurTest[]") == 1
    assert graphics.count("gMonPalette_IvysaurTest[]") == 1
    tables = _text(form_project, "src", "data", "pokemon", "form_species_tables.h")
    for base, form in (("SPECIES_BULBASAUR", a), ("SPECIES_IVYSAUR", b)):
        assert re.search(rf"{{\s*{base},\s*{form},\s*FORM_SPECIES_END", tables)


# ------------------------------------------------------------- rule tables


def _with_rules(root):
    """Bulbasaur under the tables of an older name."""
    _put(root,
         "// rules\n\nstatic const struct FormChange sOldNameFormChangeTable[] = {\n"
         "    {FORM_CHANGE_ITEM_HOLD, SPECIES_IVYSAUR, ITEM_POTION},\n"
         "    {FORM_CHANGE_END},\n};\n",
         "src", "data", "pokemon", "form_change_tables.h")
    t = _text(root, "src", "data", "pokemon", "species_info.h")
    for const in ("SPECIES_BULBASAUR", "SPECIES_IVYSAUR"):
        m = re.search(rf"\[{const}\] =\s*\{{\n", t)
        t = (t[:m.end()] + "        .formChangeTable = sOldNameFormChangeTable,\n"
             + t[m.end():])
    _put(root, t, "src", "data", "pokemon", "species_info.h")


def test_rules_are_found_through_the_species(form_project):
    _with_rules(form_project)
    before = _snapshot(form_project)
    rules = A.read_form_changes(form_project, "SPECIES_BULBASAUR")
    assert [r["target"] for r in rules] == ["SPECIES_IVYSAUR"]
    A.wire_form_change_table(form_project, "SPECIES_BULBASAUR", rules)
    after = _snapshot(form_project)
    changed = {k for k in before if before[k] != after.get(k)}
    assert changed <= {os.path.join("src", "pokemon.c")}     # its #include
    rules[0]["param"] = "ITEM_ANTIDOTE"
    A.wire_form_change_table(form_project, "SPECIES_BULBASAUR", rules)
    t = _text(form_project, "src", "data", "pokemon", "form_change_tables.h")
    assert t.count("[] = {") == 1 and "ITEM_ANTIDOTE" in t


def test_removing_all_rules_leaves_no_reference(form_project):
    _with_rules(form_project)
    A.wire_form_change_table(form_project, "SPECIES_BULBASAUR", [])
    for rel in ("species_info.h", "form_change_tables.h"):
        assert "sOldNameFormChangeTable" not in _text(
            form_project, "src", "data", "pokemon", rel)


def test_further_fields_of_the_struct(project):
    assert A.form_change_fields(project) == []
    t = _text(project, "include", "pokemon.h")
    _put(project, t.replace("struct SpeciesInfo", _STRUCT + "struct SpeciesInfo", 1),
         "include", "pokemon.h")
    assert A.form_change_fields(project) == ["ability", "fromSpecies", "minLevel"]


# ------------------------------------------------------------- the panel


@pytest.fixture
def panel(qapp_or_skip):
    from ui.dialogs.form_change_dialog import FormChangePanel
    return FormChangePanel()


@pytest.fixture
def qapp_or_skip():
    widgets = pytest.importorskip("PyQt6.QtWidgets")
    if not hasattr(widgets, "QApplication"):
        pytest.skip("no Qt")
    app = widgets.QApplication.instance() or widgets.QApplication([])
    yield app


CHOICES = [("Ivysaur", "SPECIES_IVYSAUR"), ("Venusaur", "SPECIES_VENUSAUR")]
PARAMS = {"FORM_CHANGE_ITEM_HOLD": [("ITEM_POTION", "Potion"), ("ITEM_ANTIDOTE", "Antidote")]}
METHODS = [("Holds an item", "FORM_CHANGE_ITEM_HOLD"), ("HP", "FORM_CHANGE_HP_BELOW")]
FIELDS = [{"label": "Ability", "tip": "", "options": [("0", "Any"), ("ABILITY_OVERGROW", "Overgrow")]},
          {"label": "Level", "tip": "", "options": None}]


@pytest.mark.parametrize("fields", [None, FIELDS])
def test_looking_at_rules_changes_none(panel, fields):
    rules = [
        {"method": "FORM_CHANGE_ITEM_HOLD", "target": "SPECIES_CUSTOM", "param": "(ITEM_POTION | 0x100)"},
        {"method": "FORM_CHANGE_OWN", "target": "SPECIES_IVYSAUR", "param": "OWN_VALUE"},
        {"method": "FORM_CHANGE_HP_BELOW", "target": "SPECIES_VENUSAUR", "param": "HALF",
         "extra": ["ABILITY_CUSTOM", "MAX_LEVEL - 1", "9"]},
        {"method": "FORM_CHANGE_HP_BELOW", "target": "SPECIES_IVYSAUR", "param": "50", "extra": ["0"]},
    ]
    seen = []
    panel.modified.connect(lambda: seen.append(1))
    panel.load("Bulbasaur", CHOICES, PARAMS, rules, METHODS, fields)
    assert not seen
    got = panel.entries()
    assert [{k: v for k, v in e.items() if k != "extra"} for e in got] == [
        {k: v for k, v in e.items() if k != "extra"} for e in rules]
    assert [e.get("extra", []) for e in got] == [e.get("extra", []) for e in rules]


def test_an_edit_keeps_the_rest_of_the_rule(panel):
    rules = [{"method": "FORM_CHANGE_ITEM_HOLD", "target": "SPECIES_CUSTOM", "param": "ITEM_OWN",
              "extra": ["ABILITY_CUSTOM", "20"]}]
    panel.load("Bulbasaur", CHOICES, PARAMS, rules, METHODS, FIELDS)
    combo = panel.table.cellWidget(0, 1)
    combo.setCurrentIndex(combo.findData("SPECIES_VENUSAUR"))
    assert panel.entries() == [dict(rules[0], target="SPECIES_VENUSAUR")]


def test_a_further_field_is_written(panel, form_project):
    _with_rules(form_project)
    panel.load("Bulbasaur", CHOICES, PARAMS,
               A.read_form_changes(form_project, "SPECIES_BULBASAUR"), METHODS, FIELDS)
    combo = panel.table.cellWidget(0, 3)
    combo.setCurrentIndex(combo.findData("ABILITY_OVERGROW"))
    A.wire_form_change_table(form_project, "SPECIES_BULBASAUR", panel.entries())
    t = _text(form_project, "src", "data", "pokemon", "form_change_tables.h")
    assert "{FORM_CHANGE_ITEM_HOLD, SPECIES_IVYSAUR, ITEM_POTION, ABILITY_OVERGROW}," in t
    combo.setCurrentIndex(0)
    A.wire_form_change_table(form_project, "SPECIES_BULBASAUR", panel.entries())
    t = _text(form_project, "src", "data", "pokemon", "form_change_tables.h")
    assert "{FORM_CHANGE_ITEM_HOLD, SPECIES_IVYSAUR, ITEM_POTION}," in t


# ------------------------------------------------------------- the engine


def test_a_project_with_its_own_form_engine_is_left_alone(project):
    t = _text(project, "include", "pokemon.h")
    t = t.replace("struct SpeciesInfo\n{", _STRUCT + "struct SpeciesInfo\n{\n"
                  "    const u16 *formSpeciesIdTable;\n"
                  "    const struct FormChange *formChangeTable;", 1)
    _put(project, t, "include", "pokemon.h")
    _put(project, "// this project's own\nvoid MyForms(void) {}\n", "src", "in_battle_forms.c")
    assert F.has_own_form_engine(project)
    before = _snapshot(project)
    F.apply_form_change_system(project)
    assert _snapshot(project) == before


def test_porysuites_engine_is_still_put_into_a_plain_project(project):
    assert not F.has_own_form_engine(project)
    F.apply_form_change_system(project)
    assert "TryInBattleFormChange" in _text(project, "include", "pokemon.h")
    assert not F.has_own_form_engine(project)


def test_the_file_written_before_the_last_additions_is_upgraded():
    now = F._in_battle_forms_c_for(set())
    old = F._before_later_additions(now)
    assert old != now
    assert "STATUS2_TRANSFORMED" in now and "STATUS2_TRANSFORMED" not in old
    assert F._in_battle_forms_c_was_ours(old) and F._in_battle_forms_c_was_ours(now)
    assert not F._in_battle_forms_c_was_ours(old + "// mine\n")
