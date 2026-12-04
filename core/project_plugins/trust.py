"""Which project plugins the user has approved, per project.

A plugin is Python code that runs inside PorySuite-Z with everything the app
can do. It never runs until the user has said yes for THIS project, and the
yes is tied to the plugin's fingerprint (``discovery.fingerprint``): when its
code changes, the user is asked again -- unless they ticked "Don't ask again",
which approves that plugin for that project whatever its code (``always``).

The answers are an app-owned file (``core.app_info.state_path``), never a
file in the project: a project cannot approve itself. The updater keeps the
``data`` folder, so an update does not forget the answers.
"""

from __future__ import annotations

import json
import os
import time
from typing import Optional

from core.app_info import state_path

ALLOW, DENY = "allow", "deny"
#: What the approval question returns for "Run It" with "Don't ask again".
ALWAYS = "allow-always"
_FILE = ("data", "project_plugin_trust.json")


def _store_path() -> str:
    return state_path(*_FILE)


def project_key(project_dir: str) -> str:
    """The same project folder always gives the same key."""
    return os.path.normcase(os.path.abspath(project_dir or ""))


def _read() -> dict:
    try:
        with open(_store_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    path = _store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def _entry(project_dir: str, plugin_id: str):
    entry = (_read().get("projects", {})
             .get(project_key(project_dir), {}).get(plugin_id))
    return entry if isinstance(entry, dict) else None


def decision(project_dir: str, plugin_id: str,
             fingerprint: str) -> Optional[str]:
    """ALLOW or DENY when the user answered for exactly this code, else None
    (never asked, or the code changed since). A plugin the user said to run
    without asking again is ALLOW whatever its code."""
    entry = _entry(project_dir, plugin_id)
    if entry is None:
        return None
    if entry.get("decision") == ALLOW and entry.get("always") is True:
        return ALLOW
    if entry.get("fingerprint") != fingerprint:
        return None
    d = entry.get("decision")
    return d if d in (ALLOW, DENY) else None


def is_always(project_dir: str, plugin_id: str) -> bool:
    """True when the user said to run this plugin without asking again."""
    entry = _entry(project_dir, plugin_id)
    return bool(entry and entry.get("decision") == ALLOW
                and entry.get("always") is True)


def code_changed_since(project_dir: str, plugin_id: str,
                       fingerprint: str) -> bool:
    """True when the plugin runs without asking but its code is not the code
    the user approved (worth a line in the log)."""
    entry = _entry(project_dir, plugin_id)
    return bool(entry and entry.get("fingerprint") != fingerprint)


def remember(project_dir: str, plugin_id: str, fingerprint: str,
             answer: str, name: str = "", always: bool = False) -> None:
    """Store an answer. *always* (with ALLOW only) means "don't ask again,
    even after the code changes". Any new answer replaces the old one, so
    DENY (or ALLOW without *always*) ends a "don't ask again"."""
    if answer == ALWAYS:
        answer, always = ALLOW, True
    if answer not in (ALLOW, DENY):
        raise ValueError(answer)
    data = _read()
    projects = data.setdefault("projects", {})
    entry = projects.setdefault(project_key(project_dir), {})
    entry[plugin_id] = {
        "decision": answer,
        "fingerprint": fingerprint,
        "name": name,
        "when": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    if answer == ALLOW and always:
        entry[plugin_id]["always"] = True
    _write(data)


def forget(project_dir: str, plugin_id: str) -> None:
    """Drop the answer, so the user is asked again next time."""
    data = _read()
    entry = data.get("projects", {}).get(project_key(project_dir), {})
    if plugin_id in entry:
        del entry[plugin_id]
        _write(data)
