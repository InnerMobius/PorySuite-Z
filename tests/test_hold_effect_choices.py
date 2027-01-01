"""The Items editor offers the hold effects of the open project.

The list used to be a fixed one, and nothing said what the number beside an
effect meant. Both now come from the project's own header: the constants, and
the comment beside each (``// param = TYPE_*``). A value the editor has no way
to show is kept and locked, never turned into 0.
"""
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
for _m in [m for m in list(sys.modules) if m == "PyQt6" or m.startswith("PyQt6.")]:
    del sys.modules[_m]

from PyQt6.QtWidgets import QApplication  # noqa: E402

from core.item_enums import parse_hold_effects  # noqa: E402

HEADER = """\
#ifndef GUARD_HOLD_EFFECTS_H
#define GUARD_HOLD_EFFECTS_H
#define HOLD_EFFECT_NONE 0
#define HOLD_EFFECT_RESTORE_HP 1
#define HOLD_EFFECT_WEAKEN_TYPE 2 // param = TYPE_*
#define HOLD_EFFECT_TRAINING 0x3 // param = how much more, secondaryId = STAT_*
#define HOLD_EFFECT_STRONGER 4 // param = % more
#define HOLD_EFFECT_ODD 5 // param = NOWHERE_*
#endif
"""
NUMBERS = """\
#define TYPE_NORMAL 0
#define TYPE_FIRE 10 // hot
#define TYPE_NONE 0xFF
#define TYPE_FIRST TYPE_NORMAL
#define STAT_HP 0
#define STAT_ATK 1
#define STAT_CHANGE_X (1 << 3)
"""


@pytest.fixture
def project(tmp_path):
    inc = tmp_path / "include" / "constants"
    inc.mkdir(parents=True)
    (inc / "hold_effects.h").write_text(HEADER, encoding="utf-8")
    (inc / "pokemon.h").write_text(NUMBERS, encoding="utf-8")
    # Begins alike, but is another family, and is found first.
    (inc / "battle.h").write_text("#define TYPE_MUL_NORMAL 10\n#define TYPE_MUL_X 20\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def tab(project):
    app = QApplication.instance() or QApplication(sys.argv)
    from ui.items_tab_widget import ItemsTabWidget
    w = ItemsTabWidget()
    yield w
    w.deleteLater()
    app.processEvents()


def _item(const, **more):
    return dict({"itemId": const, "english": "X", "price": 0, "pocket": "POCKET_ITEMS",
                 "type": "ITEM_TYPE_BAG_MENU", "holdEffect": "HOLD_EFFECT_NONE",
                 "holdEffectParam": 0, "secondaryId": 0, "description_english": ""}, **more)


def _show(tab, project, *items):
    tab.load_items([dict(i) for i in items], str(project))
    lst = tab._list
    for row in range(lst.count()):
        lst.setCurrentRow(row)
        if tab._current == items[0]["itemId"]:
            return tab._detail
    raise AssertionError("item not listed")


def test_reads_names_notes_and_numbers(project):
    found = {e.name: e for e in parse_hold_effects(str(project))}
    assert list(found) == ["HOLD_EFFECT_NONE", "HOLD_EFFECT_RESTORE_HP", "HOLD_EFFECT_WEAKEN_TYPE",
                           "HOLD_EFFECT_TRAINING", "HOLD_EFFECT_STRONGER", "HOLD_EFFECT_ODD"]
    assert found["HOLD_EFFECT_WEAKEN_TYPE"].values == {
        "param": [("TYPE_NORMAL", 0), ("TYPE_FIRE", 10), ("TYPE_NONE", 255)]}
    assert found["HOLD_EFFECT_TRAINING"].values == {
        "secondaryId": [("STAT_HP", 0), ("STAT_ATK", 1)]}
    assert found["HOLD_EFFECT_STRONGER"].note == "param = % more"
    assert found["HOLD_EFFECT_ODD"].values == {}


def test_an_enum_works_too(tmp_path):
    (tmp_path / "include").mkdir()
    (tmp_path / "include" / "x.h").write_text(
        "enum HoldEffect\n{\n    HOLD_EFFECT_NONE,\n    HOLD_EFFECT_A, // param = % more\n"
        "    HOLD_EFFECT_B = 7,\n    HOLD_EFFECT_COUNT\n};\n", encoding="utf-8")
    found = parse_hold_effects(str(tmp_path))
    assert [(e.name, e.note) for e in found] == [
        ("HOLD_EFFECT_NONE", ""), ("HOLD_EFFECT_A", "param = % more"), ("HOLD_EFFECT_B", "")]


def test_vanilla_gives_the_built_in_list():
    from ui.constants import HOLD_EFFECT_CHOICES
    root = r"C:\GBA\READONLYREFERENCE\pokefirered"
    if not os.path.isdir(root):
        pytest.skip("no reference copy on this machine")
    assert [e.name for e in parse_hold_effects(root)] == list(HOLD_EFFECT_CHOICES)


def test_names_follow_the_effect_and_set_the_number(tab, project):
    d = _show(tab, project, _item("ITEM_A", holdEffect="HOLD_EFFECT_WEAKEN_TYPE", holdEffectParam=10))
    assert d.f_holdEffect.count() == 6
    assert not d._param_names.isHidden() and d._param_names.currentText() == "TYPE_FIRE"
    assert d._secondary_names.isHidden() and d._hold_note.text() == "param = TYPE_*"
    d._param_names.setCurrentIndex(0)
    d._param_names.activated.emit(0)
    assert tab.collect_all()["ITEM_A"]["holdEffectParam"] == 0
    d.f_holdEffect.setCurrentText("HOLD_EFFECT_TRAINING")
    assert d._param_names.isHidden() and not d._secondary_names.isHidden()
    d.f_holdEffect.setCurrentText("HOLD_EFFECT_NONE")
    assert d._secondary_names.isHidden() and d._hold_note.text() == ""


def test_looking_changes_nothing(tab, project):
    items = [_item("ITEM_A", holdEffect="HOLD_EFFECT_WEAKEN_TYPE", holdEffectParam=77),
             _item("ITEM_B", holdEffect="HOLD_EFFECT_FROM_ELSEWHERE", holdEffectParam=300, extra={"x": [1]}),
             _item("ITEM_C", holdEffect="HOLD_EFFECT_TRAINING", secondaryId="STAT_ATK")]
    before = json.dumps(items)
    _show(tab, project, *items)
    for row in range(tab._list.count()):
        tab._list.setCurrentRow(row)
        assert not tab._detail._dirty
    assert json.dumps(list(tab.collect_all().values())) == before


@pytest.mark.parametrize("field,value", [
    ("holdEffectParam", 300), ("holdEffectParam", "TYPE_FIRE"), ("secondaryId", "OLD_ROD")])
def test_a_value_without_a_place_is_locked_and_kept(tab, project, field, value):
    d = _show(tab, project, _item("ITEM_A", **{field: value}), _item("ITEM_B", **{field: 5}))
    box = {"holdEffectParam": d.f_holdEffectParam, "secondaryId": d.f_secondaryId}[field]
    assert not box.isEnabled() and str(value) in box.toolTip()
    d.f_price.setValue(50)
    got = tab.collect_all()["ITEM_A"]
    assert got[field] == value and got["price"] == 50
    for row in range(tab._list.count()):
        tab._list.setCurrentRow(row)
        if tab._current == "ITEM_B":
            break
    assert box.isEnabled() and box.value() == 5
