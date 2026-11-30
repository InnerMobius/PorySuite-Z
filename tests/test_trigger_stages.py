"""Unit tests for eventide.backend.trigger_stages (Phase 2 grouping rules).

The grouping is deliberately conservative: only the exact vanilla stack
shape (same tile, same variable, distinct numeric values) groups. The
fixtures below mirror real vanilla data read during the research — Oak's
Lab exit row (values 2 and 3 stacked per tile), Route 22 (values 1 and 3),
boulder pads (value 99), temp-var always-run triggers.
"""
from __future__ import annotations

from eventide.backend.trigger_stages import (
    AFTER_ADVANCE, AFTER_CUSTOM, AFTER_NEVER, AFTER_NONE,
    classify_progression, find_progression_setvars, group_stage_rows,
    is_boulder_pad, next_free_stage_value,
)


def _row(x, y, var, value, script, elevation=3):
    return {'type': 'trigger', 'x': x, 'y': y, 'elevation': elevation,
            'var': var, 'var_value': str(value), 'script': script}


def test_vanilla_stack_groups_sorted_by_value():
    rows = [
        _row(5, 8, 'VAR_SCENE_A', 3, 'Map_RivalBattle'),
        _row(5, 8, 'VAR_SCENE_A', 2, 'Map_DontLeave'),
    ]
    groups, singles = group_stage_rows(rows)
    assert singles == []
    assert len(groups) == 1
    assert [r['var_value'] for r in groups[0]] == ['2', '3']
    assert groups[0][0] is rows[1], 'the ORIGINAL dicts, not copies'


def test_different_variables_on_one_tile_never_group():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 0, 'Map_A'),
        _row(3, 3, 'VAR_SCENE_B', 0, 'Map_B'),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


def test_adjacent_tiles_never_group():
    # The common vanilla idiom: one scene spanning a row of tiles.
    rows = [
        _row(33, 4, 'VAR_SCENE_A', 1, 'Map_Top'),
        _row(33, 5, 'VAR_SCENE_A', 1, 'Map_Mid'),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


def test_interleaved_stacks_group_per_tile():
    # Route 22's real layout: rows of value 1, then rows of value 3,
    # stacking per tile across the two runs.
    rows = [
        _row(33, 4, 'VAR_SCENE_A', 1, 'Map_EarlyTop'),
        _row(33, 5, 'VAR_SCENE_A', 1, 'Map_EarlyMid'),
        _row(33, 4, 'VAR_SCENE_A', 3, 'Map_LateTop'),
        _row(33, 5, 'VAR_SCENE_A', 3, 'Map_LateMid'),
    ]
    groups, singles = group_stage_rows(rows)
    assert singles == []
    assert len(groups) == 2
    assert {(g[0]['x'], g[0]['y']) for g in groups} == {(33, 4), (33, 5)}


def test_duplicate_values_do_not_group():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 1, 'Map_A'),
        _row(3, 3, 'VAR_SCENE_A', 1, 'Map_B'),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


def test_boulder_pads_never_group():
    rows = [
        _row(3, 3, 'VAR_TEMP_3', 0, 'Map_A'),
        _row(3, 3, 'VAR_TEMP_3', 99, 'Map_Boulder'),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2
    assert is_boulder_pad(rows[1]) and not is_boulder_pad(rows[0])


def test_non_numeric_values_do_not_group():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 0, 'Map_A'),
        {'type': 'trigger', 'x': 3, 'y': 3, 'elevation': 3,
         'var': 'VAR_SCENE_A', 'var_value': 'SOME_CONSTANT',
         'script': 'Map_B'},
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


def test_scriptless_rows_do_not_group():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 0, 'Map_A'),
        _row(3, 3, 'VAR_SCENE_A', 1, 'NULL'),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


def test_elevation_zero_is_a_wildcard():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 1, 'Map_A', elevation=3),
        _row(3, 3, 'VAR_SCENE_A', 2, 'Map_B', elevation=0),
    ]
    groups, _ = group_stage_rows(rows)
    assert len(groups) == 1


def test_mismatched_elevations_do_not_group():
    rows = [
        _row(3, 3, 'VAR_SCENE_A', 1, 'Map_A', elevation=3),
        _row(3, 3, 'VAR_SCENE_A', 2, 'Map_B', elevation=4),
    ]
    groups, singles = group_stage_rows(rows)
    assert groups == [] and len(singles) == 2


# ── progression classification ───────────────────────────────────────────

def test_advance_to_a_sibling_value():
    cmds = [('lock',), ('msgbox', 'T'), ('setvar', 'VAR_A, 1'),
            ('release',), ('end',)]
    kind, value = classify_progression(cmds, 'VAR_A', {0, 1})
    assert (kind, value) == (AFTER_ADVANCE, 1)


def test_retire_to_an_unused_value():
    # Route 22's early rival really does this: sets the counter to 2
    # while the stacked pages use 1 and 3.
    cmds = [('setvar', 'VAR_A, 2'), ('releaseall',), ('end',)]
    kind, value = classify_progression(cmds, 'VAR_A', {1, 3})
    assert (kind, value) == (AFTER_NEVER, 2)


def test_no_write_means_armed_elsewhere_or_repeat():
    cmds = [('msgbox', 'T'), ('release',), ('end',)]
    assert classify_progression(cmds, 'VAR_A', {0, 1}) == (AFTER_NONE, None)


def test_two_writes_are_custom():
    cmds = [('setvar', 'VAR_A, 1'), ('goto_if_set', 'FLAG_1', 'X'),
            ('setvar', 'VAR_A, 2'), ('end',)]
    kind, _ = classify_progression(cmds, 'VAR_A', {0, 1, 2})
    assert kind == AFTER_CUSTOM


def test_split_tuple_shape_is_found():
    cmds = [('setvar', 'VAR_A', '1'), ('end',)]
    assert find_progression_setvars(cmds, 'VAR_A') == [0]
    kind, value = classify_progression(cmds, 'VAR_A', {1})
    assert (kind, value) == (AFTER_ADVANCE, 1)


def test_other_variables_writes_are_ignored():
    cmds = [('setvar', 'VAR_TEMP_1, 2'), ('setvar', 'VAR_B, 1'), ('end',)]
    assert find_progression_setvars(cmds, 'VAR_A') == []


# ── relationship classification (Phase 4) ────────────────────────────────

def test_same_script_relation():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(3, 3, 'VAR_A', 1, 'Map_S')]
    b = [_row(4, 3, 'VAR_A', 1, 'Map_S')]
    assert relate_triggers(a, {'Map_S'}, b, {'Map_S'}) == 'same_script'


def test_shared_scene_relation_via_label_overlap():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(3, 3, 'VAR_TEMP_0', 0, 'Map_WrapA')]
    b = [_row(4, 3, 'VAR_TEMP_0', 0, 'Map_WrapB')]
    assert relate_triggers(a, {'Map_WrapA', 'Map_Body'},
                           b, {'Map_WrapB', 'Map_Body'}) == 'shared_scene'


def test_temp_gate_alone_never_relates():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(1, 9, 'VAR_TEMP_1', 0, 'Map_SpaA')]
    b = [_row(2, 9, 'VAR_TEMP_1', 0, 'Map_SpaB')]
    assert relate_triggers(a, {'Map_SpaA'}, b, {'Map_SpaB'}) is None


def test_lasting_gate_alone_is_only_possible():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(1, 9, 'VAR_SCENE', 2, 'Map_A')]
    b = [_row(9, 1, 'VAR_SCENE', 2, 'Map_B')]
    assert relate_triggers(a, {'Map_A'}, b, {'Map_B'}) == 'same_condition'


def test_different_gates_never_relate_even_with_same_script():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(1, 9, 'VAR_SCENE', 1, 'Map_S')]
    b = [_row(2, 9, 'VAR_SCENE', 2, 'Map_S')]
    assert relate_triggers(a, {'Map_S'}, b, {'Map_S'}) is None, (
        'different values fire at different story moments — the shared '
        'script alone is the shared-script banner\'s business, not a '
        'same-scene claim')


def test_boulder_pads_never_relate():
    from eventide.backend.trigger_stages import relate_triggers
    a = [_row(1, 9, 'VAR_TEMP_3', 99, 'Map_PadA')]
    b = [_row(2, 9, 'VAR_TEMP_3', 99, 'Map_PadB')]
    assert relate_triggers(a, {'Map_PadA'}, b, {'Map_PadB'}) is None


def test_next_free_stage_value_skips_used_and_boulder():
    assert next_free_stage_value({0}) == 1
    assert next_free_stage_value({0, 1, 2}) == 3
    assert next_free_stage_value(set()) == 1
    assert next_free_stage_value({97, 98}) == 100, 'never the boulder value'
