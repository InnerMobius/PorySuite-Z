"""JASC-PAL (text) palette read/write helpers for .pal files in pokefirered.

Format:
    JASC-PAL
    0100
    16
    R G B    (16 times, values 0-255)

GBA palettes are 15-bit BGR555, so RGB values are effectively multiples of 8.
We clamp on write.
"""

from __future__ import annotations

import os
from typing import List, Tuple


Color = Tuple[int, int, int]  # (r, g, b) 0-255


def clamp_to_gba(r: int, g: int, b: int) -> Color:
    """Round each channel down to a multiple of 8 (5-bit per channel)."""
    def q(v: int) -> int:
        v = max(0, min(255, int(v)))
        return (v >> 3) << 3
    return (q(r), q(g), q(b))


def read_jasc_pal(path: str, max_colors: int = 0) -> List[Color]:
    """Read a JASC-PAL file and return a list of (r,g,b) tuples.

    If max_colors is 0, returns all colors declared in the file (16 or 256).
    If max_colors is set, caps at that many.
    Returns an empty list on any failure.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f.readlines() if ln.strip()]
    except Exception:
        return []
    # lines[0] = 'JASC-PAL', lines[1] = '0100', lines[2] = count
    if len(lines) < 4 or lines[0] != "JASC-PAL":
        return []
    try:
        count = int(lines[2])
    except Exception:
        return []
    colors: List[Color] = []
    for i in range(count):
        idx = 3 + i
        if idx >= len(lines):
            break
        parts = lines[idx].split()
        if len(parts) < 3:
            continue
        try:
            r, g, b = int(parts[0]), int(parts[1]), int(parts[2])
            colors.append((r, g, b))
        except Exception:
            continue
    # Cap if requested
    if max_colors > 0:
        colors = colors[:max_colors]
    # Pad to at least 16
    while len(colors) < 16:
        colors.append((0, 0, 0))
    return colors


def write_jasc_pal(path: str, colors: List[Color], *, merge: bool = True) -> bool:
    """Write a JASC-PAL file. Returns True on success.

    With ``merge`` (the default, for saving a palette back) an existing file
    is MERGED, not replaced (core.overworld_palette_io.
    merge_jasc_text): it keeps its colour count (a 5-colour palette stays 5,
    an 80-colour one keeps the 64 colours past the editor's 16), its line
    endings, and the exact text of every colour the edit did not change
    (vanilla's 255 is not rounded to 248). Nothing is written when nothing
    changed. A missing or unreadable file is written fresh, and so is any
    file when ``merge`` is False (an export the user chose to overwrite).
    """
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    except Exception:
        pass
    try:
        from core.file_io import write_text_if_changed
        from core.overworld_palette_io import merge_jasc_text
        old_text = None
        if merge and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", newline="") as f:
                    old_text = f.read()
            except (OSError, UnicodeDecodeError):
                old_text = None
        merged = merge_jasc_text(old_text, list(colors))
        if merged is not None:
            write_text_if_changed(path, merged, newline="")
            return True
        # Write GBA-clamped colors — 16 or 256 depending on input
        padded = list(colors)
        # If >16 colors, write as 256-entry palette; otherwise 16
        target_count = 256 if len(padded) > 16 else 16
        while len(padded) < target_count:
            padded.append((0, 0, 0))
        padded = [clamp_to_gba(*c) for c in padded[:target_count]]
        lines = ["JASC-PAL", "0100", str(target_count)]
        for (r, g, b) in padded:
            lines.append(f"{r} {g} {b}")
        # A new file: Unix newlines + trailing newline.
        write_text_if_changed(path, "\n".join(lines) + "\n")
        return True
    except Exception:
        return False
