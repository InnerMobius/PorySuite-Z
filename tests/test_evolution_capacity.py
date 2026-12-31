"""Evolutions per species (EVOS_PER_MON): core/evolution_capacity.py, its
Engine Patches window, and the editor and species JSON following the
project's own value.

Runs on COPIES of the read-only vanilla reference (stock value 5).
"""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication  # noqa: E402

import _species_json_helpers as H  # noqa: E402
from core import evolution_capacity as ec  # noqa: E402
from core import species_json as sj  # noqa: E402

_APP = QApplication.instance() or QApplication([])


@pytest.fixture
def root(tmp_path):
    return H.make_project(tmp_path / "proj")


def _header(root):
    return os.path.join(root, ec.HEADER)


def test_reads_the_project_and_audits_the_engine(root):
    assert ec.read_capacity(root) == 5
    top, who = ec.most_used(root)
    assert top == 5 and who == ["SPECIES_EEVEE"]
    assert ec.entry_size(root) == 8      # three u16, rounded up to 4 bytes
    assert ec.table_rows(root) == 412                # NUM_SPECIES
    assert ec.rom_cost(root, 24) == 19 * 8 * 412
    found = ec.audit(root, 24)
    assert not found.blocking
    where = {(f.path, f.severity) for f in found.findings}
    assert ("src/pokemon.c", ec.SEV_OK) in where
    # The whole vanilla engine (read only): every reader follows a new
    # value; Shedinja's fixed [0]/[1] are fine; Wurmple's personality check
    # (<= 4) is not mistaken for a loop bound.
    import _project_mirror as pm
    ref = pm.VANILLA
    if os.path.isfile(os.path.join(ref, ec.HEADER)):
        full = ec.audit(ref, 24)
        assert not full.blocking
        assert any(f.path == "src/evolution_scene.c" for f in full.findings)
        assert all("written-out" not in f.note for f in full.findings)


def test_set_capacity_changes_only_the_number(root):
    before = H.tree_hashes(root)
    raw = open(_header(root), "rb").read()
    msg = ec.set_capacity(root, 24)
    assert "now 24 (was 5)" in msg and "RAM and save files" in msg
    after = open(_header(root), "rb").read()
    assert after == raw.replace(b"#define EVOS_PER_MON 5",
                                b"#define EVOS_PER_MON 24", 1)
    changed = {k for k, v in H.tree_hashes(root).items() if before.get(k) != v}
    assert changed == {ec.HEADER}
    assert ec.read_capacity(root) == 24
    assert "already 24" in ec.set_capacity(root, 24)


def test_crlf_and_comments_survive(root):
    path = _header(root)
    raw = open(path, "rb").read().replace(b"\r\n", b"\n")
    raw = raw.replace(b"#define EVOS_PER_MON 5",
                      b"#define EVOS_PER_MON 5 // per species")
    open(path, "wb").write(raw.replace(b"\n", b"\r\n"))
    ec.set_capacity(root, 12)
    out = open(path, "rb").read()
    assert b"#define EVOS_PER_MON 12 // per species\r\n" in out
    assert b"\n" not in out.replace(b"\r\n", b"")


def test_refusals_write_nothing(root):
    raw = open(_header(root), "rb").read()
    with pytest.raises(ec.CapacityError, match="SPECIES_EEVEE"):
        ec.set_capacity(root, 4)                  # would drop an evolution
    with pytest.raises(ec.CapacityError):
        ec.set_capacity(root, 0)
    # Engine code with a written-out bound blocks the change.
    extra = os.path.join(root, "src", "extra_evo.c")
    open(extra, "w").write(
        "u16 Peek(u16 s)\n{\n    u8 i;\n    for (i = 0; i < 5; i++)\n"
        "        if (gEvolutionTable[s][i].method) return 1;\n    return 0;\n}\n"
        "extern const struct Evolution gEvolutionTable[][5];\n")
    found = ec.audit(root, 24)
    notes = " ".join(f.note for f in found.blocking)
    assert "written-out number 5" in notes and "its own size 5" in notes
    with pytest.raises(ec.CapacityError, match="extra_evo.c"):
        ec.set_capacity(root, 24)
    assert open(_header(root), "rb").read() == raw
    os.remove(extra)
    # A fixed index past the new size.
    open(extra, "w").write("u16 F(u16 s) { return "
                           "gEvolutionTable[s][9].targetSpecies; }\n")
    assert ec.audit(root, 8).blocking and not ec.audit(root, 10).blocking


def test_project_without_the_constant(tmp_path):
    assert ec.read_capacity(str(tmp_path)) is None
    with pytest.raises(ec.CapacityError, match="no EVOS_PER_MON"):
        ec.set_capacity(str(tmp_path), 10)
    from core import engine_patches as ep
    st = ep.scan_all(str(tmp_path))["evolution_capacity"]
    assert st.state == ep.NOT_APPLICABLE


def test_engine_patches_status(root):
    from core import engine_patches as ep
    st = ep.scan_all(root)["evolution_capacity"]
    assert st.state == ep.NOT_INSTALLED and "Room for 5" in st.detail
    ec.set_capacity(root, 24)
    st = ep.scan_all(root)["evolution_capacity"]
    assert st.state == ep.INSTALLED and "Room for 24" in st.detail


def _seventeen():
    targets = ["SPECIES_VAPOREON", "SPECIES_JOLTEON", "SPECIES_FLAREON",
               "SPECIES_ESPEON", "SPECIES_UMBREON"]
    rows = []
    for i in range(17):
        rows.append({"method": "EVO_LEVEL", "param": 10 + i,
                     "targetSpecies": targets[i % 5]})
    return rows


def test_json_validation_and_save_follow_the_project_limit(root):
    m = H.load_manager(root)
    doc = sj.export_species(m, root, ["SPECIES_EEVEE"])
    old = list(doc["species"]["SPECIES_EEVEE"]["evolutions"])
    rows = old + _seventeen()[len(old):]
    assert rows[:len(old)] == old                 # existing ones first, kept
    doc["species"]["SPECIES_EEVEE"]["evolutions"] = rows
    plan = sj.plan_import(m, root, doc)
    assert not plan.ok
    assert any("room for 5 (EVOS_PER_MON)" in p.text() for p in plan.errors)
    ec.set_capacity(root, 24)
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    sj.apply_import(m, root, plan)
    # The real File > Save writers, then a fresh load from disk.
    w, MW = H.save_window(root, m)
    H.run_save(w, MW)
    text = open(os.path.join(root, ec.TABLE_FILE), encoding="utf-8").read()
    assert "gEvolutionTable[NUM_SPECIES][EVOS_PER_MON]" in text
    assert ec.evolution_counts(root)["SPECIES_EEVEE"] == 17
    again = H.load_manager(root)
    assert again.get_evolutions("SPECIES_EEVEE") == rows
    assert again.get_evolutions("SPECIES_BULBASAUR") == \
        m.get_evolutions("SPECIES_BULBASAUR")
    # And no longer room to lower it below 17.
    with pytest.raises(ec.CapacityError, match="17 evolutions"):
        ec.set_capacity(root, 16)


def test_editor_limit_is_read_fresh_with_a_stock_fallback(root):
    import types
    import ui.mainwindow as mw
    w = types.SimpleNamespace(project_info={"dir": root})
    assert mw.MainWindow._evos_per_mon(w) == 5
    ec.set_capacity(root, 24)
    assert mw.MainWindow._evos_per_mon(w) == 24       # no stale cache
    w.project_info = {"dir": os.path.join(root, "missing")}
    assert mw.MainWindow._evos_per_mon(w) == ec.VANILLA_CAPACITY


def test_capacity_window(root, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    from ui.dialogs.evolution_capacity_dialog import EvolutionCapacityDialog
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    dlg = EvolutionCapacityDialog(None, root)
    assert dlg.spin.minimum() == 5 and dlg.spin.value() == 5
    assert not dlg.change_btn.isEnabled()          # nothing to change yet
    assert dlg.table.rowCount() > 0
    dlg.spin.setValue(24)
    assert dlg.cost.text().startswith("+62,624")
    assert dlg.change_btn.isEnabled()
    assert "follow a new value" in dlg.summary.text()
    dlg._change()
    assert dlg.changed and ec.read_capacity(root) == 24
