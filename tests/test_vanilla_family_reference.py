"""The bundled vanilla reference (core/vanilla_family_reference.json) and the
benchmarks derived from it (core/family_profiles.py).

* The bundled file must be exactly what the build script produces from the
  read-only vanilla reference copy (only READ here; the build runs in memory).
* Its stats and EV yields must agree with core/gen3_reference.py, which was
  generated independently from the decompilation's history.
* The headline benchmarks are pinned to the numbers recorded in
  docs/FAMILY_BALANCE_ASSISTANT_PLAN.md, so a change to the data or the
  maths shows up here.
"""
import importlib.util
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core import family_profiles as fp  # noqa: E402
from core.gen3_reference import GEN3_SPECIES  # noqa: E402
from tests._project_mirror import VANILLA  # noqa: E402


def _builder():
    path = os.path.join(_ROOT, "tools", "build_vanilla_family_reference.py")
    spec = importlib.util.spec_from_file_location("_vanilla_ref_build", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ref():
    return fp.load_vanilla_reference()


@pytest.fixture(scope="module")
def prof():
    return fp.vanilla_profiles()


# ── the bundled file ─────────────────────────────────────────────────────────

@pytest.mark.skipif(not os.path.isdir(VANILLA),
                    reason="vanilla reference copy not available")
def test_bundled_file_matches_a_fresh_build():
    b = _builder()
    fresh = b.dumps(b.build(VANILLA))
    with open(fp.REFERENCE_PATH, "r", encoding="utf-8") as fh:
        bundled = fh.read()
    assert fresh == bundled, (
        "core/vanilla_family_reference.json is out of date: rebuild it with "
        "tools/build_vanilla_family_reference.py")


def test_build_refuses_a_folder_that_is_not_a_project(tmp_path):
    b = _builder()
    with pytest.raises(b.ReferenceBuildError):
        b.build(str(tmp_path))


def test_gender_ratio_matches_the_editor_model_form():
    b = _builder()
    assert b.gender_ratio("PERCENT_FEMALE(50)") == (128, 50.0)
    assert b.gender_ratio("PERCENT_FEMALE(12.5)") == (32, 12.5)
    assert b.gender_ratio("MON_GENDERLESS") == (255, None)
    assert b.gender_ratio("MON_MALE") == (0, 0.0)
    assert b.gender_ratio("MON_FEMALE") == (254, 100.0)


def test_reference_agrees_with_the_independent_gen3_table(ref):
    # core/gen3_reference.py lists species in species-ID order.
    ours = list(ref.species.values())
    assert len(ours) == len(GEN3_SPECIES) == 386
    for mine, theirs in zip(ours, GEN3_SPECIES):
        assert mine.stats == theirs.stats, mine.const
        assert mine.ev_yield == theirs.evs, mine.const
        assert (ref.stage(mine.const) == theirs.stage), mine.const


def test_reference_content_spot_checks(ref):
    bulba = ref.species["SPECIES_BULBASAUR"]
    assert bulba.national_dex == 1 and bulba.bst == 318
    assert bulba.level_up[0] == (1, "MOVE_TACKLE")
    assert "MOVE_SOLAR_BEAM" in bulba.tmhm and "MOVE_CUT" in bulba.tmhm
    assert "MOVE_SWORDS_DANCE" in bulba.tutor
    assert "MOVE_PETAL_DANCE" in bulba.egg_moves
    assert bulba.evolutions == (("EVO_LEVEL", 16, "SPECIES_IVYSAUR"),)
    eevee = ref.species["SPECIES_EEVEE"]
    assert [t for _m, _p, t in eevee.evolutions] == [
        "SPECIES_JOLTEON", "SPECIES_VAPOREON", "SPECIES_FLAREON",
        "SPECIES_ESPEON", "SPECIES_UMBREON"]
    assert ref.species["SPECIES_DEOXYS"].national_dex == 386
    assert not any("OLD_UNOWN" in c for c in ref.species)
    assert ref.moves["MOVE_TACKLE"]["power"] == 35
    assert len(ref.moves) == 354


def test_engine_physical_split(ref):
    assert ref.is_physical_type("TYPE_STEEL") is True
    assert ref.is_physical_type("TYPE_FIRE") is False
    assert fp.is_physical_type("TYPE_X", ref.types) is None


def test_unknown_format_version_is_refused():
    with pytest.raises(ValueError):
        fp.VanillaReference({"format_version": 99})


# ── generic family structure ─────────────────────────────────────────────────

def test_family_helpers_handle_branches_and_loops():
    fwd = {"A": ["B"], "B": ["C", "D"], "X": ["Y"], "Y": ["X"]}
    comps = fp.family_components(["A", "B", "C", "D", "X", "Y", "S"], fwd)
    assert comps == [frozenset("ABCD"), frozenset("XY"), frozenset("S")]
    assert fp.assign_stages(["A", "B", "C", "D"], fwd) == {
        "A": 0, "B": 1, "C": 2, "D": 2}
    # A pure loop still terminates and gives every member a stage.
    assert fp.assign_stages(["X", "Y"], fwd) == {"X": 0, "Y": 1}


def test_family_structure(ref):
    assert len(ref.families) == 202 and len(ref.edges) == 184
    assert ref.stage_key("SPECIES_BULBASAUR") == "0/2"
    assert ref.stage_key("SPECIES_VENUSAUR") == "2/2"
    assert ref.stage_key("SPECIES_RAICHU") == "2/2"
    assert ref.stage_key("SPECIES_TAUROS") == "single"
    branching = sorted(ref.species[p].name for p, k in ref.children.items()
                       if len(k) > 1)
    assert branching == ["CLAMPERL", "EEVEE", "GLOOM", "NINCADA",
                         "POLIWHIRL", "SLOWPOKE", "TYROGUE", "WURMPLE"]
    assert not [c for c, p in ref.parents.items() if len(p) > 1]


# ── benchmarks (pinned to the research) ──────────────────────────────────────

def test_stat_benchmarks(prof):
    med = {k: d.median for k, d in prof.bst_by_stage.items()}
    assert med == {"0/1": 305, "0/2": 297.5, "1/1": 470.0, "1/2": 395,
                   "2/2": 500, "single": 460}
    assert round(prof.bst_ratio_by_method["level"].median, 2) == 1.46
    steps = {k: round(d.median, 2) for k, d in prof.bst_ratio_by_step.items()}
    assert steps == {"0->1 of 2": 1.53, "0->1 of 3": 1.31,
                     "1->2 of 3": 1.32}
    assert len({(a, b) for a, b, *_ in prof.stat_drops}) == 20
    assert prof.top_stat_kept == (131, 184)
    assert prof.bst_by_stage["1/1"].position(470) == "typical"
    assert prof.bst_by_stage["1/1"].position(700) == "above"


def test_family_property_invariants(prof):
    inv = {k: (v.same, v.total) for k, v in prof.invariants.items()}
    assert inv["growth_rate"] == (184, 184)
    assert inv["egg_cycles"] == (184, 184)
    assert inv["gender_ratio"] == (182, 184)
    assert inv["egg_groups"] == (170, 184)
    assert inv["friendship"] == (183, 184)
    assert inv["types"] == (146, 184)
    assert inv["abilities"] == (143, 184)
    assert ("SPECIES_EEVEE", "SPECIES_UMBREON") in \
        prof.invariants["friendship"].exceptions
    assert prof.types_share_one == 178


def test_yield_benchmarks(prof):
    assert {k: d.median for k, d in prof.catch_rate_by_stage.items()} == {
        "0/1": 190, "0/2": 195.0, "1/1": 60.0, "1/2": 120, "2/2": 45,
        "single": 45}
    assert dict(prof.ev_total_by_stage["0/2"]) == {1: 42}
    assert dict(prof.ev_total_by_stage["2/2"]) == {3: 45}
    assert dict(prof.ev_total_by_stage["1/2"]) == {2: 43}
    assert round(prof.exp_yield_ratio.median, 2) == 1.76
    assert round(prof.exp_yield_fit[2], 2) == 0.90


def test_learnset_benchmarks(prof):
    assert dict(prof.pattern_counts) == {
        "progressive": 114, "identical": 26, "restricted": 19,
        "metamorphic": 16, "parallel": 9}
    assert round(prof.delay_factor.median, 2) == 1.53
    assert prof.delay_factor.n == 434
    assert prof.kept_share.median == 1.0
    assert prof.level1_count[4] == 101
    assert round(prof.level1_from_parent_share, 2) == 0.91
    assert len(prof.metamorphic_species) == 15


def test_learnset_patterns_of_known_evolutions(prof, ref):
    by_pair = {(le.edge.parent, le.edge.child): le.pattern
               for le in prof.learnset_edges}
    assert by_pair[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")] == "progressive"
    assert by_pair[("SPECIES_PIKACHU", "SPECIES_RAICHU")] == "restricted"
    assert by_pair[("SPECIES_CLEFAIRY", "SPECIES_CLEFABLE")] == "restricted"
    assert by_pair[("SPECIES_EEVEE", "SPECIES_JOLTEON")] == "parallel"
    assert by_pair[("SPECIES_TYROGUE", "SPECIES_HITMONLEE")] == "metamorphic"
    assert by_pair[("SPECIES_SCYTHER", "SPECIES_SCIZOR")] == "identical"


def test_machine_tutor_and_egg_benchmarks(prof):
    assert prof.tmhm_superset == (184, 184)
    assert prof.tutor_superset == (184, 184)
    assert prof.egg_move_holders == 165
    assert prof.egg_moves_on_evolved == ("SPECIES_MARILL",)


def test_stab_and_move_distribution(prof):
    assert prof.first_stab_level.median == 1
    assert prof.first_stab_level.p90 == 26
    assert len(prof.no_level_up_stab) == 30
    assert prof.level_up_move_counts["MOVE_TACKLE"] == 104
    assert len(prof.moves_never_levelled) == 18
    assert prof.damaging_level_up_by_type.most_common(1) == [
        ("TYPE_NORMAL", 49)]


def test_summary_is_plain_data(prof):
    import json
    text = json.dumps(prof.summary())
    assert '"species": 386' in text
