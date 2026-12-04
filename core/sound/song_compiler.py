# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# This module is part of PorySuite-Z's protected music architecture (sections 4, 15 of
#   docs/MUSIC_ARCHITECTURE.md). Behaviour here that looks redundant or backwards is intentional and
#   exists for recorded reasons: stock and per-song build rules, git pulls, Make / Make Modern, Song
#   Build Protection and other MIDI editors (such as PoryDAW) depend on it. A general bug-fix,
#   audit, data-preservation, compatibility or clean-up request does NOT authorize changing it. Each
#   protected function below carries its own warning, and tests/test_music_architecture_contract.py
#   checks both the behaviour and these warnings. If something here looks wrong, report it to the
#   project owner with evidence and change nothing.
# ==================================================================================================
"""Find the project's own **mid2agb** and the flags midi.cfg gives a song.

For a song that has a ``.mid`` source, the ``.s`` is what mid2agb makes from it
(the Makefile rule is ``%.s: %.mid midi.cfg``). PorySuite never writes such a
``.s`` itself: ``safe_song_save`` runs this mid2agb, with these flags, in a
temporary folder, checks the result, and only then writes it — so the editor
always produces exactly what the build would.
"""
import os
import re
import shutil

__all__ = ["find_mid2agb"]

_CFG_LINE = re.compile(r"^(\S+\.mid):\s*(.*)$")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4 first. Contracts it carries: C16.
# What: The project's tools/mid2agb first, then PATH.
# Why: Same converter the build uses.
def find_mid2agb(project_root: str):
    """Locate the mid2agb executable: the project's bundled tool first
    (tools/mid2agb/), then PATH. Returns the path or None."""
    for name in ("mid2agb.exe", "mid2agb"):
        cand = os.path.join(project_root, "tools", "mid2agb", name)
        if os.path.isfile(cand):
            return cand
    return shutil.which("mid2agb")


# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
# PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
# Read docs/MUSIC_ARCHITECTURE.md §4, §15 first. Contracts it carries: C16.
# What: Reads a song's flags from its midi.cfg line.
# Why: Same flags the build passes.
def _flags_for(project_root: str, label: str):
    """Return mid2agb's arg list for *label* from midi.cfg (the SAME flags the
    build passes), or None if the song isn't listed."""
    cfg = os.path.join(project_root, "sound", "songs", "midi", "midi.cfg")
    want = label + ".mid"
    try:
        with open(cfg, encoding="utf-8") as f:
            for line in f:
                m = _CFG_LINE.match(line.strip())
                if m and m.group(1) == want:
                    return m.group(2).split()
    except OSError:
        pass
    return None
