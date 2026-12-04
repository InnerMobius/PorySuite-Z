"""Extra entries for EVENTide's command right-click menu, supplied from outside.

A project plugin (``ctx.add_command_action``) registers an entry for the
commands whose macro it names; EVENTide asks ``actions_for`` each time the menu
opens and adds whatever comes back under its own entries. With nothing
registered the menu is exactly EVENTide's own.

No Qt here. Entries are grouped by *owner* (the plugin's module name) so that
unloading a plugin removes every entry it added in one call.
"""

from __future__ import annotations

import logging
from typing import Callable, Iterable, List, Tuple

_log = logging.getLogger("EVENTide.CommandActions")

# owner -> [(frozenset of macro names, label str or callable, callback)]
_entries: dict = {}


def add(owner: str, macros: Iterable[str], label, callback: Callable) -> None:
    """Show *label* for commands whose macro is in *macros*; run
    ``callback(command)`` when it is chosen (see ``command_info``)."""
    names = frozenset(str(m).strip() for m in macros if str(m).strip())
    if not names:
        raise ValueError("name at least one command macro, e.g. ['giveitem']")
    if not (isinstance(label, str) and label.strip()) and not callable(label):
        raise TypeError("label must be text or a function returning text")
    if not callable(callback):
        raise TypeError("callback must be callable")
    _entries.setdefault(str(owner), []).append((names, label, callback))


def remove(owner: str) -> None:
    """Remove every entry *owner* added."""
    _entries.pop(str(owner), None)


def clear() -> None:
    _entries.clear()


def command_info(cmd, map_name: str = "") -> dict:
    """What a callback receives for an EVENTide command tuple."""
    macro = str(cmd[0]) if cmd else ""
    text = " ".join(str(p) for p in cmd[1:] if p is not None).strip() if cmd else ""
    args = [a.strip() for a in text.split(",")] if text else []
    return {"macro": macro, "args": args, "text": text, "map": map_name or ""}


def actions_for(cmd, map_name: str = "") -> List[Tuple[str, Callable[[], None]]]:
    """[(menu text, run)] for one command. Never raises: an entry whose label
    function fails is left out, and ``run`` logs a failing callback instead
    of letting it escape the menu."""
    if not cmd or not _entries:
        return []
    macro = str(cmd[0])
    info = command_info(cmd, map_name)
    out = []
    for owner, entries in list(_entries.items()):
        for names, label, callback in entries:
            if macro not in names:
                continue
            try:
                text = label(dict(info)) if callable(label) else label
            except Exception as e:
                _log.error("%s: menu label failed for %s: %s", owner, macro, e)
                continue
            if not text:
                continue

            def run(cb=callback, owner=owner):
                try:
                    cb(dict(info))
                except Exception as e:
                    _log.exception("%s: command action failed: %s", owner, e)

            out.append((str(text), run))
    return out
