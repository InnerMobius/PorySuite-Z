"""Family Balance Assistant phase 5: advanced analysis and the Balance Report.

Runs on a COPY of the vanilla reference (tests never touch a real project).
Covers the engine rules read from the project's own source, the vanilla
calibration (an unmodified vanilla copy produces only a handful of
"worth a look" findings), moves kept through devolution and cross-family
links, the simulated egg species, intentional marks, the exports and the
Family tab's Analysis page.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication  # noqa: E402

import _species_json_helpers as H  # noqa: E402
from core import family_analysis as fa  # noqa: E402
from core import family_balance as fb  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.family_config import (  # noqa: E402
    FamilyConfig, FamilyNetwork, network_from_manager,
)

_APP = QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def proj(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("fa") / "proj")
    m = H.load_manager(root)
    facts = sj.ProjectFacts(root)
    moves = m.get_pokemon_moves()
    rules = fa.read_engine_rules(root, facts, moves)
    net = network_from_manager(m, FamilyConfig())
    groups = sj.current_groups(m, root, net.species, facts=facts)
    return root, m, facts, moves, rules, net, groups


def _with_rows(net, extra, config=None):
    """The same project with extra evolution rows (devolution, links to
    another family), built in memory only."""
    rows = {s: list(r) for s, r in net.evolution_rows.items()}
    for src, tgt in extra:
        rows.setdefault(src, []).append(
            {"method": "EVO_LEVEL", "param": 50, "targetSpecies": tgt})
    return FamilyNetwork(net.species, rows, config or FamilyConfig(),
                         {s: net.display(s) for s in net.species})


def test_engine_rules_are_read_from_the_project(proj):
    _root, _m, _f, _mv, rules, _n, _g = proj
    assert rules.physical_below == "TYPE_MYSTERY" and not rules.split_field
    assert rules.category_of({"type": "TYPE_FIRE", "power": 40}) == fa.SPECIAL
    assert rules.category_of({"type": "TYPE_ROCK", "power": 40}) == \
        fa.PHYSICAL
    kinds = {ab: {(r.kind, r.value) for r in lst}
             for ab, lst in rules.abilities.items()}
    assert kinds["ABILITY_OVERGROW"] == {(fa.ABILITY_TYPE, "TYPE_GRASS")}
    assert kinds["ABILITY_HUGE_POWER"] == {(fa.ABILITY_PHYSICAL, "")}
    assert kinds["ABILITY_PLUS"] == {(fa.ABILITY_SPECIAL, "")}
    assert kinds["ABILITY_SWIFT_SWIM"] == {(fa.ABILITY_WEATHER, "RAIN")}
    assert kinds["ABILITY_SERENE_GRACE"] == {(fa.ABILITY_CHANCE, "")}
    assert kinds["ABILITY_COMPOUND_EYES"] == {(fa.ABILITY_ACCURACY, "")}
    # Defensive and penalty lines are not mistaken for boosts.
    assert "ABILITY_THICK_FAT" not in kinds
    assert "ABILITY_MARVEL_SCALE" not in kinds
    assert rules.egg_walk and all(rules.egg_rules.values())


def test_vanilla_ability_mechanics_are_exactly_the_fifteen(proj):
    _root, _m, _f, _mv, rules, _n, _g = proj
    assert len(rules.abilities) == 15


_HELPER_SRC = {
    "battle_util.c": """
bool32 TestsAbility(u8 who, u16 wanted)
{
    if (gBattleMons[who].ability == wanted)
        return TRUE;
    return gExtraSlots[who] == wanted;   // innate-style second slot
}
u16 AbilityOf(u8 who)
{
    return gBattleMons[who].ability;
}
""",
    "pokemon.c": """
    if (TestsAbility(battlerIdAtk, ABILITY_IRON_FIST)
     && (gBattleMoves[move].flags & FLAG_PUNCHING_MOVE))
        gBattleMovePower = (120 * gBattleMovePower) / 100;
    if (TestsAbility(battlerIdAtk, ABILITY_RECKLESS)
     && (gBattleMoves[move].effect == EFFECT_RECOIL
      || gBattleMoves[move].effect == EFFECT_DOUBLE_EDGE))
        gBattleMovePower = (120 * gBattleMovePower) / 100;
    if (TestsAbility(battlerIdAtk, ABILITY_TECHNICIAN)
     && gBattleMoves[move].power <= 60)
        gBattleMovePower = (150 * gBattleMovePower) / 100;
    if (type == TYPE_FIRE && AbilityOf(battlerIdAtk) == ABILITY_BLAZE
     && attacker->hp <= attacker->maxHP / 3)
        gBattleMovePower = (150 * gBattleMovePower) / 100;
    if (TestsAbility(battlerIdDef, ABILITY_MARVEL_SCALE) && defender->status1)
        defense = (150 * defense) / 100;
    if ((attacker->status1 & STATUS1_BURN)
     && !TestsAbility(battlerIdAtk, ABILITY_GUTS))
        attack /= 2;
    if (TestsAbility(battlerIdAtk, ABILITY_GUTS) && attacker->status1)
        attack = (150 * attack) / 100;
""",
    "battle_main.c": """
    if (WEATHER_HAS_EFFECT
     && (TestsAbility(b, ABILITY_COMATOSE)
      || (TestsAbility(b, ABILITY_CHLOROPHYLL)
          && gBattleWeather & B_WEATHER_SUN)))
        speedMultiplier = 2;
""",
}


def test_ability_helpers_are_recognised_by_what_they_do():
    """A project that tests abilities through its own helper (as projects
    with innates do), over several lines, is read as well as vanilla's
    ``.ability ==``: negated and defender tests give nothing, and a weather
    test only pairs with the ability on its own branch."""
    testers, getters = fa.ability_helpers(_HELPER_SRC)
    assert "TestsAbility" in testers and "AbilityOf" in getters
    kinds = {ab: {(r.kind, r.value) for r in lst}
             for ab, lst in fa.scan_ability_rules(_HELPER_SRC).items()}
    assert kinds["ABILITY_IRON_FIST"] == {(fa.ABILITY_FLAG,
                                           "FLAG_PUNCHING_MOVE")}
    assert kinds["ABILITY_RECKLESS"] == {
        (fa.ABILITY_EFFECT, "EFFECT_RECOIL,EFFECT_DOUBLE_EDGE")}
    assert kinds["ABILITY_TECHNICIAN"] == {(fa.ABILITY_LOW_POWER, "60")}
    assert kinds["ABILITY_BLAZE"] == {(fa.ABILITY_TYPE, "TYPE_FIRE")}
    assert kinds["ABILITY_GUTS"] == {(fa.ABILITY_PHYSICAL, "")}
    assert kinds["ABILITY_CHLOROPHYLL"] == {(fa.ABILITY_WEATHER, "SUN")}
    assert "ABILITY_MARVEL_SCALE" not in kinds      # the defender's
    assert "ABILITY_COMATOSE" not in kinds          # not on the sun branch


def test_helpers_with_more_arguments_ratios_and_type_tables():
    """Shapes a customised battle engine may use: a helper that also takes
    the other battler, a boost written as a ratio, and a table of abilities
    that turn one type's moves into another."""
    src = {"battle_x.c": """
static bool32 Counts(u8 who, u8 other, u16 ability)
{
    return who != other && gBattleMons[who].ability == ability;
}
void Damage(void)
{
    if (Counts(battlerIdAtk, battlerIdDef, ABILITY_IRON_FIST) && (gBattleMoves[move].flags & FLAG_PUNCHING_MOVE))
        gBattleMovePower = (120 * gBattleMovePower) / 100;
    if (Counts(battlerIdDef, battlerIdAtk, ABILITY_FUR_COAT))
        attack = (attack * 4) / 3;
    if (Counts(battlerIdAtk, battlerIdDef, ABILITY_HADRON_ENGINE))
        spAttack = (spAttack * 4) / 3;
    if (Counts(battlerIdAtk, battlerIdDef, ABILITY_DEFEATIST))
        spAttack = (spAttack * 1) / 2;
    if (!Counts(battlerIdAtk, battlerIdDef, ABILITY_KLUTZ))
        attack = (150 * attack) / 100;
}
u8 MoveType(u8 user)
{
    static const struct {u16 ability; u8 type;} sTable[] =
    {
        {ABILITY_PIXILATE, TYPE_FAIRY},
        {ABILITY_AERILATE, TYPE_FLYING},
    };
    static const struct {u16 ability; u8 type;} sBlocks[] =
    {
        {ABILITY_LEVITATE, TYPE_GROUND},
    };
    if (type == TYPE_NORMAL && power != 0)
    {
        for (i = 0; i < 2; i++)
            if (Counts(user, 9, sTable[i].ability))
                type = sTable[i].type;
    }
    return type;
}
"""}
    kinds = {ab: {(r.kind, r.value) for r in lst}
             for ab, lst in fa.scan_ability_rules(src).items()}
    assert kinds == {
        "ABILITY_IRON_FIST": {(fa.ABILITY_FLAG, "FLAG_PUNCHING_MOVE")},
        "ABILITY_HADRON_ENGINE": {(fa.ABILITY_SPECIAL, "")},
        "ABILITY_PIXILATE": {(fa.ABILITY_TYPE, "TYPE_NORMAL")},
        "ABILITY_AERILATE": {(fa.ABILITY_TYPE, "TYPE_NORMAL")}}


def test_new_ability_kinds_check_the_moves_they_need():
    moves = {"MOVE_A": fa.Move("TYPE_NORMAL", 40, flags="FLAG_PUNCHING_MOVE"),
             "MOVE_B": fa.Move("TYPE_NORMAL", 90, "EFFECT_RECOIL", flags="0")}
    s = fa.species_from_groups("SPECIES_X", {
        "level_up_moves": [{"level": 1, "move": "MOVE_B"}]})
    fist = fa.AbilityRule("ABILITY_IRON_FIST", fa.ABILITY_FLAG,
                          "FLAG_PUNCHING_MOVE")
    tech = fa.AbilityRule("ABILITY_TECHNICIAN", fa.ABILITY_LOW_POWER, "60")
    reck = fa.AbilityRule("ABILITY_RECKLESS", fa.ABILITY_EFFECT,
                          "EFFECT_RECOIL")
    assert not fa._ability_used(fist, s, {"MOVE_B"}, moves)
    assert fa._ability_used(fist, s, {"MOVE_A", "MOVE_B"}, moves)
    assert not fa._ability_used(tech, s, {"MOVE_B"}, moves)
    assert fa._ability_used(reck, s, {"MOVE_B"}, moves)
    # Move data without flags gives no flag advice at all.
    bare = {"MOVE_B": fa.Move("TYPE_NORMAL", 90)}
    assert fa._ability_used(fist, s, {"MOVE_B"}, bare)


def test_ability_coverage_separates_unchecked_from_fine(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    an = fa.Analyzer(net, groups, moves, rules)
    checked, unchecked = an.ability_coverage(
        ["SPECIES_BULBASAUR", "SPECIES_PIKACHU"])
    assert checked == ["ABILITY_OVERGROW"]
    assert "ABILITY_STATIC" in unchecked


def test_egg_walk_matches_the_compiled_engine(proj, tmp_path):
    """The project's own GetEggSpecies, compiled and run on this PC with the
    same evolution table, gives the same egg species as the analysis for
    every species, with and without devolution rows."""
    import _egg_runtime as er
    if er.compiler() is None:
        pytest.skip("no C compiler on this machine")
    root, _m, facts, _mv, rules, net, _g = proj
    ids = facts.species_ids
    for extra in ([], [("SPECIES_VENUSAUR", "SPECIES_BULBASAUR"),
                       ("SPECIES_CHARIZARD", "SPECIES_CHARMELEON")]):
        n2 = _with_rows(net, extra)
        engine = er.run(root, n2.evolution_rows, ids, rules.evos_per_mon,
                        str(tmp_path))
        for sp in n2.species:
            sid = ids.get(sp)
            if sid is None or not 0 < sid < ids["NUM_SPECIES"]:
                continue
            assert ids[fa.egg_species(sp, n2, rules)] == engine[sid], sp
    walk = fa.egg_walk("SPECIES_BULBASAUR", _with_rows(net, [
        ("SPECIES_VENUSAUR", "SPECIES_BULBASAUR")]), rules)
    assert [s for s, _r in walk][:2] == ["SPECIES_VENUSAUR",
                                         "SPECIES_IVYSAUR"]


def test_a_project_with_a_category_field_uses_it(proj, tmp_path):
    _root, _m, facts, moves, _r, _n, _g = proj
    moves2 = {k: dict(v, category="DAMAGE_CATEGORY_SPECIAL")
              for k, v in moves.items()}
    rules = fa.read_engine_rules(str(tmp_path), facts, moves2)
    assert rules.split_field == "category"
    assert rules.category_of({"type": "TYPE_ROCK", "power": 40,
                              "category": "DAMAGE_CATEGORY_SPECIAL"}) == \
        fa.SPECIAL
    # No battle code or daycare here: nothing is guessed.
    assert rules.abilities == {} and not rules.egg_walk
    assert any("hatching checks are skipped" in n for n in rules.notes)


def test_an_unknown_split_skips_attack_fit(proj, tmp_path):
    _root, _m, facts, _mv, _r, net, groups = proj
    rules = fa.read_engine_rules(str(tmp_path), facts, {})
    assert not rules.split_known
    an = fa.Analyzer(net, groups, proj[3], rules)
    assert not [f for f in an.analyse_all() if f.category == fa.CAT_FIT]


def test_unmodified_vanilla_raises_almost_nothing(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    an = fa.Analyzer(net, groups, moves, rules)
    found = an.analyse_all()
    loud = [f for f in found if f.severity != fa.SEV_NOTE]
    assert len(loud) <= 5, [(f.species, f.title) for f in loud]
    assert not [f for f in found if f.severity == fa.SEV_ISSUE]
    # Every one of them says how often vanilla does the same thing.
    assert all("Vanilla" in f.basis or "vanilla" in f.basis for f in loud)
    assert {f.code for f in loud} <= {"redundant", "egg_moves_unused",
                                      "bst_drop", "ability_type"}
    # Ledian's Swarm is NOT flagged: Ledyba's egg move Silver Wind (Bug) is
    # kept when it evolves.
    assert not [f for f in found if f.species == "SPECIES_LEDIAN"
                and f.category == fa.CAT_ABILITY]


def test_thresholds_come_from_vanilla(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    g = json.loads(json.dumps(groups["SPECIES_RATTATA"]))
    # Hyper Beam at level 5 beats anything vanilla teaches that early.
    g["level_up_moves"].append({"level": 5, "move": "MOVE_HYPER_BEAM"})
    an = fa.Analyzer(net, dict(groups, SPECIES_RATTATA=g), moves, rules)
    hits = [f for f in an.species_findings("SPECIES_RATTATA")
            if f.code == "early_power"]
    assert len(hits) == 1 and hits[0].severity == fa.SEV_ADVICE
    assert "Hyper Beam" in hits[0].title
    assert "strongest move any vanilla species learns by level 5" in \
        hits[0].basis


def test_moves_kept_through_devolution_and_other_families(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    # Charizard can devolve into Charmeleon; Charmander can become
    # Bulbasaur, and that link is left out of balancing, so the two
    # families stay separate (moves still carry over).
    rows = [("SPECIES_CHARIZARD", "SPECIES_CHARMELEON"),
            ("SPECIES_CHARMANDER", "SPECIES_BULBASAUR")]
    cfg = FamilyConfig()
    cfg.set_link_excluded("SPECIES_CHARMANDER", "SPECIES_BULBASAUR", True)
    net2 = _with_rows(net, rows, cfg)
    an = fa.Analyzer(net2, groups, moves, rules, cfg)
    bulba = an.species_findings("SPECIES_BULBASAUR")
    cross = [f for f in bulba if f.category == fa.CAT_INHERIT]
    assert cross and "Charmander" in cross[0].title
    assert "another family" in cross[0].title
    assert "Ember" in cross[0].detail
    meleon = an.species_findings("SPECIES_CHARMELEON")
    devo = [f for f in meleon if f.category == fa.CAT_INHERIT]
    assert devo and "Charizard" in devo[0].title
    assert "devolution" in devo[0].title
    assert "Wing Attack" in devo[0].detail     # Charizard's level-up move
    assert "Fly" in devo[0].detail             # and its HM: moves are kept
    # Ordinary pre-evolution moves are normal and never reported.
    assert not [f for f in meleon if "Charmander" in f.title]


def test_a_stronger_kept_stab_names_the_move_and_path(proj):
    """A transformation is a design choice: the finding is for information
    and names the move, its power and the path it comes by."""
    _root, _m, _f, moves, rules, net, groups = proj
    venu = json.loads(json.dumps(groups["SPECIES_VENUSAUR"]))
    venu["level_up_moves"].append({"level": 60, "move": "MOVE_FRENZY_PLANT"})
    net2 = _with_rows(net, [("SPECIES_VENUSAUR", "SPECIES_IVYSAUR")])
    an = fa.Analyzer(net2, dict(groups, SPECIES_VENUSAUR=venu), moves, rules)
    hit = [f for f in an.species_findings("SPECIES_IVYSAUR")
           if f.code == "inherit_stronger_stab"]
    assert hit and hit[0].severity == fa.SEV_NOTE
    f = hit[0]
    assert "Frenzy Plant" in f.title and "150" in f.title
    assert "Path: Venusaur → Ivysaur (" in f.detail
    assert f.path == ("SPECIES_VENUSAUR", "SPECIES_IVYSAUR")
    assert "MOVE_FRENZY_PLANT" in f.moves


def test_the_egg_species_follows_the_engine_walk(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    assert fa.egg_species("SPECIES_VENUSAUR", net, rules) == \
        "SPECIES_BULBASAUR"
    assert fa.egg_species("SPECIES_MARILL", net, rules) == "SPECIES_AZURILL"
    # A devolution row from a LOWER-numbered species makes the walk bounce:
    # Venusaur -> Bulbasaur means eggs of the line step back to Venusaur.
    net2 = _with_rows(net, [("SPECIES_VENUSAUR", "SPECIES_BULBASAUR")])
    hatch = fa.egg_species("SPECIES_BULBASAUR", net2, rules)
    assert hatch != "SPECIES_BULBASAUR"
    an = fa.Analyzer(net2, groups, moves, rules)
    fam = net2.family_of("SPECIES_BULBASAUR")
    issues = [f for f in an.family_findings(fam)
              if f.code == "egg_hatches_elsewhere"]
    assert issues and all(f.severity == fa.SEV_ISSUE for f in issues)
    assert "GetEggSpecies" in issues[0].basis


def test_intentional_marks_silence_findings(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    cfg = FamilyConfig()
    assert not [f for f in fa.Analyzer(net, groups, moves, rules)
                .species_findings("SPECIES_MAGIKARP")
                if f.category == fa.CAT_ABILITY] == []    # Swift Swim, no rain
    assert cfg.set_intentional("SPECIES_MAGIKARP", fb.F_ABILITIES, True)
    an = fa.Analyzer(net, groups, moves, rules, cfg)
    assert not [f for f in an.species_findings("SPECIES_MAGIKARP")
                if f.category == fa.CAT_ABILITY]


def test_filters_and_exports(proj):
    _root, _m, _f, moves, rules, net, groups = proj
    an = fa.Analyzer(net, groups, moves, rules)
    found = an.analyse_all()
    notes = fa.filter_findings(found, severities=[fa.SEV_NOTE])
    assert notes and all(f.severity == fa.SEV_NOTE for f in notes)
    stab = fa.filter_findings(found, categories=[fa.CAT_STAB])
    assert stab and {f.category for f in stab} == {fa.CAT_STAB}
    karp = fa.filter_findings(found, text="magikarp",
                              names={"SPECIES_MAGIKARP": "Magikarp"})
    assert "SPECIES_MAGIKARP" in {f.species for f in karp}
    # The text filter also finds other species' findings that name it.
    assert all(f.species == "SPECIES_MAGIKARP" or "Magikarp" in f.title
               for f in karp)
    summary = fa.dex_summary(an, found)
    assert summary["species"] == len(net.species)
    assert summary["moves"]["vanilla_learned_by_level_up"] == 336
    assert summary["types"]["Fire"][0] == summary["types"]["Fire"][1]
    doc = json.loads(fa.report_json(an, found[:5], summary))
    assert doc["format"] == "porysuite-balance-report"
    assert len(doc["findings"]) == 5 and doc["findings"][0]["name"]
    md = fa.report_markdown(an, found[:5], summary)
    assert md.startswith("# Balance Report") and "| Fire |" in md


def test_the_analysis_writes_nothing(tmp_path):
    root = H.make_project(tmp_path / "ro")
    m = H.load_manager(root)
    before = H.tree_hashes(root)
    facts = sj.ProjectFacts(root)
    rules = fa.read_engine_rules(root, facts, m.get_pokemon_moves())
    net = network_from_manager(m, FamilyConfig())
    cache = fa.GroupCache(lambda s: sj.current_groups(m, root, s,
                                                      facts=facts))
    an = fa.Analyzer(net, cache, m.get_pokemon_moves(), rules)
    fa.dex_summary(an, an.analyse_all())
    assert H.tree_hashes(root) == before


# ── the Family tab ──────────────────────────────────────────────────────────

def test_analysis_page_and_balance_report(tmp_path, monkeypatch):
    from test_family_balance import _Entry
    from ui.family_tab import FamilyTab
    import ui.dialogs.family_findings as ff
    root = H.make_project(tmp_path / "tab")
    m = H.load_manager(root)
    entries = [_Entry(c) for c in sj.species_constants(m)]
    opened = []
    tab = FamilyTab(lambda: entries, lambda: m,
                    before_read=lambda: None, open_species=opened.append)
    tab.load(root)
    tab.load_species("SPECIES_AZURILL")
    tab._pages.setCurrentWidget(tab._analysis_page)
    tab.refresh()
    v = tab._findings
    assert v.tree.topLevelItemCount() == 1          # Marill's egg moves
    top = v.tree.topLevelItem(0)
    assert "egg moves" in top.text(3).lower() and "Amnesia" in top.text(3)
    assert "Basis" in v.detail.text() and "Amnesia" in v.detail.text()
    v.severity.setCurrentIndex(2)                   # everything
    assert v.tree.topLevelItemCount() > 1
    # The details always follow the selection, also after a filter change
    # that keeps the first row selected.
    first = v.current_finding() or v._shown[0]
    assert v._name(first.species) in v.detail.text() or \
        "findings" in v.detail.text()
    child = v.tree.topLevelItem(0)
    while child.childCount():
        child = child.child(0)
    v.tree.setCurrentItem(child)
    assert v.go_btn.isEnabled()
    v._on_double(child)
    f = v.current_finding()
    assert opened == ([f.species] if f.species != "SPECIES_AZURILL" else [])
    assert tab._pages.currentWidget() is tab._page_for_field(f.field)
    v.group.setChecked(False)                       # one row per finding
    assert v.tree.topLevelItemCount() == len(v._shown)
    assert "abilities checked" in tab._rules_lbl.text()
    assert "Physical or special: by type" in tab._rules_lbl.toolTip()

    shown = []
    monkeypatch.setattr(ff.BalanceReportDialog, "show",
                        lambda self: shown.append(self))
    tab._on_balance_report()
    dlg = shown[0]
    assert len(dlg.view.shown()) <= 6
    assert "Dex summary" in dlg.summary_view.toPlainText()
    path = os.path.join(str(tmp_path), "out.json")
    import ui.project_file_dialogs as pfd
    monkeypatch.setattr(pfd, "get_save_file_name", lambda *a, **k: path)
    monkeypatch.setattr(ff.QMessageBox, "information", lambda *a, **k: None)
    dlg._export("json")
    doc = json.load(open(path, encoding="utf-8"))
    assert len(doc["findings"]) == len(dlg.view.shown())
    # A whole dex has findings of one kind on several Pokémon: grouped under
    # one expandable row, whose details list them.
    dv = dlg.view
    dv.severity.setCurrentIndex(2)
    group = next(dv.tree.topLevelItem(i) for i in
                 range(dv.tree.topLevelItemCount())
                 if dv.tree.topLevelItem(i).childCount())
    dv.tree.setCurrentItem(group)
    assert f"{group.childCount()} findings" in dv.detail.text()
    assert not dv.go_btn.isEnabled()
