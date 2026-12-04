"""Finding a project's plugins.

Every immediate subfolder of ``<project>/porysuite_plugins/`` that holds a
plugin.json is one plugin. Nothing is imported or run here. A project without
that folder simply has no plugins.
"""

from __future__ import annotations

import hashlib
import os
from typing import List

from core.project_plugins.api import MANIFEST_NAME, PLUGINS_DIR_NAME
from core.project_plugins.manifest import PluginManifest, read_manifest

#: Files whose contents decide what a plugin does: its Python code, plus the
#: manifest. A change to any of them changes the fingerprint and asks for
#: approval again. Data files the plugin writes for itself (its own .json
#: notes, say) are left out, so saving in the editor never voids approval.
_CODE_SUFFIXES = (".py",)
_SKIP_DIRS = {"__pycache__", ".git"}

_SEP = bytes(1)                      # a zero byte between hashed parts
_CRLF, _LF = bytes([13, 10]), bytes([10])


def plugins_dir(project_dir: str) -> str:
    return os.path.join(project_dir, PLUGINS_DIR_NAME)


def discover(project_dir: str) -> List[PluginManifest]:
    """Every plugin folder in the project, sorted by folder name."""
    root = plugins_dir(project_dir)
    if not project_dir or not os.path.isdir(root):
        return []
    found = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    for name in names:
        folder = os.path.join(root, name)
        if name.startswith(".") or name in _SKIP_DIRS:
            continue
        if os.path.isdir(folder) and os.path.isfile(
                os.path.join(folder, MANIFEST_NAME)):
            found.append(read_manifest(folder))
    return found


def _hash_file(h, label: str, path: str) -> None:
    h.update(label.encode("utf-8") + _SEP)
    try:
        with open(path, "rb") as f:
            # Line endings do not change behaviour; a checkout that converts
            # them must not void the approval.
            h.update(f.read().replace(_CRLF, _LF))
    except OSError:
        h.update(b"<missing>")
    h.update(_SEP)


def fingerprint(folder: str, project_dir: str = "",
                extra: tuple = ()) -> str:
    """sha256 over the plugin's Python files and its plugin.json, plus any
    project files the manifest lists in ``uses_project_code`` (*extra*,
    relative to *project_dir*).

    The approval is tied to this, so a plugin whose code changed (a pull, a
    teammate's edit) is not run on the strength of an older approval.
    """
    h = hashlib.sha256()
    for rel in sorted(extra):
        _hash_file(h, "project:" + rel.replace(os.sep, "/"),
                   os.path.join(project_dir, rel))
    for dirpath, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
        for fn in sorted(files):
            if not (fn.lower().endswith(_CODE_SUFFIXES)
                    or (dirpath == folder and fn == MANIFEST_NAME)):
                continue
            path = os.path.join(dirpath, fn)
            _hash_file(h, os.path.relpath(path, folder).replace(os.sep, "/"),
                       path)
    return h.hexdigest()
