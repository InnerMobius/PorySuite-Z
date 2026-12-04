"""Deleting an overworld sprite must renumber only the sprite ids after it.

`delete_overworld_sprite` used to rewrite EVERY ``#define OBJ_EVENT_GFX_*``
with a value above the deleted one -- including OBJ_EVENT_GFX_VARS, the base
of the variable-graphics ids (240 -> 239, which repoints every VAR_n sprite)
-- and rewrote each such line as ``#define NAME N``, collapsing the column
alignment and dropping anything after the number.

Uses copies of the read-only vanilla reference's headers.
"""
from __future__ import annotations

import os
import shutil

import pytest

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
EO = os.path.join('include', 'constants', 'event_objects.h')
OE = os.path.join('src', 'data', 'object_events')

pytestmark = pytest.mark.skipif(
    not os.path.isfile(os.path.join(REF, EO)),
    reason='needs the read-only vanilla reference')


@pytest.fixture()
def proj(tmp_path):
    os.makedirs(tmp_path / 'include' / 'constants')
    shutil.copy2(os.path.join(REF, EO), tmp_path / EO)
    shutil.copytree(os.path.join(REF, OE), tmp_path / OE)
    return tmp_path


def test_delete_renumbers_only_real_ids_and_keeps_alignment(proj):
    from core.overworld_sprite_creator import delete_overworld_sprite
    path = proj / EO
    # a custom aligned, commented id above the deleted one
    text = path.read_text(encoding='utf-8').replace(
        '#define OBJ_EVENT_GFX_DEOXYS_D 148\n',
        '#define OBJ_EVENT_GFX_DEOXYS_D     148 // custom note\n')
    path.write_text(text, encoding='utf-8', newline='\n')
    before = path.read_text(encoding='utf-8').splitlines(True)

    ok, _applied, errors = delete_overworld_sprite(
        str(proj), 'Kabuto', delete_files=False)
    assert ok, errors
    after = path.read_text(encoding='utf-8')

    assert '#define OBJ_EVENT_GFX_VARS   240\n' in after
    assert '#define OBJ_EVENT_GFX_KABUTO' not in after
    assert '#define OBJ_EVENT_GFX_DEOXYS_D     147 // custom note\n' in after
    assert '#define NUM_OBJ_EVENT_GFX     151\n' in after
    # every other line is byte-identical
    gone = [ln for ln in before if ln.startswith('#define OBJ_EVENT_GFX_KABUTO ')]
    expect = [ln for ln in before if ln not in gone]
    got = after.splitlines(True)
    assert len(got) == len(expect)
    changed = [(a, b) for a, b in zip(expect, got) if a != b]
    assert sorted(a.split()[1] for a, _ in changed) == [
        'NUM_OBJ_EVENT_GFX', 'OBJ_EVENT_GFX_DEOXYS_A', 'OBJ_EVENT_GFX_DEOXYS_D',
        'OBJ_EVENT_GFX_DEOXYS_N', 'OBJ_EVENT_GFX_SS_ANNE']
    for a, b in changed:
        # only the number moved; the prefix up to it is identical
        assert a.split()[1] == b.split()[1]
        assert int(a.split()[2]) - 1 == int(b.split()[2])
