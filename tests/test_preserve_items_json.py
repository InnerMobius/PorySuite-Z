"""Saving items keeps every part of items.json the editor does not model.

``PokemonItems.save`` used to write ``{"items": [...]}`` and nothing else, so
any other top-level key of a wrapped items.json (a project's own metadata) was
deleted on the first item edit; a list element that is not an item record was
dropped (and that then tripped the count guard, refusing every later save).
"""
import json
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.pokemon_data import PokemonItems  # noqa: E402


def _item(i):
    return {"english": f"ITEM {i}", "itemId": f"ITEM_CUSTOM_{i}", "price": i,
            "holdEffect": "HOLD_EFFECT_NONE", "pocket": "POCKET_ITEMS"}


def _project(tmp_path, data):
    root = tmp_path / "proj"
    (root / "src" / "data").mkdir(parents=True)
    (root / "include" / "constants").mkdir(parents=True)
    (root / "include" / "constants" / "items.h").write_text(
        "#define ITEM_NONE 0\n", encoding="utf-8")
    path = root / "src" / "data" / "items.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return str(root), path


def test_edit_keeps_extra_top_level_keys_and_non_item_entries(tmp_path):
    data = {
        "_meta": {"note": "CUSTOM", "nested": {"keep": [1, 2, {"deep": True}]}},
        "items": [_item(0), "CUSTOM_NON_ITEM_ROW", _item(1), _item(2)],
        "zz_custom_tail": 7,
    }
    root, path = _project(tmp_path, data)
    items = PokemonItems({"dir": root, "project_name": "proj",
                          "source_prefix": ""})
    items.data["ITEM_CUSTOM_1"]["price"] = 999
    items.save()
    out = json.loads(path.read_text(encoding="utf-8"))
    assert list(out) == ["_meta", "items", "zz_custom_tail"]
    assert out["_meta"] == data["_meta"]
    assert out["zz_custom_tail"] == 7
    assert out["items"][1] == "CUSTOM_NON_ITEM_ROW"
    assert [e["itemId"] for e in out["items"] if isinstance(e, dict)] == [
        "ITEM_CUSTOM_0", "ITEM_CUSTOM_1", "ITEM_CUSTOM_2"]
    assert out["items"][2]["price"] == 999
    expect = json.loads(json.dumps(data))
    expect["items"][2]["price"] = 999
    assert out == expect


def test_untouched_save_changes_no_bytes(tmp_path):
    data = {"_meta": {"note": "CUSTOM"}, "items": [_item(0), _item(1)]}
    root, path = _project(tmp_path, data)
    before = path.read_bytes()
    items = PokemonItems({"dir": root, "project_name": "proj",
                          "source_prefix": ""})
    items.save()
    assert path.read_bytes() == before
