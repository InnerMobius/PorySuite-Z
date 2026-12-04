"""Saving starters changes only the starter species, never the code around them.

``__update_starter_choose_c_file`` rebuilt the whole ``sStarterSpecies`` body
from the starter list: comments and ``#if`` lines inside it were lost, and the
file was rewritten (line endings normalised) on every save, edited or not.

``__update_battle_setup_c_file`` replaced every line containing
``ScriptGiveMon(starterMon`` with a whole new switch. Its own output contains
that text on every case, so the second save nested a full switch inside each
case, and the extra declarations were appended again on every save.

Both run on copies in ``tmp_path`` (the array file is a copy of the vanilla
reference; vanilla FireRed has no ``CB2_GiveStarter``, so that file is a small
invented one).
"""
import os
import shutil
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import pokemon_data as pd  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
FS = os.path.join("src", "field_specials.c")
BS = os.path.join("src", "battle_setup.c")
CLS = pd.PokemonStarters


class _Util:
    def __init__(self, root):
        self.root = root

    def repo_root(self):
        return self.root


class _Stub:
    """Just what the two writers read: the project root, the file keys and
    the starter list."""
    _PokemonStarters__source_path = CLS._PokemonStarters__source_path
    _PokemonStarters__generate_switch_case_code = (
        CLS._PokemonStarters__generate_switch_case_code)
    update_array = CLS._PokemonStarters__update_starter_choose_c_file
    update_battle = CLS._PokemonStarters__update_battle_setup_c_file

    def __init__(self, root, species):
        self.local_util = _Util(root)
        self.data = [{"species": s, "level": 5, "item": "ITEM_NONE",
                      "custom_move": "MOVE_NONE", "shiny_chance": 0.0,
                      "ball_item": None} for s in species]

    def get_file_path(self, key, use_backup=False):
        return {"FIELD_SPECIALS_C": FS, "BATTLE_SETUP_C": BS}[key]


def _array_project(tmp_path):
    root = tmp_path / "proj"
    dst = root / FS
    dst.parent.mkdir(parents=True)
    raw = open(os.path.join(REF, FS), "rb").read()
    raw = raw.replace(
        b"    SPECIES_SQUIRTLE,\n",
        b"    // CUSTOM note about the water starter\n"
        b"#if CUSTOM_FLAG\n    SPECIES_SQUIRTLE,\n#endif\n", 1)
    dst.write_bytes(raw.replace(b"\n", b"\r\n"))
    return str(root), dst


def test_unchanged_starters_write_nothing(tmp_path):
    root, path = _array_project(tmp_path)
    before = path.read_bytes()
    _Stub(root, ["SPECIES_BULBASAUR", "SPECIES_SQUIRTLE",
                 "SPECIES_CHARMANDER"]).update_array()
    assert path.read_bytes() == before


def test_changed_starter_keeps_comments_and_ifs(tmp_path):
    root, path = _array_project(tmp_path)
    before = path.read_bytes()
    _Stub(root, ["SPECIES_BULBASAUR", "SPECIES_PIKACHU",
                 "SPECIES_CHARMANDER", "SPECIES_EEVEE"]).update_array()
    after = path.read_bytes()
    assert (b"    // CUSTOM note about the water starter\r\n"
            b"#if CUSTOM_FLAG\r\n    SPECIES_PIKACHU,\r\n#endif\r\n") in after
    assert b"    SPECIES_CHARMANDER,\r\n    SPECIES_EEVEE,\r\n};" in after
    # Nothing outside the array moved.
    head = before.split(b"sStarterSpecies[] = {")[0]
    tail = before.split(b"SPECIES_CHARMANDER\r\n};", 1)[1]
    assert after.startswith(head) and after.endswith(tail)


_BATTLE = (
    "static void CB2_GiveStarter(void)\n"
    "{\n"
    "    u16 starterMon;\n"
    "\n"
    "    // CUSTOM comment kept\n"
    "    starterMon = GetStarterPokemon(gSpecialVar_Result);\n"
    "    ScriptGiveMon(starterMon, 5, ITEM_NONE, 0, 0, 0);\n"
    "    ResetTasks();\n"
    "}\n"
)


def test_battle_setup_is_repeatable(tmp_path):
    root = tmp_path / "proj"
    path = root / BS
    path.parent.mkdir(parents=True)
    path.write_text(_BATTLE, encoding="utf-8", newline="")
    stub = _Stub(str(root), ["SPECIES_BULBASAUR", "SPECIES_SQUIRTLE",
                             "SPECIES_CHARMANDER"])
    stub.data[1]["shiny_chance"] = 5.0
    stub.data[2]["ball_item"] = "ITEM_POKE_BALL"
    stub.update_battle()
    once = path.read_text(encoding="utf-8")
    stub.update_battle()
    twice = path.read_text(encoding="utf-8")
    assert twice == once
    assert once.count("switch(gSpecialVar_Result)") == 1
    assert once.count("u32 shinyPersonality;") == 1
    assert once.count("u16 starterBall;") == 1
    assert "    // CUSTOM comment kept\n" in once
    assert "    ResetTasks();\n}" in once
    # Dropping the ball option removes its declaration again.
    stub.data[2]["ball_item"] = None
    stub.update_battle()
    assert "starterBall" not in path.read_text(encoding="utf-8")


def test_battle_setup_without_the_function_is_not_written(tmp_path):
    root = tmp_path / "proj"
    path = root / BS
    path.parent.mkdir(parents=True)
    shutil.copyfile(os.path.join(REF, BS), path)
    raw = path.read_bytes().replace(b"\n", b"\r\n")
    path.write_bytes(raw)
    _Stub(str(root), ["SPECIES_BULBASAUR"]).update_battle()
    assert path.read_bytes() == raw
