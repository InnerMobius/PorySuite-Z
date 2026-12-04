"""Round 2 of the preserve-unknown-data audit: Pokedex sort lists, species
rename text, and move-tutor assignments.

* G2-a  ``regenerate_pokedex_orders`` re-ordered entries with EQUAL sort values
  into national-dex order, so a hand-made order among ties was lost and an
  untouched project (vanilla included) was rewritten. It also turned a CRLF
  ``pokedex_orders.h`` into LF.
* G2-b  A species rename's base-name sweep rewrote the species word inside
  game text (``.string`` dialogue, ``_("...")`` strings, Poryscript text,
  trainer names) and turned CRLF files into LF.
* G2-c  ``_repair_invalid_tutor_moves`` deleted every tutor assignment not in
  the project's tutor table on every project open.

Every test runs on files inside ``tmp_path`` (vanilla files are COPIED there
first). Each one fails on the pre-change code; the reason is noted per test.
"""
import json
import os
import shutil
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

import _project_mirror as pm  # noqa: E402
from core import pokedex_orders as po  # noqa: E402
from core.refactor_service import RefactorService  # noqa: E402

needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason="needs the vanilla reference tree")


def _read(path):
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def _write(path, text, newline="\n"):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)


# ── G2-a: Pokedex sort lists ─────────────────────────────────────────────────

_POKEDEX_H = """enum {
    NATIONAL_DEX_NONE,
    NATIONAL_DEX_BULBASAUR,
    NATIONAL_DEX_IVYSAUR,
    NATIONAL_DEX_VENUSAUR,
    NATIONAL_DEX_CHARMANDER,
};
"""

_NAMES_H = """const u8 gSpeciesNames[][POKEMON_NAME_LENGTH + 1] = {
    [SPECIES_BULBASAUR] = _("BULBASAUR"),
    [SPECIES_IVYSAUR] = _("IVYSAUR"),
    [SPECIES_VENUSAUR] = _("VENUSAUR"),
    [SPECIES_CHARMANDER] = _("CHARMANDER"),
};
"""


def _entries(sizes):
    out = []
    for const, (h, w) in sizes.items():
        out.append(f"    [{const}] =\n    {{\n        .height = {h},\n"
                   f"        .weight = {w},\n    }},\n")
    return "const struct PokedexEntry gPokedexEntries[] = {\n" + "".join(out) + "};\n"


def _orders(alpha, weight, height):
    def arr(name, consts):
        body = "".join(f"    {c},\n" for c in consts)
        return f"const u16 {name}[] =\n{{\n{body}}};\n\n"
    return (arr("gPokedexOrder_Alphabetical", alpha)
            + arr("gPokedexOrder_Weight", weight)
            + arr("gPokedexOrder_Height", height)
            + "const u16 gPokedexOrder_Type[] =\n{\n    NATIONAL_DEX_IVYSAUR,\n};\n")


B, I, V, C = ("NATIONAL_DEX_BULBASAUR", "NATIONAL_DEX_IVYSAUR",
              "NATIONAL_DEX_VENUSAUR", "NATIONAL_DEX_CHARMANDER")


def _dex_project(root, sizes, alpha, weight, height, newline="\n"):
    _write(os.path.join(root, "include", "constants", "pokedex.h"), _POKEDEX_H, newline)
    _write(os.path.join(root, "src", "data", "text", "species_names.h"), _NAMES_H, newline)
    _write(os.path.join(root, "src", "data", "pokemon", "pokedex_entries.h"),
           _entries(sizes), newline)
    path = os.path.join(root, "src", "data", "pokemon", "pokedex_orders.h")
    _write(path, _orders(alpha, weight, height), newline)
    return path


def test_ties_keep_their_hand_made_order(tmp_path):
    """Weight ties stored as VENUSAUR, IVYSAUR, BULBASAUR (not dex order).

    Old code: re-sorted the ties into dex order and rewrote the file."""
    sizes = {B: (7, 100), I: (10, 100), V: (20, 100), C: (6, 50)}
    path = _dex_project(str(tmp_path), sizes,
                        alpha=[B, C, I, V],
                        weight=[C, V, I, B],
                        height=[C, B, I, V])
    before = _read(path)
    assert po.regenerate_pokedex_orders(str(tmp_path)) == 3
    assert _read(path) == before


def test_new_and_changed_entries_join_ties_by_dex_order(tmp_path):
    """Weight: IVYSAUR is new to the array and ties with the hand-ordered
    VENUSAUR, CHARMANDER, BULBASAUR; it goes before the first tie with a
    higher dex number. Height: CHARMANDER was edited from shortest to equal
    with the hand-ordered VENUSAUR, IVYSAUR; it joins them by dex order (last)
    and their own order stays.

    Old code: every tie group came out in plain dex order."""
    sizes = {B: (5, 100), I: (20, 100), V: (20, 100), C: (20, 100)}
    path = _dex_project(str(tmp_path), sizes,
                        alpha=[B, C, I, V],
                        weight=[V, C, B],
                        height=[C, B, V, I])
    po.regenerate_pokedex_orders(str(tmp_path))
    text = _read(path)
    assert po._stored_order(text, "gPokedexOrder_Weight") == [I, V, C, B]
    assert po._stored_order(text, "gPokedexOrder_Height") == [B, V, I, C]


def test_crlf_orders_file_stays_crlf(tmp_path):
    """A real change to a CRLF file keeps CRLF.

    Old code: read with universal newlines, so its CRLF check never fired and
    the rewrite was LF."""
    sizes = {B: (7, 69), I: (10, 130), V: (20, 1000), C: (6, 85)}
    path = _dex_project(str(tmp_path), sizes,
                        alpha=[B, I, V, C],     # stale: CHARMANDER belongs 2nd
                        weight=[B, C, I, V],
                        height=[C, B, I, V], newline="\r\n")
    po.regenerate_pokedex_orders(str(tmp_path))
    raw = open(path, "rb").read()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    assert po._stored_order(raw.decode().replace("\r\n", "\n"),
                            "gPokedexOrder_Alphabetical") == [B, C, I, V]


@needs_vanilla
def test_vanilla_orders_file_round_trips_byte_identical(tmp_path):
    """Vanilla's weight/height ties are not in dex order.

    Old code: rewrote both arrays on the first save of an untouched project."""
    for rel in (os.path.join("src", "data", "pokemon", "pokedex_orders.h"),
                os.path.join("src", "data", "pokemon", "pokedex_entries.h"),
                os.path.join("src", "data", "text", "species_names.h"),
                os.path.join("include", "constants", "pokedex.h")):
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(pm.VANILLA, rel), dst)
    path = tmp_path / "src" / "data" / "pokemon" / "pokedex_orders.h"
    before = path.read_bytes()
    assert po.regenerate_pokedex_orders(str(tmp_path)) == 3
    assert path.read_bytes() == before


# ── G2-b: species rename leaves game text alone ──────────────────────────────

def _rename_project(root):
    r = str(root)
    _write(os.path.join(r, "src", "data", "species.json"),
           json.dumps({"SPECIES_BULBASAUR": {"name": "Bulbasaur",
                                             "species_info": {"speciesName": "Bulbasaur"}}},
                      indent=2))
    _write(os.path.join(r, "include", "constants", "species.h"),
           "#define SPECIES_NONE 0\n#define SPECIES_BULBASAUR 1\n")
    _write(os.path.join(r, "src", "data", "text", "species_names.h"),
           'const u8 gSpeciesNames[][11] = {\n'
           '    [SPECIES_NONE] = _("??????????"),\n'
           '    [SPECIES_BULBASAUR] = _("BULBASAUR"),\n'
           '};\n', newline="\r\n")
    _write(os.path.join(r, "src", "strings.c"),
           'const u8 gText_Fan[] = _("I love BULBASAUR!");\n'
           'const u8 gText_Long[] = _(\n'
           '    "My BULBASAUR is the\\n"\n'
           '    "best Bulbasaur ever.");\n'
           'const u16 gFav = SPECIES_BULBASAUR; // BULBASAUR fan\n', newline="\r\n")
    _write(os.path.join(r, "src", "data", "graphics", "pokemon.h"),
           'const u32 gMonFrontPic_Bulbasaur[] = '
           'INCBIN_U32("graphics/pokemon/bulbasaur/front.4bpp.lz");\n')
    _write(os.path.join(r, "data", "text", "fan_club.inc"),
           'Text_Fan::\n'
           '    .string "BULBASAUR is the best!$"\n'
           '    .braille "BULBASAUR"\n'
           '    .include "data/text/bulbasaur.inc"\n')
    _write(os.path.join(r, "data", "scripts", "fan.pory"),
           'script Fan { msgbox("Bulbasaur rules") givemon(SPECIES_BULBASAUR, 5) }\n')
    _write(os.path.join(r, "src", "data", "trainers.json"),
           json.dumps({"TRAINER_FAN": {"trainerName": '_("BULBASAUR")',
                                       "party": "sParty_Fan",
                                       "mon": "SPECIES_BULBASAUR"}}, indent=2))


def test_species_rename_keeps_dialogue_and_line_endings(tmp_path):
    """Old code: every dialogue line below said CUSTOMMON / Custommon after the
    rename, and strings.c / species_names.h were written LF."""
    _rename_project(tmp_path)
    svc = RefactorService({"dir": str(tmp_path), "project_name": "t"})
    svc.rename_species("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON", "Custommon")

    strings = _read(tmp_path / "src" / "strings.c")
    assert '_("I love BULBASAUR!")' in strings
    assert '"My BULBASAUR is the\\n"' in strings
    assert '"best Bulbasaur ever.");' in strings
    assert "gFav = SPECIES_CUSTOMMON;" in strings          # references still follow
    assert "\r\n" in strings and "\n" not in strings.replace("\r\n", "")

    names = _read(tmp_path / "src" / "data" / "text" / "species_names.h")
    assert '[SPECIES_CUSTOMMON] = _("Custommon"),' in names  # the name-table entry follows
    assert "\n" not in names.replace("\r\n", "")

    gfx = _read(tmp_path / "src" / "data" / "graphics" / "pokemon.h")
    assert 'gMonFrontPic_Custommon[] = INCBIN_U32("graphics/pokemon/custommon/' in gfx

    inc = _read(tmp_path / "data" / "text" / "fan_club.inc")
    assert '.string "BULBASAUR is the best!$"' in inc
    assert '.braille "BULBASAUR"' in inc
    assert '.include "data/text/custommon.inc"' in inc     # a path, not text

    pory = _read(tmp_path / "data" / "scripts" / "fan.pory")
    assert 'msgbox("Bulbasaur rules")' in pory
    assert "givemon(SPECIES_CUSTOMMON, 5)" in pory

    trainers = json.loads(_read(tmp_path / "src" / "data" / "trainers.json"))
    assert trainers["TRAINER_FAN"]["trainerName"] == '_("BULBASAUR")'
    assert trainers["TRAINER_FAN"]["mon"] == "SPECIES_CUSTOMMON"

    kept = {(f.replace(os.sep, "/"), n) for f, n, _t in svc._text_kept}
    assert ("src/strings.c", 1) in kept
    assert ("data/text/fan_club.inc", 2) in kept


def test_species_info_name_field_still_follows_rename(tmp_path):
    """A fork that keeps names in species_info.h (``.speciesName``): the
    renamed species' own name field still follows the rename, another
    species' text does not."""
    _write(os.path.join(str(tmp_path), "src", "data", "species.json"), "{}")
    path = os.path.join(str(tmp_path), "src", "data", "pokemon", "species_info.h")
    _write(path,
           "[SPECIES_BULBASAUR] = {\n"
           '    .speciesName = _("BULBASAUR"),\n'
           "},\n"
           "[SPECIES_IVYSAUR] = {\n"
           '    .categoryName = _("BULBASAUR KIN"),\n'
           "},\n")
    svc = RefactorService({"dir": str(tmp_path), "project_name": "t"})
    svc.rename_species("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON", "Custommon")
    text = _read(path)
    assert '.speciesName = _("CUSTOMMON"),' in text
    assert '.categoryName = _("BULBASAUR KIN"),' in text


# ── G2-c: tutor assignments not in the tutor table ───────────────────────────

class _FakeBox:
    shown = []

    class Icon:
        Warning = 0

    class StandardButton:
        Ok = 0

    def __init__(self, _icon, title, text, _buttons, _parent):
        _FakeBox.shown.append((title, text))

    def setWindowModality(self, *_a):
        pass

    def setAttribute(self, *_a):
        pass

    def show(self):
        pass


def _tutor_window(valid, species_moves):
    pm_data = types.SimpleNamespace(data={"species_moves": species_moves})
    src = types.SimpleNamespace(data={"pokemon_moves": pm_data}, pending_changes=False)
    modified = []
    return types.SimpleNamespace(
        source_data=src,
        learnset_tutor_moves=list(valid),
        _refresh_learnset_option_cache=lambda: None,
        _move_display_name=lambda mv: mv,
        setWindowModified=modified.append,
        modified=modified,
    )


def _run_load_check(monkeypatch, win):
    import ui.mainwindow as mw
    callbacks = []
    monkeypatch.setattr(mw, "QTimer", types.SimpleNamespace(
        singleShot=lambda _ms, fn: callbacks.append(fn)))
    monkeypatch.setattr(mw, "QMessageBox", _FakeBox)
    _FakeBox.shown = []
    mw.MainWindow._warn_unlisted_tutor_moves(win)
    for fn in callbacks:
        fn()
    return mw


def test_unlisted_tutor_moves_are_kept_and_reported(monkeypatch):
    """Old code (``_repair_invalid_tutor_moves``): MOVE_CUSTOM_KICK was deleted
    from the data on open and the project marked modified."""
    moves = {"SPECIES_BULBASAUR": [
        {"move": "MOVE_TACKLE", "method": "LEVEL", "value": 1},
        {"move": "MOVE_MEGA_PUNCH", "method": "TUTOR", "value": ""},
        {"move": "MOVE_CUSTOM_KICK", "method": "TUTOR", "value": "", "extra": 1},
    ]}
    before = json.loads(json.dumps(moves))
    win = _tutor_window(["MOVE_MEGA_PUNCH"], moves)
    mw = _run_load_check(monkeypatch, win)
    assert moves == before
    assert win.modified == [] and win.source_data.pending_changes is False
    assert len(_FakeBox.shown) == 1
    _title, text = _FakeBox.shown[0]
    assert "MOVE_CUSTOM_KICK" in text and "BULBASAUR" in text
    assert "KEPT" in text
    # The load path calls the read-only check; the deleting repair is gone.
    assert not hasattr(mw.MainWindow, "_repair_invalid_tutor_moves")


def test_unreadable_tutor_table_reports_nothing(monkeypatch):
    moves = {"SPECIES_BULBASAUR": [
        {"move": "MOVE_CUSTOM_KICK", "method": "TUTOR", "value": ""}]}
    win = _tutor_window([], moves)
    _run_load_check(monkeypatch, win)
    assert _FakeBox.shown == []
    assert moves["SPECIES_BULBASAUR"][0]["move"] == "MOVE_CUSTOM_KICK"


def test_rename_preview_lists_the_dialogue_the_save_leaves_alone(tmp_path):
    """Round 3: the rename confirm box used to say nothing about dialogue left
    saying the old name (it was only in the save log). The preview now runs
    the save's own sweep without writing, and lists the same lines."""
    from pathlib import Path
    import ui.mainwindow as mw
    _rename_project(tmp_path)
    files = {p: p.read_bytes() for p in Path(tmp_path).rglob("*") if p.is_file()}
    svc = RefactorService({"dir": str(tmp_path), "project_name": "t"})
    kept = svc.preview_kept_text("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON",
                                 "Custommon")
    assert {p: p.read_bytes() for p in Path(tmp_path).rglob("*")
            if p.is_file()} == files                       # wrote nothing
    assert ("src/strings.c", 1) in {(f, n) for f, n, _t in kept}
    note = mw._kept_text_note(kept)
    assert "Left unchanged (dialogue / game text)" in note
    assert "I love BULBASAUR!" in note
    assert mw._kept_text_note([]) == ""

    svc.rename_species("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON", "Custommon")
    saved = sorted({(f.replace(os.sep, "/"), n, t) for f, n, t in svc._text_kept})
    assert [(f, n) for f, n, _t in kept] == [(f, n) for f, n, _t in saved]
