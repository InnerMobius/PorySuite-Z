"""What an editor itself just wrote, so the file watcher can tell it apart.

``porymap_bridge/shared_file_watcher.py`` notices when a shared project file
changes (Porymap, a text editor, a git pull) and tells the editor showing it to
reload. An editor's OWN save changes the same files, and must not come back to
it as an outside change: EVENTide reloaded the map it had just saved, twice,
inside its own "Saved" box.

The record is the file's CONTENT as the editor left it (a SHA-1 of its bytes,
taken right after the write), not a name or a time window:

* a change that lands after the save, from anything else, has different bytes,
  so it is still reported, however soon it comes;
* a save that writes the same file twice records the second write over the
  first, so the final content is what is compared.

Record a write only when the editor's own in-memory state already holds what it
wrote. A tool that rewrites a file the editor is showing (a repair, a rename) is
an outside change from that editor's point of view and must not be recorded,
which is why this is not done inside the shared low-level writers.

Each record answers ONE look from the watcher and is then dropped, whether it
matched or not. So once something else has changed the file, a later rewrite
back to the recorded bytes is reported too.
"""
from __future__ import annotations

import hashlib
import os
import threading

_lock = threading.Lock()
_records: dict[str, str] = {}


def _key(path) -> str:
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def _digest(path) -> str | None:
    try:
        with open(path, "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()
    except OSError:
        return None


def note_written(*paths) -> None:
    """Record each file's content as it is now, right after writing it."""
    for p in paths:
        if p is None:
            continue
        d = _digest(p)
        with _lock:
            if d is None:
                _records.pop(_key(p), None)
            else:
                _records[_key(p)] = d


def claim(path) -> bool:
    """True when *path* still holds exactly what was last recorded for it.

    Drops the record either way (see the module notes).
    """
    with _lock:
        recorded = _records.pop(_key(path), None)
    return recorded is not None and _digest(path) == recorded
