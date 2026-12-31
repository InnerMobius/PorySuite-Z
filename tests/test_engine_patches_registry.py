"""The engine-patch registry behind Tools → Engine Patches.

The window (`ui/dialogs/engine_patches_dialog.py`) renders whatever
`core/engine_patches.py` declares, so these tests pin the registry's
contract: no Qt in the registry, every entry shaped so the window can draw
it, and the two sentinel patchers (Music Override, Sprite Swap) able to
install, detect and cleanly remove themselves — including recognizing a
project whose maintainer made the same engine changes BY HAND, which must
read as installed and must never be touched by remove.

Everything runs on invented project trees in a temp directory — the rules
under test are about reading whatever a project's source says, not about any
particular game.
"""
from __future__ import annotations

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core'), os.path.join(_ROOT, 'ui')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import engine_patches as ep                     # noqa: E402
from core import music_override_patch as mop              # noqa: E402
from core import sprite_swap_patch as ssp                 # noqa: E402


_STOCK_SCRCMD = """\
#include "global.h"

bool8 ScrCmd_playbgm(struct ScriptContext * ctx)
{
    u16 songId = ScriptReadHalfword(ctx);
    bool8 save = ScriptReadByte(ctx);

    if (save == TRUE)
        Overworld_SetSavedMusic(songId);
    PlayNewMapMusic(songId);
    return FALSE;
}

bool8 ScrCmd_savebgm(struct ScriptContext * ctx)
{
    Overworld_SetSavedMusic(ScriptReadHalfword(ctx));
    return FALSE;
}

bool8 ScrCmd_fadedefaultbgm(struct ScriptContext * ctx)
{
    Overworld_ChangeMusicToDefault();
    return FALSE;
}
"""

# The same two behaviors written by a project's own maintainer: no PorySuite
# sentinels, different comments and guard spelling. Must read as installed.
_HAND_PATCHED_SCRCMD = """\
#include "global.h"
#include "constants/songs.h"

// this project: savebgm is a real override, not just a stash.
bool8 ScrCmd_savebgm(struct ScriptContext * ctx)
{
    u16 songId = ScriptReadHalfword(ctx);

    Overworld_SetSavedMusic(songId);
    if (songId != MUS_DUMMY)
        PlayNewMapMusic(songId);
    return FALSE;
}

bool8 ScrCmd_fadedefaultbgm(struct ScriptContext * ctx)
{
    Overworld_ClearSavedMusic();
    Overworld_ChangeMusicToDefault();
    return FALSE;
}
"""


@pytest.fixture
def stock_project(tmp_path):
    root = tmp_path / 'stock'
    (root / 'src').mkdir(parents=True)
    (root / 'src' / 'scrcmd.c').write_text(_STOCK_SCRCMD, newline='\n')
    return str(root)


@pytest.fixture
def hand_patched_project(tmp_path):
    root = tmp_path / 'hand'
    (root / 'src').mkdir(parents=True)
    (root / 'src' / 'scrcmd.c').write_text(
        _HAND_PATCHED_SCRCMD, newline='\n')
    return str(root)


# ── the registry itself ───────────────────────────────────────────────────

def test_registry_imports_no_qt():
    src = open(os.path.join(_ROOT, 'core', 'engine_patches.py'),
               encoding='utf-8').read()
    assert 'PyQt' not in src and 'QtWidgets' not in src


def test_every_spec_is_drawable():
    """The window renders kind, title, explanation and the right buttons."""
    keys = set()
    for spec in ep.available_patches():
        assert spec.key not in keys, f'duplicate key {spec.key}'
        keys.add(spec.key)
        assert spec.kind in (ep.MANUAL, ep.ONE_WAY, ep.AUTO), spec.key
        assert spec.title and spec.explanation, spec.key
        if spec.kind == ep.AUTO:
            # A feature installs it, so the window never offers Install.
            # It may offer Remove (the window shows it once installed).
            assert spec.install is None, spec.key
            assert spec.opens_dialog is None, spec.key
            assert spec.managed_by, spec.key
        else:
            assert spec.install is not None or spec.opens_dialog, spec.key


def test_scan_all_never_raises_on_an_empty_tree(tmp_path):
    """A folder that isn't a game project degrades to statuses, not a crash."""
    statuses = ep.scan_all(str(tmp_path))
    assert set(statuses) == {s.key for s in ep.available_patches()}
    for key, status in statuses.items():
        if status is not None:
            assert status.state in (
                ep.INSTALLED, ep.INSTALLED_BY_HAND, ep.NOT_INSTALLED,
                ep.PARTIAL, ep.NOT_APPLICABLE, ep.UNKNOWN), key


# ── Music Override: install / detect / remove ─────────────────────────────

def test_music_override_stock_reads_not_installed(stock_project):
    assert not mop.is_installed(stock_project)
    assert not mop.installed_by_porysuite(stock_project)


def test_music_override_install_round_trip(stock_project):
    before = open(os.path.join(stock_project, 'src', 'scrcmd.c')).read()
    summary = mop.ensure_music_override_support(stock_project)
    assert 'Installed' in summary
    assert mop.is_installed(stock_project)
    assert mop.installed_by_porysuite(stock_project)
    after = open(os.path.join(stock_project, 'src', 'scrcmd.c')).read()
    # The guard that keeps MUS_DUMMY (0) away from the music player.
    assert 'songId != 0' in after
    # playbgm was not touched.
    assert 'bool8 ScrCmd_playbgm' in after

    # Idempotent.
    assert 'nothing to do' in mop.ensure_music_override_support(stock_project)

    # Remove restores the stock file byte-identically.
    summary = mop.remove_music_override_support(stock_project)
    assert 'Removed' in summary
    restored = open(os.path.join(stock_project, 'src', 'scrcmd.c')).read()
    assert restored == before
    assert not mop.is_installed(stock_project)


def test_music_override_hand_patch_is_recognized_and_protected(
        hand_patched_project):
    assert mop.is_installed(hand_patched_project)
    assert not mop.installed_by_porysuite(hand_patched_project)
    # Install is a no-op...
    assert 'nothing to do' in mop.ensure_music_override_support(
        hand_patched_project)
    # ...and remove refuses to touch the maintainer's own code.
    before = open(os.path.join(hand_patched_project, 'src',
                               'scrcmd.c')).read()
    with pytest.raises(mop.MusicOverridePatchError):
        mop.remove_music_override_support(hand_patched_project)
    after = open(os.path.join(hand_patched_project, 'src', 'scrcmd.c')).read()
    assert after == before


def test_music_override_refuses_an_unrecognized_fork(tmp_path):
    """A rewritten handler that is neither stock nor the patch: hands off."""
    (tmp_path / 'src').mkdir()
    (tmp_path / 'src' / 'scrcmd.c').write_text(_STOCK_SCRCMD.replace(
        'Overworld_SetSavedMusic(ScriptReadHalfword(ctx));',
        'MyCustomMusicRouter(ScriptReadHalfword(ctx));'), newline='\n')
    root = str(tmp_path)
    assert not mop.is_installed(root)
    with pytest.raises(mop.MusicOverridePatchError):
        mop.ensure_music_override_support(root)


def test_registry_music_override_states(stock_project, hand_patched_project):
    spec = {s.key: s for s in ep.available_patches()}['music_override']
    assert spec.status(stock_project).state == ep.NOT_INSTALLED
    assert spec.status(hand_patched_project).state == ep.INSTALLED_BY_HAND
    spec.install(stock_project)
    assert spec.status(stock_project).state == ep.INSTALLED


# ── Sprite Swap: remove support ───────────────────────────────────────────

@pytest.fixture
def swap_project(tmp_path):
    (tmp_path / 'asm' / 'macros').mkdir(parents=True)
    (tmp_path / 'src').mkdir()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro lock\n\t.byte 0x69\n\t.endm\n", newline='\n')
    (tmp_path / 'src' / 'scrcmd.c').write_text(_STOCK_SCRCMD, newline='\n')
    (tmp_path / 'data' / 'script_cmd_table.inc').write_text(
        "gScriptCmdTable::\n"
        "\t.4byte ScrCmd_nop                            @ 0x00\n"
        "\t.4byte ScrCmd_nop1                           @ 0x01\n"
        "\ngScriptCmdTableEnd::\n\t.4byte ScrCmd_nop\n", newline='\n')
    return str(tmp_path)


def test_sprite_swap_remove_round_trip(swap_project):
    originals = {}
    for rel in (('asm', 'macros', 'event.inc'), ('src', 'scrcmd.c'),
                ('data', 'script_cmd_table.inc')):
        path = os.path.join(swap_project, *rel)
        originals[path] = open(path).read()

    ssp.ensure_sprite_swap_support(swap_project)
    assert ssp.is_installed(swap_project)
    summary = ssp.remove_sprite_swap_support(swap_project)
    assert 'Removed' in summary
    assert not ssp.is_installed(swap_project)
    # Each file is back to its meaning (allow trailing-newline drift only).
    for path, before in originals.items():
        assert open(path).read().rstrip('\n') == before.rstrip('\n'), path


def test_sprite_swap_remove_refuses_while_scripts_use_it(swap_project):
    ssp.ensure_sprite_swap_support(swap_project)
    maps = os.path.join(swap_project, 'data', 'maps', 'Town')
    os.makedirs(maps)
    with open(os.path.join(maps, 'scripts.inc'), 'w') as fh:
        fh.write("\tsetobjectgraphics 1, OBJ_EVENT_GFX_ITEM_BALL\n")
    with pytest.raises(ssp.SpriteSwapPatchError):
        ssp.remove_sprite_swap_support(swap_project)
    assert ssp.is_installed(swap_project)   # untouched


def test_sprite_swap_remove_when_not_installed_is_a_noop(swap_project):
    assert 'nothing to do' in ssp.remove_sprite_swap_support(swap_project)
