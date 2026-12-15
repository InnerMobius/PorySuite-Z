"""Adding a trainer to the VS Seeker table must write the map's REAL constant.

The bug: the Trainers tab built it as ``MAP_`` + the upper-cased folder name
(``PalletTown`` -> ``MAP_PALLETTOWN``), which exists nowhere, so the game
stopped building after one click on "Add to VS Seeker Rematch Table".
"""
import json
import types

from ui import trainers_tab_widget as ttw


def _project(tmp_path, folder, const, trainer="TRAINER_TEST_ONE"):
    d = tmp_path / "data" / "maps" / folder
    d.mkdir(parents=True)
    (d / "scripts.inc").write_text(
        f"\ttrainerbattle_single {trainer}, A, B\n", encoding="utf-8")
    if const is not None:
        (d / "map.json").write_text(json.dumps({"id": const}), encoding="utf-8")
    return types.SimpleNamespace(_project_root=str(tmp_path))


def _find(tab, trainer="TRAINER_TEST_ONE"):
    return ttw.TrainersTabWidget._find_trainer_map(tab, trainer)


def test_multi_word_folder_uses_the_declared_constant(tmp_path):
    assert _find(_project(tmp_path, "PalletTown", "MAP_PALLET_TOWN")) == "MAP_PALLET_TOWN"


def test_constant_that_does_not_follow_the_folder_name(tmp_path):
    assert _find(_project(tmp_path, "Route1", "MAP_MY_FIRST_ROAD")) == "MAP_MY_FIRST_ROAD"


def test_no_constant_is_never_invented(tmp_path):
    assert _find(_project(tmp_path, "PalletTown", None)) == ""


def test_written_table_row_names_the_real_map(tmp_path):
    const = _find(_project(tmp_path, "PalletTown", "MAP_PALLET_TOWN"))
    raw = ["static const struct RematchData sRematches[] = {\n", "};\n"]
    out = ttw._write_rematch_table(
        raw, [{"trainers": ["TRAINER_TEST_ONE", ""], "map": const}])
    assert out[1] == "   { {TRAINER_TEST_ONE}, MAP(MAP_PALLET_TOWN) },\n"
