"""Adding battle-animation art: sprites, backgrounds, templates.

DO NOT REGRESS: adding art only adds lines and files. Everything the project
already had keeps its bytes, whatever it is; a project laid out differently is
refused, never guessed at; and a template added after the preview engine was
built still plays in the preview.
"""
from __future__ import annotations

import difflib
import os
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
import numpy as np  # noqa: E402
from PyQt6.QtGui import QImage, qRgb  # noqa: E402
from PyQt6.QtWidgets import QApplication, QDialog  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core import battle_anim_assets as A  # noqa: E402
from core.battle_anim_bg import assemble_bg_indexed, parse_bg_map  # noqa: E402
from core.battle_anim_data import parse_battle_anim_sprites  # noqa: E402

VANILLA = r"C:\GBA\READONLYREFERENCE\pokefirered"
pytestmark = pytest.mark.skipif(not os.path.isdir(VANILLA),
                                reason="vanilla reference not present")
SOURCES = (A.CONSTANTS, A.EXTERNS, A.GRAPHICS, A.TABLES)
COLORS = [(8 * i, 80, 248 - 8 * i) for i in range(16)]


@pytest.fixture()
def project(tmp_path):
    dst = tmp_path / "game"
    os.makedirs(dst / "src" / "data")
    for n in os.listdir(os.path.join(VANILLA, "src")):
        if n.startswith("battle_anim") or n == "graphics.c":
            shutil.copy(os.path.join(VANILLA, "src", n), dst / "src" / n)
    shutil.copy(os.path.join(VANILLA, "src", "data", "battle_anim.h"),
                dst / "src" / "data")
    shutil.copytree(os.path.join(VANILLA, "include"), dst / "include")
    shutil.copytree(os.path.join(VANILLA, "graphics", "battle_anims"),
                    dst / "graphics" / "battle_anims",
                    ignore=shutil.ignore_patterns("*.lz", "*.4bpp", "*.gbapal"))
    os.makedirs(dst / "data")
    shutil.copy(os.path.join(VANILLA, "data", "battle_anim_scripts.s"),
                dst / "data")
    return str(dst)


def _read(root, rel):
    with open(os.path.join(root, *rel.split("/")), "rb") as f:
        return f.read()


def _tree(root):
    out = {}
    for d, _s, names in os.walk(root):
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root).replace(os.sep, "/")] = f.read()
    return out


def _picture(w, h, seed=1):
    px = np.random.default_rng(seed).integers(0, 16, (h, w), np.uint8)
    return A.Picture(px, list(COLORS))


def _only_added(before, after, plan):
    """Every old file and line is still there, in order; only the plan's lines
    and files are new."""
    assert set(after) - set(before) == set(plan.files)
    for rel, old in before.items():
        new = after[rel]
        if rel not in plan.texts:
            assert new == old, rel
            continue
        extra = []
        old_lines, new_lines = old.split(b"\n"), new.split(b"\n")
        for op, _a, _b, j, k in difflib.SequenceMatcher(
                None, old_lines, new_lines, autojunk=False).get_opcodes():
            assert op in ("equal", "insert"), rel
            if op == "insert":
                extra += new_lines[j:k]
        assert sorted(e.rstrip(b"\r").decode() for e in extra) == sorted(
            plan.added[rel])
        if b"\r\n" in old:
            assert new.count(b"\n") == new.count(b"\r\n")


@pytest.mark.parametrize("crlf", [False, True])
def test_a_new_sprite_only_adds(project, crlf):
    odd = b"\n// caf\xe9 \x93note\x94: ANIM_TAG_NOT_REAL {1, 2},\n#if 0\nint gMine;\n#endif\n"
    for rel in SOURCES:
        data = _read(project, rel) + odd
        if crlf:
            data = data.replace(b"\n", b"\r\n")
        with open(os.path.join(project, *rel.split("/")), "wb") as f:
            f.write(data)
    before = _tree(project)
    plan = A.plan_add_sprite(project, "fast ball", _picture(32, 64))
    assert _tree(project) == before, "planning wrote something"
    plan.apply()
    _only_added(before, _tree(project), plan)

    sprites = parse_battle_anim_sprites(project)
    new = sprites[-1]
    assert (new.tag, new.vram_size) == ("ANIM_TAG_FAST_BALL", 32 * 64 // 2)
    img = QImage(new.png_path)
    assert (img.width(), img.height()) == (32, 64)
    text = _read(project, A.CONSTANTS).decode("latin-1")
    assert "ANIM_TAG_FAST_BALL" in text and "ANIM_SPRITES_START + %d)" % (
        len(sprites) - 1) in text


def test_a_picture_can_be_shared_with_a_new_palette(project):
    plan = A.plan_add_sprite(project, "RED BONE", picture_of="ANIM_TAG_BONE",
                             palette=COLORS)
    plan.apply()
    new = parse_battle_anim_sprites(project)[-1]
    assert new.gfx_symbol == "gBattleAnimSpriteGfx_Bone"
    assert new.pal_symbol == "gBattleAnimSpritePal_RedBone"
    assert new.pal_path.endswith("red_bone.pal")
    assert A.read_palette_file(new.pal_path) == COLORS


def test_refusals_leave_the_project_alone(project):
    before = _tree(project)
    pic = _picture(32, 32)
    for bad in (
            lambda: A.plan_add_sprite(project, "BONE", pic),
            lambda: A.plan_add_sprite(project, "a/b", pic),
            lambda: A.plan_add_sprite(project, "NEW", _picture(30, 32)),
            lambda: A.plan_add_sprite(project, "NEW", pic, frame=(24, 32)),
            lambda: A.plan_add_sprite(project, "NEW", _picture(256, 512)),
            lambda: A.plan_add_sprite(project, "NEW"),
            lambda: A.plan_add_background(project, "GHOST", _picture(256, 160)),
            lambda: A.plan_add_background(project, "NEW", _picture(256, 160)),
            lambda: A.plan_add_background(project, "NEW", _picture(128, 8),
                                          tilemap=b"\xff\x00" * 1024),
            lambda: A.plan_add_background(project, "NEW", picture_of="BG_GHOST"),
            lambda: A.plan_add_template(project, "gX1", "gNope",
                                        tile_tag="ANIM_TAG_BONE",
                                        palette_tag="ANIM_TAG_BONE"),
            lambda: A.plan_add_template(
                project, "gTinyBoneTemplate", "gShadowBallSpriteTemplate",
                tile_tag="ANIM_TAG_SPARKLE_6", palette_tag="ANIM_TAG_BONE",
                oam="gOamData_AffineOff_ObjNormal_64x64")):
        with pytest.raises(A.AssetError):
            bad()
    assert _tree(project) == before


def test_tables_that_do_not_line_up_are_refused(project):
    p = os.path.join(project, *A.CONSTANTS.split("/"))
    with open(p, "a") as f:
        f.write("#define ANIM_TAG_EXTRA (ANIM_SPRITES_START + 400)\n")
    with pytest.raises(A.AssetError, match="line up"):
        A.plan_add_sprite(project, "NEW", _picture(32, 32))


def test_a_failed_write_puts_everything_back(project, monkeypatch):
    before = _tree(project)
    plan = A.plan_add_sprite(project, "NEW", _picture(32, 32))
    real, seen = open, []

    def flaky(path, mode="r", *a, **k):
        if mode == "wb":
            seen.append(path)
            if len(seen) == 3:
                raise OSError("disk full")
        return real(path, mode, *a, **k)
    monkeypatch.setattr(A, "open", flaky, raising=False)
    with pytest.raises(A.AssetError, match="disk full"):
        plan.apply()
    monkeypatch.undo()
    assert _tree(project) == before


def test_a_file_changed_since_planning_is_not_overwritten(project):
    plan = A.plan_add_sprite(project, "NEW", _picture(32, 32))
    with open(os.path.join(project, "src", "graphics.c"), "ab") as f:
        f.write(b"// someone else\n")
    before = _tree(project)
    with pytest.raises(A.AssetError, match="changed on disk"):
        plan.apply()
    assert _tree(project) == before


def test_side_by_side_frames_are_stacked():
    a, b = _picture(16, 16, 1), _picture(16, 16, 2)
    sheet = A.Picture(np.hstack([a.pixels, b.pixels]), COLORS)
    got = A.restack_frames(sheet, (16, 16))
    assert (got.pixels == np.vstack([a.pixels, b.pixels])).all()


def test_a_full_colour_picture_is_indexed_exactly_or_refused():
    img = QImage(8, 8, QImage.Format.Format_RGB32)
    for y in range(8):
        for x in range(8):
            img.setPixel(x, y, qRgb(*COLORS[(x + y) % 16]))
    pic = A.picture_from_qimage(img)
    for y in range(8):
        for x in range(8):
            assert pic.palette[pic.pixels[y, x]] == tuple(
                v & 0xF8 for v in COLORS[(x + y) % 16])
    for x in range(8):
        img.setPixel(x, 0, qRgb(248, 8 * x, 8))
    with pytest.raises(A.TooManyColors):
        A.picture_from_qimage(img)


def test_a_whole_screen_becomes_a_background(project):
    rng = np.random.default_rng(3)
    tiles = rng.integers(0, 16, (40, 8, 8), np.uint8)
    px = np.zeros((160, 256), np.uint8)
    for ty in range(20):
        for tx in range(32):
            t = tiles[rng.integers(0, 40)]
            px[ty * 8:ty * 8 + 8, tx * 8:tx * 8 + 8] = (
                t, t[:, ::-1], t[::-1], t[::-1, ::-1])[rng.integers(0, 4)]
    before = _tree(project)
    plan = A.plan_add_background(project, "red sky", A.Picture(px, list(COLORS)))
    plan.apply()
    _only_added(before, _tree(project), plan)
    img, _pal, slot = assemble_bg_indexed(*parse_bg_map(project)["BG_RED_SKY"])
    assert slot == 2
    got = np.array([[img.pixelIndex(x, y) for x in range(0, 256, 3)]
                    for y in range(0, 160, 3)])
    assert (got == px[::3, ::3]).all()


def test_a_background_can_be_a_recolour(project):
    plan = A.plan_add_background(project, "RED GHOST", palette=COLORS,
                                 picture_of="BG_GHOST")
    plan.apply()
    table = A.parse_backgrounds(project)
    ghost, new = table["BG_GHOST"], table["BG_RED_GHOST"]
    assert (new[0], new[2]) == (ghost[0], ghost[2]) and new[1] != ghost[1]
    assert [r for r in plan.files] == [A.BG_DIR + "/red_ghost.pal"]


def test_a_template_added_later_plays_in_the_preview(project):
    pytest.importorskip("wasmtime")
    from core.battle_anim_engine import load_engine
    A.plan_add_sprite(project, "FAST BALL", _picture(16, 32)).apply()
    before = _tree(project)
    plan = A.plan_add_template(
        project, "gFastBallSpriteTemplate", "gShadowBallSpriteTemplate",
        tile_tag="ANIM_TAG_FAST_BALL", palette_tag="ANIM_TAG_FAST_BALL",
        oam="gOamData_AffineNormal_ObjNormal_16x16",
        frames=A.parse_sequences("frame 0 3\nframe 4 3 hflip\njump 0", False),
        scaling=A.parse_sequences("frame 16 16 10 1\njump 0", True))
    plan.apply()
    _only_added(before, _tree(project), plan)

    def play(name, root):
        engine = load_engine(root)
        op = {"op": "createsprite", "template": name, "battler": 1,
              "subpriority": 2, "args": [16, 16, 8]}
        assert engine.unsupported([op]) == []
        frames = engine.play_timeline([op, {"op": "waitforvisualfinish"}])
        return [s for fr in frames for s in fr if s["isMon"] == -1], engine
    stock, _e = play("gShadowBallSpriteTemplate", None)
    new, engine = play("gFastBallSpriteTemplate", project)
    # The same movement, frame for frame; its own frames and turning.
    assert [(s["x"], s["y"], s["x2"], s["y2"]) for s in new] == [
        (s["x"], s["y"], s["x2"], s["y2"]) for s in stock]
    assert {s["hFlip"] for s in stock} == {0}
    assert len({s["tileNum"] for s in new}) == 2
    assert len({s["mB"] for s in new}) > 4
    assert engine.template_name(new[0]["templateIndex"]) == "gFastBallSpriteTemplate"


def test_private_frames_of_another_file_are_copied(project):
    plan = A.plan_add_template(
        project, "gSoftBallSpriteTemplate", "gShadowBallSpriteTemplate",
        tile_tag="ANIM_TAG_ORBS", palette_tag="ANIM_TAG_ORBS",
        oam="gOamData_AffineNormal_ObjNormal_16x16",
        frames_of="gPowerAbsorptionOrbSpriteTemplate")
    text = "\n".join(plan.added["src/battle_anim_ghost.c"])
    assert "sAnim_SoftBall" in text and "sPowerAbsorption" not in text


def test_several_frame_lists_can_be_typed(project):
    text = "frame 0 1\nend\n\nframe 16 4 hflip\nframe 0 4\njump 0"
    lists = A.parse_sequences(text, False)
    assert [len(s) for s in lists] == [2, 3]
    assert A.format_sequences(lists, False) == text
    A.plan_add_template(
        project, "gTwoListTemplate", "gShadowBallSpriteTemplate",
        tile_tag="ANIM_TAG_ROCKS", palette_tag="ANIM_TAG_ROCKS",
        frames=lists).apply()
    from core.battle_anim_templates import Catalog
    cat = Catalog(project)
    new = cat.templates["gTwoListTemplate"]
    assert cat.sequences(new.symbol("anims"), new.file) == lists


def test_a_movement_the_engine_lacks_is_still_named(project):
    pytest.importorskip("wasmtime")
    from core.battle_anim_engine import load_engine
    with open(os.path.join(project, "src", "battle_anim_new.c"), "w") as f:
        f.write("const struct SpriteTemplate gOddTemplate =\n{\n"
                "    .tileTag = ANIM_TAG_BONE,\n    .paletteTag = ANIM_TAG_BONE,\n"
                "    .oam = &gOamData_AffineOff_ObjNormal_32x32,\n"
                "    .callback = AnimNotInTheEngine,\n};\n")
    engine = load_engine(project)
    op = {"op": "createsprite", "template": "gOddTemplate"}
    assert engine.unsupported([op]) == ["gOddTemplate"]


def test_adding_keeps_unsaved_edits_and_shows_the_new_art(project, monkeypatch):
    import ui.battle_anim_tab as T
    tab = T.BattleAnimTab(project)
    tab.load(project)
    tab._select_sprite_by_tag("ANIM_TAG_BONE")
    tab._load_colors_into_row(list(COLORS))
    tab._scripts_text += "@ pending\n"
    tab._scripts_dirty = True

    def fill(dlg):
        if isinstance(dlg, T.AddSpriteDialog):
            assert not dlg.add_btn.isEnabled()
            dlg.name.setText("fast ball")
            dlg._picture = _picture(32, 32)
        elif isinstance(dlg, T.AddBackgroundDialog):
            dlg.name.setText("red sky")
            dlg._picture = A.Picture(np.zeros((160, 256), np.uint8) + 3,
                                     list(COLORS))
        else:
            dlg.name.setText("gFastBallSpriteTemplate")
            dlg.tile.setCurrentText("ANIM_TAG_FAST_BALL")
            dlg.pal.setCurrentText("ANIM_TAG_FAST_BALL")
        dlg.refresh()
        assert dlg.add_btn.isEnabled(), dlg.what.toPlainText()
        dlg._add()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", fill)
    tab._add_sprite()
    assert tab._current == "ANIM_TAG_FAST_BALL"
    tab._add_background("BG_GHOST")
    assert tab._backgrounds_panel.current() == "BG_RED_SKY"
    assert not tab._backgrounds_panel.picture.pixmap().isNull()
    tab._add_template("gShadowBallSpriteTemplate")
    assert tab._templates_panel.current() == "gFastBallSpriteTemplate"
    assert tab._template_tags["gFastBallSpriteTemplate"] == "ANIM_TAG_FAST_BALL"
    assert tab._palettes["ANIM_TAG_BONE"] == COLORS
    assert "ANIM_TAG_BONE" in tab._palette_dirty
    assert tab._scripts_dirty and tab._scripts_text.endswith("@ pending\n")


def test_closing_the_window_writes_nothing(project, monkeypatch):
    import ui.battle_anim_tab as T
    tab = T.BattleAnimTab(project)
    tab.load(project)
    before = _tree(project)
    monkeypatch.setattr(QDialog, "exec", lambda d: QDialog.DialogCode.Rejected)
    tab._add_sprite()
    tab._add_background("")
    tab._add_template("")
    assert tab.flush_to_disk() == (0, [])
    assert _tree(project) == before


def test_one_block_background_is_never_laid_out_wide():
    """A sliding background ends with the engine's size set back to "wide". Laid
    out that way, half the picture had no map data and showed old memory."""
    d = os.path.join(VANILLA, "graphics", "battle_anims", "backgrounds")
    files = [os.path.join(d, n) for n in ("highspeed.png", "highspeed.pal", "highspeed_player.bin")]
    if not os.path.isfile(files[1]):
        files[1] = files[0]
    small, _, _ = assemble_bg_indexed(*files, screen_size=0)
    for size in (1, 2, 3):
        img, _, _ = assemble_bg_indexed(*files, screen_size=size)
        assert (img.width(), img.height()) == (256, 256)
        assert img == small
    # a real two-block map keeps its width
    water = [os.path.join(d, n) for n in ("water.png", "water.pal", "water_player.bin")]
    if os.path.isfile(water[1]):
        img, _, _ = assemble_bg_indexed(*water, screen_size=1)
        assert (img.width(), img.height()) == (512, 256)
