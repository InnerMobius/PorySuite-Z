"""A species rename never destroys data it was not asked to change.

Three losses in ``RefactorService``:

* an existing ``rename_history.json`` that failed to parse was silently
  replaced by a file holding only the newest rename;
* ``_rename_in_json`` moved the renamed species to the END of species.json and
  stamped the base's new name onto every form, including forms with a name of
  their own;
* when the new graphics folder name already existed, the whole folder was
  deleted before the move, whatever it held.

Runs on a small project in ``tmp_path``.
"""
import json
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.refactor_service import RefactorService  # noqa: E402


def _svc(root):
    return RefactorService({"dir": str(root), "project_name": "t"})


def _species_json(root):
    data = {
        "SPECIES_BULBASAUR": {
            "species_info": {"speciesName": "Bulbasaur"},
            "forms": {
                "SPECIES_BULBASAUR_CUSTOM_A": {"species_info": {"speciesName": "Bulbasaur"}},
                "SPECIES_BULBASAUR_CUSTOM_B": {"species_info": {"speciesName": "Odd Bulb"}},
            },
        },
        "SPECIES_IVYSAUR": {"species_info": {"speciesName": "Ivysaur"}},
    }
    path = root / "src" / "data" / "species.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def test_rename_keeps_position_and_own_form_names(tmp_path):
    path = _species_json(tmp_path)
    _svc(tmp_path)._rename_in_json(str(path), "SPECIES_BULBASAUR",
                                   "SPECIES_CUSTOMMON", "Custommon")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert list(data) == ["SPECIES_CUSTOMMON", "SPECIES_IVYSAUR"]
    forms = data["SPECIES_CUSTOMMON"]["forms"]
    assert forms["SPECIES_BULBASAUR_CUSTOM_A"]["species_info"]["speciesName"] == "Custommon"
    assert forms["SPECIES_BULBASAUR_CUSTOM_B"]["species_info"]["speciesName"] == "Odd Bulb"


def test_unreadable_history_is_kept(tmp_path):
    hist = tmp_path / "src" / "data" / "rename_history.json"
    hist.parent.mkdir(parents=True)
    broken = '{"species": [{"old": "SPECIES_A", "new": "SPECIES_B"}],,}'
    hist.write_text(broken, encoding="utf-8")
    svc = _svc(tmp_path)
    svc._record("species", "SPECIES_C", "SPECIES_D")
    kept = [p for p in hist.parent.iterdir() if p.name != "rename_history.json"]
    assert [p.read_text(encoding="utf-8") for p in kept] == [broken]
    assert json.loads(hist.read_text(encoding="utf-8")) == {
        "species": [{"old": "SPECIES_C", "new": "SPECIES_D"}]}


def test_existing_destination_folder_with_files_is_not_deleted(tmp_path):
    _species_json(tmp_path)
    gfx = tmp_path / "graphics" / "pokemon"
    (gfx / "bulbasaur").mkdir(parents=True)
    (gfx / "bulbasaur" / "front.png").write_bytes(b"old-art")
    (gfx / "custommon").mkdir()
    (gfx / "custommon" / "front.png").write_bytes(b"CUSTOM user art")
    svc = _svc(tmp_path)
    svc.rename_species("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON", "Custommon")
    assert (gfx / "custommon" / "front.png").read_bytes() == b"CUSTOM user art"
    assert (gfx / "bulbasaur" / "front.png").read_bytes() == b"old-art"


def test_destination_with_only_build_output_is_replaced(tmp_path):
    _species_json(tmp_path)
    gfx = tmp_path / "graphics" / "pokemon"
    (gfx / "bulbasaur").mkdir(parents=True)
    (gfx / "bulbasaur" / "front.png").write_bytes(b"old-art")
    (gfx / "custommon").mkdir()
    (gfx / "custommon" / "front.4bpp").write_bytes(b"stale")
    svc = _svc(tmp_path)
    svc.rename_species("SPECIES_BULBASAUR", "SPECIES_CUSTOMMON", "Custommon")
    assert (gfx / "custommon" / "front.png").read_bytes() == b"old-art"
    assert not (gfx / "bulbasaur").exists()
