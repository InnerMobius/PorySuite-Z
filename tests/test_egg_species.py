"""The optional Egg Species table (core/egg_species.py).

Everything runs on copies of the read-only vanilla reference in the test's
temp folder. Vanilla must keep stock breeding untouched; the table is only
used when a project has it, and edits to it change only the edited entry.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _species_json_helpers as H  # noqa: E402
from core import egg_species as es  # noqa: E402
from core import family_analysis as fa  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.family_config import (FamilyConfig, FamilyNetwork,  # noqa: E402
                                network_from_manager)


@pytest.fixture(scope="module")
def vanilla(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("egg") / "proj")
    m = H.load_manager(root)
    net = network_from_manager(m, FamilyConfig())
    return root, m, net


def _copy(root, tmp_path):
    dst = str(tmp_path / "copy")
    os.makedirs(os.path.join(dst, "src", "data", "pokemon"))
    shutil.copyfile(os.path.join(root, "src", "daycare.c"),
                    os.path.join(dst, "src", "daycare.c"))
    return dst


def _read(path):
    with open(path, "rb") as fh:
        return fh.read()


# ── detection: vanilla keeps stock breeding ─────────────────────────────────

def test_vanilla_uses_stock_breeding_and_needs_nothing(vanilla):
    root, m, _net = vanilla
    st = es.status(root)
    assert st.state == es.NOT_INSTALLED and not st.active
    rules = fa.read_engine_rules(root, sj.ProjectFacts(root),
                                 m.get_pokemon_moves())
    assert rules.egg_table is None and rules.egg_walk
    model = es.EggSpeciesModel()
    model.load(root)
    assert not model.editable and model.egg_species("SPECIES_IVYSAUR") == \
        "SPECIES_IVYSAUR"
    assert model.flush() == []


def test_a_changed_get_egg_species_is_left_alone(vanilla, tmp_path):
    root, _m, _net = vanilla
    dst = _copy(root, tmp_path)
    path = os.path.join(dst, "src", "daycare.c")
    text = _read(path).decode().replace("int i, j, k;", "int i, j, k; // x")
    open(path, "w", encoding="utf-8", newline="").write(text)
    assert es.status(dst).state == es.NOT_APPLICABLE
    with pytest.raises(es.EggPatchError):
        es.install(dst, {})
    assert _read(path).decode() == text
    assert not os.path.exists(os.path.join(dst, *es.TABLE_REL))


# ── install / remove ────────────────────────────────────────────────────────

def test_install_changes_only_get_egg_species_and_remove_restores(
        vanilla, tmp_path):
    root, _m, _net = vanilla
    dst = _copy(root, tmp_path)
    path = os.path.join(dst, "src", "daycare.c")
    before = _read(path)
    es.install(dst, {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR"})
    after = _read(path).decode()
    assert es.status(dst).state == es.INSTALLED
    assert es.STOCK_FUNCTION not in after and es.PATCHED_FUNCTION in after
    assert after.count(es.INCLUDE_LINE) == 1
    # Everything outside the function and the include line is unchanged.
    rebuilt = (after.replace(es.PATCHED_FUNCTION, es.STOCK_FUNCTION)
               .replace(es.INCLUDE_LINE + f" // {es.SIGNATURE}\n", ""))
    assert rebuilt.encode() == before
    table = es.EggTable.load(dst)
    assert table.mapping() == {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR"}
    # The rest of breeding is untouched: the callers are the same.
    for name in ("DetermineEggSpeciesAndParentSlots", "BuildEggMoveset",
                 "InheritIVs", "GetBoxMonGender"):
        assert after.count(name) == before.decode().count(name)
    es.remove(dst)
    assert _read(path) == before
    assert os.path.isfile(os.path.join(dst, *es.TABLE_REL))   # data kept
    assert es.status(dst).state == es.NOT_INSTALLED


def test_install_keeps_crlf_and_an_existing_table(vanilla, tmp_path):
    root, _m, _net = vanilla
    dst = _copy(root, tmp_path)
    path = os.path.join(dst, "src", "daycare.c")
    crlf = _read(path).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    open(path, "wb").write(crlf)
    tpath = os.path.join(dst, *es.TABLE_REL)
    mine = es.table_text({"SPECIES_RAICHU": "SPECIES_PICHU"})
    open(tpath, "w", encoding="utf-8", newline="").write(mine)
    es.install(dst, {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR"})
    assert open(tpath, encoding="utf-8", newline="").read() == mine
    after = _read(path)
    assert b"\r\n" in after and b"\n" not in after.replace(b"\r\n", b"")
    es.remove(dst)
    assert _read(path) == crlf


# ── the table file ──────────────────────────────────────────────────────────

_TABLE = (
    "// mine\r\n"
    "const u16 gEggSpeciesTable[NUM_SPECIES] =\r\n"
    "{\r\n"
    "    [SPECIES_IVYSAUR] = SPECIES_BULBASAUR, // keep this note\r\n"
    "#if MY_OPTION\r\n"
    "    [SPECIES_PIKACHU]   = SPECIES_PICHU,\r\n"
    "#endif\r\n"
    "    [SPECIES_RAICHU] = MY_MACRO,\r\n"
    "};\r\n")


def test_table_round_trips_and_edits_one_line():
    t = es.EggTable(_TABLE)
    assert t.text() == _TABLE and not t.changed()
    assert t.mapping() == {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR",
                           "SPECIES_PIKACHU": "SPECIES_PICHU",
                           "SPECIES_RAICHU": "MY_MACRO"}
    assert not t.set("SPECIES_IVYSAUR", "SPECIES_BULBASAUR")
    assert t.set("SPECIES_IVYSAUR", "SPECIES_VENUSAUR")
    new = t.text()
    assert new == _TABLE.replace("= SPECIES_BULBASAUR, // keep",
                                 "= SPECIES_VENUSAUR, // keep")
    # Adding goes before "};", removing deletes only that entry.
    assert t.set("SPECIES_GLOOM", "SPECIES_ODDISH")
    assert t.set("SPECIES_RAICHU", "SPECIES_RAICHU")
    lines = t.text().split("\r\n")
    assert "    [SPECIES_GLOOM] = SPECIES_ODDISH," in lines
    assert not any("SPECIES_RAICHU" in ln for ln in lines)
    assert "#if MY_OPTION" in lines and lines[-2] == "};"


def test_model_saves_nothing_without_edits_and_refuses_stale_files(
        vanilla, tmp_path):
    root, _m, _net = vanilla
    dst = _copy(root, tmp_path)
    es.install(dst, {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR"})
    tpath = os.path.join(dst, *es.TABLE_REL)
    before = _read(tpath)
    model = es.EggSpeciesModel()
    model.load(dst)
    assert model.editable and model.flush() == [] and _read(tpath) == before
    model.set("SPECIES_VENUSAUR", "SPECIES_BULBASAUR")
    # Someone else changed the file: the save refuses and keeps the edit.
    open(tpath, "ab").write(b"// changed elsewhere\n")
    problems = model.flush()
    assert problems and "changed on disk" in problems[0]
    assert model.dirty() and model.egg_species("SPECIES_VENUSAUR") == \
        "SPECIES_BULBASAUR"
    model.load(dst)
    model.set("SPECIES_VENUSAUR", "SPECIES_BULBASAUR")
    assert model.flush() == []
    assert es.EggTable.load(dst).get("SPECIES_VENUSAUR") == \
        "SPECIES_BULBASAUR"


def test_the_patched_engine_function_compiles_and_reads_the_table(
        vanilla, tmp_path):
    """The real patched GetEggSpecies and a generated table, compiled with
    the PC's C compiler: species with an entry hatch as it, others as
    themselves."""
    import _egg_runtime as er
    cc = er.compiler()
    if cc is None:
        pytest.skip("no C compiler on this machine")
    root, _m, _net = vanilla
    dst = _copy(root, tmp_path)
    # SPECIES_EXTRA is numbered above the others, as projects do for
    # forms and extra species past NUM_SPECIES: the table grows to fit it.
    es.install(dst, {"SPECIES_IVYSAUR": "SPECIES_BULBASAUR",
                     "SPECIES_VENUSAUR": "SPECIES_BULBASAUR",
                     "SPECIES_EXTRA": "SPECIES_IVYSAUR"})
    func = er.function_source(open(os.path.join(dst, "src", "daycare.c"),
                                   encoding="utf-8").read())
    table = open(os.path.join(dst, *es.TABLE_REL), encoding="utf-8").read()
    src = ("#include <stdio.h>\ntypedef unsigned short u16;\n"
           "#define ARRAY_COUNT(a) (sizeof(a) / sizeof((a)[0]))\n"
           "#define SPECIES_NONE 0\n"
           "#define SPECIES_BULBASAUR 1\n#define SPECIES_IVYSAUR 2\n"
           "#define SPECIES_VENUSAUR 3\n#define SPECIES_EXTRA 9\n"
           + table + func +
           "\nint main(void){int i;for(i=0;i<12;i++)"
           "printf(\"%d \",GetEggSpecies(i));return 0;}\n")
    c = tmp_path / "t.c"
    c.write_text(src, encoding="utf-8")
    exe = tmp_path / "t.exe"
    subprocess.run([cc, "-Wall", "-Werror", "-o", str(exe), str(c)],
                   check=True, capture_output=True)
    out = subprocess.run([str(exe)], capture_output=True, text=True,
                         check=True).stdout.split()
    assert out == ["0", "1", "1", "1", "4", "5", "6", "7", "8", "2", "10",
                   "11"]


# ── starting mappings from the Evo Family stages ───────────────────────────

def test_starting_mappings_follow_the_family_stages(vanilla):
    _root, _m, net = vanilla
    start = es.starting_mappings(net)
    mp = start.mapping
    assert mp["SPECIES_IVYSAUR"] == mp["SPECIES_VENUSAUR"] == \
        "SPECIES_BULBASAUR"
    assert "SPECIES_BULBASAUR" not in mp
    # A split evolution maps every branch to the one first stage.
    for sp in ("SPECIES_GLOOM", "SPECIES_VILEPLUME", "SPECIES_BELLOSSOM"):
        assert mp[sp] == "SPECIES_ODDISH"
    for sp in ("SPECIES_VAPOREON", "SPECIES_JOLTEON", "SPECIES_ESPEON"):
        assert mp[sp] == "SPECIES_EEVEE"
    # Vanilla's baby stages are the first stage.
    assert mp["SPECIES_PIKACHU"] == "SPECIES_PICHU"
    assert start.ambiguous == []


def test_starting_mappings_respect_groups_exclusions_and_loops(vanilla):
    _root, _m, net = vanilla
    rows = {s: list(r) for s, r in net.evolution_rows.items()}
    # Devolution rows (one item, used the same way down the whole line)
    # never join or remap a family.
    rows["SPECIES_VENUSAUR"] = [{"method": "EVO_ITEM", "param": "ITEM_X",
                                 "targetSpecies": "SPECIES_IVYSAUR"}]
    rows["SPECIES_IVYSAUR"] = list(rows["SPECIES_IVYSAUR"]) + [
        {"method": "EVO_ITEM", "param": "ITEM_X",
         "targetSpecies": "SPECIES_BULBASAUR"}]
    # A circular transformation between two separate families.
    rows["SPECIES_CHARMANDER"] = list(rows.get("SPECIES_CHARMANDER", [])) + [
        {"method": "EVO_ITEM", "param": "ITEM_Y",
         "targetSpecies": "SPECIES_SQUIRTLE"}]
    rows["SPECIES_SQUIRTLE"] = list(rows.get("SPECIES_SQUIRTLE", [])) + [
        {"method": "EVO_ITEM", "param": "ITEM_Y",
         "targetSpecies": "SPECIES_CHARMANDER"}]
    names = {s: net.display(s) for s in net.species}
    joined = FamilyNetwork(net.species, rows, FamilyConfig(), names)
    start = es.starting_mappings(joined)
    assert joined.link("SPECIES_VENUSAUR", "SPECIES_IVYSAUR").kind == \
        "devolution"
    assert start.mapping["SPECIES_VENUSAUR"] == "SPECIES_BULBASAUR"
    fam = joined.family_of("SPECIES_CHARMANDER")
    assert "SPECIES_SQUIRTLE" in fam.members
    flagged = {f.key: why for f, _firsts, why in start.ambiguous}
    assert "circular" in flagged[fam.key]
    assert "SPECIES_CHARMELEON" not in start.mapping
    # Stages set by hand are trusted: no flag, everything maps to stage 1.
    staged = FamilyConfig({"stages": {"SPECIES_CHARMANDER": 0,
                                      "SPECIES_SQUIRTLE": 0}})
    two = es.starting_mappings(FamilyNetwork(net.species, rows, staged,
                                             names))
    fam2 = [f for f, _x, why in two.ambiguous]
    assert [f.key for f in fam2] == [fam.key]
    assert "more than one first stage" in two.ambiguous[0][2]
    # Excluding the cross-family links splits them again.
    cfg = FamilyConfig({"excluded_links": [
        ["SPECIES_CHARMANDER", "SPECIES_SQUIRTLE"],
        ["SPECIES_SQUIRTLE", "SPECIES_CHARMANDER"]]})
    apart = es.starting_mappings(FamilyNetwork(net.species, rows, cfg,
                                               names))
    assert apart.ambiguous == []
    assert apart.mapping["SPECIES_CHARIZARD"] == "SPECIES_CHARMANDER"
    assert apart.mapping["SPECIES_BLASTOISE"] == "SPECIES_SQUIRTLE"


# ── species JSON and analysis ───────────────────────────────────────────────

def test_species_json_exports_and_imports_egg_species_only_when_supported(
        vanilla, tmp_path):
    root, m, _net = vanilla
    doc = sj.export_species(m, root, ["SPECIES_IVYSAUR"])
    rec = doc["species"]["SPECIES_IVYSAUR"]
    assert "egg_species" not in rec
    assert "egg_species" in doc.get("unsupported", {})

    # A copy of the project with the table installed.
    dst = H.make_project(tmp_path / "with_table")
    es.install(dst, {"SPECIES_VENUSAUR": "SPECIES_BULBASAUR"})
    m2 = H.load_manager(dst)
    model = es.EggSpeciesModel()
    model.load(dst)
    es.attach(m2, model)
    doc = sj.export_species(m2, dst, ["SPECIES_IVYSAUR", "SPECIES_VENUSAUR"])
    assert doc["species"]["SPECIES_IVYSAUR"]["egg_species"] == \
        "SPECIES_IVYSAUR"
    assert doc["species"]["SPECIES_VENUSAUR"]["egg_species"] == \
        "SPECIES_BULBASAUR"
    doc["species"]["SPECIES_IVYSAUR"]["egg_species"] = "SPECIES_BULBASAUR"
    plan = sj.plan_import(m2, dst, doc)
    assert plan.ok, plan.errors
    changed = [c for c in plan.changes if c.group == "egg_species"]
    assert [(c.species, c.after) for c in changed] == [
        ("SPECIES_IVYSAUR", "SPECIES_BULBASAUR")]
    sj.apply_import(m2, dst, plan)
    assert model.egg_species("SPECIES_IVYSAUR") == "SPECIES_BULBASAUR"
    assert model.egg_species("SPECIES_VENUSAUR") == "SPECIES_BULBASAUR"
    bad = sj.plan_import(m2, dst, {**doc, "species": {"SPECIES_IVYSAUR": {
        **doc["species"]["SPECIES_IVYSAUR"],
        "egg_species": "SPECIES_NOT_REAL"}}})
    assert not bad.ok


def test_analysis_reads_the_table_and_flags_missing_entries(tmp_path):
    dst = H.make_project(tmp_path / "with_table")
    es.install(dst, {"SPECIES_VENUSAUR": "SPECIES_BULBASAUR",
                     "SPECIES_GLOOM": "SPECIES_VILEPLUME"})
    m = H.load_manager(dst)
    facts = sj.ProjectFacts(dst)
    rules = fa.read_engine_rules(dst, facts, m.get_pokemon_moves())
    assert rules.egg_table == {"SPECIES_VENUSAUR": "SPECIES_BULBASAUR",
                               "SPECIES_GLOOM": "SPECIES_VILEPLUME"}
    assert not rules.egg_walk
    net = network_from_manager(m, FamilyConfig())
    assert fa.egg_species("SPECIES_IVYSAUR", net, rules) == "SPECIES_IVYSAUR"
    groups = sj.current_groups(m, dst, net.species, facts=facts)
    an = fa.Analyzer(net, groups, m.get_pokemon_moves(), rules)
    found = an.analyse_family(net.family_of("SPECIES_BULBASAUR"))
    codes = {(f.species, f.code) for f in found}
    assert ("SPECIES_IVYSAUR", "egg_table_missing") in codes
    assert not any(c[0] == "SPECIES_VENUSAUR" and c[1].startswith("egg_table")
                   for c in codes)
    found = an.analyse_family(net.family_of("SPECIES_ODDISH"))
    choice = [f for f in found if f.code == "egg_table_choice"]
    assert [f.species for f in choice] == ["SPECIES_GLOOM"]
    assert choice[0].severity == fa.SEV_ADVICE
