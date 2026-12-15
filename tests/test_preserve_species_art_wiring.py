"""Saved species art must reach the game's picture tables.

Bug (2026-12-08): species whose rows were placeholders ("?") kept them after
their real art was added to graphics/pokemon/<slug>/, so the editor showed the
art and the game showed "?" in battle, the PC and the party. The fix,
``core/species_art_wiring.find_and_wire``, points ONLY placeholder rows of a
species with its own art at that art, and touches no other byte.

Runs on copies of the vanilla reference, never on a real project.
"""

from __future__ import annotations

import os
import shutil
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(_ROOT, "core") not in sys.path:
    sys.path.insert(0, os.path.join(_ROOT, "core"))

import species_art_wiring as saw  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

FILES = [t[1] for t in saw._TABLES] + list(saw._DEF_FILES) + [saw._EXTERN_FILE]
ART = ["graphics/pokemon/treecko", "graphics/pokemon/torchic",
       "graphics/pokemon/question_mark"]

PLACEHOLDERS = {
    "src/data/pokemon_graphics/front_pic_table.h":
        ("SPECIES_SPRITE(TREECKO, gMonFrontPic_Treecko)",
         "SPECIES_SPRITE(TREECKO, gMonFrontPic_CircledQuestionMark)"),
    "src/data/pokemon_graphics/back_pic_table.h":
        ("SPECIES_SPRITE(TREECKO, gMonBackPic_Treecko)",
         "SPECIES_SPRITE(TREECKO, gMonBackPic_CircledQuestionMark)"),
    "src/data/pokemon_graphics/palette_table.h":
        ("SPECIES_PAL(TREECKO, gMonPalette_Treecko)",
         "SPECIES_PAL(TREECKO, gMonPalette_CircledQuestionMark)"),
    "src/data/pokemon_graphics/shiny_palette_table.h":
        ("SPECIES_SHINY_PAL(TREECKO, gMonShinyPalette_Treecko)",
         "SPECIES_SHINY_PAL(TREECKO, gMonShinyPalette_CircledQuestionMark)"),
    "src/pokemon_icon.c":
        ("[SPECIES_TREECKO]     = gMonIcon_Treecko,",
         "[SPECIES_TREECKO]     = gMonIcon_QuestionMark,"),
}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    for rel in FILES:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    for rel in ART:
        shutil.copytree(os.path.join(REF, rel), root / rel)
    return str(root)


def _rb(root, rel):
    with open(os.path.join(root, rel), "rb") as f:
        return f.read()


def _wb(root, rel, data):
    with open(os.path.join(root, rel), "wb") as f:
        f.write(data)


def _make_placeholders(root):
    """Treecko has its own art but every row points at the "?" (the bug)."""
    for rel, (good, bad) in PLACEHOLDERS.items():
        data = _rb(root, rel)
        assert data.count(good.encode()) == 1, rel
        _wb(root, rel, data.replace(good.encode(), bad.encode()))


def _snapshot(root):
    return {rel: _rb(root, rel) for rel in FILES}


def test_placeholder_rows_point_at_own_art(project):
    _make_placeholders(project)
    vanilla = {rel: open(os.path.join(REF, rel), "rb").read() for rel in FILES}
    res = saw.find_and_wire(project, ["SPECIES_TREECKO"])
    assert res["errors"] == []
    assert set(res["wired"]["SPECIES_TREECKO"]) == {
        "front picture", "back picture", "palette", "shiny palette",
        "menu icon"}
    # Every file is byte-identical to vanilla again: only the symbols changed.
    for rel in FILES:
        assert _rb(project, rel) == vanilla[rel], rel


def test_whole_project_scan_finds_it_and_leaves_old_unown_alone(project):
    _make_placeholders(project)
    vanilla = {rel: open(os.path.join(REF, rel), "rb").read() for rel in FILES}
    res = saw.find_and_wire(project)          # no species list = every one
    assert list(res["wired"]) == ["SPECIES_TREECKO"]
    for rel in FILES:   # OLD_UNOWN_* placeholders stay exactly as they were
        assert _rb(project, rel) == vanilla[rel], rel


def test_untouched_project_changes_no_bytes(project):
    before = _snapshot(project)
    res = saw.find_and_wire(project)
    assert res["wired"] == {} and res["files"] == []
    assert _snapshot(project) == before


def test_folder_still_holding_placeholder_art_is_left_alone(project):
    _make_placeholders(project)
    # Treecko's folder holds copies of the "?" art: nothing to show yet.
    q = os.path.join(project, "graphics/pokemon/question_mark")
    t = os.path.join(project, "graphics/pokemon/treecko")
    shutil.copyfile(os.path.join(q, "circled", "front.png"),
                    os.path.join(t, "front.png"))
    shutil.copyfile(os.path.join(q, "icon.png"), os.path.join(t, "icon.png"))
    before = _snapshot(project)
    res = saw.find_and_wire(project, ["SPECIES_TREECKO"])
    assert res["wired"] == {}
    assert "SPECIES_TREECKO" in res["skipped"]
    assert _snapshot(project) == before


def test_non_placeholder_row_is_never_changed(project):
    # Treecko deliberately shares Torchic's front art: not a placeholder.
    rel = "src/data/pokemon_graphics/front_pic_table.h"
    data = _rb(project, rel).replace(
        b"SPECIES_SPRITE(TREECKO, gMonFrontPic_Treecko)",
        b"SPECIES_SPRITE(TREECKO, gMonFrontPic_Torchic)")
    _wb(project, rel, data)
    before = _snapshot(project)
    res = saw.find_and_wire(project, ["SPECIES_TREECKO"])
    assert res["wired"] == {}
    assert _snapshot(project) == before


def test_crlf_and_foreign_bytes_survive(project):
    _make_placeholders(project)
    rel = "src/data/pokemon_graphics/front_pic_table.h"
    data = _rb(project, rel).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    data = data + b"// caf\xe9\r\n"           # a non-UTF-8 byte
    _wb(project, rel, data)
    saw.find_and_wire(project, ["SPECIES_TREECKO"])
    out = _rb(project, rel)
    assert out == data.replace(
        b"SPECIES_SPRITE(TREECKO, gMonFrontPic_CircledQuestionMark)",
        b"SPECIES_SPRITE(TREECKO, gMonFrontPic_Treecko)")


def test_dry_run_writes_nothing(project):
    _make_placeholders(project)
    before = _snapshot(project)
    res = saw.find_and_wire(project, ["SPECIES_TREECKO"], apply=False)
    assert "SPECIES_TREECKO" in res["wired"]
    assert _snapshot(project) == before


# ── Graphics tab Save connects the art (the path the editor actually uses) ──

def _read_pal(path):
    with open(path, encoding="ascii") as f:
        lines = f.read().split()
    n = int(lines[2])
    vals = list(map(int, lines[3:3 + 3 * n]))
    return [tuple(vals[i:i + 3]) for i in range(0, 3 * n, 3)]


def _tab_stub(project, dirty_shiny):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for p in (_ROOT, os.path.join(_ROOT, "ui")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from ui.graphics_tab_widget import GraphicsTabWidget

    sp = "SPECIES_TREECKO"
    shiny = _read_pal(os.path.join(project, "graphics/pokemon/treecko/shiny.pal"))

    class _Stub:
        def __init__(self):
            self._data = None
            self._project_root = project
            self._current_species = sp
            self._palettes = {sp: {"normal": [], "shiny": shiny}}
            self._sprite_paths = {sp: {}}
            self._sprite_imgs = {sp: {}}
            self._icon_palettes = {}
            self._icon_import_src = {}
            self._pal_folder = {}
            self._normal_pal_dirty = set()
            self._shiny_pal_dirty = {sp} if dirty_shiny else set()
            self._sprite_png_dirty = set()
            self._icon_png_dirty = set()
            self._footprint_png_dirty = set()
            self._icon_pal_dirty = set()
    _Stub._pal_paths_for = GraphicsTabWidget._pal_paths_for
    return GraphicsTabWidget, _Stub()


def test_graphics_tab_save_points_rows_at_saved_art(project):
    _make_placeholders(project)
    vanilla = {rel: open(os.path.join(REF, rel), "rb").read() for rel in FILES}
    tab, stub = _tab_stub(project, dirty_shiny=True)
    ok, errors = tab.flush_to_disk(stub)
    assert errors == []
    for rel in FILES:
        assert _rb(project, rel) == vanilla[rel], rel


def test_graphics_tab_save_with_nothing_dirty_changes_no_tables(project):
    _make_placeholders(project)
    before = _snapshot(project)
    tab, stub = _tab_stub(project, dirty_shiny=False)
    tab.flush_to_disk(stub)
    assert _snapshot(project) == before


# ── Graphics tab banner: looking changes nothing; the button connects on Save ──

def _real_tab(project):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    for p in (_ROOT, os.path.join(_ROOT, "ui")):
        if p not in sys.path:
            sys.path.insert(0, p)
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from ui.graphics_tab_widget import GraphicsTabWidget
    tab = GraphicsTabWidget(os.path.join(_ROOT, "res", "images"))
    tab.set_project_root(project)
    return app, tab


def _select(tab, project, sp="SPECIES_TREECKO"):
    d = os.path.join(project, "graphics/pokemon", sp[8:].lower())
    tab.load_species(sp, front_path=os.path.join(d, "front.png"),
                     back_path=os.path.join(d, "back.png"),
                     icon_path=os.path.join(d, "icon.png"),
                     footprint_path=os.path.join(d, "footprint.png"))


def test_banner_shows_but_selecting_changes_nothing(project):
    _make_placeholders(project)
    app, tab = _real_tab(project)
    before = _snapshot(project)
    _select(tab, project)
    assert not tab._wire_banner.isHidden()
    assert not tab.has_unsaved_changes()
    assert _snapshot(project) == before


def test_banner_hidden_when_game_already_uses_the_art(project):
    app, tab = _real_tab(project)
    _select(tab, project)
    assert tab._wire_banner.isHidden()


def test_banner_button_connects_art_on_save(project):
    _make_placeholders(project)
    vanilla = {rel: open(os.path.join(REF, rel), "rb").read() for rel in FILES}
    app, tab = _real_tab(project)
    _select(tab, project)
    tab._stage_wire_current()
    assert tab.has_unsaved_changes()
    ok, errors = tab.flush_to_disk()
    assert errors == []
    for rel in FILES:
        assert _rb(project, rel) == vanilla[rel], rel
    assert not tab.has_unsaved_changes()
    assert tab._wire_banner.isHidden()


def test_project_reload_drops_a_pending_connect(project):
    _make_placeholders(project)
    app, tab = _real_tab(project)
    _select(tab, project)
    tab._stage_wire_current()
    tab.set_project_root(project)            # what refresh / reopen does
    assert not tab.has_unsaved_changes()
    before = _snapshot(project)
    tab.flush_to_disk()
    assert _snapshot(project) == before
