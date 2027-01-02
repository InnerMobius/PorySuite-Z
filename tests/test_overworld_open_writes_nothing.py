"""Opening the Overworld tab writes nothing; using a preset table installs it.

Opening used to add 963 lines of preset animation tables to
``object_event_anims.h``. They are offered without being in the file now, and
go in when a sprite is given one, so the game still builds.
"""
import hashlib
import os
import re
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt6.QtGui import QImage  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import _project_mirror as pm  # noqa: E402
from core import anim_table_upgrade as atu  # noqa: E402
from core.overworld_sprite_creator import create_overworld_sprite  # noqa: E402

pytestmark = pytest.mark.skipif(not pm.has_vanilla(),
                                reason="vanilla reference not available")
BRUNO = "OBJ_EVENT_GFX_BRUNO"
LOOP = atu.generic_loop_table_symbol(4, False)
FACING = atu.directional_table_symbol("Face4")


@pytest.fixture
def root(tmp_path):
    ref = str(pm.VANILLA)
    out = tmp_path / "game"
    for sub in ("src", "include", "data", "graphics/object_events"):
        shutil.copytree(os.path.join(ref, sub), out / sub)
    for f in ("Makefile", "spritesheet_rules.mk"):
        shutil.copyfile(os.path.join(ref, f), out / f)
    return str(out)


def _hashes(root):
    out = {}
    for folder, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(folder, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(
                    fh.read()).hexdigest()
    return out


def _text(root, name):
    with open(os.path.join(root, "src", "data", "object_events", name),
              encoding="utf-8") as fh:
        return fh.read()


def _defined(root, symbol):
    return len(re.findall(rf"\b{symbol}\[\]\s*=",
                          _text(root, "object_event_anims.h")))


def _open(root):
    from core.sprite_palette_bus import get_bus
    from ui.overworld_graphics_tab import OverworldGraphicsTab
    get_bus().clear()
    t = OverworldGraphicsTab()
    t.load(root)
    return t


def test_opening_and_looking_writes_nothing(root):
    before = _hashes(root)
    tab = _open(root)
    for gfx in list(tab._all_sprites)[:12]:
        tab._on_sprite_clicked(tab._all_sprites[gfx])
    tab.load(root)                                                   # F5
    assert _hashes(root) == before
    offered = [tab._detail_anim_combo.itemData(i)
               for i in range(tab._detail_anim_combo.count())]
    assert LOOP in offered and FACING in offered
    assert len(offered) == len(set(offered))


@pytest.mark.parametrize("symbol", [LOOP, FACING])
def test_choosing_a_preset_installs_it_with_the_save(root, symbol):
    before = _hashes(root)
    vanilla = _text(root, "object_event_anims.h")
    tab = _open(root)
    tab._on_sprite_clicked(tab._all_sprites[BRUNO])
    combo = tab._detail_anim_combo
    combo.setCurrentIndex(combo.findData(symbol))
    assert _hashes(root) == before, "written before Save"
    ok, errors = tab.flush_to_disk()
    assert ok and not errors
    assert re.search(rf"gObjectEventGraphicsInfo_Bruno = \{{[^;]*\.anims = "
                     rf"{symbol},", _text(root, "object_event_graphics_info.h"))
    assert _defined(root, symbol) == 1
    after = _text(root, "object_event_anims.h")
    assert after.startswith(vanilla.rstrip())
    atu._rewrite_sprite_anims(root, "Brock", symbol)
    assert _text(root, "object_event_anims.h") == after, "installed twice"


def test_an_ordinary_table_installs_nothing(root):
    before = _text(root, "object_event_anims.h")
    assert atu._rewrite_sprite_anims(root, "Bruno", "sAnimTable_Inanimate")[0]
    assert _text(root, "object_event_anims.h") == before


def test_a_new_sprite_brings_the_preset_it_uses(root, tmp_path):
    png = str(tmp_path / "s.png")
    img = QImage(64, 32, QImage.Format.Format_Indexed8)
    img.setColorTable([0xFF000000 | i * 0x101010 for i in range(16)])
    img.fill(1)
    assert img.save(png)
    ok, _applied, errors = create_overworld_sprite(
        root, png, "spinner", 16, 32, LOOP, "people",
        palette_tag="OBJ_EVENT_PAL_TAG_NPC_BLUE", palette_slot="PALSLOT_NPC_1")
    assert ok, errors
    assert _defined(root, LOOP) == 1


def test_nothing_points_at_a_table_that_could_not_be_installed(root):
    os.remove(os.path.join(root, "src", "data", "object_events",
                           "object_event_anims.h"))
    before = _hashes(root)
    assert not atu._rewrite_sprite_anims(root, "Bruno", LOOP)[0]
    assert _hashes(root) == before
