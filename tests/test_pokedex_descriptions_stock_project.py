"""Saving Pokedex descriptions of an unmodified FireRed project.

Its dex list has 25 numbers without an entry, and two descriptions are worded
per game revision (``#if REVISION``). The first gave 25 "could not be written"
messages with every save; the second were shown with LeafGreen's words, counted
as changed every time, and an edit of them was dropped without a word.
"""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import _species_json_helpers as H  # noqa: E402
from core import pokedex_descriptions as D  # noqa: E402

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="vanilla reference not available")
CHIKORITA, TYRANITAR = "SPECIES_CHIKORITA", "SPECIES_TYRANITAR"


@pytest.fixture
def root(tmp_path):
    return H.make_project(tmp_path / "proj")


def _path(root, name="pokedex_text_fr.h"):
    return os.path.join(root, "src", "data", "pokemon", name)


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _row(manager, species):
    return next(r for r in manager.data["pokedex"].data["national_dex"]
                if r["species"] == species)


def _without(text, *symbols):
    for s in symbols:
        text, n = re.subn(rf"const u8 {s}\[\].*?\)\s*;", s, text, flags=re.S)
        assert n == 1
    return text


def test_a_save_reports_nothing_and_changes_no_description(root):
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    files = [_path(root), _path(root, "pokedex_text_lg.h"),
             _path(root, "pokedex_entries.h")]
    before = [_read(f) for f in files]
    m.set_species_info("SPECIES_BULBASAUR", "baseHP", 50)
    assert H.run_save(w, MW)["pokedex_text"] == 0
    assert w._write_failures == []
    assert [_read(f) for f in files] == before


def test_text_worded_per_revision_is_shown_and_saved(root):
    m = H.load_manager(root)
    assert _row(m, CHIKORITA)["descriptionText"] == (
        "Its pleasantly aromatic leaves have the\n"
        "ability to check the humidity and\ntemperature.")
    w, MW = H.save_window(root, m)
    before = _read(_path(root))
    rev1 = D.parse_blocks(before, 1)
    new = {CHIKORITA: "It likes\nthe sun.", TYRANITAR: "It sulks."}
    for species, text in new.items():
        _row(m, species)["descriptionText"] = text
    assert H.run_save(w, MW)["pokedex_text"] == 2
    assert w._write_failures == []
    after = _read(_path(root))
    syms = ("gChikoritaPokedexText", "gTyranitarPokedexText")
    assert [D.parse_blocks(after, 0)[s] for s in syms] == list(new.values())
    assert D.parse_blocks(after, 1) == rev1, "another revision's words changed"
    assert _without(after, *syms) == _without(before, *syms)
    m = H.load_manager(root)
    assert [_row(m, s)["descriptionText"] for s in new] == list(new.values())


def test_the_revision_of_the_project_is_used(root):
    cfg = os.path.join(root, "config.mk")
    with open(cfg, "w", encoding="utf-8") as fh:
        fh.write("GAME_REVISION ?= 1\n")
    assert D.game_revision(_path(root)) == 1
    m = H.load_manager(root)
    assert _row(m, TYRANITAR)["descriptionText"].startswith("It has an impud")
    rev0 = D.parse_blocks(_read(_path(root)), 0)
    w, MW = H.save_window(root, m)
    _row(m, TYRANITAR)["descriptionText"] = "It sulks."
    assert H.run_save(w, MW)["pokedex_text"] == 1
    after = _read(_path(root))
    assert D.parse_blocks(after, 0) == rev0
    assert D.parse_blocks(after, 1)["gTyranitarPokedexText"] == "It sulks."


def test_an_edit_that_cannot_be_written_is_said_and_the_file_kept(root):
    path = _path(root)
    text = _read(path).replace("#if REVISION == 0", "#if CUSTOM_TEXT")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    m.set_species_info("SPECIES_BULBASAUR", "baseHP", 50)
    assert H.run_save(w, MW)["pokedex_text"] == 0
    assert w._write_failures == []                       # nothing was edited
    _row(m, CHIKORITA)["descriptionText"] = "It likes\nthe sun."
    assert H.run_save(w, MW)["pokedex_text"] == 0
    assert len(w._write_failures) == 1
    assert "NATIONAL_DEX_CHIKORITA" in w._write_failures[0]
    assert _read(path) == text


def test_text_for_a_number_without_an_entry_is_still_reported(root):
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    _row(m, "SPECIES_OLD_UNOWN_B")["descriptionText"] = "Words."
    H.run_save(w, MW)
    assert len(w._write_failures) == 1
    assert "OLD_UNOWN_B is not in pokedex_entries.h" in w._write_failures[0]
