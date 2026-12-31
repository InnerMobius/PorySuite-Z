"""The battle-animation preview follows the open project.

The bundled preview engine is built from stock FireRed. A project with its own
animation code may carry an engine built from that code; without one, whatever
the bundled engine lacks is named instead of silently missing. A project engine
that cannot start must never cost the user the preview.

DO NOT REGRESS: ``setarg`` reaches the engine (scripts stop a sliding backdrop
with it), and a steadily sliding backdrop does not hold up a wait.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("wasmtime")
pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.battle_anim_engine import (  # noqa: E402
    PROJECT_ENGINE_DIR, AnimEngine, load_engine)
from core.battle_anim_script import Command  # noqa: E402
from ui.battle_anim_tab import BattleAnimTab  # noqa: E402

BUNDLED = AnimEngine()
SLIDE = {"op": "createvisualtask", "func": "AnimTask_StartSlidingBg",
         "args": [-2304, 768, 1, -1]}
WAIT = {"op": "waitforvisualfinish"}


def _project_with_engine(tmp_path, wasm=None):
    d = tmp_path / PROJECT_ENGINE_DIR
    d.mkdir()
    shutil.copy(BUNDLED.names_path, d / "names.json")
    if wasm is None:
        shutil.copy(BUNDLED.wasm_path, d / "anim_engine.wasm")
    else:
        (d / "anim_engine.wasm").write_bytes(wasm)
    return str(tmp_path)


def test_project_without_an_engine_uses_the_bundled_one(tmp_path):
    for root in (None, "", str(tmp_path)):
        e = load_engine(root)
        assert e.wasm_path == BUNDLED.wasm_path and not e.project_engine_error


def test_project_engine_is_used_when_present(tmp_path):
    e = load_engine(_project_with_engine(tmp_path))
    assert e.wasm_path.startswith(str(tmp_path)) and not e.project_engine_error


@pytest.mark.parametrize("wasm", [b"", b"not wasm", b"\0asm\1\0\0\0"])
def test_broken_project_engine_falls_back_and_says_so(tmp_path, wasm):
    e = load_engine(_project_with_engine(tmp_path, wasm))
    assert e.wasm_path == BUNDLED.wasm_path and e.project_engine_error


def test_unknown_effects_are_named_once_and_the_rest_still_plays():
    ops = [
        {"op": "createsprite", "template": "gTestSpriteTemplate", "args": []},
        {"op": "createsprite", "template": "gTestSpriteTemplate", "args": []},
        {"op": "createvisualtask", "func": "AnimTask_Test", "args": []},
        {"op": "createvisualtask", "func": "SoundTask_Test", "args": []},
        {"op": "createvisualtask", "func": "GetIsDoomDesireHitTurn", "args": []},
        SLIDE, {"op": "delay", "frames": 5}]
    assert BUNDLED.unsupported(ops) == ["gTestSpriteTemplate", "AnimTask_Test"]
    assert len(BUNDLED.play_timeline(ops)) >= 5


def test_a_steadily_sliding_backdrop_does_not_hold_up_a_wait():
    assert len(BUNDLED.play_timeline([SLIDE, WAIT], bg3scroll_out=[])) < 80


def test_a_backdrop_sliding_half_a_pixel_a_frame_is_steady_too():
    slow = dict(SLIDE, args=[0, 128, 1, -1])
    assert len(BUNDLED.play_timeline([slow, WAIT], bg3scroll_out=[])) < 100


# Which way a script goes after a task is the engine's answer, not a guess.
BRANCHES = """
Move_BRANCH:
	createvisualtask AnimTask_IsTargetPlayerSide, 2
	jumpargeq 7, FALSE, OnOpponent
	createsprite gBasicHitSplatSpriteTemplate, ANIM_TARGET, 2, 0, 0, 1, 1
	playsewithpan SE_M_CUT, 0
	end

OnOpponent:
	playsewithpan SE_M_VITAL_THROW, 0
	end

Move_UNKNOWN:
	createvisualtask AnimTask_FromSomewhereElse, 2
	jumpargeq 7, 1, OnOpponent
	end
"""


def _sounds(tab, scripts, label):
    from core.battle_anim_script import resolve_timeline
    return [c.args[0] for c in resolve_timeline(
        scripts, label, jump_taken=tab._is_arg_jump_taken)
        if c.name == "playsewithpan"]


def test_a_script_branches_the_way_its_task_answers(tmp_path):
    from core.battle_anim_script import parse_anim_scripts
    data = tmp_path / "data"
    data.mkdir()
    (data / "battle_anim_scripts.s").write_text(BRANCHES, encoding="utf-8")
    scripts = parse_anim_scripts(str(tmp_path))
    tab = BattleAnimTab(str(tmp_path))
    tab._get_anim_engine = lambda: BUNDLED
    assert _sounds(tab, scripts, "Move_BRANCH") == ["SE_M_VITAL_THROW"]
    tab._play_direction = "enemy"
    assert _sounds(tab, scripts, "Move_BRANCH") == ["SE_M_CUT"]
    # A task the engine does not have: the first branch stands for all.
    assert _sounds(tab, scripts, "Move_UNKNOWN") == ["SE_M_VITAL_THROW"]


def test_an_argument_the_engine_does_not_have_has_no_answer():
    assert BUNDLED.task_result("AnimTask_IsTargetPlayerSide", [], 7) == 0
    assert BUNDLED.task_result("AnimTask_IsTargetPlayerSide", [], 7, False) == 1
    assert BUNDLED.task_result("AnimTask_IsTargetPlayerSide", [], 15) is None
    assert BUNDLED.task_result("AnimTask_Nowhere", [], 7) is None


def test_setarg_stops_the_sliding_backdrop():
    bg = []
    BUNDLED.play_timeline(
        [SLIDE, {"op": "delay", "frames": 10},
         {"op": "setarg", "index": 7, "value": -1},
         {"op": "delay", "frames": 20}], bg3scroll_out=bg)
    assert bg[3] != bg[8], "it slides first"
    assert len(set(bg[14:])) == 1, "and rests after the signal"


def test_the_tab_passes_setarg_and_names_the_gaps(tmp_path):
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    ops = tab._build_engine_ops([
        Command("setarg", ["7", "0xFFFF"])])
    assert ops == [{"op": "setarg", "index": 7, "value": 0xFFFF}]

    before = tab._move_prev_lbl.text()
    tab._show_engine_gaps(BUNDLED, [SLIDE])
    assert tab._move_prev_lbl.text() == before
    tab._show_engine_gaps(BUNDLED, [
        {"op": "createvisualtask", "func": "AnimTask_Test", "args": []}])
    assert "AnimTask_Test" in tab._move_prev_lbl.text()


def test_sounds_started_by_either_task_command_are_heard():
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))

    def sounds(*commands):
        return [o["se"] for o in tab._build_engine_ops(list(commands))
                if o["op"] == "sound"]
    assert sounds(
        Command("createsoundtask", ["SoundTask_FireBlast", "SE_M_FLAME_WHEEL",
                                    "SE_M_FLAME_WHEEL2"]),
        Command("createsoundtask", ["SoundTask_TheirOwn", "SE_M_MIST", "4"]),
        Command("createvisualtask", ["SoundTask_PlaySE1WithPanning", "5",
                                     "SE_M_BITE", "SOUND_PAN_TARGET"]),
        Command("createvisualtask", ["SoundTask_PlayDoubleCry", "2", "0"]),
    ) == ["SE_M_FLAME_WHEEL", "SE_M_MIST", "SE_M_BITE", "__CRY__"]
    # Neither a task that only moves the pan nor one that draws makes a sound.
    assert sounds(
        Command("createvisualtask", ["SoundTask_AdjustPanningVar", "2", "4"]),
        Command("createvisualtask", ["AnimTask_ShakeMon", "2", "0"])) == []


def test_reloading_picks_up_the_engine_of_the_project_now_open(tmp_path):
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    _project_with_engine(a)
    tab.load(str(a))
    assert tab._get_anim_engine().wasm_path.startswith(str(a))
    tab.load(str(b))
    assert tab._get_anim_engine().wasm_path == BUNDLED.wasm_path


def test_a_recolour_before_the_first_sprite_reaches_that_sprite():
    tpl = "gFireSpiralInwardSpriteTemplate"
    make = {"op": "createsprite", "template": tpl, "battler": 1,
            "subpriority": 2, "args": [0]}
    step = {"op": "delay", "frames": 3}
    first = BUNDLED.play_timeline([make, step])
    tag = next(s["tileTag"] for f in first for s in f if s["isMon"] == -1)
    blend = {"op": "createvisualtask", "func": "AnimTask_BlendParticle",
             "args": [tag, 0, 12, 12, 0x7C00]}
    seen = [(s["blendCoeff"], s["blendColor"]) for f in BUNDLED.play_timeline(
        [{"op": "loadgfx", "tag": tag}, blend, step, make, step])
        for s in f if s["isMon"] == -1]
    assert seen and set(seen) == {(12, 0x7C00)}


def test_the_tab_loads_sheets_in_script_order():
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    tab._tag_by_value = {10005: "ANIM_TAG_TEST"}
    ops = tab._build_engine_ops([Command("loadspritegfx", ["ANIM_TAG_TEST"]),
                                 Command("unloadspritegfx", ["ANIM_TAG_TEST"])])
    assert ops == [{"op": "loadgfx", "tag": 10005},
                   {"op": "unloadgfx", "tag": 10005}]


def test_a_script_backdrop_follows_layer_three_only():
    """Copying a mon moves layer 1; the backdrop used to slide along with it."""
    tab = BattleAnimTab.__new__(BattleAnimTab)
    tab.__dict__.update(
        _engine_bgscroll=[(0, 0), (200, 90)], _engine_bg2scroll=[(0, 0), (0, 0)],
        _engine_bg3scroll=[(0, 0), (4, 0)], _anim_bg_layer_cache=None,
        _engine_bg_from_task=False)
    assert tab._anim_bg_scroll_layer() == [(0, 0), (4, 0)]
    tab.__dict__["_engine_bg_from_task"] = True       # Surf: the task picks the layer
    assert tab._anim_bg_scroll_layer() == [(0, 0), (200, 90)]


def _spawn(engine):
    return [s for f in engine.play_timeline(
        [{"op": "createsprite", "template": "gFireSpiralInwardSpriteTemplate",
          "battler": 1, "subpriority": 2, "args": [0]}, {"op": "delay", "frames": 3}])
        for s in f if s["isMon"] == -1]


def test_the_engine_names_the_sheet_a_sprite_takes_its_colours_from():
    sprites = _spawn(BUNDLED)
    assert sprites and all(s["paletteTag"] == s["tileTag"] > 0 for s in sprites)


def test_an_engine_built_before_that_field_still_plays(monkeypatch):
    import core.battle_anim_engine as mod
    monkeypatch.setattr(mod, "_SNAP_FIELDS", mod._SNAP_FIELDS + ("newer",))
    sprites = _spawn(AnimEngine())
    assert sprites and all(s["newer"] == -1 for s in sprites)
    assert all(s["paletteTag"] == s["tileTag"] for s in sprites)


def test_a_sheet_is_drawn_in_the_colours_its_template_names(tmp_path):
    from PyQt6.QtGui import QColor, QImage
    from core.battle_anim_data import BattleAnimSprite

    tab = BattleAnimTab(str(tmp_path))
    png = str(tmp_path / "shape.png")
    img = QImage(8, 8, QImage.Format.Format_Indexed8)
    img.setColorTable([QColor(0, 0, 0).rgb(), QColor(255, 0, 0).rgb()])
    img.fill(1)
    assert img.save(png)

    def sheet(tag):
        return BattleAnimSprite(tag=tag, gfx_symbol="", pal_symbol="",
                                vram_size=32, png_path=png, pal_path="")

    tab._sprites = {t: sheet(t) for t in ("SHAPE", "COLOURS")}
    tab._palettes = {"SHAPE": [(0, 0, 0)] + [(255, 0, 0)] * 15,
                     "COLOURS": [(0, 0, 0)] + [(0, 0, 255)] * 15}

    def drawn(colours):
        key = tab._bake_play_frames("SHAPE", colours)
        return tab._play_frame_cache[key][0].toImage().pixelColor(4, 4)

    assert drawn("COLOURS").blue() > 200 and drawn("COLOURS").red() == 0
    assert drawn("SHAPE").red() > 200
    assert drawn("NOT_IN_THIS_PROJECT").red() > 200


def test_a_sheet_kept_in_another_shape_is_laid_out_again(tmp_path):
    """A 16x32 sprite whose picture is stored 32x16: the second half of the
    tiles is the sprite's lower half, not a second frame."""
    from PIL import Image
    from types import SimpleNamespace
    img = Image.new("P", (32, 16), 1)
    img.putpalette([0, 0, 0, 255, 0, 0, 0, 0, 255] + [0] * 39)
    for tile in range(4, 8):                       # tiles 4-7: the lower half
        img.paste(2, (tile % 4 * 8, tile // 4 * 8,
                      tile % 4 * 8 + 8, tile // 4 * 8 + 8))
    path = tmp_path / "ring.png"
    img.save(path)
    tab = BattleAnimTab(os.path.join(_ROOT, "res"))
    sheet = SimpleNamespace(tag="ANIM_TAG_RING", png_exists=True,
                            png_path=str(path))
    pal = [(0, 0, 0), (248, 0, 0), (0, 0, 248)] + [(0, 0, 0)] * 13

    tab._frame_sizes["ANIM_TAG_RING"] = (16, 32)
    frames = tab._slice_frames(sheet, pal)
    assert [(f.width(), f.height()) for f in frames] == [(16, 32)]
    pic = frames[0].toImage()
    assert all(pic.pixelColor(x, y).red() > 200 for x in (0, 15) for y in (0, 15))
    assert all(pic.pixelColor(x, y).blue() > 200 for x in (0, 15) for y in (16, 31))

    tab._frame_sizes["ANIM_TAG_RING"] = (16, 16)   # a sheet that fits is cut as before
    assert [(f.width(), f.height()) for f in tab._slice_frames(sheet, pal)] == [(16, 16)] * 2
