"""Stage grouping for walking triggers (Phase 2 of the pages redesign).

The engine's native "pages" mechanism: when the player steps on a tile it
walks EVERY coord event there and runs the first whose variable equals its
value (src/field_control_avatar.c). Vanilla stacks triggers this way —
Oak's Lab exit row holds value 2 ("don't leave yet") and value 3 (rival
battle) on the same tiles; Route 22 stacks values 1 and 3.

This module decides, from map.json data alone, which coord events belong
together as stages of one event. It is deliberately conservative: a wrong
"these are separate" costs a little convenience; a wrong "these are one
event" misrepresents working data and invites edits that break it.

Grouping is a VIEW, never a migration: nothing here writes anything, and a
grouped save emits exactly the ordinary coord event rows Porymap expects.
"""
from __future__ import annotations

# The engine runs a value-99 trigger only from the boulder-landing path
# (never by walking), ignoring the variable entirely — it is not a stage.
BOULDER_PAD_VALUE = 99


def _parse_stage_value(raw) -> int | None:
    """A stage value must be a plain number to order stages and pick the
    next one. Anything else (a constant name, an expression) is legal
    FireRed but not safely orderable — those rows never group."""
    s = str(raw).strip()
    try:
        return int(s, 0)
    except (TypeError, ValueError):
        return None


def _elevations_compatible(rows) -> bool:
    """Same height layer, or 0 (the engine's wildcard) mixed in."""
    elevs = {int(r.get('elevation', 0) or 0) for r in rows}
    elevs.discard(0)
    return len(elevs) <= 1


def is_boulder_pad(row: dict) -> bool:
    """value 99: runs when a boulder lands on the tile, never by walking."""
    return _parse_stage_value(row.get('var_value')) == BOULDER_PAD_VALUE


def is_temp_var(name) -> bool:
    return str(name or '').startswith('VAR_TEMP')


def group_stage_rows(coord_events):
    """Partition coord event dicts into stage groups and singles.

    Returns ``(groups, singles)`` where ``groups`` is a list of lists —
    each the ORIGINAL dicts of one tile's stack, sorted by numeric
    var_value — and ``singles`` is every other dict, in input order.

    Rows group ONLY when all of these hold (the exact vanilla stack shape):
    - same tile (x, y) and the same non-empty variable;
    - every var_value parses as a plain number, all values distinct
      (a duplicated value means the later row can never run — that is a
      problem to show, not a stage to merge);
    - no row is a boulder pad (value 99);
    - every row has a script of its own;
    - elevations are the same height layer (0 wildcard allowed).

    Two triggers sharing a tile under DIFFERENT variables are unrelated
    events and never group. Adjacent-tile rows (same var+value, different
    tiles — the common vanilla idiom) never group either: merging them
    would mean choosing between shared scripts and per-tile wrappers, and
    a wrong choice rewrites working events.
    """
    buckets: dict[tuple, list] = {}
    order: list[tuple] = []
    for row in coord_events or []:
        var = str(row.get('var', '') or '')
        key = (row.get('x'), row.get('y'), var)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(row)

    groups: list[list] = []
    singles: list = []
    for key in order:
        rows = buckets[key]
        var = key[2]
        values = [_parse_stage_value(r.get('var_value')) for r in rows]
        groupable = (
            len(rows) >= 2
            and var not in ('', '0', '0x0')
            and all(v is not None for v in values)
            and len(set(values)) == len(values)
            and not any(v == BOULDER_PAD_VALUE for v in values)
            and all(str(r.get('script', '') or '')
                    not in ('', '0', '0x0', 'NULL') for r in rows)
            and _elevations_compatible(rows)
        )
        if groupable:
            groups.append(sorted(
                rows, key=lambda r: _parse_stage_value(r.get('var_value'))))
        else:
            singles.extend(rows)
    return groups, singles


def find_progression_setvars(commands, var):
    """Indexes of ``setvar <var>, <value>`` commands in a page's command
    list — the writes that advance or retire the stage counter.

    Both parsed shapes are checked: ``('setvar', 'VAR, 1')`` and a split
    ``('setvar', 'VAR', '1')``.
    """
    var = str(var or '').strip()
    if not var:
        return []
    hits = []
    for i, cmd in enumerate(commands or []):
        if not isinstance(cmd, (list, tuple)) or not cmd:
            continue
        if str(cmd[0]).strip() != 'setvar':
            continue
        if len(cmd) >= 3:
            target = str(cmd[1]).strip()
        elif len(cmd) == 2:
            target = str(cmd[1]).split(',')[0].strip()
        else:
            continue
        if target == var:
            hits.append(i)
    return hits


def setvar_value(cmd):
    """The value a ``setvar`` command tuple writes, as a string."""
    if len(cmd) >= 3:
        return str(cmd[2]).strip()
    parts = str(cmd[1]).split(',', 1)
    return parts[1].strip() if len(parts) > 1 else ''


# What happens after a stage page runs, read from its own script.
AFTER_ADVANCE = 'advance'          # setvar to another page's stage value
AFTER_NEVER = 'never'              # setvar to a value no page uses
AFTER_NONE = 'none'                # no write: repeats / armed elsewhere
AFTER_CUSTOM = 'custom'            # several writes, or a non-numeric value


def classify_progression(commands, var, stage_values):
    """What this page does to its own counter: one of the AFTER_* kinds,
    plus the written value (or None).

    ``stage_values`` is the set of numeric values the sibling pages use.
    A single write to a sibling's value is an advance; to an unused value,
    a retirement ("never again"); no write means the page leaves
    progression to someone else (vanilla's dominant cross-map pattern) or
    simply repeats. More than one write — branching scripts choose
    different outcomes — is honest custom scripting, left alone.
    """
    hits = find_progression_setvars(commands, var)
    if not hits:
        return AFTER_NONE, None
    if len(hits) > 1:
        return AFTER_CUSTOM, None
    value = setvar_value(commands[hits[0]])
    parsed = _parse_stage_value(value)
    if parsed is None:
        return AFTER_CUSTOM, value
    if parsed in set(stage_values or ()):
        return AFTER_ADVANCE, parsed
    return AFTER_NEVER, parsed


# How two walking triggers on one map can relate (Phase 4 — recognition
# only, never merging):
REL_SAME_SCRIPT = 'same_script'       # confirmed: the very same script
REL_SHARED_SCENE = 'shared_scene'     # confirmed: scripts meet in a shared body
REL_SAME_CONDITION = 'same_condition'  # possible: same lasting gate, no overlap


def relate_triggers(rows_a, labels_a, rows_b, labels_b):
    """How trigger A relates to trigger B, or None.

    Deliberately conservative, from the vanilla survey: multi-tile scenes
    always share the engine GATE (same variable, same value — Pewter's gym
    guide row, Route 22's rival columns, Oak's lab exit row), so a shared
    gate is required before anything relates. Then:

    - the same script on both rows → REL_SAME_SCRIPT (certain);
    - different scripts whose label closures overlap (per-tile wrappers
      jumping into one shared body — the Route 22 idiom) →
      REL_SHARED_SCENE (certain);
    - a shared LASTING gate with no script overlap → REL_SAME_CONDITION
      (possible — armed at the same story moment, but nothing proves one
      scene). A shared TEMPORARY gate proves nothing at all (every
      always-run trigger in the game fires while VAR_TEMP_* == 0), so
      without script overlap temp-gated neighbors never relate.
    Boulder pads (value 99) never relate by gate — the engine ignores
    their variable entirely.
    """
    def _gates(rows):
        return {(str(r.get('var') or ''), str(r.get('var_value') or ''))
                for r in rows or ()
                if not is_boulder_pad(r)
                and str(r.get('var') or '') not in ('', '0', '0x0')}

    common = _gates(rows_a) & _gates(rows_b)
    if not common:
        return None

    def _scripts(rows):
        return {str(r.get('script') or '') for r in rows or ()} \
            - {'', 'NULL', '0', '0x0'}

    sa, sb = _scripts(rows_a), _scripts(rows_b)
    if sa & sb:
        return REL_SAME_SCRIPT
    la = {str(x) for x in (labels_a or ())}
    lb = {str(x) for x in (labels_b or ())}
    if (la & lb) - {'', 'NULL', '0', '0x0'}:
        return REL_SHARED_SCENE
    if any(not is_temp_var(var) for var, _ in common):
        return REL_SAME_CONDITION
    return None


def next_free_stage_value(stage_values) -> int:
    """The value a new stage (or a retirement) should use: one past the
    highest existing stage, never colliding with a sibling and never the
    boulder-pad sentinel."""
    used = {v for v in (stage_values or ()) if v is not None}
    candidate = (max(used) + 1) if used else 1
    while candidate in used or candidate == BOULDER_PAD_VALUE:
        candidate += 1
    return candidate
