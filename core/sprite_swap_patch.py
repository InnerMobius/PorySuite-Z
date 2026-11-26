"""Engine patcher: a script command that changes an event's overworld sprite.

What it installs
================

A ``setobjectgraphics`` script command, so a script can swap any event's
sprite mid-scene — the player included. RPG Maker has had this as one command
since forever ("Change Event Graphic"); pokefirered has no equivalent at all,
which means an emotion pose, a character picking something up, an NPC changing
outfit, or a door sliding open are each a C function somebody
has to write by hand.

Three idempotent edits, each fenced with a sentinel so re-running is safe:

- ``asm/macros/event.inc`` — the ``setobjectgraphics localId, graphicsId``
  macro on the next free opcode.
- ``src/scrcmd.c`` — ``ScrCmd_setobjectgraphics``, the handler.
- ``data/script_cmd_table.inc`` — the opcode's table entry, inserted directly
  before ``gScriptCmdTableEnd``.

Why the handler is not a one-liner
==================================

``ObjectEventSetGraphicsId`` allocates fresh VRAM for the new graphics but does
NOT populate it — the frame tiles are DMA'd when the sprite's animation is
(re)started. Swapping without restarting the animation leaves the sprite
rendering as invisible or garbage tiles. The fix is to follow every swap with
``ObjectEventTurn`` on the object's CURRENT facing, which re-inits the facing
animation without forcing it to turn.

That is not a guess: every vanilla site that swaps a sprite's graphics follows
it with an animation restart, never the set on its own —
``StartPlayerAvatarSummonMonForFieldMoveAnim`` and
``StartPlayerAvatarVsSeekerAnim`` in ``src/field_player_avatar.c``, and the
rock-smash field effect. Anyone who writes this handler without the turn will
spend an afternoon on it, so the generated code says why.

The player is addressed with ``OBJ_EVENT_ID_PLAYER`` like every other object
command, and routed to ``gPlayerAvatar.objectEventId`` rather than looked up by
local id, because the player is not in the map's object event list.
"""

from __future__ import annotations

import os
import re

# ── Where things live ───────────────────────────────────────────────────────
_MACROS_REL = os.path.join("asm", "macros", "event.inc")
_SCRCMD_REL = os.path.join("src", "scrcmd.c")
_TABLE_REL = os.path.join("data", "script_cmd_table.inc")

# ── Sentinels. Every inserted block is fenced so the patch is idempotent and
#    a human reading the source can see where it came from. ─────────────────
_MACRO_SENTINEL = "PORYSUITE-SPRITESWAP macro"
_HANDLER_SENTINEL = "PORYSUITE-SPRITESWAP handler"
_TABLE_SENTINEL = "PORYSUITE-SPRITESWAP table"

_TABLE_END_ANCHOR = "gScriptCmdTableEnd::"

#: Name of the command as scripts write it.
COMMAND_NAME = "setobjectgraphics"


class SpriteSwapPatchError(RuntimeError):
    """Raised when an anchor is missing or ambiguous, rather than guessing."""


# ─────────────────────────────────────────────────────────────────────────────
# Small file helpers
# ─────────────────────────────────────────────────────────────────────────────

def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def _require_anchor(content: str, anchor: str, label: str) -> None:
    n = content.count(anchor)
    if n != 1:
        raise SpriteSwapPatchError(
            f"{label}: expected exactly one '{anchor}', found {n}. The file "
            f"has moved on from what this patch understands — fix the patch "
            f"rather than forcing it.")


# ─────────────────────────────────────────────────────────────────────────────
# Opcode discovery
# ─────────────────────────────────────────────────────────────────────────────

def next_free_opcode(project_root: str) -> int:
    """The first unused script opcode, read from the project's own table.

    Counted from the table rather than hard-coded: a project that has already
    added commands of its own would otherwise get a collision, and a colliding
    opcode is a bug that shows up as a completely unrelated command running.
    """
    table = _read(os.path.join(project_root, _TABLE_REL))

    # Count entries BEFORE the end marker only. `gScriptCmdTableEnd::` is
    # followed by its own `.4byte ScrCmd_nop`, which is a terminator and not
    # an opcode — counting it gives a number one too high, and because the
    # table is INDEX-addressed that is not a cosmetic error: the macro would
    # emit an opcode pointing one slot past its own entry, so the command
    # would silently do nothing at runtime.
    body = table.split(_TABLE_END_ANCHOR, 1)[0]
    entries = len(re.findall(r"^\s*\.4byte\s+ScrCmd_", body, re.M))

    # Cross-check against the `@ 0xNN` comments. They are documentation, not
    # the source of truth, but a disagreement means the table is not the dense
    # 0..N-1 run this assumes and guessing would be wrong.
    used = [int(m, 16) for m in re.findall(r"@\s*0x([0-9A-Fa-f]{2})", body)]
    if used and max(used) + 1 != entries:
        raise SpriteSwapPatchError(
            f"The script command table is not a dense run: it has {entries} "
            f"entries but its highest documented opcode is 0x{max(used):02X}. "
            f"Adding a command safely needs that resolved first.")

    nxt = entries
    if nxt > 0xFF:
        raise SpriteSwapPatchError(
            "The script command table is full (256 opcodes). A new command "
            "would need the table widened first.")
    return nxt


# ─────────────────────────────────────────────────────────────────────────────
# Status
# ─────────────────────────────────────────────────────────────────────────────

def is_installed(project_root: str) -> bool:
    """True when all three edits are present."""
    try:
        return all((
            _MACRO_SENTINEL in _read(os.path.join(project_root, _MACROS_REL)),
            _HANDLER_SENTINEL in _read(os.path.join(project_root, _SCRCMD_REL)),
            _TABLE_SENTINEL in _read(os.path.join(project_root, _TABLE_REL)),
        ))
    except OSError:
        return False


def describe(project_root: str) -> str:
    """One line on where this project stands, for a dialog or the log."""
    if is_installed(project_root):
        return (f"`{COMMAND_NAME}` is installed — scripts can change any "
                f"event's sprite, including the player's.")
    try:
        op = next_free_opcode(project_root)
    except Exception as exc:
        return f"Cannot read the script command table: {exc}"
    return (f"`{COMMAND_NAME}` is not installed. It would take opcode "
            f"0x{op:02X}, and touch 3 files.")


# ─────────────────────────────────────────────────────────────────────────────
# The generated code
# ─────────────────────────────────────────────────────────────────────────────

def _macro_block(opcode: int) -> str:
    return (
        f"\n"
        f"\t@ {_MACRO_SENTINEL}\n"
        f"\t@ Change an object event's overworld sprite mid-script.\n"
        f"\t@ localId: the event's LOCALID_* (OBJ_EVENT_ID_PLAYER for the player).\n"
        f"\t@ graphicsId: an OBJ_EVENT_GFX_* constant.\n"
        f"\t@ Both accept a variable, so a script can pick the sprite at runtime.\n"
        f"\t.macro {COMMAND_NAME} localId:req, graphicsId:req\n"
        f"\t.byte 0x{opcode:02x}\n"
        f"\t.2byte \\localId\n"
        f"\t.2byte \\graphicsId\n"
        f"\t.endm\n"
    )


_HANDLER_BLOCK = f"""
// {_HANDLER_SENTINEL}
// Change an object event's overworld sprite. The player is addressed as
// OBJ_EVENT_ID_PLAYER and routed through gPlayerAvatar, because the player is
// not in the map's object event list.
//
// DO NOT drop the ObjectEventTurn call. ObjectEventSetGraphicsId allocates
// fresh VRAM for the new graphics but does NOT populate it -- the frame tiles
// are DMA'd when the sprite's animation is (re)started. Without the turn the
// sprite renders as invisible or garbage tiles. Passing the object's CURRENT
// facing re-inits the animation without making it turn. See the comment above
// BombApplyCarryPose in src/bomb.c, which is where this was learned.
bool8 ScrCmd_{COMMAND_NAME}(struct ScriptContext * ctx)
{{
    u16 localId = VarGet(ScriptReadHalfword(ctx));
    u16 graphicsId = VarGet(ScriptReadHalfword(ctx));
    struct ObjectEvent *objectEvent;
    u8 objectEventId;

    if (localId == OBJ_EVENT_ID_PLAYER)
    {{
        objectEvent = &gObjectEvents[gPlayerAvatar.objectEventId];
    }}
    else
    {{
        if (TryGetObjectEventIdByLocalIdAndMap(localId,
                                               gSaveBlock1Ptr->location.mapNum,
                                               gSaveBlock1Ptr->location.mapGroup,
                                               &objectEventId))
            return FALSE;   // no such event on this map -- do nothing, don't crash
        objectEvent = &gObjectEvents[objectEventId];
    }}

    ObjectEventSetGraphicsId(objectEvent, graphicsId);
    ObjectEventTurn(objectEvent, objectEvent->facingDirection);
    return FALSE;
}}
"""


def _table_block(opcode: int) -> str:
    return (f"\t.4byte ScrCmd_{COMMAND_NAME}"
            f"{' ' * max(1, 30 - len(COMMAND_NAME))}@ 0x{opcode:02x}"
            f"  {_TABLE_SENTINEL}\n")


# ─────────────────────────────────────────────────────────────────────────────
# Install
# ─────────────────────────────────────────────────────────────────────────────

def ensure_sprite_swap_support(project_root: str) -> str:
    """Install the command if it is not already there. Returns a summary.

    Idempotent: a second run reports that nothing was needed. Each file is
    read, checked and written on its own, so a failure part-way leaves the
    earlier files already consistent rather than half-written.
    """
    if is_installed(project_root):
        return f"`{COMMAND_NAME}` was already installed — nothing to do."

    macros_path = os.path.join(project_root, _MACROS_REL)
    scrcmd_path = os.path.join(project_root, _SCRCMD_REL)
    table_path = os.path.join(project_root, _TABLE_REL)
    for path, label in ((macros_path, "event.inc"),
                        (scrcmd_path, "scrcmd.c"),
                        (table_path, "script_cmd_table.inc")):
        if not os.path.isfile(path):
            raise SpriteSwapPatchError(
                f"{label} not found at {path}. Is this a pokefirered project?")

    opcode = next_free_opcode(project_root)
    done: list[str] = []

    # ── 1. the macro ────────────────────────────────────────────────────
    macros = _read(macros_path)
    if _MACRO_SENTINEL not in macros:
        if re.search(rf"^\s*\.macro\s+{COMMAND_NAME}\b", macros, re.M):
            raise SpriteSwapPatchError(
                f"This project already defines a `{COMMAND_NAME}` macro that "
                f"PorySuite did not write. Rename or remove it first — two "
                f"macros with one name will not assemble.")
        macros = macros.rstrip("\n") + "\n" + _macro_block(opcode)
        _write(macros_path, macros)
        done.append(f"added the `{COMMAND_NAME}` macro (opcode 0x{opcode:02X})")

    # ── 2. the handler ──────────────────────────────────────────────────
    scrcmd = _read(scrcmd_path)
    if _HANDLER_SENTINEL not in scrcmd:
        scrcmd = scrcmd.rstrip("\n") + "\n" + _HANDLER_BLOCK
        _write(scrcmd_path, scrcmd)
        done.append("added the handler to scrcmd.c")

    # ── 3. the table entry ──────────────────────────────────────────────
    table = _read(table_path)
    if _TABLE_SENTINEL not in table:
        _require_anchor(table, _TABLE_END_ANCHOR, "script_cmd_table.inc")
        table = table.replace(
            _TABLE_END_ANCHOR,
            _table_block(opcode) + "\n" + _TABLE_END_ANCHOR, 1)
        _write(table_path, table)
        done.append(f"registered opcode 0x{opcode:02X} in the command table")

    # The opcode the macro emits MUST equal the index of the entry just added,
    # because the table is index-addressed. If those ever disagree the command
    # dispatches to whatever sits at that index instead — which at the end of
    # the table is the terminator, so it would appear to do nothing at all.
    verify = _read(table_path).split(_TABLE_END_ANCHOR, 1)[0]
    final_index = len(re.findall(r"^\s*\.4byte\s+ScrCmd_", verify, re.M)) - 1
    if final_index != opcode:
        raise SpriteSwapPatchError(
            f"Internal check failed: the macro emits 0x{opcode:02X} but the "
            f"table entry landed at index 0x{final_index:02X}. The command "
            f"would dispatch to the wrong slot — not installing.")

    if not done:
        return f"`{COMMAND_NAME}` was already installed — nothing to do."
    return (f"Installed `{COMMAND_NAME}`:\n  • "
            + "\n  • ".join(done)
            + "\n\nRebuild the game for the new command to take effect.")


# ─────────────────────────────────────────────────────────────────────────────
# Remove
# ─────────────────────────────────────────────────────────────────────────────

def _scripts_still_using(project_root: str) -> str | None:
    """The first script file that still calls the command, or None.

    Removing the command while a script uses it turns into an assembler error
    at the next build, so removal refuses until the scripts are cleaned up.
    """
    data_dir = os.path.join(project_root, "data")
    pattern = re.compile(rf"^\s*{COMMAND_NAME}\b", re.M)
    for dirpath, _dirnames, filenames in os.walk(data_dir):
        for fname in filenames:
            if not fname.endswith((".inc", ".s")):
                continue
            path = os.path.join(dirpath, fname)
            if os.path.abspath(path) == os.path.abspath(
                    os.path.join(project_root, _MACROS_REL)):
                continue   # the macro definition itself is not a use
            try:
                if pattern.search(_read(path)):
                    return os.path.relpath(path, project_root)
            except OSError:
                continue
    return None


def remove_sprite_swap_support(project_root: str) -> str:
    """Delete the three sentinel-fenced edits. Refuses on anything else.

    Only blocks this module wrote (recognized by their sentinels) are removed;
    a project that defined its own command is left alone.
    """
    if not is_installed(project_root):
        return f"`{COMMAND_NAME}` is not installed — nothing to do."

    used_in = _scripts_still_using(project_root)
    if used_in:
        raise SpriteSwapPatchError(
            f"A script still uses `{COMMAND_NAME}` ({used_in}), so removing "
            f"the command would break the next build. Remove those script "
            f"lines first. Nothing was changed.")

    macros_path = os.path.join(project_root, _MACROS_REL)
    scrcmd_path = os.path.join(project_root, _SCRCMD_REL)
    table_path = os.path.join(project_root, _TABLE_REL)

    # Validate ALL three shapes before writing anything, so a refusal can
    # honestly say nothing was changed — a half-removed command would both
    # fail to build and read as "not installed" to a retry.
    macros = _read(macros_path)
    m = re.search(
        rf"\n?\t@ {re.escape(_MACRO_SENTINEL)}\n(?:\t@[^\n]*\n)*"
        rf"\t\.macro {COMMAND_NAME}\b.*?\n\t\.endm\n",
        macros, re.S)
    if not m:
        raise SpriteSwapPatchError(
            "The macro block is not in the shape this patch wrote. Nothing "
            "was changed — remove it by hand.")

    scrcmd = _read(scrcmd_path)
    h = re.search(
        rf"\n?// {re.escape(_HANDLER_SENTINEL)}\n(?://[^\n]*\n)*"
        rf"bool8 ScrCmd_{COMMAND_NAME}\(struct ScriptContext \*\s*ctx\)\s*\n\{{.*?\n\}}\n?",
        scrcmd, re.S)
    if not h:
        raise SpriteSwapPatchError(
            "The scrcmd.c handler is not in the shape this patch wrote. "
            "Nothing was changed — remove it by hand.")

    table = _read(table_path)
    rows = [ln for ln in table.splitlines(keepends=True)
            if _TABLE_SENTINEL in ln]
    if len(rows) != 1:
        raise SpriteSwapPatchError(
            f"Expected exactly one sentinel table row, found {len(rows)}. "
            f"Nothing was changed — fix the table by hand.")
    body = table.split(_TABLE_END_ANCHOR, 1)[0]
    last = re.findall(r"^\s*\.4byte\s+ScrCmd_\w+", body, re.M)[-1]
    if COMMAND_NAME not in last:
        raise SpriteSwapPatchError(
            f"`{COMMAND_NAME}` is no longer the last opcode in the table — "
            f"commands added after it would be renumbered by removing it. "
            f"Nothing was changed — resolve the table by hand.")

    # All three recognized — now write. The row sits at the end of the
    # table, so deleting it cannot renumber any other opcode. Install wrote
    # the row plus one blank line before the end anchor; take both back out
    # when that exact shape is still there, so the file round-trips.
    _write(macros_path, macros.replace(m.group(0), "\n", 1))
    _write(scrcmd_path, scrcmd.replace(h.group(0), "\n", 1))
    row_and_blank = rows[0] + "\n"
    if row_and_blank + _TABLE_END_ANCHOR in table:
        _write(table_path, table.replace(row_and_blank, "", 1))
    else:
        _write(table_path, table.replace(rows[0], "", 1))

    return (f"Removed `{COMMAND_NAME}`:\n"
            f"  • removed the macro\n"
            f"  • removed the handler from scrcmd.c\n"
            f"  • removed the table entry\n\n"
            f"Rebuild the game for the change to take effect.")
