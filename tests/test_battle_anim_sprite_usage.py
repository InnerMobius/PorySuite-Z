"""Battle Animations → Sprites: the "Used by" list of animations per sprite.

The list is worked out from the open project's own animation scripts (and the
C animation code their visual tasks and templates name), never hardcoded.
Everything here runs on a COPY of the read-only vanilla reference, or on
small made-up sources.  Showing the list must never write or dirty anything.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.battle_anim_script import parse_scripts_text  # noqa: E402
from core.battle_anim_usage import (  # noqa: E402
    AnimUse, CAT_GENERAL, CAT_MOVE, CAT_STATUS, UnusedExplainer, anim_roots,
    build_sprite_usage, c_sprite_graph, included_script_texts,
    project_sprite_usage, project_unused_explainer, usage_summary)

VANILLA = r"C:\GBA\READONLYREFERENCE\pokefirered"
_APP = None   # the Qt application, once a test needs one
needs_vanilla = pytest.mark.skipif(not os.path.isdir(VANILLA),
                                   reason="vanilla reference not present")


# ── made-up sources: every way a script can reach a sprite ──────────────

SCRIPTS = """
Move_ALPHA:
	loadspritegfx ANIM_TAG_A
	call SharedSub
	end
SharedSub:
	createsprite gTplB, ANIM_TARGET, 2, 0, 0
	return
Move_BETA:
	choosetwoturnanim BetaOne, BetaTwo
BetaOne:
	end
BetaTwo:
	loadspritegfx ANIM_TAG_C
	end
Move_GAMMA:
	jumpargeq 0, 1, GammaVariant
	goto GammaMain
GammaVariant:
	loadspritegfx ANIM_TAG_D
	end
GammaMain:
	createvisualtask AnimTask_MakesE, 2
	end
Move_DELTA:
	delay 1
DeltaFallsInto:
	createsprite gTplPalOfF, ANIM_TARGET, 2
	end
Move_EPSILON:
	createvisualtask AnimTask_ScratchPalette, 2
	end
Status_Thing:
	call SharedSub
	end
"""

C_SOURCE = """
const struct SpriteTemplate gTplB =
{
    .tileTag = ANIM_TAG_B,
    .paletteTag = ANIM_TAG_B,
    .callback = AnimB,
};

const struct SpriteTemplate gTplPalOfF =
{
    .tileTag = ANIM_TAG_A,
    .paletteTag = ANIM_TAG_F,
    .callback = AnimB,
};

static const struct SpriteTemplate sTplE =
{
    .tileTag = ANIM_TAG_E,
    .paletteTag = ANIM_TAG_E,
};

void AnimTask_MakesE(u8 taskId)
{
    LoadCompressedSpriteSheetUsingHeap(&gBattleAnimPicTable[ANIM_TAG_G - ANIM_SPRITES_START]);
    gTasks[taskId].func = MakesE_Step;
}

static void MakesE_Step(u8 taskId)
{
    CreateSprite(&sTplE, 0, 0, 2);
}

void AnimTask_ScratchPalette(u8 taskId)
{
    // borrows a tag as a scratch palette slot: draws nothing of it
    gTasks[taskId].data[1] = AllocSpritePalette(ANIM_TAG_SCRATCH);
}
"""


def _made_up_usage():
    scripts = parse_scripts_text(SCRIPTS)
    roots = anim_roots(
        ["Move_ALPHA", "Move_BETA", "Move_GAMMA", "Move_DELTA", "Move_EPSILON"],
        {"MOVE_ALPHA": "ALPHA STRIKE", "MOVE_BETA": "Beta beam"},
        {"Status Conditions": [("Thing", "Status_Thing")]})
    return build_sprite_usage(
        [scripts], {"gTplB": "ANIM_TAG_B", "gTplPalOfF": "ANIM_TAG_A"},
        {"gTplB": "ANIM_TAG_B", "gTplPalOfF": "ANIM_TAG_F"}, roots,
        c_sprite_graph([C_SOURCE]))


def _labels(usage, tag):
    return [u.label for u in usage.get(tag, [])]


def test_direct_load_and_a_called_subroutine():
    usage = _made_up_usage()
    assert _labels(usage, "ANIM_TAG_A") == ["Move_ALPHA", "Move_DELTA"]
    # gTplB reached through `call` — by the move and by the status animation
    assert _labels(usage, "ANIM_TAG_B") == ["Move_ALPHA", "Status_Thing"]


def test_every_branch_and_jump_target_counts():
    usage = _made_up_usage()
    assert _labels(usage, "ANIM_TAG_C") == ["Move_BETA"]      # 2nd branch only
    assert _labels(usage, "ANIM_TAG_D") == ["Move_GAMMA"]     # jump target


def test_fall_through_and_a_template_drawn_in_another_sprites_colours():
    usage = _made_up_usage()
    assert _labels(usage, "ANIM_TAG_F") == ["Move_DELTA"]


def test_visual_task_creating_and_loading_sprites_in_c():
    usage = _made_up_usage()
    assert _labels(usage, "ANIM_TAG_E") == ["Move_GAMMA"]     # task → step → template
    assert _labels(usage, "ANIM_TAG_G") == ["Move_GAMMA"]     # sheet loaded by the task


def test_a_borrowed_scratch_palette_is_not_a_use():
    assert "ANIM_TAG_SCRATCH" not in _made_up_usage()


def test_names_and_labels_and_order():
    usage = _made_up_usage()
    b = usage["ANIM_TAG_B"]
    # project's own name (all-caps prettified), moves before other animations
    assert [u.text for u in b] == ["Alpha Strike", "Thing  (Status condition)"]
    assert b[1].category == CAT_STATUS
    assert usage["ANIM_TAG_C"][0].text == "Beta beam"     # mixed case kept as-is
    assert usage_summary(b).startswith("Used by 1 move and 1 other animation")
    assert usage_summary([]) == "No move or other battle animation uses this sprite."


def test_includes_are_followed_only_inside_data(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "more.s").write_text("Sub_X:\n\tloadspritegfx ANIM_TAG_X\n\treturn\n")
    (tmp_path / "data" / "more2.s").write_text('\t.include "data/more.s"\n')
    main = ('\t.include "asm/macros.inc"\n\t.include "data/more2.s"\n'
            '\t.include "data/missing.s"\n')
    got = included_script_texts(str(tmp_path), main)
    assert [rel for rel, _ in got] == ["data/more2.s", "data/more.s"]


# ── why a sprite has no uses ─────────────────────────────────────────────

REGISTRY = """
const struct CompressedSpriteSheet gBattleAnimPicTable[] =
{
""" + "".join(f"    {{gGfx{i}, 0x200, ANIM_TAG_R{i}}},\n" for i in range(30)) + """    {gGfxLone, 0x200, ANIM_TAG_LONE},
};
"""

ORPHAN = SCRIPTS + """
UnusedLeftover:
	loadspritegfx ANIM_TAG_ORPHAN
	end
"""

EXTRA_C = """
static const struct SpriteTemplate sUnusedThing =
{
    .tileTag = ANIM_TAG_UNUSED_TPL,
    .paletteTag = ANIM_TAG_UNUSED_TPL,
};
"""


def _explainer(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "field_thing.c").write_text(
        "void ShowIt(void) { LoadSheet(ANIM_TAG_ELSEWHERE); } // ANIM_TAG_LONE\n")
    return UnusedExplainer(
        str(tmp_path), [parse_scripts_text(ORPHAN)], {}, {},
        [C_SOURCE, REGISTRY, EXTRA_C])


def test_only_registered(tmp_path):
    reasons = _explainer(tmp_path).reasons("ANIM_TAG_LONE")
    # the registry and a comment in other code are not uses
    assert reasons == ["Nothing in the animation scripts or the game's code uses "
                       "it. It is only registered: a picture no animation loads."]


def test_each_kind_of_leftover_is_named(tmp_path):
    ex = _explainer(tmp_path)
    assert ex.reasons("ANIM_TAG_UNUSED_TPL") == [
        "It is the picture or colours of sprite templates that no animation "
        "creates: sUnusedThing."]
    (scratch,) = ex.reasons("ANIM_TAG_SCRATCH")
    assert "no animation reaches: AnimTask_ScratchPalette." in scratch
    assert ex.reasons("ANIM_TAG_ORPHAN") == [
        "It appears only in animation scripts that nothing plays: UnusedLeftover."]
    (other,) = ex.reasons("ANIM_TAG_ELSEWHERE")
    assert other.endswith("outside animations: src/field_thing.c.")


# ── a copy of vanilla FireRed ────────────────────────────────────────────

def _copy_project(dst):
    os.makedirs(dst / "src" / "data" / "text")
    for n in os.listdir(os.path.join(VANILLA, "src")):
        if n.startswith("battle_anim") or n == "graphics.c":
            shutil.copy(os.path.join(VANILLA, "src", n), dst / "src" / n)
    shutil.copy(os.path.join(VANILLA, "src", "data", "battle_anim.h"),
                dst / "src" / "data")
    for rel in (("src", "data", "text", "move_names.h"),
                ("src", "data", "battle_moves.h")):
        if os.path.isfile(os.path.join(VANILLA, *rel)):
            shutil.copy(os.path.join(VANILLA, *rel), dst.joinpath(*rel))
    shutil.copytree(os.path.join(VANILLA, "include"), dst / "include")
    shutil.copytree(os.path.join(VANILLA, "graphics", "battle_anims", "sprites"),
                    dst / "graphics" / "battle_anims" / "sprites",
                    ignore=shutil.ignore_patterns("*.lz", "*.4bpp", "*.gbapal"))
    os.makedirs(dst / "data")
    shutil.copy(os.path.join(VANILLA, "data", "battle_anim_scripts.s"),
                dst / "data")
    return str(dst)


@pytest.fixture()
def project(tmp_path):
    return _copy_project(tmp_path / "game")


def _tree(root):
    out = {}
    for d, _subs, files in os.walk(root):
        for n in files:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


def _vanilla_usage(root):
    from core.battle_anim_data import parse_template_palette_tags, parse_template_tags
    from core.battle_anim_script import (
        parse_anim_scripts, parse_move_anim_table, parse_move_names,
        parse_named_anim_table, scripts_path)
    with open(scripts_path(root), encoding="utf-8") as f:
        text = f.read()
    tables = {k: parse_named_anim_table(root, t) for k, t in (
        ("Status Conditions", "gBattleAnims_StatusConditions"),
        ("General", "gBattleAnims_General"),
        ("Special", "gBattleAnims_Special"))}
    return project_sprite_usage(
        root, parse_anim_scripts(root), text, parse_move_anim_table(root),
        parse_move_names(root), tables, parse_template_tags(root),
        parse_template_palette_tags(root))


@needs_vanilla
def test_vanilla_known_uses(project):
    usage = _vanilla_usage(project)
    names = lambda tag: [u.text for u in usage.get(tag, [])]  # noqa: E731
    assert "Pound" in names("ANIM_TAG_IMPACT")
    # Curse's Ghost-type branch, and the Cursed status animation
    assert names("ANIM_TAG_GHOSTLY_SPIRIT") == ["Curse", "Cursed  (Status condition)"]
    assert "Sheer Cold" in names("ANIM_TAG_ICE_CUBE")
    assert any(u.category == CAT_STATUS for u in usage["ANIM_TAG_ICE_CUBE"])
    assert [u.category for u in usage["ANIM_TAG_SAFARI_BAIT"]] == [CAT_GENERAL]
    assert names("ANIM_TAG_HAIL")[:2] == ["Hail", "Weather Ball"]
    # Double Team / Sing only borrow Bent Spoon's palette slot
    assert "Double Team" not in names("ANIM_TAG_BENT_SPOON")
    assert "Sing" not in names("ANIM_TAG_BENT_SPOON")
    # a sprite no script loads (vanilla leaves many unused)
    assert "ANIM_TAG_CIRCLE_IMPACT" not in usage


@needs_vanilla
def test_vanilla_why_unused(project):
    from core.battle_anim_data import parse_template_palette_tags, parse_template_tags
    from core.battle_anim_script import parse_anim_scripts, scripts_path
    with open(scripts_path(project), encoding="utf-8") as f:
        text = f.read()
    ex = project_unused_explainer(project, parse_anim_scripts(project), text,
                                  parse_template_tags(project),
                                  parse_template_palette_tags(project))
    assert ex.reasons("ANIM_TAG_PINK_ORB")[0].startswith("Nothing in the animation")
    assert ex.reasons("ANIM_TAG_HUMANOID_FOOT") == [
        "It is the picture or colours of sprite templates that no animation "
        "creates: sUnusedHumanoidFootSpriteTemplate."]
    circle = ex.reasons("ANIM_TAG_CIRCLE_IMPACT")
    assert "sFlashingCircleImpactSpriteTemplate" in circle[0]
    assert "Task_FlashingCircleImpacts" in circle[1]


@needs_vanilla
def test_vanilla_every_direct_load_is_listed(project):
    """Cross-check against a plain reading of each move's own block: every
    sprite a move's script loads itself must list that move."""
    from core.battle_anim_script import parse_anim_scripts, parse_move_anim_table
    usage = _vanilla_usage(project)
    scripts = parse_anim_scripts(project)
    checked = 0
    for label in set(parse_move_anim_table(project)):
        for cmd in scripts.get(label, []):
            if cmd.name == "loadspritegfx" and re.match(r"ANIM_TAG_\w+$", cmd.args[0]):
                assert label in _labels(usage, cmd.args[0]), (label, cmd.args[0])
                checked += 1
    assert checked > 300


@needs_vanilla
def test_project_names_and_included_files_are_read(project):
    p = os.path.join(project, "src", "data", "text", "move_names.h")
    with open(p, encoding="utf-8") as f:
        text = f.read()
    with open(p, "w", encoding="utf-8") as f:
        f.write(re.sub(r'(\[MOVE_POUND\]\s*=\s*_\(")POUND"', r'\1Tap Strike"', text))
    s = os.path.join(project, "data", "battle_anim_scripts.s")
    with open(s, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("Move_POUND:\n", "Move_POUND:\n\tcall ExtraPoundBits\n", 1)
    text = text.replace('\t.include "constants/constants.inc"\n',
                        '\t.include "constants/constants.inc"\n'
                        '\t.include "data/extra_anims.s"\n', 1)
    with open(s, "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(project, "data", "extra_anims.s"), "w") as f:
        f.write("ExtraPoundBits:\n\tloadspritegfx ANIM_TAG_CIRCLE_IMPACT\n\treturn\n")
    usage = _vanilla_usage(project)
    assert [u.text for u in usage["ANIM_TAG_CIRCLE_IMPACT"]] == ["Tap Strike"]
    assert "Tap Strike" in [u.text for u in usage["ANIM_TAG_IMPACT"]]


# ── the tab ──────────────────────────────────────────────────────────────

@needs_vanilla
def test_tab_list_updates_never_dirties_and_writes_nothing(project):
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    global _APP
    _APP = QApplication.instance() or QApplication([])   # kept alive
    import ui.battle_anim_tab as T

    before = _tree(project)
    tab = T.BattleAnimTab(project)
    fired = []
    tab.modified.connect(lambda: fired.append(1))
    tab.load(project)
    rows = lambda: [tab._used_list.item(i).text()  # noqa: E731
                    for i in range(tab._used_list.count())]
    assert rows() == [] and "Select a sprite" in tab._used_lbl.text()

    tab._on_card_clicked("ANIM_TAG_GHOSTLY_SPIRIT")
    assert rows() == ["Curse", "Cursed  (Status condition)"]
    assert tab._used_lbl.text().startswith("Used by 1 move and 1 other animation")

    tab._on_card_clicked("ANIM_TAG_CIRCLE_IMPACT")            # selection change
    assert rows() == []
    assert tab._used_lbl.text().startswith(
        "No move or other battle animation uses this sprite.\n\n")
    assert "sFlashingCircleImpactSpriteTemplate" in tab._used_lbl.text()
    tab._on_card_clicked("ANIM_TAG_PINK_ORB")
    assert "It is only registered" in tab._used_lbl.text()

    tab._select_sprite_by_tag("ANIM_TAG_IMPACT")
    assert "Pound" in rows()

    # "Hide unused" drops sprites with an empty list from the grid only
    total = len(tab._cards)
    tab._hide_unused_cb.setChecked(True)
    usage = tab._usage_index()
    assert set(tab._cards) == {t for t in tab._order if usage.get(t)}
    assert "ANIM_TAG_PINK_ORB" not in tab._cards and "ANIM_TAG_IMPACT" in tab._cards
    assert f"({total - len(tab._cards)} unused hidden)" in tab._count_lbl.text()
    tab._select_sprite_by_tag("ANIM_TAG_PINK_ORB")      # jumping to one shows it
    assert not tab._hide_unused_cb.isChecked() and "ANIM_TAG_PINK_ORB" in tab._cards
    assert len(tab._cards) == total
    tab._select_sprite_by_tag("ANIM_TAG_IMPACT")

    # double-click opens the animation in Move Animations
    tab._select_sprite_by_tag("ANIM_TAG_GHOSTLY_SPIRIT")
    tab._open_used_anim(tab._used_list.item(1))
    assert tab._subtabs.currentIndex() == 1
    assert tab._anim_cat_combo.currentText() == "Status Conditions"
    assert tab._move_current == tab._used_list.item(1).data(
        T.Qt.ItemDataRole.UserRole)[1]
    tab._subtabs.setCurrentIndex(0)
    tab._open_used_anim(tab._used_list.item(0))
    assert tab._anim_cat_combo.currentText() == "Moves"
    assert tab._move_current == "Move_CURSE"
    tab._stop_play_move()

    # viewing dirtied nothing and wrote nothing
    assert not fired
    assert not tab._palette_dirty and not tab._scripts_dirty and not tab._dirty_moves
    assert _tree(project) == before

    # F5: list resets, then reflects the scripts as they now are on disk
    s = os.path.join(project, "data", "battle_anim_scripts.s")
    with open(s, encoding="utf-8") as f:
        text = f.read()
    with open(s, "w", encoding="utf-8") as f:
        f.write(text.replace("Move_POUND:\n",
                             "Move_POUND:\n\tloadspritegfx ANIM_TAG_CIRCLE_IMPACT\n", 1))
    tab._subtabs.setCurrentIndex(0)
    tab.load(project)
    assert rows() == [] and "Select a sprite" in tab._used_lbl.text()
    tab._on_card_clicked("ANIM_TAG_CIRCLE_IMPACT")
    assert rows() == ["Pound"]
    assert not fired
