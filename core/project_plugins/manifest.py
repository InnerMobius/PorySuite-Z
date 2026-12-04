"""Reading and checking a plugin's plugin.json.

    {
      "id": "example.hello",          required: letters, digits, . _ -
      "name": "Hello Editor",          required: shown to the user
      "version": "1.0.0",              required: the plugin's own version
      "api_version": 1,                required: the contract it was written for
      "entry": "plugin.py",            optional (default plugin.py)
      "min_porysuite": "0.1.57b",      optional
      "max_porysuite": "0.9.0",        optional
      "author": "...",                 optional
      "description": "...",            optional
      "uses_project_code": ["tools/x.py"]   optional: other project files
                                       the plugin imports. They are part of
                                       what the user approves.
    }

Nothing here imports or runs plugin code. A manifest that cannot be read is
reported, never raised.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import List, Optional

from core.project_plugins.api import (
    MANIFEST_NAME, SUPPORTED_API_VERSIONS, parse_version)

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass
class PluginManifest:
    folder: str                       # absolute path of the plugin's folder
    id: str = ""
    name: str = ""
    version: str = ""
    api_version: object = None
    entry: str = "plugin.py"
    min_porysuite: str = ""
    max_porysuite: str = ""
    author: str = ""
    description: str = ""
    uses_project_code: tuple = ()
    #: Problems that stop the plugin from loading at all (bad or missing
    #: fields). Compatibility is judged separately by ``compatibility()``.
    errors: List[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return self.name or self.id or os.path.basename(self.folder)

    @property
    def entry_path(self) -> str:
        return os.path.join(self.folder, self.entry)

    def compatibility(self, app_version: str) -> Optional[str]:
        """None when this PorySuite-Z can load it, else the reason in words."""
        if self.api_version not in SUPPORTED_API_VERSIONS:
            have = ", ".join(str(v) for v in sorted(SUPPORTED_API_VERSIONS))
            return (f"it was written for plugin API version "
                    f"{self.api_version!r}; this PorySuite-Z supports "
                    f"version {have}")
        app = parse_version(app_version)
        if self.min_porysuite:
            lo = parse_version(self.min_porysuite)
            if lo is None:
                return f"min_porysuite {self.min_porysuite!r} is not a version"
            if app is not None and app < lo:
                return (f"it needs PorySuite-Z {self.min_porysuite} or newer; "
                        f"this is {app_version}")
        if self.max_porysuite:
            hi = parse_version(self.max_porysuite)
            if hi is None:
                return f"max_porysuite {self.max_porysuite!r} is not a version"
            if app is not None and app > hi:
                return (f"it supports PorySuite-Z up to {self.max_porysuite}; "
                        f"this is {app_version}")
        return None


def read_manifest(folder: str) -> PluginManifest:
    """Read ``folder/plugin.json``. Problems land in ``.errors``."""
    m = PluginManifest(folder=os.path.abspath(folder))
    path = os.path.join(folder, MANIFEST_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        m.errors.append(f"{MANIFEST_NAME} is missing")
        return m
    except (OSError, ValueError) as e:
        m.errors.append(f"{MANIFEST_NAME} could not be read: {e}")
        return m
    if not isinstance(data, dict):
        m.errors.append(f"{MANIFEST_NAME} must hold one JSON object")
        return m

    def text(key, required=False):
        v = data.get(key, "")
        if v is None:
            v = ""
        if not isinstance(v, str):
            m.errors.append(f'"{key}" must be text')
            return ""
        if required and not v.strip():
            m.errors.append(f'"{key}" is required')
        return v.strip()

    m.id = text("id", required=True)
    if m.id and not _ID_RE.match(m.id):
        m.errors.append('"id" may use only letters, digits, ".", "_" and "-"')
    m.name = text("name", required=True)
    m.version = text("version", required=True)
    m.author = text("author")
    m.description = text("description")
    m.min_porysuite = text("min_porysuite")
    m.max_porysuite = text("max_porysuite")
    entry = text("entry") or "plugin.py"
    # The entry must be a .py file inside the plugin's own folder.
    norm = os.path.normpath(entry)
    if (os.path.isabs(norm) or norm.startswith("..")
            or not norm.endswith(".py")):
        m.errors.append('"entry" must be a .py file inside the plugin folder')
    else:
        m.entry = norm
        if not os.path.isfile(m.entry_path):
            m.errors.append(f'the entry file "{entry}" does not exist')
    extra = data.get("uses_project_code", []) or []
    if not isinstance(extra, list) or not all(isinstance(x, str) for x in extra):
        m.errors.append('"uses_project_code" must be a list of file paths')
    else:
        clean = []
        for rel in extra:
            norm_rel = os.path.normpath(rel)
            if os.path.isabs(norm_rel) or norm_rel.startswith(".."):
                m.errors.append(f'"uses_project_code": {rel!r} must be a '
                                f'path inside the project')
            else:
                clean.append(norm_rel)
        m.uses_project_code = tuple(clean)
    if "api_version" not in data:
        m.errors.append('"api_version" is required')
    m.api_version = data.get("api_version")
    return m
