"""The Fling power in the Items tab: offered only where the project has a
table for it, and an edit changes that one number and nothing else."""

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.item_fling import find_fling_table  # noqa: E402

VANILLA = os.environ.get("PORYSUITE_VANILLA",
                         r"C:\GBA\READONLYREFERENCE\pokefirered")

TABLE = (
    b"// the caf\xe9's table  [ITEM_ETHER] = 99,\r\n"
    b"static const u8 sFlingPowers[ITEMS_COUNT] =\r\n"
    b"{\r\n"
    b"    [ITEM_POTION]   = 30, // light\r\n"
    b"    /* [ITEM_REPEL] = 7, } */\r\n"
    b"    [ITEM_NUGGET] = NUGGET_POWER,\r\n"
    b"#if HEAVY\r\n"
    b"    [ITEM_POKE_DOLL] = 90,\r\n"
    b"#else\r\n"
    b"    [ITEM_POKE_DOLL] = 10,\r\n"
    b"#endif\r\n"
    b"    [ITEM_ANTIDOTE] = 0x1E\r\n"
    b"};\r\n"
    b"static const u8 sOther[] = { [ITEM_POTION] = 5 };\r\n"
)


def _project(tmp_path, data=TABLE):
    d = tmp_path / "src" / "data"
    d.mkdir(parents=True)
    f = d / "thrown_items.h"
    f.write_bytes(data)
    return f, find_fling_table(str(tmp_path))


def test_reads_numbers_and_locks_the_rest(tmp_path):
    _, t = _project(tmp_path)
    assert t.powers == {"ITEM_POTION": 30, "ITEM_ANTIDOTE": 30}
    assert t.locked["ITEM_NUGGET"] == "NUGGET_POWER"
    assert "ITEM_POKE_DOLL" in t.locked


def test_no_change_writes_nothing(tmp_path):
    f, t = _project(tmp_path)
    stamp = f.stat().st_mtime_ns
    t.save({})
    assert f.read_bytes() == TABLE and f.stat().st_mtime_ns == stamp


def test_an_edit_changes_one_number(tmp_path):
    f, t = _project(tmp_path)
    t.save({"ITEM_POTION": 45})
    assert f.read_bytes() == TABLE.replace(b"  = 30, // light", b"  = 45, // light")
    assert t.powers["ITEM_POTION"] == 45


def test_a_new_item_goes_last_and_the_comma_is_added(tmp_path):
    f, t = _project(tmp_path)
    t.save({"ITEM_ETHER": 60})
    assert f.read_bytes() == TABLE.replace(
        b"0x1E\r\n", b"0x1E,\r\n    [ITEM_ETHER] = 60,\r\n")
    assert t.powers["ITEM_ETHER"] == 60


def test_a_new_item_is_never_put_inside_an_if(tmp_path):
    body = (b"const u8 gFlingPower[] = {\n  [ITEM_POTION] = 1,\n#if X\n"
            b"  [ITEM_ETHER] = 2,\n#endif\n};\n")
    f, t = _project(tmp_path, body)
    t.save({"ITEM_REPEL": 3})
    assert f.read_bytes() == body.replace(
        b"#endif\n", b"#endif\n  [ITEM_REPEL] = 3,\n")


@pytest.mark.parametrize("body,want", [
    (b"const u8 gFling[] = { [ITEM_A] = 1, [ITEM_B] = 2 };\n",
     {"ITEM_A": 1, "ITEM_B": 2, "ITEM_C": 9}),
    (b"const u16 gFling[4] = {\n [ITEM_A] = 1, [ITEM_B] = 2,\n};\n",
     {"ITEM_A": 1, "ITEM_B": 2, "ITEM_C": 9}),
])
def test_one_line_tables(tmp_path, body, want):
    f, t = _project(tmp_path, body)
    t.save({"ITEM_C": 9})
    assert t.powers == want
    assert f.read_bytes().count(b"}") == 1


@pytest.mark.parametrize("change", [
    {"ITEM_POTION": 45, "ITEM_NUGGET": 3},
    {"ITEM_POTION": 45, "ITEM_POKE_DOLL": 3},
    {"ITEM_POTION": 256},
])
def test_what_cannot_be_written_refuses_whole(tmp_path, change):
    f, t = _project(tmp_path)
    with pytest.raises(ValueError):
        t.save(change)
    assert f.read_bytes() == TABLE


def test_zero_keeps_the_entry(tmp_path):
    f, t = _project(tmp_path)
    t.save({"ITEM_POTION": 0, "ITEM_ETHER": 0})
    assert f.read_bytes() == TABLE.replace(b"  = 30, // light", b"  = 0, // light")


@pytest.mark.skipif(not os.path.isdir(VANILLA), reason="no vanilla copy")
def test_vanilla_has_none():
    assert find_fling_table(VANILLA) is None
    assert find_fling_table("") is None


# ── the tab itself ──────────────────────────────────────────────────────────

ITEMS = {c: {"itemId": c, "english": c[5:], "price": 1, "pocket": "POCKET_ITEMS"}
         for c in ("ITEM_POTION", "ITEM_NUGGET", "ITEM_ETHER")}


@pytest.fixture
def tab():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ui.items_tab_widget import ItemsTabWidget
    w = ItemsTabWidget()
    w._keep_app = app
    yield w
    w.deleteLater()


def _pick(tab, const):
    from PyQt6.QtCore import Qt
    for i in range(tab._list.count()):
        if tab._list.item(i).data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(const)


def test_tab_edit_and_untouched_save(tab, tmp_path):
    f, _ = _project(tmp_path)
    tab.load_items(ITEMS, str(tmp_path))
    assert tab._detail._hold_form.isRowVisible(tab._detail.f_fling)
    for const in ITEMS:                       # looking is not editing
        _pick(tab, const)
    tab.save_fling_changes()
    assert f.read_bytes() == TABLE
    assert not tab._detail._dirty

    _pick(tab, "ITEM_NUGGET")
    assert not tab._detail.f_fling.isEnabled()
    _pick(tab, "ITEM_POTION")
    assert tab._detail.f_fling.value() == 30
    tab._detail.f_fling.setValue(70)
    _pick(tab, "ITEM_ETHER")
    _pick(tab, "ITEM_POTION")
    assert tab._detail.f_fling.value() == 70  # pending edit is remembered
    assert tab.collect_all()["ITEM_POTION"].keys() >= {"price"}
    assert not any("fling" in k.lower() for k in tab.collect_all()["ITEM_POTION"])
    tab.save_fling_changes()
    assert f.read_bytes() == TABLE.replace(b"  = 30, // light", b"  = 70, // light")


def test_tab_failed_write_stays_pending(tab, tmp_path):
    f, _ = _project(tmp_path)
    tab.load_items(ITEMS, str(tmp_path))
    _pick(tab, "ITEM_POTION")
    tab._detail.f_fling.setValue(70)
    f.write_bytes(b"int nothing;\n")
    with pytest.raises(ValueError):
        tab.save_fling_changes()
    assert tab._fling_dirty == {"ITEM_POTION": 70}


def test_tab_hides_it_without_a_table(tab, tmp_path):
    tab.load_items(ITEMS, str(tmp_path))
    assert not tab._detail._hold_form.isRowVisible(tab._detail.f_fling)
    _pick(tab, "ITEM_POTION")
    tab._detail.f_price.setValue(5)
    tab.save_fling_changes()
    assert list(tmp_path.iterdir()) == []


def test_a_reload_never_leaves_an_item_behind_an_empty_panel(tab, tmp_path):
    _project(tmp_path)
    items = {k: dict(v, description_english="A " + k) for k, v in ITEMS.items()}
    for _ in range(2):                        # first open, then a refresh
        tab.load_items(items, str(tmp_path))
        const = tab._current
        assert tab._detail.f_name.text() == items[const]["english"]
        tab._detail.f_price.setValue(tab._detail.f_price.value() + 1)
        got = tab.collect_all()[const]
        assert got["english"] == items[const]["english"]
        assert got["description_english"] == "A " + const
