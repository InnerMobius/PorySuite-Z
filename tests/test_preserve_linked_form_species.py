"""Loading species.json never drops a species that is only LINKED as a form.

``form_species_tables.h`` can list an existing species (one with its own dex
entry) as an alternate form of another. The header parse keeps it top-level
and only references it under the base with ``"linked": True``. The cached
load then treated every member of a base's ``forms`` as a form that had
"leaked in as a top-level species" and popped it, so the linked species and
everything the user had saved for it vanished from the loaded data (and from
species.json on the next save). A created form (``SPECIES_<BASE>_<SUFFIX>``)
that leaked in is still dropped.
"""
import json
import os
import sys
import types

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

qt_module = types.ModuleType("PyQt6")
qt_core = types.ModuleType("PyQt6.QtCore")
qt_gui = types.ModuleType("PyQt6.QtGui")
qt_core.pyqtSignal = lambda *a, **k: None
qt_gui.QImage = type("QImage", (), {})
qt_gui.QPixmap = type("QPixmap", (), {})
qt_module.QtCore = qt_core
qt_module.QtGui = qt_gui
sys.modules.setdefault("PyQt6", qt_module)
sys.modules.setdefault("PyQt6.QtCore", qt_core)
sys.modules.setdefault("PyQt6.QtGui", qt_gui)

import core.pokemon_data_extractor as pde  # noqa: E402


def test_linked_species_survives_cached_load(tmp_path, monkeypatch):
    si = {"types": ["TYPE_NORMAL", "TYPE_NORMAL"], "genderRatio": 127}
    cached = {
        "SPECIES_RATTATA": {"species_info": dict(si), "name": "Rattata"},
        "SPECIES_RATICATE": {"species_info": dict(si), "name": "Raticate",
                             "CUSTOM_user_field": 7},
        "SPECIES_RATTATA_CUSTOM": {"species_info": dict(si)},
    }
    jpath = tmp_path / "src" / "data" / "species.json"
    jpath.parent.mkdir(parents=True)
    jpath.write_text(json.dumps(cached), encoding="utf-8")

    header = {
        "SPECIES_RATTATA": {"species_info": dict(si), "forms": {
            "SPECIES_RATTATA_CUSTOM": {"species_info": dict(si)},
            "SPECIES_RATICATE": {"species_info": dict(si), "linked": True},
        }},
        "SPECIES_RATICATE": {"species_info": dict(si)},
    }
    monkeypatch.setattr(pde.SpeciesDataExtractor, "_parse_header_data",
                        lambda self: header)
    ext = pde.SpeciesDataExtractor({"dir": str(tmp_path), "project_name": "t"},
                                   "species.json")
    data = ext.extract_data()

    assert "SPECIES_RATICATE" in data
    assert data["SPECIES_RATICATE"]["CUSTOM_user_field"] == 7
    # A created form that leaked in as a top-level entry is still moved out.
    assert "SPECIES_RATTATA_CUSTOM" not in data
    assert "SPECIES_RATTATA_CUSTOM" in data["SPECIES_RATTATA"]["forms"]
