"""Species data JSON import: every rejection class, and all-or-nothing.

Each case changes ONE thing in an exported document and checks that the
import is refused with a reason naming the field, and that nothing at all
was applied. Runs on a COPY of the read-only vanilla reference.
"""
import json

import pytest

import _species_json_helpers as H
from core import species_json as sj

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="needs the vanilla reference tree")

SP = "SPECIES_BULBASAUR"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("sjv") / "proj")
    m = H.load_manager(root)
    doc = json.loads(sj.dumps(sj.export_species(
        m, root, [SP, "SPECIES_IVYSAUR", "SPECIES_EEVEE"])))
    return root, m, doc, sj.ProjectFacts(root)


def _rec(d, sp=SP):
    return d["species"][sp]


def _set(path, value, sp=SP):
    """Mutator: set rec[a][b]... = value."""
    def mut(d):
        node = _rec(d, sp)
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = value
    return mut


def _append(path, value, sp=SP):
    def mut(d):
        node = _rec(d, sp)
        for k in path:
            node = node[k]
        node.append(value)
    return mut


CASES = [
    # identity
    ("name mismatch", _set(["identity", "name"], "BULBY"), "identity.name",
     "never renames"),
    ("dex number mismatch", _set(["identity", "national_dex_number"], 5),
     "identity.national_dex_number", "never renames"),
    ("constant mismatch", _set(["identity", "constant"], "SPECIES_MEW"),
     "identity.constant", "keyed"),
    ("species ID mismatch", _set(["identity", "species_id"], 7),
     "identity.species_id", "never renames"),
    ("identity missing", lambda d: _rec(d).pop("identity"), "identity",
     "required"),
    ("unknown species", lambda d: d["species"].update(
        {"SPECIES_NOPE": {"identity": {"constant": "SPECIES_NOPE",
                                       "name": "NOPE"}}}),
     "identity", "does not exist"),
    # numbers
    ("stat over u8", _set(["base_stats", "baseHP"], 256), "baseHP", "0..255"),
    ("negative stat", _set(["base_stats", "baseHP"], -1), "baseHP", "0..255"),
    ("ev over bitfield", _set(["ev_yield", "evYield_HP"], 4), "evYield_HP",
     "0..3"),
    ("number as text", _set(["catch_and_exp", "catchRate"], "45"),
     "catchRate", "whole number"),
    ("boolean as number", _set(["growth", "friendship"], True), "friendship",
     "whole number"),
    ("float", _set(["breeding", "eggCycles"], 20.5), "eggCycles",
     "whole number"),
    ("dex size over u16", _set(["pokedex_size", "height"], 70000), "height",
     "65535"),
    # references
    ("unknown type", _set(["types"], ["TYPE_GRASS", "TYPE_SOUND"]), "types[1]",
     "not a type"),
    ("type slot count", _set(["types"], ["TYPE_GRASS"]), "types",
     "exactly 2"),
    ("unknown ability", _set(["abilities"],
                             ["ABILITY_OVERGROW", "ABILITY_NOPE",
                              "ABILITY_NONE"]),
     "abilities[1]", "not an ability"),
    ("unknown item", _set(["held_items", "itemRare"], "ITEM_NOPE"), "itemRare",
     "not an item"),
    ("unknown growth", _set(["growth", "growthRate"], "GROWTH_NOPE"),
     "growthRate", "growth rate"),
    ("unknown egg group", _set(["breeding", "eggGroups"],
                               ["EGG_GROUP_MONSTER", "EGG_GROUP_NOPE"]),
     "eggGroups[1]", "egg group"),
    ("unknown body colour", _set(["appearance", "bodyColor"], "BODY_COLOR_X"),
     "bodyColor", "body colour"),
    ("noFlip not TRUE/FALSE", _set(["appearance", "noFlip"], "YES"), "noFlip",
     "TRUE"),
    # evolutions
    ("too many evolutions", _set(["evolutions"], [
        {"method": "EVO_LEVEL", "param": 16 + i,
         "targetSpecies": "SPECIES_IVYSAUR"} for i in range(6)]),
     "evolutions", "EVOS_PER_MON"),
    ("unknown evolution target", _append(["evolutions"], {
        "method": "EVO_LEVEL", "param": 30, "targetSpecies": "SPECIES_NOPE"}),
     "targetSpecies", "not a species"),
    ("unknown evolution method", _append(["evolutions"], {
        "method": "EVO_DANCE", "param": 30,
        "targetSpecies": "SPECIES_IVYSAUR"}),
     "method", "evolution method"),
    ("level over MAX_LEVEL", _append(["evolutions"], {
        "method": "EVO_LEVEL", "param": 101,
        "targetSpecies": "SPECIES_IVYSAUR"}), "param", "1..100"),
    ("evolution item missing", _append(["evolutions"], {
        "method": "EVO_ITEM", "param": "ITEM_NONE",
        "targetSpecies": "SPECIES_IVYSAUR"}), "param", "not an item"),
    ("evolution row field missing", _append(["evolutions"], {
        "method": "EVO_LEVEL", "targetSpecies": "SPECIES_IVYSAUR"}),
     "evolutions[1]", "missing param"),
    ("evolution unknown field", _append(["evolutions"], {
        "method": "EVO_LEVEL", "param": 20, "targetSpecies": "SPECIES_IVYSAUR",
        "time": "night"}), "evolutions[1]", "do not use"),
    # learnsets
    ("unknown move", _append(["level_up_moves"],
                             {"level": 20, "move": "MOVE_NOPE"}),
     "move", "not a move"),
    ("level over MAX_LEVEL", _append(["level_up_moves"],
                                     {"level": 101, "move": "MOVE_TACKLE"}),
     "level", "0..100"),
    ("TM machine and move disagree", _append(
        ["tm_hm_moves"], {"machine": "TM01", "move": "MOVE_SURF"}),
     "tm_hm_moves", "teaches"),
    ("unknown machine", _append(["tm_hm_moves"],
                                {"machine": "TM99", "move": "MOVE_SURF"}),
     "machine", "TM or HM"),
    ("duplicate TM", lambda d: _rec(d)["tm_hm_moves"].append(
        dict(_rec(d)["tm_hm_moves"][0])), "tm_hm_moves", "twice"),
    ("tutor move not in the table", _append(["tutor_moves"],
                                            {"move": "MOVE_SURF"}),
     "move", "tutor move table"),
    ("too many egg moves", _set(["egg_moves"], [
        {"move": m} for m in ("MOVE_SURF", "MOVE_FLY", "MOVE_CUT",
                              "MOVE_STRENGTH", "MOVE_FLASH", "MOVE_DIG",
                              "MOVE_ROCK_SMASH", "MOVE_WATERFALL", "MOVE_POUND",
                              "MOVE_SLAM", "MOVE_GROWL")]),
     "egg_moves", "EGG_MOVES_ARRAY_COUNT"),
    ("learnset entry unknown field", _append(
        ["level_up_moves"], {"level": 20, "move": "MOVE_TACKLE", "x": 1}),
     "level_up_moves", "do not use"),
    # text
    ("category too long", _set(["pokedex_entry", "categoryName"],
                               "ABCDEFGHIJKL"), "categoryName", "at most 11"),
    ("description line too long", _set(
        ["pokedex_entry", "description"], "x" * 60), "description",
     "per line"),
    ("description too many lines", _set(
        ["pokedex_entry", "description"], "a\nb\nc\nd"), "description",
     "at most 3"),
    ("character not in charmap", _set(["pokedex_entry", "categoryName"],
                                      "SEED\u4e2d"), "categoryName",
     "charmap"),
    ("unknown text code", _set(["pokedex_entry", "categoryName"],
                               "{NOPE}"), "categoryName", "text code"),
    ("quote in text", _set(["pokedex_entry", "categoryName"], 'SE"ED'),
     "categoryName", "cannot be written"),
    # structure
    ("unknown field in group", _set(["base_stats", "baseLuck"], 5),
     "base_stats", "does not define"),
    ("unknown group", _set(["mood"], "happy"), "", "does not define"),
    ("group of wrong type", _set(["base_stats"], [45]), "base_stats",
     "object"),
    ("regional membership not true/false",
     _set(["dex_membership", "regional_dex"], "yes"),
     "dex_membership.regional_dex", "true or false"),
    ("unknown membership field",
     _set(["dex_membership", "national_dex"], True), "dex_membership",
     "does not define"),
    ("read-only form data edited",
     _set(["form_data"], {"forms": ["SPECIES_IVYSAUR"]}), "form_data",
     "read-only"),
    ("read-only assets edited", lambda d: _rec(d)["assets"]["front_pic"]
     .update({"png": "graphics/elsewhere.png"}), "assets", "read-only"),
]


@pytest.mark.parametrize("name,mutate,path_part,reason", CASES,
                         ids=[c[0] for c in CASES])
def test_each_rejection_class(env, name, mutate, path_part, reason):
    root, m, doc, facts = env
    before = H.data_snapshot(m)
    bad = H.edited(doc, mutate)
    plan = sj.plan_import(m, root, bad, facts=facts)
    assert not plan.ok, name
    texts = [p.text() for p in plan.errors]
    assert any(path_part in t and reason in t for t in texts), texts
    with pytest.raises(ValueError):
        sj.apply_import(m, root, plan, facts=facts)
    assert H.data_snapshot(m) == before


def test_one_error_blocks_the_whole_selection(env):
    root, m, doc, facts = env
    before = H.data_snapshot(m)

    def mut(d):
        _rec(d)["base_stats"]["baseHP"] = 50                    # fine
        _rec(d, "SPECIES_IVYSAUR")["base_stats"]["baseHP"] = 999  # not
    plan = sj.plan_import(m, root, H.edited(doc, mut), facts=facts)
    assert not plan.ok and len(plan.errors) == 1
    assert "SPECIES_IVYSAUR" in plan.errors[0].text()
    with pytest.raises(ValueError):
        sj.apply_import(m, root, plan, facts=facts)
    assert H.data_snapshot(m) == before
    # Unticking the bad species leaves a valid import of the good one.
    plan = sj.plan_import(m, root, H.edited(doc, mut), species=[SP],
                          facts=facts)
    assert plan.ok and len(plan.changes) == 1


def test_every_problem_is_reported_not_just_the_first(env):
    root, m, doc, facts = env

    def mut(d):
        _rec(d)["base_stats"]["baseHP"] = 999
        _rec(d)["types"] = ["TYPE_NOPE", "TYPE_GRASS"]
        _rec(d, "SPECIES_EEVEE")["catch_and_exp"]["expYield"] = -5
    plan = sj.plan_import(m, root, H.edited(doc, mut), facts=facts)
    assert len(plan.errors) == 3


@pytest.mark.parametrize("mutate,reason", [
    (lambda d: d.update(schema="something-else"), "not a PorySuite-Z"),
    (lambda d: d.update(schema_version=3), "schema version 3"),
    (lambda d: d.update(schema_version="1"), "whole number"),
    (lambda d: d.update(species=[]), "keyed by species"),
    (lambda d: d.update(extra=1), "top-level keys"),
])
def test_file_level_rejections(env, mutate, reason):
    root, m, doc, facts = env
    plan = sj.plan_import(m, root, H.edited(doc, mutate), facts=facts)
    assert not plan.ok
    assert any(reason in p.text() for p in plan.errors), [
        p.text() for p in plan.errors]


def test_duplicate_keys_and_bad_json_are_refused(tmp_path):
    p = tmp_path / "dup.json"
    p.write_text('{"schema": "a", "schema": "b"}', encoding="utf-8")
    with pytest.raises(sj.ImportFileError, match="appears twice"):
        sj.load_document(str(p))
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(sj.ImportFileError, match="not valid JSON"):
        sj.load_document(str(p))


def test_values_already_in_the_project_are_never_errors(env):
    """An unchanged value is not re-validated, so data the project already
    holds (even data the import would refuse as new) round-trips."""
    root, m, doc, facts = env
    si = m.get_pokemon_data()[SP]["species_info"]
    old = si["baseHP"]
    try:
        si["baseHP"] = "SOME_MACRO"       # a value the import cannot write
        fresh = json.loads(sj.dumps(sj.export_species(m, root, [SP])))
        plan = sj.plan_import(m, root, fresh, facts=facts)
        assert plan.ok and plan.changes == []
    finally:
        si["baseHP"] = old


def test_a_macro_species_entry_is_refused_for_stat_changes(env, tmp_path):
    root, m, doc, facts = env
    facts2 = sj.ProjectFacts(root)
    facts2.info_blocks.discard(SP)
    facts2.info_macros[SP] = "SOME_SPECIES_INFO"
    plan = sj.plan_import(m, root, H.edited(
        doc, _set(["base_stats", "baseHP"], 50)), facts=facts2)
    assert not plan.ok
    assert "macro SOME_SPECIES_INFO" in plan.errors[0].message


def test_level_up_moves_over_relearner_limit_is_a_warning(env):
    root, m, doc, facts = env
    moves = [{"level": i + 1, "move": "MOVE_TACKLE"} for i in range(21)]
    plan = sj.plan_import(m, root, H.edited(
        doc, _set(["level_up_moves"], moves)), facts=facts)
    assert plan.ok
    assert any("Move Relearner stops after" in w.message for w in plan.warnings)


def test_derived_and_unsupported_are_never_read(env):
    """BST and the other derived figures are worked out again, and the
    "unsupported" notes are information: editing them in the file is not an
    import and not an error."""
    root, m, doc, facts = env

    def mut(d):
        _rec(d)["derived"]["base_stat_total"] = 999
        _rec(d)["derived"]["anything"] = "else"
        _rec(d)["unsupported"] = {"evolutions": "made up"}
    plan = sj.plan_import(m, root, H.edited(doc, mut), facts=facts)
    assert plan.ok and plan.changes == [], [p.text() for p in plan.errors]


def test_version_1_files_are_still_read(env):
    root, m, doc, facts = env
    old = H.edited(doc, lambda d: d.update(schema_version=1))
    plan = sj.plan_import(m, root, old, facts=facts)
    assert plan.ok and plan.changes == []
