"""Project plugins: editors that live inside a game project, not in PorySuite-Z.

A project can carry its own editor pages in ``<project>/porysuite_plugins/``.
They are versioned with that project, never shipped with PorySuite-Z, and
never run until the user has approved them for that project.

    api.py        what a plugin may use (PLUGIN_API_VERSION, PluginContext)
    manifest.py   reading and checking a plugin's plugin.json
    discovery.py  finding plugins in a project
    trust.py      the per-project approval store (an app-owned file)
    manager.py    loading, saving, unloading

The Qt side (pages, toolbar buttons, the approval dialog) is
``ui/project_plugin_host.py``. Developer guide: ``docs/PROJECT_PLUGINS.md``.

Not to be confused with the old "FireRed plugin" metadata in ``core/__init__``,
which describes the game base and has nothing to do with this.
"""

from core.project_plugins.api import PLUGIN_API_VERSION, PLUGINS_DIR_NAME  # noqa: F401
