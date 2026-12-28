"""Typed straight quotes, saved as the curly ones the game's font has.

The stock ``charmap.txt`` defines the curly quotes and no ``"``. The game's own
text step stops the build at a straight one ("no mapping exists for double
quote"), however it is escaped, so every writer of game text passes its text
through :func:`game_quotes` first. A project whose charmap has a straight quote
of its own, or lacks the curly pair, gets its text back exactly as typed.
"""
from __future__ import annotations

import os
import re

_PART_RE = re.compile(r'\\[pln"\\]|\{[^{}]*\}|.', re.S)
_OPENS_AFTER = ("(", "[", "\\p", "\\l", "\\n")


def has_only_curly_quotes(charmap: str) -> bool:
    """True when *charmap* defines both curly quotes but no straight one."""
    defined = set(re.findall(r"^'(\\?.)'\s*=", charmap, re.M))
    return ({"\u201c", "\u201d"} <= defined
            and not defined & {'"', '\\"'})


def curl_quotes(text: str) -> str:
    """Every ``"`` in *text* as the curly quote a book would print there.

    A quote that starts the text or follows a space, a line break or an
    opening bracket opens; any other one closes. ``{COLOR RED}`` and other
    codes with an argument print nothing, so they are looked through.
    """
    out: list[str] = []
    before = " "
    for part in _PART_RE.findall(text):
        if part in ('"', '\\"'):
            opens = before.isspace() or before in _OPENS_AFTER
            part = "\u201c" if opens else "\u201d"
        out.append(part)
        if not (part.startswith("{") and " " in part):
            before = part
    return "".join(out)


def _charmap_above(path: str) -> str:
    """The text of the nearest ``charmap.txt`` in a folder above *path*."""
    folder = os.path.abspath(path)
    while True:
        parent = os.path.dirname(folder)
        if parent == folder:
            return ""
        folder = parent
        candidate = os.path.join(folder, "charmap.txt")
        if os.path.isfile(candidate):
            try:
                with open(candidate, encoding="utf-8-sig") as fh:
                    return fh.read()
            except (OSError, UnicodeDecodeError):
                return ""


def game_quotes(text: str, path) -> str:
    """*text* as it must be written into *path*, a file of the open project."""
    if '"' not in text or not has_only_curly_quotes(_charmap_above(str(path))):
        return text
    return curl_quotes(text)
