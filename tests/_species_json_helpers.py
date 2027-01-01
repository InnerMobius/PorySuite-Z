"""Shared set-up for the species JSON export/import tests.

Every project used here is a COPY of the read-only vanilla reference, made in
the test's own temp folder. The reference is only read.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _project_mirror as pm  # noqa: E402

#: What the species editor, its writers and the JSON module read.
_COPY = ("include", os.path.join("src", "data"),
         os.path.join("src", "battle_main.c"),
         os.path.join("src", "battle_util.c"),
         os.path.join("src", "pokemon.c"),
         # The Family Balance analysis reads ability mechanics and the
         # breeding rules from these.
         os.path.join("src", "battle_script_commands.c"),
         os.path.join("src", "daycare.c"),
         os.path.join("src", "move_descriptions.c"), "charmap.txt")


def make_project(dst) -> str:
    """Copy the parts of the vanilla reference the species data uses into
    *dst* (inside the test's temp folder) and return it."""
    dst = str(dst)
    for rel in _COPY:
        src = os.path.join(pm.VANILLA, rel)
        out = os.path.join(dst, rel)
        if os.path.isdir(src):
            shutil.copytree(src, out, dirs_exist_ok=True)
        elif os.path.isfile(src):
            os.makedirs(os.path.dirname(out), exist_ok=True)
            shutil.copyfile(src, out)
    return dst


def load_manager(root):
    from core import create_data_manager
    return create_data_manager({"dir": str(root), "project_name": "proj",
                                "name": "proj"})


def data_snapshot(manager) -> dict:
    """Every plugin's data, serialised WITH key order (so a reordered key is
    a difference too)."""
    return {k: json.dumps(getattr(p, "data", None), ensure_ascii=False)
            for k, p in manager.data.items()}


def tree_hashes(root) -> dict:
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            p = os.path.join(dirpath, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, root)] = hashlib.sha256(
                    fh.read()).hexdigest()
    return out


def save_window(root, manager):
    """A stand-in for the Pokemon editor window carrying the REAL save
    writers' state: the data manager and the load baseline the writers diff
    against (what `_capture_plugin_signatures` takes after a load)."""
    import ui.mainwindow as mw
    MW = mw.MainWindow
    w = types.SimpleNamespace()
    w.project_info = {"dir": str(root)}
    w.source_data = manager
    w._write_failures = []
    w._log_save_diag = lambda *a, **k: None
    w._stable_default = MW._stable_default
    w._plugin_data_unchanged = lambda key: MW._plugin_data_unchanged(w, key)
    w._project_supports_innates = lambda: False
    w._report_description_conflicts = lambda c: w._write_failures.extend(c)
    MW._capture_plugin_signatures(w)
    return w, MW


def run_save(w, MW) -> dict:
    """The header and JSON writers File > Save runs for species data, in
    update_save's order. Returns each writer's result."""
    res = {
        "species_info": MW._write_species_info_header(w),
        "pokedex_entries": MW._write_pokedex_entries_header(w),
        "pokedex_text": MW._write_pokedex_text_header(w),
        "learnsets": MW._write_moves_headers(w),
    }
    for key in ("species_data", "pokedex", "pokemon_moves",
                "pokemon_evolutions"):
        plugin = w.source_data.data.get(key)
        if plugin is not None:
            plugin.save()
    w.source_data.data["pokemon_evolutions"].parse_to_c_code()
    return res


def edited(doc, mutate):
    """A deep copy of *doc* with *mutate(copy)* applied."""
    d = copy.deepcopy(doc)
    mutate(d)
    return d
