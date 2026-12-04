"""Pokedex saves and re-reads keep what PorySuite does not model.

* ``Pokedex.parse_to_c_code`` rebuilt the National Dex enum body from
  pokedex.json: explicit values, trailing comments, ``/* */`` lines, ``#if``
  lines and members missing from the JSON were all lost.
* ``PokedexDataExtractor.extract_data`` (run on project open whenever a watched
  header is newer than the cache, e.g. after any rename Save) rebuilt
  pokedex.json from the engine alone, deleting every key only the JSON held.

Works on copies of the read-only vanilla reference in ``tmp_path``.
"""
import json
import os
import shutil
import sys
import time

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.pokemon_data import Pokedex  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
_FILES = (
    "include/constants/pokedex.h",
    "include/constants/species.h",
    "src/pokemon.c",
    "src/data/pokemon/pokedex_entries.h",
    "src/data/pokemon/pokedex_text_fr.h",
    "src/data/pokemon/pokedex_text_lg.h",
)


def _project(tmp_path):
    root = str(tmp_path / "proj")
    for rel in _FILES:
        dst = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    os.makedirs(os.path.join(root, "src", "data"), exist_ok=True)
    return root


def _info(root):
    return {"dir": root, "project_name": "proj", "source_prefix": ""}


def _read(p):
    with open(p, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(p, t):
    with open(p, "w", encoding="utf-8", newline="") as fh:
        fh.write(t)


def test_national_enum_edit_keeps_unmodelled_lines(tmp_path):
    root = _project(tmp_path)
    ph = os.path.join(root, "include/constants/pokedex.h")
    text = _read(ph)
    text = text.replace("    NATIONAL_DEX_IVYSAUR,\n",
                        "    NATIONAL_DEX_IVYSAUR, // CUSTOM_TRAIL\n", 1)
    text = text.replace("    NATIONAL_DEX_CHARMANDER,\n",
                        "    /* CUSTOM_BLOCK */\n    NATIONAL_DEX_CHARMANDER,\n", 1)
    _write(ph, text)
    dex = Pokedex(_info(root))
    # Edit: swap BULBASAUR and IVYSAUR; drop a member from the JSON.
    nd = dex.data["national_dex"]
    nd[0], nd[1] = nd[1], nd[0]
    dropped = nd.pop(5)["dex_constant"]
    dex.save()
    dex.parse_to_c_code()
    after = _read(ph)
    assert "NATIONAL_DEX_IVYSAUR, // CUSTOM_TRAIL" in after
    assert "/* CUSTOM_BLOCK */\n    NATIONAL_DEX_CHARMANDER," in after
    assert after.index("NATIONAL_DEX_IVYSAUR") < after.index("NATIONAL_DEX_BULBASAUR")
    assert dropped in after, "a member missing from the JSON must be kept"
    assert after.count(dropped + ",") == 1
    # Everything outside the National enum is unchanged.
    assert after[after.index("};"):] == text[text.index("};"):]


def test_national_enum_untouched_save_changes_nothing(tmp_path):
    root = _project(tmp_path)
    ph = os.path.join(root, "include/constants/pokedex.h")
    text = _read(ph).replace("    NATIONAL_DEX_IVYSAUR,\n",
                             "#if CUSTOM_FLAG\n    NATIONAL_DEX_IVYSAUR = 2,\n#endif\n", 1)
    _write(ph, text)
    dex = Pokedex(_info(root))
    dex.parse_to_c_code()
    assert _read(ph) == text


def test_reextract_keeps_json_only_keys(tmp_path):
    root = _project(tmp_path)
    first = Pokedex(_info(root))
    jpath = os.path.join(root, "src", "data", "pokedex.json")
    data = json.loads(_read(jpath))
    data["custom_top"] = {"nested": [1, {"deep": "CUSTOM"}]}
    data["national_dex"][0]["custom_entry_key"] = "CUSTOM_VALUE"
    data["national_dex"][0]["height"] = 12345   # engine value: re-read restores it
    regional = data.get("regional_dex")
    _write(jpath, json.dumps(data, indent=1))
    # A watched header newer than the cache forces a re-read on open.
    later = time.time() + 5
    os.utime(os.path.join(root, "src/data/pokemon/pokedex_entries.h"), (later, later))
    second = Pokedex(_info(root))
    assert second.data["national_dex"][0]["height"] != 12345, "no re-read happened"
    assert second.data["custom_top"] == {"nested": [1, {"deep": "CUSTOM"}]}
    assert second.data["national_dex"][0]["custom_entry_key"] == "CUSTOM_VALUE"
    assert second.data.get("regional_dex") == regional
    on_disk = json.loads(_read(jpath))
    assert on_disk["custom_top"] == data["custom_top"]
    del first


def test_hoenn_enum_save_keeps_plain_comments():
    from core import hoenn_dex
    with open(os.path.join(REF, "include/constants/pokedex.h"), encoding="utf-8") as fh:
        header = fh.read()
    with open(os.path.join(REF, "src/pokemon.c"), encoding="utf-8") as fh:
        c_text = fh.read()
    header = header.replace("    HOENN_DEX_GROVYLE,\n",
                            "    // CUSTOM hoenn note\n    HOENN_DEX_GROVYLE,\n", 1)
    assert "CUSTOM hoenn note" in header
    dex = hoenn_dex.parse(header, c_text)
    assert hoenn_dex.serialize(header, dex) == header      # no-op save
    i = dex.order.index("HOENN_DEX_GROVYLE")
    dex.order[i - 1], dex.order[i] = dex.order[i], dex.order[i - 1]
    out = hoenn_dex.serialize(header, dex)
    assert "    // CUSTOM hoenn note\n    HOENN_DEX_GROVYLE,\n    HOENN_DEX_TREECKO," in out
