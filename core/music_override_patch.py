"""Engine patcher: make Override Map Music (`savebgm`) actually override.

What it installs
================

In stock pokefirered, `savebgm` only STORES a song (`Overworld_SetSavedMusic`);
the one reader, `Overworld_PlaySpecialMapMusic`, runs when the game (re)starts
the current map's music, and every map load clears the stored song first. So a
cutscene's `savebgm MUS_X` is silent where it runs, and `fadedefaultbgm`
("Back to Map Music") leaves the stored song set, so the override comes back
after the next battle even though the script asked for the map's own music.

Two idempotent rewrites inside ``src/scrcmd.c``, each fenced with a sentinel:

- ``ScrCmd_savebgm`` also starts the song at once (`PlayNewMapMusic`), guarded
  so ``savebgm MUS_DUMMY`` stays a silent clear (MUS_DUMMY is 0 and must never
  reach the music player).
- ``ScrCmd_fadedefaultbgm`` clears the stored song before fading back, so
  "Back to Map Music" truly restores the map's own music.

Together the pair behaves as the store/restore pair scripts treat them as:
play-this-instead for the rest of the visit, battles bring it back, "Back to
Map Music" or leaving the map ends it.

Hand-patched projects
=====================

Detection is CONTENT-based, not sentinel-based: a project whose maintainer
already made these exact changes by hand reads as installed and is never
double-patched. Removal, on the other hand, is only offered when the fenced
blocks this module wrote are present — hand-written changes are the project's
own and are not touched.
"""

from __future__ import annotations

import os
import re

_SCRCMD_REL = os.path.join("src", "scrcmd.c")

_SAVEBGM_SENTINEL = "PORYSUITE-MUSICOVERRIDE savebgm"
_FADEDEFAULT_SENTINEL = "PORYSUITE-MUSICOVERRIDE fadedefaultbgm"

#: Names of the commands as scripts write them.
SAVEBGM_NAME = "savebgm"
FADEDEFAULT_NAME = "fadedefaultbgm"


class MusicOverridePatchError(RuntimeError):
    """Raised when a handler is missing or unrecognized, rather than guessing."""


# ─────────────────────────────────────────────────────────────────────────────
# Small file helpers
# ─────────────────────────────────────────────────────────────────────────────

def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _write(path: str, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)


def _scrcmd_path(project_root: str) -> str:
    return os.path.join(project_root, _SCRCMD_REL)


def _function_body(content: str, name: str) -> str | None:
    """The text of `bool8 ScrCmd_<name>(...) { ... }`, or None if absent.

    scrcmd.c handlers are flat functions whose closing brace sits in column 0,
    so the body runs from the signature to the first line that is just `}`.
    """
    m = re.search(
        rf"^bool8 ScrCmd_{name}\(struct ScriptContext \*\s*ctx\)\s*\n\{{.*?\n\}}",
        content, re.M | re.S)
    return m.group(0) if m else None


# ─────────────────────────────────────────────────────────────────────────────
# Status
# ─────────────────────────────────────────────────────────────────────────────

def is_installed(project_root: str) -> bool:
    """True when BOTH behaviors are present, however they got there.

    Content-based on purpose: `PlayNewMapMusic` inside ScrCmd_savebgm and
    `Overworld_ClearSavedMusic` inside ScrCmd_fadedefaultbgm are the two
    behaviors, whether this module wrote them or the project's maintainer did.
    """
    try:
        content = _read(_scrcmd_path(project_root))
    except OSError:
        return False
    save = _function_body(content, SAVEBGM_NAME)
    fade = _function_body(content, FADEDEFAULT_NAME)
    return bool(save and fade
                and "PlayNewMapMusic" in save
                and "Overworld_ClearSavedMusic" in fade)


def installed_by_porysuite(project_root: str) -> bool:
    """True when the fenced blocks this module writes are present."""
    try:
        content = _read(_scrcmd_path(project_root))
    except OSError:
        return False
    return (_SAVEBGM_SENTINEL in content
            and _FADEDEFAULT_SENTINEL in content)


def describe(project_root: str) -> str:
    """One line on where this project stands, for a dialog or the log."""
    if is_installed(project_root):
        how = ("" if installed_by_porysuite(project_root)
               else " (patched by hand — removal is up to the project)")
        return (f"Music Override is installed{how} — `{SAVEBGM_NAME}` starts "
                f"its song at once and `{FADEDEFAULT_NAME}` truly restores "
                f"the map's music.")
    try:
        _check_stock(_read(_scrcmd_path(project_root)))
    except MusicOverridePatchError as exc:
        return f"Cannot install Music Override here: {exc}"
    except OSError as exc:
        return f"Cannot read scrcmd.c: {exc}"
    return ("Music Override is not installed. `savebgm` only stores its song "
            "for the next map-music restart; installing makes it play at "
            "once, and makes `fadedefaultbgm` end the override. Touches 1 "
            "file (src/scrcmd.c).")


# ─────────────────────────────────────────────────────────────────────────────
# Stock-shape recognition
# ─────────────────────────────────────────────────────────────────────────────

def _check_stock(content: str) -> tuple[str, str]:
    """The two stock handler texts, or a refusal naming what is off.

    The rewrite replaces whole functions, so it only proceeds when each
    function is the stock shape it understands. A fork that rewrote either
    handler for its own reasons gets told, not guessed at.
    """
    save = _function_body(content, SAVEBGM_NAME)
    if save is None:
        raise MusicOverridePatchError(
            "scrcmd.c has no ScrCmd_savebgm handler. Is this a pokefirered "
            "project?")
    fade = _function_body(content, FADEDEFAULT_NAME)
    if fade is None:
        raise MusicOverridePatchError(
            "scrcmd.c has no ScrCmd_fadedefaultbgm handler. Is this a "
            "pokefirered project?")
    if "Overworld_SetSavedMusic(ScriptReadHalfword(ctx))" not in save:
        raise MusicOverridePatchError(
            "ScrCmd_savebgm is not the stock store-only handler this patch "
            "understands. The project has changed it for its own reasons — "
            "fix the patch rather than forcing it.")
    if "Overworld_ChangeMusicToDefault" not in fade:
        raise MusicOverridePatchError(
            "ScrCmd_fadedefaultbgm is not the stock handler this patch "
            "understands. The project has changed it for its own reasons — "
            "fix the patch rather than forcing it.")
    return save, fade


# ─────────────────────────────────────────────────────────────────────────────
# The generated code
# ─────────────────────────────────────────────────────────────────────────────

_SAVEBGM_BLOCK = f"""\
// {_SAVEBGM_SENTINEL}
// Installed by PorySuite's Music Override patch. Stock savebgm only STORED the
// song for the next time the map's music restarted, so a cutscene's savebgm
// was silent where it ran. It now also starts the song at once, and the song
// stays this map's music for the rest of the visit (battles bring it back).
// savebgm MUS_DUMMY still only clears -- MUS_DUMMY is 0 and must never reach
// the music player, which is why the guard compares against 0 rather than
// pulling in constants/songs.h.
bool8 ScrCmd_{SAVEBGM_NAME}(struct ScriptContext * ctx)
{{
    u16 songId = ScriptReadHalfword(ctx);

    Overworld_SetSavedMusic(songId);
    if (songId != 0)    // 0 == MUS_DUMMY: clear only, nothing plays
        PlayNewMapMusic(songId);
    return FALSE;
}}"""

_FADEDEFAULT_BLOCK = f"""\
// {_FADEDEFAULT_SENTINEL}
// Installed by PorySuite's Music Override patch. "Back to map music" also ends
// a savebgm/playbgm-saved override; stock left it set, so the override came
// back after the next battle even though the script asked for the map's own
// song.
bool8 ScrCmd_{FADEDEFAULT_NAME}(struct ScriptContext * ctx)
{{
    Overworld_ClearSavedMusic();
    Overworld_ChangeMusicToDefault();
    return FALSE;
}}"""

# What removal restores: the stock pokefirered handlers, verbatim.
_SAVEBGM_STOCK = f"""\
bool8 ScrCmd_{SAVEBGM_NAME}(struct ScriptContext * ctx)
{{
    Overworld_SetSavedMusic(ScriptReadHalfword(ctx));
    return FALSE;
}}"""

_FADEDEFAULT_STOCK = f"""\
bool8 ScrCmd_{FADEDEFAULT_NAME}(struct ScriptContext * ctx)
{{
    Overworld_ChangeMusicToDefault();
    return FALSE;
}}"""


# ─────────────────────────────────────────────────────────────────────────────
# Install / remove
# ─────────────────────────────────────────────────────────────────────────────

def _fenced_block(content: str, sentinel: str, name: str) -> str | None:
    """The sentinel comment block plus the function it fences, or None."""
    m = re.search(
        rf"^// {re.escape(sentinel)}\n(?://[^\n]*\n)*"
        rf"bool8 ScrCmd_{name}\(struct ScriptContext \*\s*ctx\)\s*\n\{{.*?\n\}}",
        content, re.M | re.S)
    return m.group(0) if m else None


def ensure_music_override_support(project_root: str) -> str:
    """Install the patch if it is not already there. Returns a summary.

    Idempotent, and each handler is rewritten independently, so a project
    that somehow has one half gets only the missing half.
    """
    if is_installed(project_root):
        how = ("" if installed_by_porysuite(project_root)
               else " (patched by hand)")
        return f"Music Override was already installed{how} — nothing to do."

    path = _scrcmd_path(project_root)
    if not os.path.isfile(path):
        raise MusicOverridePatchError(
            f"scrcmd.c not found at {path}. Is this a pokefirered project?")

    content = _read(path)
    save, fade = _check_stock(content)
    done: list[str] = []

    if "PlayNewMapMusic" not in save:
        content = content.replace(save, _SAVEBGM_BLOCK, 1)
        done.append(f"`{SAVEBGM_NAME}` now starts its song at once "
                    f"(MUS_DUMMY still only clears)")
    if "Overworld_ClearSavedMusic" not in fade:
        content = content.replace(fade, _FADEDEFAULT_BLOCK, 1)
        done.append(f"`{FADEDEFAULT_NAME}` now ends the override before "
                    f"fading back")

    if not done:
        return "Music Override was already installed — nothing to do."
    _write(path, content)
    return ("Installed Music Override:\n  • "
            + "\n  • ".join(done)
            + "\n\nRebuild the game for the change to take effect.")


def remove_music_override_support(project_root: str) -> str:
    """Put the stock handlers back. Only touches blocks this module wrote."""
    path = _scrcmd_path(project_root)
    content = _read(path)

    if not installed_by_porysuite(project_root):
        if is_installed(project_root):
            raise MusicOverridePatchError(
                "This project's Music Override was patched by hand, not by "
                "PorySuite — those changes are the project's own, so nothing "
                "was touched.")
        return "Music Override is not installed — nothing to do."

    done: list[str] = []
    for sentinel, name, stock in (
            (_SAVEBGM_SENTINEL, SAVEBGM_NAME, _SAVEBGM_STOCK),
            (_FADEDEFAULT_SENTINEL, FADEDEFAULT_NAME, _FADEDEFAULT_STOCK)):
        block = _fenced_block(content, sentinel, name)
        if block is None:
            raise MusicOverridePatchError(
                f"The fenced ScrCmd_{name} block is not in the shape this "
                f"patch wrote. Nothing was changed — remove it by hand.")
        content = content.replace(block, stock, 1)
        done.append(f"restored the stock `{name}` handler")

    _write(path, content)
    return ("Removed Music Override:\n  • "
            + "\n  • ".join(done)
            + "\n\nRebuild the game for the change to take effect.")
