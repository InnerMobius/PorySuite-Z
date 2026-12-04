"""Re-reading include/constants/pokemon.h keeps what constants.json holds.

``PokemonConstantsExtractor.extract_data`` replaced the types / evolution
types / egg groups / growth rates blocks whole, so a field a cached entry
carried beyond name/value was lost, and a constant defined through another
constant (``#define TYPE_X NUMBER_OF_MON_TYPES``) was dropped altogether.
"""
import json
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.pokemon_data_extractor import PokemonConstantsExtractor  # noqa: E402

HEADER = """#define TYPE_NORMAL 0
#define TYPE_FIRE 1
#define NUMBER_OF_MON_TYPES 2
#define TYPE_CUSTOM NUMBER_OF_MON_TYPES
#define TYPE_CUSTOM_NEXT (TYPE_CUSTOM + 1)
#define EVO_LEVEL 4
#define EGG_GROUP_FIELD 5
#define GROWTH_FAST 5
"""


def test_reread_keeps_extra_fields_and_expression_constants(tmp_path):
    root = tmp_path / "proj"
    (root / "include" / "constants").mkdir(parents=True)
    (root / "src" / "data").mkdir(parents=True)
    (root / "include" / "constants" / "pokemon.h").write_text(HEADER, encoding="utf-8")
    cache = {"types": {"TYPE_FIRE": {"name": "Fire", "value": 1,
                                     "custom_color": [255, 0, 0]}},
             "custom_top": {"keep": 1}}
    (root / "src" / "data" / "constants.json").write_text(json.dumps(cache), encoding="utf-8")
    ext = PokemonConstantsExtractor({"dir": str(root), "project_name": "proj",
                                     "source_prefix": ""}, "constants.json")
    data = ext.extract_data()
    assert data["types"]["TYPE_FIRE"] == {"name": "Fire", "value": 1,
                                          "custom_color": [255, 0, 0]}
    assert data["types"]["TYPE_CUSTOM"]["value"] == 2
    assert data["types"]["TYPE_CUSTOM_NEXT"]["value"] == 3
    assert data["custom_top"] == {"keep": 1}
    assert data["evolution_types"]["EVO_LEVEL"] == {"name": "Level", "value": 4}
