"""The species export's reference lists are the project's source files.

2027-01-01: an export held 408 of a project's 845 moves, old values for the
moves changed since, and numbers one too high. An old ``moves.json`` copied in
over a newer source was the newest file, and file dates decided which of the
two was read. Nothing in the export said that anything was missing.

Every project here is a copy of the vanilla reference in a temp folder.
"""
import json
import os
import re
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import _species_json_helpers as H  # noqa: E402
from core import gender_ratio, species_json as sj  # noqa: E402
from core.move_source import read_battle_moves, read_descriptions  # noqa: E402

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="needs the vanilla reference tree")

BULBA = "SPECIES_BULBASAUR"


def _edit(root, rel, *pairs):
    path = os.path.join(root, *rel.split("/"))
    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    for old, new in pairs:
        assert text.count(old) >= 1, old
        text = text.replace(old, new, 1)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _add_move(root, const="MOVE_STAR_LANCE", number=355):
    _edit(root, "include/constants/moves.h",
          ("#define MOVES_COUNT 355",
           f"#define {const} {number}\n#define MOVES_COUNT {number + 1}"))
    _edit(root, "src/data/battle_moves.h",
          ("    [MOVE_PSYCHO_BOOST] =", f"""    [{const}] =
    {{
        .effect = EFFECT_HIT, // not .power = 1
        .power = 95,
        .type = TYPE_STEEL,
        .accuracy = 100,
        .pp = 10,
        .secondaryEffectChance = 30,
        .target = MOVE_TARGET_SELECTED,
        .priority = -1,
        .flags = FLAG_PROTECT_AFFECTED,
        .extras = {{ {{.kind = EXTRA_A, .chance = 30}}, {{.kind = EXTRA_B}} }},
    }},

    [MOVE_PSYCHO_BOOST] ="""))
    _edit(root, "src/data/text/move_names.h",
          ("    [MOVE_PSYCHO_BOOST]", f'    [{const}] = _("STAR LANCE"),\n'
           "    [MOVE_PSYCHO_BOOST]"))
    _edit(root, "src/move_descriptions.c",
          ("const u8 *const gMoveDescriptionPointers",
           'const u8 gMoveDescription_Odd[] = _("A lance of\\n"\n'
           '    "starlight.");\n\nconst u8 *const gMoveDescriptionPointers'),
          ("    [MOVE_PSYCHO_BOOST ", f"    [{const} - 1] = "
           "gMoveDescription_Odd,\n    [MOVE_PSYCHO_BOOST "))


def _add_item(root, const="ITEM_STAR_CHARM"):
    _edit(root, "include/constants/items.h",
          ("#define ITEMS_COUNT 375",
           f"#define {const} 375\n#define ITEMS_COUNT 376"))
    path = os.path.join(root, "src", "data", "items.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data["items"].append({**data["items"][-1], "itemId": const,
                          "english": "STAR CHARM"})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def _make_newest(root, name="moves.json"):
    ahead = time.time() + 3600
    os.utime(os.path.join(root, "src", "data", name), (ahead, ahead))


@pytest.fixture
def root(tmp_path):
    return H.make_project(tmp_path / "proj")


@pytest.fixture
def stale(root):
    """A project whose moves.json is older than its source, but has the
    newest date."""
    H.load_manager(root)                    # writes moves.json
    _add_move(root)
    _edit(root, "src/data/battle_moves.h",
          (".power = 40", ".power = 45"))   # MOVE_POUND
    _make_newest(root)
    return root


def test_an_old_cache_with_a_new_date_does_not_hide_the_source(stale):
    before = H.tree_hashes(stale)
    m = H.load_manager(stale)
    ref = sj.export_species(m, stale)["reference"]["moves"]
    assert len(ref) == 356
    assert int(ref["MOVE_POUND"]["power"]) == 45
    new = ref["MOVE_STAR_LANCE"]
    assert new["id"] == 355 and ref["MOVE_PSYCHO_BOOST"]["id"] == 354
    assert (int(new["power"]), int(new["priority"])) == (95, -1)
    assert new["effect"] == "EFFECT_HIT"
    assert "EXTRA_A" in str(new["extras"]) and "EXTRA_B" in str(new["extras"])
    assert new["name"] == "STAR LANCE"
    assert new["description"] == "A lance of\\nstarlight."
    assert H.tree_hashes(stale) == before, "opening a project wrote to it"


@pytest.mark.parametrize("name", ["species.json", "moves.json",
                                  "abilities.json", "evolutions.json"])
def test_reading_again_changes_nothing(root, name):
    """Opening twice gives the same data: nothing keeps differing."""
    first = H.data_snapshot(H.load_manager(root))
    path = os.path.join(root, "src", "data", name)
    if os.path.isfile(path):
        _make_newest(root, name)
    m = H.load_manager(root)
    assert H.data_snapshot(m) == first
    assert sj.source_drift(m) == {}


def test_unknown_keys_survive_and_removed_fields_do_not_return(stale):
    path = os.path.join(stale, "src", "data", "moves.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data["moves"]["MOVE_POUND"]["myNote"] = "keep me"
    data["my_table"] = {"a": 1}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    _make_newest(stale)
    src = os.path.join(stale, "src", "data", "battle_moves.h")
    with open(src, encoding="utf-8") as fh:
        text = fh.read()
    with open(src, "w", encoding="utf-8") as fh:
        fh.write(re.sub(r"(\[MOVE_POUND\].*?)        "
                        r"\.secondaryEffectChance = 0,\n", r"\1", text,
                        count=1, flags=re.S))
    moves = H.load_manager(stale).data["pokemon_moves"].data
    assert moves["moves"]["MOVE_POUND"]["myNote"] == "keep me"
    assert moves["my_table"] == {"a": 1}
    assert "secondaryEffectChance" not in moves["moves"]["MOVE_POUND"]


def test_stale_species_ability_and_evolution_data_is_refreshed(root):
    H.load_manager(root)
    _edit(root, "src/data/pokemon/species_info.h",
          (".baseHP = 45", ".baseHP = 46"))
    for name in ("species.json", "abilities.json", "evolutions.json"):
        if os.path.isfile(os.path.join(root, "src", "data", name)):
            _make_newest(root, name)
    _edit(root, "src/data/pokemon/evolution.h",
          ("{EVO_LEVEL, 16, SPECIES_IVYSAUR}",
           "{EVO_LEVEL, 17, SPECIES_IVYSAUR}"))
    rec = sj.export_species(H.load_manager(root), root,
                            [BULBA])["species"][BULBA]
    assert rec["base_stats"]["baseHP"] == 46
    assert str(rec["evolutions"][0]["param"]) == "17"


def test_numbers_follow_the_constants_not_the_table_order(root):
    path = os.path.join(root, "src", "data", "battle_moves.h")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    at, pound = text.index("    [MOVE_POUND]"), text.index(
        "    [MOVE_KARATE_CHOP]")
    block = text[at:pound]
    end = text.rindex("};")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text[:at] + text[pound:end] + block + text[end:])
    ref = sj.export_species(H.load_manager(root), root)["reference"]["moves"]
    with open(os.path.join(root, "include", "constants", "moves.h"),
              encoding="utf-8") as fh:
        ids = {k: int(v) for k, v in re.findall(
            r"#define (MOVE_\w+) (\d+)", fh.read())}
    assert {k: e["id"] for k, e in ref.items()} == {k: ids[k] for k in ref}


def test_every_move_has_its_description(root):
    ref = sj.export_species(H.load_manager(root), root)["reference"]["moves"]
    assert [k for k, e in ref.items()
            if k != "MOVE_NONE" and not e["description"]] == []


def test_gender_ratio_is_the_byte_the_game_stores():
    assert [gender_ratio.from_percent(p) for p in (12.5, 25, 50, 75, 100)] \
        == [31, 63, 127, 191, 254]
    assert gender_ratio.to_c(31) == "PERCENT_FEMALE(12.5)"
    for value in range(256):
        text = gender_ratio.to_c(value)
        m = re.fullmatch(r"PERCENT_FEMALE\((.+)\)", text)
        if m:
            assert gender_ratio.from_percent(m.group(1)) == value
        else:
            assert value in (0, 254, 255), text


# ── nothing is left out without saying so ───────────────────────────────────
def test_complete_export_says_so(root):
    check = sj.export_species(H.load_manager(root), root)["source_check"]
    assert check["complete"] is True
    assert check["exported"]["moves"] == 355
    assert check["used_but_not_listed"] == {}
    assert check["changed_since_opening"] == {}
    # vanilla's unused item numbers are named, and are not a problem
    assert "ITEM_034" in check["defined_without_data"]["items"]
    assert sj.source_check_text(check) == ""


def test_gaps_are_listed(root):
    _edit(root, "include/constants/moves.h",
          ("#define MOVES_COUNT 355",
           "#define MOVE_HOLLOW 355\n#define MOVES_COUNT 356"))
    m = H.load_manager(root)
    m.set_species_info(BULBA, "itemRare", "ITEM_NOT_LISTED")
    check = sj.export_species(m, root)["source_check"]
    assert check["complete"] is False
    assert check["defined_without_data"]["moves"] == ["MOVE_HOLLOW"]
    assert check["used_but_not_listed"] == {"items": ["ITEM_NOT_LISTED"]}
    text = sj.source_check_text(check)
    assert "MOVE_HOLLOW" in text and "ITEM_NOT_LISTED" in text


def test_files_changed_after_opening_are_reported(root):
    m = H.load_manager(root)
    m.set_species_info(BULBA, "baseHP", 99)         # an unsaved edit
    assert sj.source_drift(m) == {}
    _add_move(root)
    _add_item(root)
    drift = sj.source_drift(m)
    assert drift["moves"] == ["MOVE_STAR_LANCE"]
    assert drift["items"] == ["ITEM_STAR_CHARM"]
    check = sj.export_species(m, root)["source_check"]
    assert check["complete"] is False
    assert "F5" in sj.source_check_text(check)
    plan = sj.plan_import(m, root, sj.export_species(m, root), drift=drift)
    assert any("press F5" in w.message for w in plan.warnings)


DEX_TEXT = "src/data/pokemon/pokedex_text_fr.h"


def test_a_save_by_the_editor_is_not_a_change_from_outside(root):
    """Import, save, export again in one session: nothing to refresh."""
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    doc = json.loads(sj.dumps(sj.export_species(m, root)))
    rec = doc["species"][BULBA]
    rec["pokedex_entry"]["description"] = "It naps in\nthe warm sun."
    rec["pokedex_size"].update(height=12, weight=345)
    rec["base_stats"]["baseHP"] = 77
    rec["evolutions"][0]["param"] = 21
    rec["egg_moves"].append({"move": "MOVE_POUND"})
    rec["level_up_moves"].append({"level": 90, "move": "MOVE_POUND"})
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, root, plan) == [BULBA]
    H.run_save(w, MW)
    with open(os.path.join(root, DEX_TEXT), encoding="utf-8") as fh:
        assert "It naps in" in fh.read()
    assert sj.source_drift(m) == {}
    assert sj.export_species(m, root)["source_check"]["complete"] is True


def test_pokedex_text_changed_outside_is_still_reported(root):
    m = H.load_manager(root)
    path = os.path.join(root, DEX_TEXT)
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    new, n = re.subn(r"(gBulbasaurPokedexText\[\] = _\(\s*\")", r"\1Zz ", text,
                     count=1)
    assert n == 1
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(new)
    assert sj.source_drift(m)["pokedex"] == [BULBA]


def test_only_changes_to_the_exported_species_are_reported(root):
    m = H.load_manager(root)
    _edit(root, "src/data/pokemon/species_info.h",
          (".baseHP = 45", ".baseHP = 46"))            # Bulbasaur's comes first
    drift = sj.source_drift(m)
    assert drift["species_data"] == [BULBA]
    mine = sj.export_species(m, root, [BULBA])
    assert mine["source_check"]["changed_since_opening"] == {
        "species_data": [BULBA]}
    other = sj.export_species(m, root, ["SPECIES_PIDGEY"])
    assert other["source_check"]["changed_since_opening"] == {}
    assert sj.source_check_text(other["source_check"]) == ""
    assert sj.export_species(m, root)["source_check"]["complete"] is False
    def told(doc):
        return any("press F5" in p.message for p in
                   sj.plan_import(m, root, doc, drift=drift).warnings)
    assert told(mine) and not told(other)
    # the shared tables are in every export
    _add_move(root)
    other = sj.export_species(m, root, ["SPECIES_PIDGEY"])
    assert other["source_check"]["changed_since_opening"]["moves"] == [
        "MOVE_STAR_LANCE"]


def test_the_editor_asks_before_writing_an_incomplete_export(
        root, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog, QFileDialog
    import test_species_json_roundtrip as rt
    import ui.dialogs.species_json_dialog as dlgmod
    m = H.load_manager(root)
    w, MW, _info = rt._editor_stub(root, m, monkeypatch)
    _add_move(root)
    out = tmp_path / "b.json"

    class _Export:
        def __init__(self, *a, **k):
            self.selection = [BULBA]

        def exec(self):
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(dlgmod, "SpeciesExportDialog", _Export)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(out), "")))
    asked = []
    answer = [QMessageBox.StandardButton.Cancel]
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(
        lambda *a, **k: asked.append(a[2]) or answer[0]))
    MW.export_species_json(w)
    assert len(asked) == 1 and "MOVE_STAR_LANCE" in asked[0]
    assert not out.exists()
    answer[0] = QMessageBox.StandardButton.Yes
    MW.export_species_json(w)
    assert json.loads(out.read_text(encoding="utf-8"))[
        "source_check"]["complete"] is False


# ── round trip with added moves and items ───────────────────────────────────
def test_added_moves_and_items_round_trip_through_save(stale):
    _add_item(stale)
    m = H.load_manager(stale)
    w, MW = H.save_window(stale, m)
    doc = json.loads(sj.dumps(sj.export_species(m, stale)))
    rec = doc["species"][BULBA]
    rec["level_up_moves"].append({"level": 90, "move": "MOVE_STAR_LANCE"})
    rec["egg_moves"].append({"move": "MOVE_STAR_LANCE"})
    rec["held_items"]["itemRare"] = "ITEM_STAR_CHARM"
    plan = sj.plan_import(m, stale, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, stale, plan) == [BULBA]
    assert H.run_save(w, MW)["learnsets"] == 2
    # (stock FireRed's unused letter entries have no Pokedex text to write)
    assert [f for f in w._write_failures if "pokedex_entries.h" not in f] == []
    again = json.loads(sj.dumps(sj.export_species(H.load_manager(stale),
                                                  stale)))
    got = again["species"][BULBA]
    assert got["level_up_moves"] == rec["level_up_moves"]
    assert {"move": "MOVE_STAR_LANCE"} in got["egg_moves"]
    assert got["held_items"]["itemRare"] == "ITEM_STAR_CHARM"
    assert again["reference_fingerprints"] == doc["reference_fingerprints"]
    assert {s for s in doc["species"]
            if again["species"][s]["fingerprints"]
            != doc["species"][s]["fingerprints"]} == {BULBA}


def test_editing_a_shared_list_leaves_added_species_alone(root):
    """A species numbered after the originals is not a form of every other
    species: it must keep its moves when one it shares a list with changes."""
    _edit(root, "include/constants/species.h",
          ("#define SPECIES_ABRA 63", "#define SPECIES_ABRA (NUM_SPECIES + 1)"))
    _edit(root, "src/data/pokemon/level_up_learnset_pointers.h",
          ("sAbraLevelUpLearnset", "sBulbasaurLevelUpLearnset"))
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    doc = json.loads(sj.dumps(sj.export_species(m, root)))
    before = doc["species"]["SPECIES_ABRA"]["level_up_moves"]
    assert before == doc["species"][BULBA]["level_up_moves"]
    doc["species"][BULBA]["level_up_moves"].append(
        {"level": 90, "move": "MOVE_SURF"})
    sj.apply_import(m, root, sj.plan_import(m, root, doc))
    H.run_save(w, MW)
    after = sj.export_species(H.load_manager(root), root)["species"]
    assert after["SPECIES_ABRA"]["level_up_moves"] == before
    assert {"level": 90, "move": "MOVE_SURF"} in after[BULBA]["level_up_moves"]


# ── the source readers ──────────────────────────────────────────────────────
def test_move_readers_take_other_layouts():
    assert read_descriptions(
        'const u8 *const t[] = { [MOVE_A] = _("one\\n" "two"), };') == {
            "MOVE_A": "one\\ntwo"}
    assert read_descriptions(
        'const u8 gMoveDescription_BigHit[] = _("x");') == {"MOVE_BIG_HIT": "x"}
    moves = read_battle_moves(
        "const struct BattleMove gBattleMoves[] = { [MOVE_NONE] = {0},\n"
        "[MOVE_A] = { .power = 5, .extra = { {1, 2}, {.x = 3} }, .pp = 1 } };")
    assert moves == {"MOVE_NONE": {}, "MOVE_A": {
        "power": "5", "extra": "{ {1, 2}, {.x = 3} }", "pp": "1"}}
    assert read_battle_moves("int x;") == {}
