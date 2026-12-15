"""Pokédex size comparison: an accurate preview, an Auto-fit that only runs
when clicked, and nothing written by merely looking.

WHAT WAS WRONG (2026-12-05). The "Sprite Scale & Offset" card predicted the
comparison with a model that treated the whole 64-px sprite square as the
space available and used one stock player pic's measurements (55 px tall,
feet on row 58), so values it derived could still draw art past the frame,
and a project whose player art fills its square was mis-drawn. Height was a
read-only number derived from the scale, the stored Height was ignored, and
the two player values could not be edited.

DO NOT REGRESS:
  * The preview draws the four STORED values the way the hardware does
    (`core.pokedex_size.draw_sprite`), inside the frame read from the project.
  * The player pics come from the project (`player_pic_paths`), and are
    measured, never assumed.
  * Loading / viewing an entry never changes a value (`collect` == entry),
    even when the stored values overflow the frame, a field is missing, or a
    value is not a plain number.
  * Auto-fit runs only on click and writes only the four size fields of the
    entry shown.
  * A project whose engine sizes the comparison itself (POKEDEX_SIZE_AUTO_FIT)
    keeps the four values as stored and shows them as unused.

Every project here is a COPY of the read-only stock reference.
"""
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication(sys.argv)

import _project_mirror as pm  # noqa: E402
import core.pokedex_size as ps  # noqa: E402

# small, medium, large, giant/wide, serpent/tall, wide, tall, off-centre
SPECIES = ("diglett", "caterpie", "pikachu", "charmander", "blastoise", "lapras",
           "wailord", "kyogre", "onix", "steelix", "wingull", "slowking",
           "chimecho", "chikorita", "mew", "luvdisc")

_FILES = ("src/pokedex_screen.c", "src/trainer_pokemon_sprites.c",
          "src/data/pokemon/trainer_class_lookups.h",
          "src/data/pokemon/pokedex_entries.h",
          "src/data/graphics/trainers.h", "include/constants/trainers.h",
          "include/config.h",
          "graphics/pokedex/national_dex_bgtiles.png",
          "graphics/pokedex/national_dex_bgpals.pal",
          "graphics/pokedex/silhouette_sprite_pal.pal")


@pytest.fixture(scope="module")
def stock(tmp_path_factory):
    """A private copy of what the size page reads from the stock reference."""
    if not os.path.isdir(os.path.join(pm.VANILLA, "graphics", "pokemon")):
        pytest.skip("needs the stock FireRed reference tree")
    dst = tmp_path_factory.mktemp("dexsize")
    src = pm.VANILLA

    def cp(rel):
        q = dst / rel
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(src, rel), q)

    for rel in _FILES:
        cp(rel)
    for name in os.listdir(os.path.join(src, "src")):
        if name.endswith(".c"):
            cp("src/" + name)
    for name in os.listdir(os.path.join(src, "graphics", "trainers", "front_pics")):
        cp("graphics/trainers/front_pics/" + name)
    for sp in SPECIES:
        cp(f"graphics/pokemon/{sp}/front.png")
    return str(dst)


def _fresh(stock, tmp_path):
    """A per-test copy of the stock copy, for tests that change files."""
    dst = tmp_path / "proj"
    shutil.copytree(stock, dst)
    return str(dst)


def _entries(root):
    text = open(os.path.join(root, "src/data/pokemon/pokedex_entries.h"),
                encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"\[NATIONAL_DEX_(\w+)\]\s*=\s*\{(.*?)\n\s*\}", text, re.S):
        d = {}
        for k in ("height", "weight", "pokemonScale", "pokemonOffset",
                  "trainerScale", "trainerOffset"):
            mm = re.search(rf"\.{k}\s*=\s*(-?\d+)", m.group(2))
            if mm:
                d[k] = int(mm.group(1))
        out[m.group(1).lower()] = d
    return out


def _grid(root, rel, page):
    return ps.load_grid(os.path.join(root, rel), page.silhouette, silhouette=True)


def _players(root, page):
    return {g: ps.load_grid(p, page.silhouette, silhouette=True)
            for g, p in ps.player_pic_paths(root).items()}


# ── the page as the game draws it ─────────────────────────────────────────────

def test_frame_and_positions_are_read_from_the_project(stock):
    page = ps.read_size_page(stock)
    assert page.notes == []
    assert page.mon_pos == (40, 104) and page.player_pos == (80, 104)
    assert page.frame_rect == (1, 9, 10, 6)
    # the visible line is x=9 / x=102 and y=73 / y=134; the open area is inside
    assert page.interior == (10, 74, 101, 133)
    assert (9, 100) in page.frame_pixels and (102, 100) in page.frame_pixels
    assert (50, 73) in page.frame_pixels and (50, 134) in page.frame_pixels
    assert (50, 100) not in page.frame_pixels


def test_a_moved_frame_is_followed(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    p = os.path.join(root, "src/pokedex_screen.c")
    text = open(p, encoding="utf-8").read()
    new = text.replace("width = 10;\n    height = 6;\n    left = 1;\n    top = 9;",
                       "width = 12;\n    height = 7;\n    left = 1;\n    top = 8;")
    assert new != text
    open(p, "w", encoding="utf-8", newline="").write(new)
    page = ps.read_size_page(root)
    assert page.frame_rect == (1, 8, 12, 7)
    assert page.interior == (10, 66, 117, 133)


def test_drawing_matches_the_hardware(stock):
    """Stock player at 256 / -2: the art (rows 8..62) lands on screen rows
    78..132 — one pixel above the frame line — exactly as on hardware."""
    page = ps.read_size_page(stock)
    red = _players(stock, page)["male"]
    assert ps.art_bounds(red)[1::2] == (8, 62)
    box = ps.drawn_bounds(red, page.player_pos, 256, -2)
    assert (box[1], box[3]) == (78, 132)
    # 512 draws at half size about the sprite's centre
    half = ps.drawn_bounds(red, page.player_pos, 512, 0)
    assert half[3] - half[1] + 1 in (27, 28)
    # below 256 the art grows but is cut at the 64x64 sprite square
    big = ps.drawn_bounds(red, page.player_pos, 128, 0)
    assert big[0] >= 48 and big[2] <= 111 and big[1] >= 72 and big[3] <= 135
    # stored u16 offsets are the engine's signed y2
    assert ps.drawn_bounds(red, page.player_pos, 256, 0xFFFE) == box


def test_stock_entries_sit_inside_the_frame(stock):
    """The model reproduces stock FireRed: its hand-made values all fit."""
    page = ps.read_size_page(stock)
    red = _players(stock, page)["male"]
    ents = _entries(stock)
    for sp in SPECIES:
        e = ents[sp]
        mon = _grid(stock, f"graphics/pokemon/{sp}/front.png", page)
        assert ps.overflow(page, ps.drawn_bounds(
            mon, page.mon_pos, e["pokemonScale"], e["pokemonOffset"])) == {}, sp
        assert ps.overflow(page, ps.drawn_bounds(
            red, page.player_pos, e["trainerScale"], e["trainerOffset"])) == {}, sp


# ── the player pics come from the project ─────────────────────────────────────

def test_player_pics_follow_the_projects_lookup(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    paths = ps.player_pic_paths(root)
    assert paths["male"].endswith("red_front_pic.png")
    assert paths["female"].endswith("leaf_front_pic.png")
    p = os.path.join(root, "src/data/pokemon/trainer_class_lookups.h")
    text = open(p, encoding="utf-8").read()
    new = re.sub(r"(\[FACILITY_CLASS_RED\]\s*=\s*)TRAINER_PIC_RED",
                 r"\1TRAINER_PIC_BUG_CATCHER", text, count=1)
    assert new != text
    open(p, "w", encoding="utf-8", newline="").write(new)
    assert ps.player_pic_paths(root)["male"].endswith("bug_catcher_front_pic.png")


def _fill_player_frame(root):
    """Make the male player's art reach row 0 and row 63 (a full-height pic)."""
    p = os.path.join(root, "graphics/trainers/front_pics/red_front_pic.png")
    img = QImage(p)
    assert img.format() == QImage.Format.Format_Indexed8
    for y in range(64):
        img.setPixel(30, y, 1)
    assert img.save(p)


def test_a_full_height_player_is_measured_not_assumed(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    _fill_player_frame(root)
    page = ps.read_size_page(root)
    pl = _players(root, page)
    assert ps.art_bounds(pl["male"])[1::2] == (0, 63)
    # the stock values now poke out of the frame (the reported bug)...
    over = ps.overflow(page, ps.drawn_bounds(pl["male"], page.player_pos, 256, -2))
    assert over.get("above", 0) > 0
    # ...and auto-fit brings every pixel of BOTH player pics back inside
    mon = _grid(root, "graphics/pokemon/charmander/front.png", page)
    res = ps.auto_fit(page, mon, 6, list(pl.values()))
    assert res.fits
    for g in pl.values():
        b = ps.drawn_bounds(g, page.player_pos, res.values["trainerScale"],
                            res.values["trainerOffset"])
        assert ps.overflow(page, b) == {}


# ── auto-fit on representative monsters ───────────────────────────────────────

@pytest.mark.parametrize("sp", SPECIES)
def test_auto_fit_keeps_both_inside_and_on_the_floor(stock, sp):
    page = ps.read_size_page(stock)
    pl = _players(stock, page)
    mon = _grid(stock, f"graphics/pokemon/{sp}/front.png", page)
    h = _entries(stock)[sp]["height"]
    res = ps.auto_fit(page, mon, h, list(pl.values()))
    assert res is not None and res.fits, (sp, res)
    v = res.values
    x0, y0, x1, y1 = page.fit_box
    mb = ps.drawn_bounds(mon, page.mon_pos, v["pokemonScale"], v["pokemonOffset"])
    assert x0 <= mb[0] and mb[2] <= x1 and y0 <= mb[1], (sp, mb)
    assert mb[3] == page.ground_y, (sp, mb)
    for g in pl.values():
        pb = ps.drawn_bounds(g, page.player_pos, v["trainerScale"], v["trainerOffset"])
        assert x0 <= pb[0] and pb[2] <= x1 and y0 <= pb[1] and pb[3] <= page.ground_y
    assert v["pokemonScale"] >= 256 and v["trainerScale"] >= 256   # never enlarged
    # true to height unless a sprite was held at the minimum visible size
    if not res.notes:
        mh = mb[3] - mb[1] + 1
        red = pl["male"]
        pb = ps.drawn_bounds(red, page.player_pos, v["trainerScale"], v["trainerOffset"])
        ratio = mh / (pb[3] - pb[1] + 1)
        assert abs(ratio - h / ps.PLAYER_HEIGHT_DM) <= 0.2 * (h / ps.PLAYER_HEIGHT_DM) + 0.05, sp


def test_auto_fit_needs_both_pics():
    page = ps.SizePage()
    assert ps.auto_fit(page, None, 10, [[[0] * 64 for _ in range(64)]]) is None


# ── scaling mode detection ────────────────────────────────────────────────────

def _set_define(root, value):
    p = os.path.join(root, "include/config.h")
    with open(p, "a", encoding="utf-8", newline="") as f:
        f.write(f"\n#define POKEDEX_SIZE_AUTO_FIT {value}\n")


def _use_define(root):
    p = os.path.join(root, "src/pokedex_screen.c")
    with open(p, "a", encoding="utf-8", newline="") as f:
        f.write("\n#if POKEDEX_SIZE_AUTO_FIT\n#endif\n")


def test_stock_draws_the_stored_values(stock):
    assert ps.detect_scaling_mode(stock).automatic is False


def test_auto_fit_define_with_engine_code_is_automatic(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    _set_define(root, "TRUE")
    _use_define(root)
    mode = ps.detect_scaling_mode(root)
    assert mode.automatic and "POKEDEX_SIZE_AUTO_FIT" in mode.detail


def test_define_without_engine_code_is_not_automatic(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    _set_define(root, "TRUE")
    mode = ps.detect_scaling_mode(root)
    assert not mode.automatic and "no code" in mode.detail


def test_define_false_is_not_automatic(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    _set_define(root, "FALSE")
    _use_define(root)
    assert not ps.detect_scaling_mode(root).automatic


def test_engine_that_never_reads_the_values(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    p = os.path.join(root, "src/pokedex_screen.c")
    text = open(p, encoding="utf-8").read()
    for f in ("pokemonScale", "pokemonOffset", "trainerScale", "trainerOffset"):
        text = text.replace("." + f, ".unusedSize")
    open(p, "w", encoding="utf-8", newline="").write(text)
    assert ps.detect_scaling_mode(root).automatic


# ── the editor panel: viewing writes nothing, auto-fit writes four fields ─────

def _panel(root):
    from ui.pokedex_detail_panel import PokedexDetailPanel
    panel = PokedexDetailPanel()
    panel.set_project_root(root)
    return panel


def _entry(root, sp, **extra):
    e = dict(_entries(root)[sp])
    e.update({"dex_constant": "NATIONAL_DEX_" + sp.upper(), "dex_num": 1,
              "categoryName": "TEST", "descriptionText": "Text.",
              "custom": {"nested": [1, {"keep": True}]}})
    e.update(extra)
    return e


def _load(panel, root, sp, entry):
    panel.load_entry(dict(entry), sp.upper(),
                     os.path.join(root, f"graphics/pokemon/{sp}/front.png"),
                     "SPECIES_" + sp.upper())


def test_viewing_a_species_changes_nothing(stock):
    panel = _panel(stock)
    for sp in SPECIES:
        e = _entry(stock, sp)
        _load(panel, stock, sp, e)
        assert panel.collect(dict(e)) == e, sp
        # flipping the preview's own toggles is looking, not editing
        panel._set_gender("female")
        panel._colour_btn.setChecked(True)
        panel._colour_btn.setChecked(False)
        panel._set_gender("male")
        assert panel.collect(dict(e)) == e, sp


def test_viewing_overflowing_odd_or_partial_entries_changes_nothing(stock):
    panel = _panel(stock)
    odd = [
        # values that draw far outside the frame are shown, never corrected
        _entry(stock, "onix", pokemonScale=100, pokemonOffset=-40,
               trainerScale=65535, trainerOffset=65534),
        # values that aren't plain numbers are kept as they are
        _entry(stock, "pikachu", pokemonScale="SIZE_MACRO", height="(4)"),
        # an entry with almost nothing in it gains nothing
        {"dex_num": 7, "species": "SPECIES_X", "dex_constant": "NATIONAL_DEX_X"},
    ]
    for e in odd:
        sp = e["dex_constant"][len("NATIONAL_DEX_"):].lower()
        _load(panel, stock, sp, e)
        assert panel.collect(dict(e)) == e
    # the macro is kept, its box disabled, and auto-fit refuses rather than guess
    _load(panel, stock, "pikachu", odd[1])
    assert not panel.f_pokemon_scale.isEnabled()
    panel._on_auto_fit()
    assert panel.collect(dict(odd[1])) == odd[1]
    assert "not a number" in panel._fit_report.text()


def test_auto_fit_writes_only_the_four_fields_of_that_species(stock):
    panel = _panel(stock)
    other = _entry(stock, "lapras")
    _load(panel, stock, "lapras", other)
    assert panel.collect(dict(other)) == other

    e = _entry(stock, "charmander", pokemonScale=150, pokemonOffset=-20)
    _load(panel, stock, "charmander", e)
    assert panel.collect(dict(e)) == e          # nothing happens until clicked
    panel._on_auto_fit()
    got = panel.collect(dict(e))
    changed = {k for k in got if got[k] != e.get(k)}
    assert changed and changed <= {"pokemonScale", "pokemonOffset",
                                   "trainerScale", "trainerOffset"}
    assert {k: v for k, v in got.items() if k not in changed} == \
        {k: v for k, v in e.items() if k not in changed}
    report = panel._fit_report.text()
    assert "Pokémon Scale 150 → " in report and "Pokémon Offset -20 → " in report

    # the other species, shown again, is untouched by that click
    _load(panel, stock, "lapras", other)
    assert panel.collect(dict(other)) == other


def test_auto_fit_then_edit_height_writes_only_what_changed(stock):
    panel = _panel(stock)
    e = _entry(stock, "blastoise")
    _load(panel, stock, "blastoise", e)
    panel.f_height_ft.setValue(panel.f_height_ft.value() + 1)
    got = panel.collect(dict(e))
    assert {k for k in got if got[k] != e.get(k)} == {"height"}


def test_automatic_project_keeps_the_values_and_marks_them_unused(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    _set_define(root, "TRUE")
    _use_define(root)
    panel = _panel(root)
    e = _entry(root, "wailord", pokemonScale=999, trainerOffset=77)
    _load(panel, root, "wailord", e)
    assert not panel._scaling_banner.isHidden()
    assert all(not s.isEnabled() for s in panel._size_spins.values())
    assert not panel._auto_fit_btn.isEnabled()
    assert panel.f_pokemon_scale.value() == 999     # shown exactly as stored
    panel._on_auto_fit()                            # inert in this mode
    assert panel.collect(dict(e)) == e
    assert "Estimated" in panel._size_status.text()


def test_preview_draws_the_stored_values(stock):
    """The preview image is the game's drawing of the stored numbers."""
    panel = _panel(stock)
    e = _entry(stock, "charmander")
    _load(panel, stock, "charmander", e)
    img = panel._size_preview.image()
    x0, y0 = panel._size_preview._X0, panel._size_preview._Y0
    page = ps.read_size_page(stock)
    sil = page.silhouette[1]
    want = 0xFF000000 | (sil[0] << 16) | (sil[1] << 8) | sil[2]
    mon = _grid(stock, "graphics/pokemon/charmander/front.png", page)
    for sx, sy, _ in ps.draw_sprite(mon, page.mon_pos, e["pokemonScale"],
                                    e["pokemonOffset"]):
        if (sx, sy) not in page.frame_pixels:
            assert img.pixel(sx - x0, sy - y0) == want
    # and the frame line is drawn over the sprites, as BG0 outranks them
    for (sx, sy), (r, g, b) in list(page.frame_pixels.items())[:50]:
        if y0 <= sy < panel._size_preview._Y1:
            assert img.pixel(sx - x0, sy - y0) == 0xFF000000 | (r << 16) | (g << 8) | b


def test_a_frame_named_by_defines_is_followed(stock, tmp_path):
    """A project may name the rectangle and positions with #defines."""
    root = _fresh(stock, tmp_path)
    p = os.path.join(root, "src/pokedex_screen.c")
    text = open(p, encoding="utf-8").read()
    new = text.replace("width = 10;\n    height = 6;\n    left = 1;\n    top = 9;",
                       "width = SIZE_W;\n    height = SIZE_H;\n    left = SIZE_L;\n"
                       "    top = SIZE_T;")
    new = new.replace("TRUE, 40, 104, 0, 0xFFFF", "TRUE, MON_X, PICS_Y, 0, 0xFFFF")
    assert new.count("SIZE_W") == 1 and "MON_X" in new
    new = ("#define SIZE_W 12\n#define SIZE_H 7\n#define SIZE_L 1\n#define SIZE_T 8\n"
           "#define MON_X 36\n#define PICS_Y (104)\n") + new
    open(p, "w", encoding="utf-8", newline="").write(new)
    page = ps.read_size_page(root)
    assert page.notes == []
    assert page.frame_rect == (1, 8, 12, 7) and page.mon_pos == (36, 104)


def test_a_project_player_height_is_followed(stock, tmp_path):
    root = _fresh(stock, tmp_path)
    assert ps.read_size_page(root).player_height_dm == ps.PLAYER_HEIGHT_DM
    with open(os.path.join(root, "include/config.h"), "a", encoding="utf-8",
              newline="") as f:
        f.write("\n#define POKEDEX_PLAYER_HEIGHT_DM 17\n")
    page = ps.read_size_page(root)
    assert page.player_height_dm == 17
    pl = list(_players(root, page).values())
    mon = _grid(root, "graphics/pokemon/blastoise/front.png", page)
    # Blastoise (16 dm) is shorter than a 17 dm player: the player stays full size
    assert ps.auto_fit(page, mon, 16, pl).values["trainerScale"] == 256
    assert ps.auto_fit(page, mon, 16, pl, player_height_dm=14).values["trainerScale"] > 256
