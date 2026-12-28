"""Mistakes in a scene that the game never complains about.

Each of these builds, runs, and simply behaves wrongly, so the only way to
find one is to know to look. They are checked on the commands as the editor
shows them (choice blocks folded), which is what the user is looking at.

    end_mark     a "$" inside a message: it is the game's end-of-message
                 mark, so the message stops there.
    after_warp   a command after a Warp: the new map loads, the engine
                 resets its script runner, and the rest never finishes.
                 True of a warp to the same map too.
    no_release   a scene that locks and can reach End without a Release:
                 Lock freezes every character on the map and only Release
                 lets them go.

All three are true of stock pokefirered (`src/script.c`, `src/scrcmd.c`,
`src/overworld.c`, `charmap.txt`).
"""
from __future__ import annotations

#: Commands that load a map. `setwarp` and its relatives only store a
#: destination and are not here.
WARP_COMMANDS = frozenset({
    'warp', 'warpsilent', 'warpdoor', 'warphole', 'warpteleport',
    'warpteleport2', 'warpspinenter'})

# What stock scripts write after a warp: wait for it, then the tidy ending.
_AFTER_WARP_OK = frozenset({'waitstate', 'release', 'releaseall', 'nop'})
_STOPS = frozenset({'end', 'return'})
_OPENERS = ('choice_yesno', 'choice_menu', 'if_money')
_ARMS = ('when_yes', 'when_no', 'when_option')
# The message types whose own routine locks and lets go again.
_SELF_RELEASING = frozenset({'MSGBOX_NPC', 'MSGBOX_SIGN'})

END_MARK_TEXT = (
    'This message has a "$" in it. In game text "$" means "end of '
    'message", so the game shows nothing from there on. For a price, use '
    'the money sign "¥" or write the word out.')
EMPTY_MESSAGE_TEXT = (
    'This message has no text, so the game shows an empty box. Type its '
    'text, or delete the message.')
AFTER_WARP_TEXT = (
    'This comes after a Warp, so it never finishes: the game loads the map '
    'and stops the script there, even when the warp leads to the same map. '
    'Move it above the Warp, or remove it.')
NO_RELEASE_TEXT = (
    'The scene can end here while still locked. Lock freezes every '
    'character on the map and only Release lets them go, so they stay '
    'frozen until the player leaves. Add Release (or Release All) above '
    'this End.')


def has_stray_end_mark(text) -> bool:
    """True when *text* holds a "$" anywhere but its very end."""
    body = str(text or '')
    if body.endswith('$'):
        body = body[:-1]
    return '$' in body


def is_empty_message(c) -> bool:
    """True for a message with nothing to say.

    A labelled message whose words are not known here (a text kept in another
    file) is not called empty.
    """
    text = str(c[2] or '') if len(c) > 2 else ''
    if text:
        return not text.rstrip('$').strip()
    return not (len(c) > 1 and c[1])


def _head(c) -> str:
    return str(c[0]) if c else ''


def _block(cmds: list, start: int):
    """([(first, last+1), ...] one range per branch, index of Branch End)
    for the block opened at *start*; (None, -1) when it is never closed."""
    arms: list = []
    depth = 0
    arm_at = None
    for i in range(start + 1, len(cmds)):
        h = _head(cmds[i])
        if h in _OPENERS:
            depth += 1
        elif h == 'branch_end':
            if depth == 0:
                if arm_at is not None:
                    arms.append((arm_at, i))
                return arms, i
            depth -= 1
        elif h in _ARMS and depth == 0:
            if arm_at is not None:
                arms.append((arm_at, i))
            arm_at = i + 1
    return None, -1


class _CannotFollow(Exception):
    """A block is never closed: its paths are not ours to guess, and a
    wrong warning is worse than none."""


def _unreleased_ends(cmds: list) -> list:
    found: list = []

    def walk(first: int, last: int, locked: bool):
        """Locked state where this run falls out of its bottom, or None
        when every way through it has already ended."""
        i = first
        while i < last:
            c = cmds[i]
            h = _head(c)
            if h in ('lock', 'lockall'):
                locked = True
            elif h in ('release', 'releaseall'):
                locked = False
            elif h == 'message' and len(c) > 3 and c[3] in _SELF_RELEASING:
                locked = False
            elif h in WARP_COMMANDS or h == 'goto':
                return None
            elif h in _STOPS:
                if locked and h == 'end':
                    found.append(i)
                return None
            elif h in _OPENERS:
                arms, end_i = _block(cmds, i)
                if arms is None:
                    raise _CannotFollow
                states = [walk(a, b, locked) for a, b in arms]
                states = [s for s in states if s is not None]
                if not states:
                    return None
                locked = any(states)
                i = end_i
            i += 1
        return locked

    # Checked before walking: a jump that is not one of the folded blocks
    # can sit above an `end` it makes unreachable (stock scripts close a
    # list of `goto_if`s or `case`s that way), and where it lands is not in
    # view.
    for c in cmds:
        h = _head(c)
        if h in ('_label_marker', 'case') or h.startswith('goto_if'):
            return []
    try:
        walk(0, len(cmds), False)
    except _CannotFollow:
        return []
    return found


def scene_problems(commands) -> list:
    """[{kind, severity, cmd_idx, text}] for one scene, in command order."""
    cmds = list(commands or [])
    # the scene's own name, where the list carries it, is not a jump target
    lead = 1 if cmds and _head(cmds[0]) == '_label_marker' else 0
    out: list = []

    for i, c in enumerate(cmds):
        h = _head(c)
        if h == 'message' and len(c) > 2 and has_stray_end_mark(c[2]):
            out.append({'kind': 'end_mark', 'severity': 'warning',
                        'cmd_idx': i, 'text': END_MARK_TEXT})
        if h == 'message' and is_empty_message(c):
            out.append({'kind': 'empty_message', 'severity': 'warning',
                        'cmd_idx': i, 'text': EMPTY_MESSAGE_TEXT})
        if h in WARP_COMMANDS:
            for j in range(i + 1, len(cmds)):
                nxt = _head(cmds[j])
                if nxt in _AFTER_WARP_OK:
                    continue
                if not (nxt in _STOPS or nxt in _OPENERS or nxt in _ARMS
                        or nxt in ('branch_end', '_label_marker', 'goto')):
                    out.append({'kind': 'after_warp', 'severity': 'warning',
                                'cmd_idx': j, 'text': AFTER_WARP_TEXT})
                break

    for i in _unreleased_ends(cmds[lead:]):
        out.append({'kind': 'no_release', 'severity': 'warning',
                    'cmd_idx': i + lead, 'text': NO_RELEASE_TEXT})
    out.sort(key=lambda p: p['cmd_idx'])
    return out
