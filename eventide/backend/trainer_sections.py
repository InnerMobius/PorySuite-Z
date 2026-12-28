"""Sort a trainer's script into the parts the player meets one at a time.

A trainer is ONE script in the game: the battle command, then what they say
once beaten, then (through a jump) the rematch. The script has to stay that
way, because a trainer who spots the player from a distance only works when
the battle command is the very first thing in it. Shown as one long list it
is hard to read, so the event editor shows one part at a time.

Nothing here changes a script. It only says which ROWS belong to which part.
"""
from __future__ import annotations

from typing import Callable, Optional

BATTLE = 'battle'
WON = 'won'
AFTER = 'after'
REMATCH = 'rematch'

TITLES = {
    BATTLE: 'First battle',
    WON: 'Right after winning',
    AFTER: "After they're beaten",
    REMATCH: 'Rematch',
}

_STANDS_STILL = (
    'The game stops this movement when the battle starts: the trainer stands '
    'still, facing the player. It starts again after the player leaves the '
    'map and comes back, or once the trainer has been off screen (a trainer '
    'who spotted the player stays still until the map is left).')

# What the game does with the trainer's Movement setting in each part. The
# setting itself is stored once for the whole event, so on its own it reads
# as if a beaten trainer kept moving.
MOVEMENT_NOTES = {
    WON: _STANDS_STILL,
    AFTER: _STANDS_STILL,
    REMATCH: (
        'When the VS Seeker calls this trainer for a rematch, the game uses '
        'its own movement for them instead of this one. They stand still, '
        'facing the player, when the rematch starts.'),
}

# Only these fall through to the rest of the script once the trainer is
# beaten. The no-intro and early-rival forms always battle and then carry on,
# so "after" would mean something else there. The number is the position of
# the optional "run this after winning" script.
_FIRST_BATTLES = {'trainerbattle_single': 3, 'trainerbattle_double': 4}
_STOPS = frozenset({'end', 'return', 'goto'})


def command_args(cmd: tuple) -> list:
    """A command's arguments, whether they were kept joined or split."""
    return [p.strip() for p in ', '.join(str(a) for a in cmd[1:]).split(',')]


def _win_label(cmd: tuple) -> str:
    """The script a battle runs right after the player wins, or ''."""
    at = _FIRST_BATTLES[cmd[0]]
    parts = command_args(cmd)
    label = parts[at] if len(parts) > at else ''
    return '' if label in ('', '0', 'FALSE', 'NULL') else label


def split_trainer_rows(cmds: list,
                       target_of: Callable[[tuple], Optional[str]]
                       ) -> Optional[dict]:
    """``{part: [row, ...]}`` covering every row of *cmds* exactly once, or
    None when the page is not a trainer's. ``target_of`` returns the label a
    command jumps to. BATTLE and AFTER are always present (AFTER may be
    empty); WON and REMATCH only when the script has them."""
    if not cmds:
        return None
    # Labels cut the list into blocks; block 0 is the page's own start.
    starts = [0] + [i for i, c in enumerate(cmds)
                    if i and c and c[0] == '_label_marker']
    blocks = [range(a, b) for a, b in zip(starts, starts[1:] + [len(cmds)])]
    name_to_block = {str(cmds[b.start][1]): n for n, b in enumerate(blocks)
                     if n and len(cmds[b.start]) > 1}
    battle = next((i for i in blocks[0]
                   if cmds[i] and cmds[i][0] in _FIRST_BATTLES), None)
    if battle is None:
        return None
    # A battle inside a Show Choices branch is one step of an ordinary
    # event, not a trainer's script: splitting the page would cut the
    # branch in half across the part tabs.
    from eventide.backend.eventide_utils import _CHOICE_OPENERS
    depth = 0
    for c in cmds[:battle]:
        if c and c[0] in _CHOICE_OPENERS:
            depth += 1
        elif c and c[0] == 'branch_end':
            depth -= 1
    if depth > 0:
        return None

    def block_of_jump(i: int):
        return name_to_block.get(target_of(cmds[i]) or '')

    rematch_blocks = {
        n for n in range(1, len(blocks))
        if any(cmds[i] and str(cmds[i][0]).startswith('trainerbattle_rematch')
               for i in blocks[n])}

    # The check that sends the player to the rematch belongs with it.
    check_rows: set = set()
    for i in blocks[0]:
        if i > battle and cmds[i] and block_of_jump(i) in rematch_blocks:
            check_rows.add(i)
            prev = cmds[i - 1]
            if (i - 1 > battle and prev and prev[0] == 'specialvar'
                    and 'ShouldTryRematchBattle' in command_args(prev)):
                check_rows.add(i - 1)

    def reach(first: list, stop: set) -> set:
        """Blocks the game can get to from *first* without entering *stop*."""
        seen: set = set()
        todo = list(first)
        while todo:
            n = todo.pop()
            if n is None or n in seen or n in stop or n >= len(blocks):
                continue
            seen.add(n)
            rows = [i for i in blocks[n] if cmds[i]]
            todo.extend(block_of_jump(i) for i in rows)
            if not rows or cmds[rows[-1]][0] not in _STOPS:
                todo.append(n + 1)
        return seen

    main_first = [block_of_jump(i) for i in blocks[0]
                  if i > battle and cmds[i] and i not in check_rows]
    last = next(i for i in reversed(blocks[0]) if cmds[i])
    if cmds[last][0] not in _STOPS:
        main_first.append(1)
    from_main = reach(main_first, rematch_blocks)
    from_rematch = reach(sorted(rematch_blocks), set()) - from_main
    win = name_to_block.get(_win_label(cmds[battle]))
    from_win = reach([win], rematch_blocks) - from_main - from_rematch

    out: dict = {BATTLE: list(range(0, battle + 1))}
    if from_win:
        out[WON] = []
    out[AFTER] = []
    if rematch_blocks:
        out[REMATCH] = []
    for n, block in enumerate(blocks):
        for i in block:
            if n == 0:
                if i > battle:
                    out[REMATCH if i in check_rows else AFTER].append(i)
            elif n in from_rematch:
                out[REMATCH].append(i)
            elif n in from_win:
                out[WON].append(i)
            else:
                out[AFTER].append(i)
    return out


def insert_row(rows: list, cmds: list) -> int:
    """Where a new command goes when nothing is selected in a part: after its
    last command, but before the `end` that closes it (and the Release just
    above it, so the player stays still while it runs)."""
    at = rows[-1] + 1
    last = cmds[rows[-1]]
    if not (last and last[0] in ('end', 'return')):
        return at
    at -= 1
    # and before the Release that lets the player move again
    if len(rows) > 1 and cmds[rows[-2]] \
            and cmds[rows[-2]][0] in ('release', 'releaseall'):
        at -= 1
    return at
