"""Missing species stats are filled in one fixed order, whatever run it is.

They were filled by walking a set, whose order changes every time the app
starts, so an unedited save swapped two lines of species.json now and then.
"""
import json
import os
import subprocess
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CHILD = """
import json, os, sys
sys.path[:0] = [sys.argv[1], os.path.join(sys.argv[1], "core")]
from core.pokemon_data_extractor import SpeciesDataExtractor
d = SpeciesDataExtractor({"dir": sys.argv[2], "project_name": "p"},
                         "species.json").extract_data()
print("KEYS" + json.dumps(list(d["SPECIES_NONE"]["species_info"])))
"""


def test_missing_stats_are_filled_in_a_fixed_order(tmp_path):
    for path, text in {
        "src/data/pokemon/species_info.h":
            "const struct SpeciesInfo gSpeciesInfo[] =\n{\n"
            "    [SPECIES_NONE] = {0},\n"
            "    [SPECIES_BULBASAUR] =\n    {\n        .baseHP = 45,\n"
            "        .types = {TYPE_GRASS, TYPE_POISON},\n"
            "        .abilities = {ABILITY_OVERGROW, ABILITY_NONE},\n    },\n};\n",
        "src/data/text/species_names.h":
            "const u8 gSpeciesNames[][POKEMON_NAME_LENGTH + 1] = {\n"
            "    [SPECIES_NONE] = _(\"??????????\"),\n"
            "    [SPECIES_BULBASAUR] = _(\"BULBASAUR\"),\n};\n",
        "include/constants/species.h":
            "#define SPECIES_NONE 0\n#define SPECIES_BULBASAUR 1\n"
            "#define NUM_SPECIES 2\n",
    }.items():
        f = tmp_path / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
    runs = [subprocess.Popen(
        [sys.executable, "-c", _CHILD, _ROOT, str(tmp_path)],
        env={**os.environ, "PYTHONHASHSEED": str(seed)}, cwd=str(tmp_path),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for seed in range(1, 6)]
    seen = []
    for r in runs:
        out, err = r.communicate(timeout=60)
        assert r.returncode == 0, err
        seen.append(json.loads(out.split("KEYS")[1]))
    assert all(k == seen[0] for k in seen), seen
    assert {"baseHP", "types", "abilities"} <= set(seen[0])
