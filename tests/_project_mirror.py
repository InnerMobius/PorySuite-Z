"""A private, writable copy of a project's script surface, for tests.

WHY. On 2026-11-25 a test copied each MAP to a temp folder but left the
editor's project root on the live game, and the editor's shared-script
write-back rewrote the game's ``data/scripts/*.inc``. A copied map is not an
isolated test while anything it references still points at a real project.
The editor's root must be a copy of EVERYTHING it reads and may write: this.

One implementation, used by every test that needs a real project's scripts
(it was copy-pasted four times before 2026-11-30).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

#: The read-only vanilla reference. Read here; never written.
VANILLA = os.environ.get(
    'EVENTIDE_VANILLA_ROOT', r'C:\GBA\READONLYREFERENCE\pokefirered')

#: Everything the event editor reads during load/save resolution: script and
#: map sources, constants headers, assembler macros. Graphics and binaries
#: are never read by it and stay out of the copy.
SURFACE = (('data', {'.inc', '.json', '.s', '.pory'}),
           ('include', {'.h'}),
           ('asm', {'.inc', '.s'}))


def has_vanilla() -> bool:
    return os.path.isdir(os.path.join(VANILLA, 'data', 'maps'))


def mirror_project(src, dst) -> Path:
    """Copy *src*'s script surface into *dst* (inside the test sandbox) and
    return *dst*. The source is only read."""
    src, dst = Path(src), Path(dst)
    for sub, exts in SURFACE:
        base = src / sub
        if not base.is_dir():
            continue
        for p in base.rglob('*'):
            if p.is_file() and p.suffix.lower() in exts:
                q = dst / p.relative_to(src)
                q.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p, q)
    return dst
