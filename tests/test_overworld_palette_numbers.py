"""A new sprite palette never gets a number something else already uses.

The game draws a sprite with the first palette registered under its number.
Both allocators only saw ``#define OBJ_EVENT_PAL_TAG_X <number>``, so a tag
spelled through another name was invisible and its number was handed out again.
"""
from __future__ import annotations

import os
import re
import shutil

import pytest

from core.overworld_palette_fork import (
    _existing_palette_tags, fork_palette_for_sprite, next_palette_tag_value)

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
EOM = 'src/event_object_movement.c'
COLORS = [(i * 8, i * 8, i * 8) for i in range(16)]

pytestmark = pytest.mark.skipif(
    not os.path.isdir(os.path.join(REF, 'src', 'data', 'object_events')),
    reason='needs the read-only vanilla reference')


@pytest.fixture
def root(tmp_path):
    r = tmp_path / 'game'
    for sub in ('src', 'include', 'graphics/object_events'):
        shutil.copytree(os.path.join(REF, sub), r / sub)
    shutil.copyfile(os.path.join(REF, 'spritesheet_rules.mk'),
                    r / 'spritesheet_rules.mk')
    return r


def _add(root, rel, after, text):
    p = root / rel
    s = p.read_text(encoding='utf-8')
    assert after in s
    p.write_text(s.replace(after, after + text, 1), encoding='utf-8')


NONE = '#define OBJ_EVENT_PAL_TAG_NONE                        0x11FF'


def test_stock_project_stays_clear_of_the_weather_palette(root):
    assert next_palette_tag_value(str(root)) == 0x1400


def test_a_tag_spelled_through_another_name_counts(root):
    (root / 'include' / 'my_scene.h').write_text(
        '#define SCENE_BASE 0x1400\n'
        '#define SCENE_PALETTE (SCENE_BASE + 1)  // two names away\n',
        encoding='utf-8')
    _add(root, EOM, NONE, '\n#define OBJ_EVENT_PAL_TAG_PLAIN 0x1400'
                          '\n#define OBJ_EVENT_PAL_TAG_SCENE SCENE_PALETTE')
    tags = _existing_palette_tags(str(root))
    assert tags['OBJ_EVENT_PAL_TAG_SCENE'] == {0x1401}
    assert next_palette_tag_value(str(root)) == 0x1402


def test_other_users_of_the_number_count(root):
    (root / 'include' / 'other.h').write_text(
        '#define TAG_OTHER_SYSTEM 0x1400\n', encoding='utf-8')
    assert next_palette_tag_value(str(root)) == 0x1401
    # A palette registered under a bare number, with no name at all.
    _add(root, EOM, 'sObjectEventSpritePalettes[] = {',
         '\n    {gObjectEventPal_NpcBlue, 0x1401},')
    assert next_palette_tag_value(str(root)) == 0x1402


def test_fork_and_new_sprite_write_free_numbers(root):
    from core.overworld_sprite_creator import create_overworld_sprite
    (root / 'include' / 'my_scene.h').write_text(
        '#define SCENE_PALETTE 0x1400\n', encoding='utf-8')
    _add(root, EOM, NONE, '\n#define OBJ_EVENT_PAL_TAG_SCENE SCENE_PALETTE')
    before = (root / EOM).read_text(encoding='utf-8').splitlines()

    ok, _a, errors, _t = fork_palette_for_sprite(str(root), 'Boy', COLORS)
    assert ok, errors
    png = str(root / 'graphics/object_events/pics/people/boy.png')
    ok, _a, errors = create_overworld_sprite(
        str(root), png, 'my_npc', 16, 32, 'sAnimTable_Standard', 'people',
        create_new_palette=True, palette_colors=COLORS)
    assert ok, errors

    text = (root / EOM).read_text(encoding='utf-8')
    got = dict(re.findall(r'(OBJ_EVENT_PAL_TAG_(?:BOY|MY_NPC))\s+(0x\w+)', text))
    assert got == {'OBJ_EVENT_PAL_TAG_BOY': '0x1401',
                   'OBJ_EVENT_PAL_TAG_MY_NPC': '0x1402'}
    # Nothing that was already in the file changed or moved.
    rest = iter(text.splitlines())
    assert all(line in rest for line in before)


def test_a_name_already_taken_through_another_name_is_not_reused(root):
    (root / 'include' / 'my_scene.h').write_text(
        '#define SCENE_PALETTE 0x1400\n', encoding='utf-8')
    _add(root, EOM, NONE, '\n#define OBJ_EVENT_PAL_TAG_BOY SCENE_PALETTE')
    ok, _a, errors, tag = fork_palette_for_sprite(str(root), 'Boy', COLORS)
    assert ok and tag == 'OBJ_EVENT_PAL_TAG_BOY_1', errors
