"""The family learnset designer: core/family_designer.py and its window
(ui/dialogs/family_learnset_designer.py), opened from the Evo Family tab.

Vanilla families run on a COPY of the read-only reference; the unconventional
networks are synthetic (invented species names). Covers every pattern the
Phase 1 research found (progressive, identical, restricted, parallel,
metamorphic), mixed-pattern families, two- and three-stage lines, branches,
circular transformations, user changes that pass on or stay put, edits of the
foundation flowing down without losing overrides, the separation from vanilla
move identities, storing the design, and the rendered window.
"""
import copy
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
from core import family_balance as fb  # noqa: E402
from core import family_config as fc  # noqa: E402
from core import family_designer as fd  # noqa: E402
from core import family_learnsets as fl  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.learnset_limits import stock_limits  # noqa: E402
from core.family_profiles import vanilla_profiles  # noqa: E402

_APP = QApplication.instance() or QApplication([])
P = vanilla_profiles()


@pytest.fixture(scope="module")
def proj(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("fd") / "proj")
    m = H.load_manager(root)
    return root, m, sj.ProjectFacts(root)


def _design(proj, species, groups=None, limits=None):
    root, m, facts = proj
    net = fc.network_from_manager(m, fc.FamilyConfig())
    fam = net.family_of(species)
    g = sj.current_groups(m, root, fam.members, facts=facts)
    for sp, moves in (groups or {}).items():
        g[sp] = dict(g[sp], level_up_moves=_objs(moves))
    view = fb.family_view(fam, net, g)
    return fd.FamilyDesign(view, net, P, limits or fl.limits_from_facts(facts))


def _objs(pairs):
    return [{"level": lv, "move": mv} for lv, mv in pairs]


def _lv(props, sp, move):
    """The move's level after level 1 (the level-1 relearn entry aside)."""
    got = [e.level for e in props[sp].entries if e.move == move and e.level > 1]
    return got[0] if got else None


def _m(*names):
    return ["MOVE_" + n for n in names]


# ── defaults come from the research ─────────────────────────────────────────

def test_profiles_carry_the_research_defaults():
    assert P.pattern_by_method["level"].most_common(1)[0][0] == "progressive"
    assert P.pattern_by_method["stone"].most_common(1)[0][0] == "restricted"
    assert sum(sum(c.values()) for c in P.pattern_by_method.values()) == 184
    # Every evolution starts as Progressive, whatever its method: the rest
    # are the user's choices (owner, 2026-12-28).
    assert fd.DEFAULT_PATTERN == fd.PATTERN_PROGRESSIVE
    assert fd.PATTERN_PARALLEL in fd.PATTERNS
    assert fd.default_relearn(fd.PATTERN_PROGRESSIVE, P) == 4
    assert fd.default_known_by(0, P) == 25 and fd.default_known_by(1, P) == 36
    # Latest levels: 9 in 10 vanilla Pokémon of the stage are done by then.
    assert [fd.default_top_level(k, P) for k in ("1/1", "1/2", "2/2")] == \
        [64, 62, 68]
    assert fd.default_top_level("3/3", P) == 68       # deeper than vanilla


# ── conventional three-stage progression ───────────────────────────────────

def test_progressive_builds_each_stage_from_its_parent(proj):
    d = _design(proj, "SPECIES_BULBASAUR",
                {"SPECIES_IVYSAUR": [(1, "MOVE_SPLASH")],      # placeholders
                 "SPECIES_VENUSAUR": [(5, "MOVE_METRONOME")]})
    assert d.roots == ["SPECIES_BULBASAUR"]
    links = d.links
    assert links[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")].delay_after == 16
    assert links[("SPECIES_IVYSAUR", "SPECIES_VENUSAUR")].delay_after == 32
    assert all(l.pattern == fd.PATTERN_PROGRESSIVE for l in links.values())
    props = d.generate()
    # The foundation is its own learnset, untouched.
    assert props["SPECIES_BULBASAUR"].pairs == d.current["SPECIES_BULBASAUR"]
    assert not d.changes("SPECIES_BULBASAUR", props["SPECIES_BULBASAUR"])
    # Early moves keep their level; later ones come later, measured from
    # the evolution level: Razor Leaf 16 + 4 × 1.53 = 22.
    for mv, ivy in (("MOVE_VINE_WHIP", 10), ("MOVE_RAZOR_LEAF", 22),
                    ("MOVE_SWEET_SCENT", 30), ("MOVE_GROWTH", 40)):
        assert _lv(props, "SPECIES_IVYSAUR", mv) == ivy
    # Venusaur is built from Ivysaur's PROPOSED list, not from Bulbasaur and
    # not from its own list. Ivysaur's last move (Solar Beam 62) would land
    # at 32 + 30 × 1.53 = 78, past the stage-3 latest level 68, so the delay
    # is lowered to (68 − 32) / 30 = 1.2: Growth 40 → 32 + 8 × 1.2 = 42.
    assert _lv(props, "SPECIES_IVYSAUR", "MOVE_SOLAR_BEAM") == 62
    assert _lv(props, "SPECIES_VENUSAUR", "MOVE_SOLAR_BEAM") == 68
    assert _lv(props, "SPECIES_VENUSAUR", "MOVE_GROWTH") == 42
    assert "lowered" in props["SPECIES_VENUSAUR"].basis
    assert "lowered" not in props["SPECIES_IVYSAUR"].basis
    assert _lv(props, "SPECIES_VENUSAUR", "MOVE_VINE_WHIP") == 10
    for sp in ("SPECIES_IVYSAUR", "SPECIES_VENUSAUR"):
        moves = {e.move for e in props[sp].entries}
        assert "MOVE_SPLASH" not in moves and "MOVE_METRONOME" not in moves
        # Vanilla-style level-1 relearning entries, with the move repeated
        # at its own level too.
        ones = [e.move for e in props[sp].entries if e.level == 1]
        assert ones == _m("TACKLE", "GROWL", "LEECH_SEED", "VINE_WHIP")
        assert (10, "MOVE_VINE_WHIP") in props[sp].pairs
    src = {e.move: e.source for e in props["SPECIES_IVYSAUR"].entries
           if e.level > 1}
    assert src["MOVE_VINE_WHIP"] == fd.SRC_INHERITED
    assert src["MOVE_RAZOR_LEAF"] == fd.SRC_DELAYED


def test_the_factor_and_relearn_count_are_settings(proj):
    d = _design(proj, "SPECIES_BULBASAUR")
    link = d.links[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")]
    link.factor, link.relearn = 1.0, 0
    props = d.generate()
    ivy = props["SPECIES_IVYSAUR"].pairs
    assert ivy == d.current["SPECIES_BULBASAUR"]   # no delay, no relearn
    assert all(e.source == fd.SRC_INHERITED
               for e in props["SPECIES_IVYSAUR"].entries)


# ── evolution-specific additions and replacements ──────────────────────────

def test_an_addition_on_one_stage_leaves_the_rest_alone(proj):
    d = _design(proj, "SPECIES_CHARMANDER")
    before = d.generate()
    d.add_op("SPECIES_CHARIZARD", fd.Op(fd.OP_ADD, "MOVE_WING_ATTACK",
                                        level=36, propagate=False))
    d.add_op("SPECIES_CHARIZARD", fd.Op(fd.OP_ADD, "MOVE_HEAT_WAVE",
                                        level=1, propagate=False))
    props = d.generate()
    zard = props["SPECIES_CHARIZARD"]
    assert (36, "MOVE_WING_ATTACK") in zard.pairs
    assert (1, "MOVE_HEAT_WAVE") in zard.pairs
    assert next(e for e in zard.entries
                if e.move == "MOVE_WING_ATTACK").source == fd.SRC_ADDED
    rest = [p for p in zard.pairs
            if p not in ((36, "MOVE_WING_ATTACK"), (1, "MOVE_HEAT_WAVE"))]
    assert rest == before["SPECIES_CHARIZARD"].pairs
    for sp in ("SPECIES_CHARMANDER", "SPECIES_CHARMELEON"):
        assert props[sp].pairs == before[sp].pairs


def test_a_replacement_on_the_final_stage(proj):
    d = _design(proj, "SPECIES_RATTATA")
    d.add_op("SPECIES_RATICATE", fd.Op(fd.OP_REPLACE, "MOVE_FOCUS_ENERGY",
                                       new_move="MOVE_SCARY_FACE",
                                       propagate=False))
    props = d.generate()
    rat = {e.move: e for e in props["SPECIES_RATICATE"].entries}
    assert "MOVE_FOCUS_ENERGY" not in rat
    assert rat["MOVE_SCARY_FACE"].level == 20         # the slot it replaced
    assert rat["MOVE_SCARY_FACE"].source == fd.SRC_REPLACED
    assert _lv(props, "SPECIES_RATICATE", "MOVE_PURSUIT") == 31   # delayed
    assert _lv(props, "SPECIES_RATTATA", "MOVE_FOCUS_ENERGY") == 20
    # Removal and rescheduling.
    d.add_op("SPECIES_RATICATE", fd.Op(fd.OP_REMOVE, "MOVE_ENDEAVOR"))
    d.add_op("SPECIES_RATICATE", fd.Op(fd.OP_LEVEL, "MOVE_SUPER_FANG",
                                       level=40))
    props = d.generate()
    assert "MOVE_ENDEAVOR" not in {e.move
                                   for e in props["SPECIES_RATICATE"].entries}
    assert _lv(props, "SPECIES_RATICATE", "MOVE_SUPER_FANG") == 40


# ── identical, restricted, parallel, metamorphic ───────────────────────────

def test_identical_trade_evolution(proj):
    d = _design(proj, "SPECIES_GEODUDE")
    assert d.links[("SPECIES_GEODUDE", "SPECIES_GRAVELER")].pattern == \
        fd.PATTERN_PROGRESSIVE
    link = d.links[("SPECIES_GRAVELER", "SPECIES_GOLEM")]
    assert link.pattern == fd.PATTERN_PROGRESSIVE     # every start
    link.pattern = fd.PATTERN_IDENTICAL               # a trade evolution
    assert link.evolution_level is None and link.delay_after == 1
    assert "trading" in d.delay_after_reason("SPECIES_GRAVELER", "SPECIES_GOLEM")
    props = d.generate()
    gol = [p for p in props["SPECIES_GOLEM"].pairs if p[0] > 1]
    assert gol == [p for p in props["SPECIES_GRAVELER"].pairs if p[0] > 1]


def test_restricted_stone_evolution(proj):
    d = _design(proj, "SPECIES_PIKACHU")
    link = d.links[("SPECIES_PIKACHU", "SPECIES_RAICHU")]
    # A stone evolution starts as Progressive too; Raichu style is chosen.
    assert link.pattern == fd.PATTERN_PROGRESSIVE and \
        link.evolution_level is None
    link.pattern = fd.PATTERN_RESTRICTED
    reason = d.delay_after_reason("SPECIES_PIKACHU", "SPECIES_RAICHU")
    assert "item" in reason and "no evolution level" in reason
    link.known_by, link.start_count = 20, 3
    props = d.generate()
    pika = props["SPECIES_PIKACHU"].pairs
    known = [mv for lv, mv in pika if lv <= 20]
    rai = props["SPECIES_RAICHU"]
    assert all(e.level == 1 and e.source == fd.SRC_START
               for e in rai.entries)
    assert [e.move for e in rai.entries] == \
        list(dict.fromkeys(reversed(known)))[:3][::-1]
    # Pichu is the first stage, so Pikachu's list is built from Pichu's.
    assert d.roots == ["SPECIES_PICHU"]
    link.late_from = max(lv for lv, _mv in pika)  # "occasional later attacks"
    props = d.generate()
    late = [p for p in pika if p[0] >= link.late_from]
    assert late and all(p in props["SPECIES_RAICHU"].pairs for p in late)


EEVEE = [(1, "MOVE_TACKLE"), (8, "MOVE_SAND_ATTACK"), (16, "MOVE_GROWL"),
         (23, "MOVE_QUICK_ATTACK"), (30, "MOVE_BITE"), (36, "MOVE_BATON_PASS")]


def test_branches_take_defaults_by_method_and_specialise(proj):
    d = _design(proj, "SPECIES_EEVEE", {"SPECIES_EEVEE": EEVEE})
    kids = d.children["SPECIES_EEVEE"]
    assert len(kids) >= 3
    # Neither branching nor the method picks the progression.
    assert {d.links[("SPECIES_EEVEE", k)].pattern for k in kids} == \
        {fd.PATTERN_PROGRESSIVE}
    # Vanilla's Eevee shape: identical levels, specialised by replacements.
    for k in kids:
        d.links[("SPECIES_EEVEE", k)].pattern = fd.PATTERN_IDENTICAL
    for k, new in (("SPECIES_VAPOREON", "MOVE_WATER_GUN"),
                   ("SPECIES_JOLTEON", "MOVE_THUNDER_SHOCK"),
                   ("SPECIES_FLAREON", "MOVE_EMBER")):
        d.add_op(k, fd.Op(fd.OP_REPLACE, "MOVE_GROWL", new_move=new,
                          propagate=False))
    d.add_op("SPECIES_JOLTEON", fd.Op(fd.OP_REPLACE, "MOVE_BITE",
                                      new_move="MOVE_DOUBLE_KICK",
                                      propagate=False))
    props = d.generate()
    slots = [lv for lv, _ in EEVEE if lv > 1]
    for k in ("SPECIES_VAPOREON", "SPECIES_JOLTEON", "SPECIES_FLAREON"):
        assert [lv for lv, _ in props[k].pairs if lv > 1] == slots
    assert (16, "MOVE_WATER_GUN") in props["SPECIES_VAPOREON"].pairs
    assert (16, "MOVE_EMBER") in props["SPECIES_FLAREON"].pairs
    assert (30, "MOVE_DOUBLE_KICK") in props["SPECIES_JOLTEON"].pairs
    assert (30, "MOVE_BITE") in props["SPECIES_VAPOREON"].pairs
    # A branch's change never reaches its siblings.
    assert (16, "MOVE_GROWL") in props["SPECIES_UMBREON"].pairs


def test_metamorphic_stage_is_independent_and_its_children_build_on_it(proj):
    d = _design(proj, "SPECIES_CATERPIE")
    d.links[("SPECIES_CATERPIE", "SPECIES_METAPOD")].pattern = \
        fd.PATTERN_METAMORPHIC
    props = d.generate()
    meta = props["SPECIES_METAPOD"]
    assert meta.pairs == [(lv, mv) for lv, mv in
                          d.current["SPECIES_METAPOD"]]
    assert all(e.source == fd.SRC_INDEPENDENT for e in meta.entries)
    # Butterfree builds on Metapod's independent list, not Caterpie's.
    cat = {mv for _l, mv in props["SPECIES_CATERPIE"].pairs}
    bf = {mv for _l, mv in props["SPECIES_BUTTERFREE"].pairs}
    assert bf >= {mv for _l, mv in meta.pairs}
    assert not (cat - {mv for _l, mv in meta.pairs}) & bf
    # Starting empty: the stage's moves are the user's own additions.
    d.links[("SPECIES_CATERPIE", "SPECIES_METAPOD")].from_current = False
    d.add_op("SPECIES_METAPOD", fd.Op(fd.OP_ADD, "MOVE_HARDEN", level=7))
    props = d.generate()
    assert props["SPECIES_METAPOD"].pairs == [(7, "MOVE_HARDEN")]


def test_mixed_pattern_family(proj):
    d = _design(proj, "SPECIES_ODDISH")
    assert d.links[("SPECIES_ODDISH", "SPECIES_GLOOM")].pattern == \
        fd.PATTERN_PROGRESSIVE
    d.links[("SPECIES_GLOOM", "SPECIES_VILEPLUME")].pattern = \
        fd.PATTERN_RESTRICTED
    d.links[("SPECIES_GLOOM", "SPECIES_BELLOSSOM")].pattern = \
        fd.PATTERN_IDENTICAL
    props = d.generate()
    assert all(e.level == 1 for e in props["SPECIES_VILEPLUME"].entries)
    gloom = [p for p in props["SPECIES_GLOOM"].pairs if p[0] > 1]
    bell = [p for p in props["SPECIES_BELLOSSOM"].pairs if p[0] > 1]
    assert bell == gloom


# ── unconventional networks (synthetic) ────────────────────────────────────

def _evo(method, param, target):
    return {"method": method, "param": param, "targetSpecies": target}


def _synthetic(species, evos, groups, config=None):
    net = fc.FamilyNetwork(species, evos, config)
    fam = net.family_of(species[0])
    view = fb.family_view(fam, net, {s: {"level_up_moves": _objs(g)}
                                     for s, g in groups.items()})
    return fd.FamilyDesign(view, net, P, fl.Limits())


SEED = [(1, "MOVE_POUND"), (5, "MOVE_LEER"), (12, "MOVE_BUBBLE"),
        (24, "MOVE_WRAP"), (30, "MOVE_SURF")]


def test_branching_family_built_from_an_edited_middle_stage():
    """A first stage, a middle stage, then three specialised finals — all
    from the user's foundation; the finals use the proposed middle stage."""
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB", "SPECIES_FINALA",
          "SPECIES_FINALB", "SPECIES_FINALC"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 18, "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_LEVEL", 36, "SPECIES_FINALA"),
                              _evo("EVO_ITEM", "ITEM_WATER_STONE",
                                   "SPECIES_FINALB"),
                              _evo("EVO_FRIENDSHIP", 0, "SPECIES_FINALC")]}
    groups = {"SPECIES_SEEDA": SEED,
              **{s: [(1, "MOVE_SPLASH")] for s in sp[1:]}}
    d = _synthetic(sp, evos, groups)
    assert d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")].pattern == \
        fd.PATTERN_PROGRESSIVE
    finals = sp[2:]
    # Three branches, three methods, one starting progression.
    assert [d.links[("SPECIES_SEEDB", f)].pattern for f in finals] == \
        [fd.PATTERN_PROGRESSIVE] * 3
    d.links[("SPECIES_SEEDB", "SPECIES_FINALC")].pattern = \
        fd.PATTERN_IDENTICAL
    # Without an evolution level the whole list is delayed, explained.
    fb_link = d.links[("SPECIES_SEEDB", "SPECIES_FINALB")]
    assert fb_link.evolution_level is None and fb_link.delay_after == 1
    assert fb_link.known_by >= 19
    assert "friendship" in d.delay_after_reason("SPECIES_SEEDB", "SPECIES_FINALC")
    # Customise the middle stage (passes on) …
    d.add_op("SPECIES_SEEDB", fd.Op(fd.OP_ADD, "MOVE_INK", level=26))
    # … and specialise each final.
    for f, new in zip(finals, _m("HYDRO_PUMP", "BLIZZARD", "PSYCHIC")):
        d.add_op(f, fd.Op(fd.OP_REPLACE, "MOVE_SURF", new_move=new,
                          propagate=False))
    props = d.generate()
    for f, new in zip(finals, _m("HYDRO_PUMP", "BLIZZARD", "PSYCHIC")):
        moves = {e.move for e in props[f].entries}
        assert "MOVE_INK" in moves and new in moves
        assert "MOVE_SURF" not in moves and "MOVE_SPLASH" not in moves
    assert "MOVE_SURF" in {e.move for e in props["SPECIES_SEEDB"].entries}
    # Every move comes from the foundation or the user's choices.
    allowed = {mv for _l, mv in SEED} | set(_m(
        "INK", "HYDRO_PUMP", "BLIZZARD", "PSYCHIC"))
    for s in sp:
        assert {e.move for e in props[s].entries} <= allowed


def test_editing_the_foundation_flows_down_and_keeps_overrides():
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB", "SPECIES_SEEDC"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_LEVEL", 32, "SPECIES_SEEDC")]}
    d = _synthetic(sp, evos, {s: SEED for s in sp})
    d.add_op("SPECIES_SEEDC", fd.Op(fd.OP_REPLACE, "MOVE_WRAP",
                                    new_move="MOVE_CRUNCH", propagate=False))
    d.add_op("SPECIES_SEEDB", fd.Op(fd.OP_ADD, "MOVE_ROAR", level=40,
                                    propagate=False))
    first = d.generate()
    # Now edit the foundation: a new move and a rescheduled one.
    d.add_op("SPECIES_SEEDA", fd.Op(fd.OP_ADD, "MOVE_BITE", level=20))
    d.add_op("SPECIES_SEEDA", fd.Op(fd.OP_LEVEL, "MOVE_WRAP", level=27))
    props = d.generate()
    assert _lv(props, "SPECIES_SEEDB", "MOVE_BITE") == \
        int(round(16 + 4 * d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")].factor))
    assert _lv(props, "SPECIES_SEEDC", "MOVE_BITE") is not None
    # The overrides survived the regeneration.
    c = {e.move: e for e in props["SPECIES_SEEDC"].entries if e.level > 1}
    assert "MOVE_WRAP" not in c and c["MOVE_CRUNCH"].source == fd.SRC_REPLACED
    # … and the replacement follows Wrap's new (later) slot.
    assert c["MOVE_CRUNCH"].level > [e.level for e in
                                     first["SPECIES_SEEDC"].entries
                                     if e.move == "MOVE_CRUNCH"][0]
    assert (40, "MOVE_ROAR") in props["SPECIES_SEEDB"].pairs
    # An exclusive change never reaches the next stage.
    assert "MOVE_ROAR" not in {e.move for e in props["SPECIES_SEEDC"].entries}


def test_a_change_that_finds_nothing_is_kept_and_reported():
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDB")]}
    d = _synthetic(sp, evos, {s: SEED for s in sp})
    d.add_op("SPECIES_SEEDB", fd.Op(fd.OP_REPLACE, "MOVE_SURF",
                                    new_move="MOVE_FLY", propagate=False))
    d.add_op("SPECIES_SEEDA", fd.Op(fd.OP_REMOVE, "MOVE_SURF"))
    props = d.generate()
    b = props["SPECIES_SEEDB"]
    assert [o.new_move for o in b.unused] == ["MOVE_FLY"]
    assert any("finds no" in w and "Surf" in w for w in b.warnings)
    assert len(d.ops["SPECIES_SEEDB"]) == 1             # still there
    d.ops["SPECIES_SEEDA"].clear()                       # undo the removal
    props = d.generate()
    assert not props["SPECIES_SEEDB"].unused
    assert "MOVE_FLY" in {e.move for e in props["SPECIES_SEEDB"].entries}


def test_circular_transformations_never_recurse():
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_ITEM", "ITEM_UP_GRADE",
                                   "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_ITEM", "ITEM_DUBIOUS_DISC",
                                   "SPECIES_SEEDA")]}
    d = _synthetic(sp, evos, {s: SEED for s in sp})
    # Each member has at most one parent and the design is a tree.
    assert sum(1 for m in d.members if d.parent[m] is None) >= 1
    seen = set()
    for m in d.members:
        p = d.parent[m]
        assert p is None or p in seen
        seen.add(m)
    d.generate()                                        # terminates


def test_devolution_and_excluded_links_are_respected():
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB", "SPECIES_SEEDC"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_LEVEL", 32, "SPECIES_SEEDC"),
                              _evo("EVO_ITEM", "ITEM_TIME_SHARD",
                                   "SPECIES_SEEDA")]}
    d = _synthetic(sp, evos, {s: SEED for s in sp})
    assert d.parent == {"SPECIES_SEEDA": None,
                        "SPECIES_SEEDB": "SPECIES_SEEDA",
                        "SPECIES_SEEDC": "SPECIES_SEEDB"}
    cfg = fc.FamilyConfig()
    cfg.set_link_excluded("SPECIES_SEEDB", "SPECIES_SEEDC", True)
    d2 = _synthetic(sp, evos, {s: SEED for s in sp}, cfg)
    assert "SPECIES_SEEDC" not in d2.members


# ── separation from vanilla, warnings, storage ─────────────────────────────

def test_move_identities_never_come_from_vanilla(proj):
    """A custom first stage in a vanilla slot: no stage gets a move the
    vanilla occupant of its slot learns."""
    own = [(1, "MOVE_POUND"), (9, "MOVE_SPLASH"), (21, "MOVE_TELEPORT"),
           (40, "MOVE_METRONOME")]
    d = _design(proj, "SPECIES_BULBASAUR", {"SPECIES_BULBASAUR": own})
    props = d.generate()
    for sp in d.members:
        assert {e.move for e in props[sp].entries} <= {mv for _l, mv in own}


def test_long_results_are_never_cut(proj):
    d = _design(proj, "SPECIES_BULBASAUR",
                limits=fl.Limits(level_up_readers=stock_limits(5)))
    props = d.generate()
    ivy = props["SPECIES_IVYSAUR"]
    assert len(ivy.entries) > 5
    assert any("stops after 5 rows" in w for w in ivy.warnings)


def test_levels_past_the_cap_are_stacked_at_the_end(proj):
    root, m, facts = proj
    d = _design(proj, "SPECIES_BULBASAUR",
                limits=fl.Limits(max_level=50))
    d.known_moves = set(m.get_pokemon_moves())
    d.add_op("SPECIES_BULBASAUR", fd.Op(fd.OP_ADD, "MOVE_NOT_REAL", 12))
    props = d.generate()
    ven = props["SPECIES_VENUSAUR"]
    assert any("MOVE_NOT_REAL" in w for w in ven.warnings)
    late = [e.level for e in ven.entries][-2:]
    assert late[-1] == 50 and late[0] < 50 and not ven.over_cap
    assert any("stacked at Lv" in w for w in ven.warnings)


def test_delays_no_longer_compound_past_level_100():
    """A foundation that learns late moves: without a latest level the third
    stage passes 100; the research default keeps it vanilla-like."""
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB", "SPECIES_SEEDC"]
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_LEVEL", 32, "SPECIES_SEEDC")]}
    late = [(1, "MOVE_POUND"), (20, "MOVE_LEER"), (45, "MOVE_SURF"),
            (55, "MOVE_WRAP"), (60, "MOVE_FLY")]
    d = _synthetic(sp, evos, {s: late for s in sp})
    d.limits = fl.Limits(max_level=100)
    props = d.generate()
    assert max(e.level for e in props["SPECIES_SEEDC"].entries) == 68
    assert max(e.level for e in props["SPECIES_SEEDB"].entries) == 62
    for plan in d.links.values():
        plan.top_level = 0
    props = d.generate()
    c = props["SPECIES_SEEDC"]
    # 16→83, 32→110 without a limit: stacked at the end instead, and said.
    assert max(e.level for e in c.entries) == 100 and not c.over_cap
    assert any("stacked at Lv" in w for w in c.warnings)


def test_design_storage_round_trip_keeps_unknown_entries(proj):
    d = _design(proj, "SPECIES_BULBASAUR")
    d.links[("SPECIES_IVYSAUR", "SPECIES_VENUSAUR")].pattern = \
        fd.PATTERN_IDENTICAL
    d.links[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")].factor = 1.4
    d.add_op("SPECIES_VENUSAUR", fd.Op(fd.OP_ADD, "MOVE_PETAL_DANCE", 1,
                                       propagate=False))
    cfg = fc.FamilyConfig()
    cfg.doc[fd.DESIGNS_KEY] = {"SPECIES_OTHER": {"x": 1}}
    stored = d.to_dict()
    stored["future_key"] = [1, 2]
    stored["ops"]["SPECIES_GONE"] = [{"op": "add", "move": "MOVE_A",
                                      "level": 3}]
    cfg.doc[fd.DESIGNS_KEY]["SPECIES_BULBASAUR"] = stored
    d2 = _design(proj, "SPECIES_BULBASAUR")
    assert d2.load_dict(fd.stored_design(cfg, d2.key())) == []
    assert d2.links[("SPECIES_IVYSAUR", "SPECIES_VENUSAUR")].pattern == \
        fd.PATTERN_IDENTICAL
    assert d2.links[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")].factor == 1.4
    assert d2.generate()["SPECIES_VENUSAUR"].pairs == \
        d.generate()["SPECIES_VENUSAUR"].pairs
    assert fd.store_design(cfg, d2)
    again = cfg.doc[fd.DESIGNS_KEY]
    assert again["SPECIES_OTHER"] == {"x": 1}
    assert again["SPECIES_BULBASAUR"]["future_key"] == [1, 2]
    assert again["SPECIES_BULBASAUR"]["ops"]["SPECIES_GONE"]
    # The evolution's own level is read again, never frozen into the file.
    assert "delay_after" not in again["SPECIES_BULBASAUR"]["links"][
        "SPECIES_BULBASAUR>SPECIES_IVYSAUR"]
    # A stored "parallel" is read back as Parallel, with its own delay.
    d3 = _design(proj, "SPECIES_BULBASAUR")
    d3.load_dict({"links": {"SPECIES_BULBASAUR>SPECIES_IVYSAUR": {
        "pattern": "parallel", "branch_factor": 1.2}}})
    lk = d3.links[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")]
    assert lk.pattern == fd.PATTERN_PARALLEL and lk.branch_factor == 1.2
    # Unreadable stored changes are reported, not silently used.
    bad = {"ops": {"SPECIES_IVYSAUR": [{"op": "explode", "move": "X"}]}}
    assert d2.load_dict(bad)
    cfg.doc[fd.DESIGNS_KEY] = "not a table"
    assert not fd.store_design(cfg, d2)
    assert cfg.doc[fd.DESIGNS_KEY] == "not a table"


def test_suggestions_keep_stored_entry_objects(proj):
    d = _design(proj, "SPECIES_BULBASAUR")
    objs = d.view.groups["SPECIES_IVYSAUR"]["level_up_moves"]
    vine = next(o for o in objs if o["move"] == "MOVE_VINE_WHIP")
    vine["comment"] = "kept"
    props = d.generate()
    s = d.suggestion("SPECIES_IVYSAUR", props["SPECIES_IVYSAUR"])
    assert s.field == fb.F_LEVEL_UP and s.before == objs
    assert any(o is vine for o in s.after)
    assert [(o["level"], o["move"]) for o in s.after] == \
        props["SPECIES_IVYSAUR"].pairs


# ── the window ──────────────────────────────────────────────────────────────

def _tab(tmp_path, applied):
    from test_family_balance import _Entry
    from ui.family_tab import FamilyTab
    root = H.make_project(tmp_path / "tab")
    m = H.load_manager(root)
    entries = [_Entry(c) for c in sj.species_constants(m)]
    tab = FamilyTab(lambda: entries, lambda: m,
                    before_read=lambda: None,
                    apply_suggestions=lambda *a, **k: applied.append(a) or True)
    tab.load(root)
    tab.load_species("SPECIES_BULBASAUR")
    return tab, root, m


def test_designer_window_edits_flow_down_and_apply(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog
    import ui.dialogs.family_learnset_designer as ld
    applied = []
    tab, root, m = _tab(tmp_path, applied)
    tab._pages.setCurrentWidget(tab._lvl_page)
    tab.refresh()
    seen = {}

    class _Dlg(ld.FamilyLearnsetDesigner):
        def exec(self):
            t = self.table
            assert self.members == ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR",
                                    "SPECIES_VENUSAUR"]
            # One aligned table: a Move column plus one per member, whose
            # header names the Pokémon it inherits from.
            assert t.columnCount() == 4
            heads = [t.horizontalHeaderItem(c).text() for c in range(4)]
            assert heads[1].endswith("first stage")
            assert heads[2].endswith("from Bulbasaur")
            assert heads[3].endswith("from Ivysaur")
            assert t.item(ld.ROW_STYLE, 2).text() == "Progressive ×1.53"
            # A row per move, levels aligned across the family.
            assert self.cell("SPECIES_BULBASAUR", "MOVE_VINE_WHIP").text() \
                == "10"
            assert self.cell("SPECIES_IVYSAUR", "MOVE_RAZOR_LEAF").text() \
                == "22"
            names = [t.item(r, 0).text()
                     for r in range(ld.INFO_ROWS, t.rowCount())]
            assert "Razor Leaf" in names               # project move names
            r = ld.INFO_ROWS + names.index("Vine Whip")
            assert t.item(r, 0).background().color().name() != "#000000"
            # Add to the foundation: it flows down, delayed.
            self.ask_move = lambda *a, **k: (21, "MOVE_BODY_SLAM")
            self.add_move(["SPECIES_BULBASAUR"])
            _APP.processEvents()
            assert self.cell("SPECIES_IVYSAUR", "MOVE_BODY_SLAM").text() \
                == "24"
            assert self.cell("SPECIES_VENUSAUR",
                             "MOVE_BODY_SLAM").font().italic() is False
            # An Ivysaur-only replacement stays there.
            self.tick(["SPECIES_IVYSAUR"])
            self.p_pass.click()
            self.ask_move = lambda *a, **k: (1, "MOVE_MEGA_DRAIN")
            self.replace_move("SPECIES_IVYSAUR", "MOVE_RAZOR_LEAF")
            _APP.processEvents()
            assert self.cell("SPECIES_IVYSAUR", "MOVE_MEGA_DRAIN").text() \
                == "22"
            assert self.cell("SPECIES_VENUSAUR", "MOVE_MEGA_DRAIN").text() \
                == ""
            assert self.cell("SPECIES_VENUSAUR", "MOVE_RAZOR_LEAF").text()
            assert self.p_ops.count() == 1
            # The style regenerates the ticked column.
            self.tick(["SPECIES_VENUSAUR"])
            self.style_box.setCurrentIndex(self.style_box.findData(
                fd.PATTERN_IDENTICAL))
            _APP.processEvents()
            assert t.item(ld.ROW_STYLE, 3).text() == "Identical"
            assert "Identical" in t.item(ld.ROW_STYLE, 3).toolTip()
            # The optional comparison adds the moves members would lose.
            rows = t.rowCount()
            self.compare.setChecked(True)
            _APP.processEvents()
            assert t.rowCount() >= rows
            # Apply hands over the ticked Pokémon only; the window stays.
            assert self.pending(self.members) == self.members
            self.tick(["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"])
            assert self.apply_btn.text() == "Apply to the 2 ticked"
            self.apply_btn.click()
            assert "✓" in self.status.text()
            assert self.pending(self.members) == ["SPECIES_VENUSAUR"]
            seen["applied"] = len(applied)
            self.apply_btn.click()             # again: nothing left to do
            assert "Nothing to apply" in self.status.text()
            return QDialog.DialogCode.Rejected
    monkeypatch.setattr(ld, "FamilyLearnsetDesigner", _Dlg)
    tab._on_generate_levelup()
    assert seen["applied"] == len(applied) == 1
    doc, species, groups = applied[0]
    assert groups == ["level_up_moves"]
    assert sorted(species) == ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR"]
    assert sj.plan_import(m, root, doc, species=species, groups=groups).ok
    # The design is remembered in the family settings (saved with Save).
    stored = fd.stored_design(tab._config, "SPECIES_BULBASAUR")
    assert stored["ops"]["SPECIES_BULBASAUR"][0]["move"] == "MOVE_BODY_SLAM"
    assert stored["ops"]["SPECIES_IVYSAUR"][0]["propagate"] is False
    assert stored["links"]["SPECIES_IVYSAUR>SPECIES_VENUSAUR"][
        "pattern"] == fd.PATTERN_IDENTICAL


def test_designer_window_refuses_levels_past_the_cap(proj, monkeypatch):
    import ui.dialogs.family_learnset_designer as ld
    d = _design(proj, "SPECIES_BULBASAUR", limits=fl.Limits(max_level=50))
    dlg = ld.FamilyLearnsetDesigner(None, d)
    assert dlg.cell("SPECIES_VENUSAUR", "MOVE_SOLAR_BEAM").text() == "50"
    d.add_op("SPECIES_VENUSAUR", fd.Op(fd.OP_ADD, "MOVE_CUT", level=60))
    dlg.tick(["SPECIES_VENUSAUR"])
    dlg.refresh()
    cell = dlg.cell("SPECIES_VENUSAUR", "MOVE_CUT")
    assert cell.text() == "60"                         # shown as it is
    assert cell.background().color().name() == "#7f1d1d"
    said = []
    monkeypatch.setattr(ld.QMessageBox, "warning",
                        lambda *a: said.append(a[2]))
    given = []
    dlg._on_apply = lambda sugs: given.append(sugs) or True
    dlg.apply(dlg.ticked)
    assert said and "above Lv 50" in said[0] and not given


def test_designer_cancel_changes_nothing(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QDialog
    import ui.dialogs.family_learnset_designer as ld
    applied = []
    tab, root, m = _tab(tmp_path, applied)

    class _Dlg(ld.FamilyLearnsetDesigner):
        def exec(self):
            self.ask_move = lambda *a, **k: (21, "MOVE_BODY_SLAM")
            self.add_move(["SPECIES_BULBASAUR"])
            return QDialog.DialogCode.Rejected
    monkeypatch.setattr(ld, "FamilyLearnsetDesigner", _Dlg)
    tab._on_generate_levelup()
    assert not applied
    assert fd.stored_design(tab._config, "SPECIES_BULBASAUR") is None
    assert not tab.has_unsaved_changes()


def test_the_settings_on_show_fit_the_style_and_explain_themselves(proj):
    import ui.dialogs.family_learnset_designer as ld
    d = _design(proj, "SPECIES_PIKACHU")
    link = d.links[("SPECIES_PIKACHU", "SPECIES_RAICHU")]
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(["SPECIES_RAICHU"])
    box = dlg.boxes

    def shown():
        return {k for k, w in box.items() if dlg.form.isRowVisible(w)}

    def style(pattern):
        dlg.style_box.setCurrentIndex(dlg.style_box.findData(pattern))
        dlg.refresh()
    assert box["delay_after"].value() == 1
    assert "no evolution level" in box["delay_after"].toolTip()
    assert "9 in 10" in box["top_level"].toolTip()
    assert box["factor"].value() == link.factor
    every = {"min_gap", "keep_own", "build_from"}
    assert shown() == {"factor", "delay_after", "top_level", "relearn"} | every
    style(fd.PATTERN_RESTRICTED)
    assert shown() == {"known_by", "start_count", "late_from"} | every
    style(fd.PATTERN_METAMORPHIC)
    assert shown() == {"from_current"}
    style(fd.PATTERN_PARALLEL)
    assert box["factor"].value() == 1.0        # Eevee style: its own rate
    style(fd.PATTERN_PROGRESSIVE)
    assert box["factor"].value() == link.factor
    box["delay_after"].setValue(30)
    assert link.pattern == fd.PATTERN_PROGRESSIVE and link.delay_after == 30
    dlg.defaults_btn.click()
    assert d.links[("SPECIES_PIKACHU", "SPECIES_RAICHU")].delay_after == 1
    b = _design(proj, "SPECIES_BULBASAUR")
    dlg = ld.FamilyLearnsetDesigner(None, b)
    # Opens on the first evolution, starting at its evolution level.
    assert dlg.ticked == ["SPECIES_IVYSAUR"]
    assert dlg.boxes["delay_after"].value() == 16


# ── parallel branches, no room to delay, several at once (2026-12-28) ───────

BRANCH_SEED = [(1, "MOVE_POUND"), (5, "MOVE_LEER"), (12, "MOVE_BITE"),
               (30, "MOVE_SLAM"), (60, "MOVE_THRASH"), (90, "MOVE_OUTRAGE")]


def _branchy(n_finals=4):
    """A first stage, a level-16 middle stage, then *n_finals* item-evolved
    finals: a large branching family like the ones parallel is for."""
    finals = [f"SPECIES_BRANCH{i}" for i in range(n_finals)]
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB"] + finals
    evos = {"SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDB")],
            "SPECIES_SEEDB": [_evo("EVO_ITEM", f"ITEM_STONE{i}", f)
                              for i, f in enumerate(finals)]}
    groups = {"SPECIES_SEEDA": BRANCH_SEED,
              **{s: [(1, "MOVE_SPLASH")] for s in sp[1:]}}
    d = _synthetic(sp, evos, groups)
    d.limits = fl.Limits(max_level=100)
    return d, finals


def test_parallel_branches_share_one_aligned_list():
    d, finals = _branchy()
    assert fd.PATTERN_PARALLEL in fd.PATTERNS
    assert "Eevee" in fd.PATTERN_LABELS[fd.PATTERN_PARALLEL]
    assert set(fd.PATTERN_LABELS) == set(fd.PATTERN_SHORT) == \
        set(fd.PATTERNS)
    for f in finals:
        d.set_pattern("SPECIES_SEEDB", f, fd.PATTERN_PARALLEL)
    assert d.parallel_siblings("SPECIES_SEEDB", finals[2]) == finals
    props = d.generate()
    base = [p for p in props["SPECIES_SEEDB"].pairs if p[0] > 1]
    for f in finals:                       # the parent's levels by default
        assert [p for p in props[f].pairs if p[0] > 1] == base
        assert "Eevee style" in props[f].basis
    # One branch's shared setting moves every branch.
    d.set_link_settings("SPECIES_SEEDB", finals[1],
                        {"branch_factor": 1.3, "top_level": 100})
    assert {d.links[("SPECIES_SEEDB", f)].branch_factor
            for f in finals} == {1.3}
    props = d.generate()
    lists = {tuple(p for p in props[f].pairs if p[0] > 1) for f in finals}
    assert len(lists) == 1 and list(lists.pop()) != base
    # A branch-only replacement stays on its branch, at the shared level.
    d.add_op(finals[0], fd.Op(fd.OP_REPLACE, "MOVE_SLAM",
                              new_move="MOVE_EMBER", propagate=False))
    props = d.generate()
    lvl = next(lv for lv, mv in props[finals[1]].pairs if mv == "MOVE_SLAM")
    assert (lvl, "MOVE_EMBER") in props[finals[0]].pairs
    assert all("MOVE_EMBER" not in [mv for _l, mv in props[f].pairs]
               for f in finals[1:])
    # A branch that joins later takes the group's settings and lines up.
    d.set_pattern("SPECIES_SEEDB", finals[3], fd.PATTERN_PROGRESSIVE)
    d.links[("SPECIES_SEEDB", finals[3])].branch_factor = 2.0
    d.set_pattern("SPECIES_SEEDB", finals[3], fd.PATTERN_PARALLEL)
    assert d.links[("SPECIES_SEEDB", finals[3])].branch_factor == 1.3
    # Stored and read back.
    again, _f = _branchy()
    again.load_dict(d.to_dict())
    assert again.links[("SPECIES_SEEDB", finals[2])].pattern == \
        fd.PATTERN_PARALLEL


@pytest.mark.parametrize("parent, child, pattern, own", [
    ("NINCADA", "SHEDINJA", fd.PATTERN_SPLIT, [25, 31, 38, 45]),
    ("POLIWHIRL", "POLITOED", fd.PATTERN_OWN_LATE, [1, 35, 51]),
    ("POLIWHIRL", "POLIWRATH", fd.PATTERN_OWN_LATE, [1, 35, 51]),
    ("GLOOM", "BELLOSSOM", fd.PATTERN_KEEP_LAST, [1]),
    ("EEVEE", "JOLTEON", fd.PATTERN_PARALLEL, [16, 30, 36, 42, 47, 52]),
    ("EEVEE", "ESPEON", fd.PATTERN_PARALLEL, [16, 30, 36, 42, 47, 52]),
])
def test_each_style_matches_its_vanilla_example(proj, parent, child, pattern,
                                                own):
    """The slots a style leaves open are the levels where the Pokémon it is
    named after (or its sibling) really has a move of its own, and what it
    keeps is what that Pokémon keeps."""
    p, c = "SPECIES_" + parent, "SPECIES_" + child
    d = _design(proj, p)
    link = d.links[(p, c)]
    d.set_pattern(p, c, pattern)
    link.relearn = 0
    for gp in d.members:                   # the parent as vanilla has it
        if d.parent.get(p) == gp:
            d.set_pattern(gp, p, fd.PATTERN_METAMORPHIC)
    props = d.generate()
    slots = d.open_slots(c, props)
    assert [s.level for s in slots] == own
    real = d.current[c]
    parents = {mv for _lv, mv in d.current[p]}
    assert all(any(lv == s.level and mv not in parents for lv, mv in real)
               for s in slots)
    if pattern in (fd.PATTERN_PARALLEL, fd.PATTERN_SPLIT):
        open_ = {(s.level, s.move) for s in slots}
        assert all(e.pair in real for e in props[c].entries
                   if e.level > 1 and e.pair not in open_)
    if pattern == fd.PATTERN_KEEP_LAST:
        assert [x for x in props[c].pairs if x[0] > 1] == [
            (44, "MOVE_PETAL_DANCE")]


def test_open_slots_close_as_moves_are_picked():
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    f = finals[0]
    d.set_pattern("SPECIES_SEEDB", f, fd.PATTERN_SPLIT)
    d.set_link_settings("SPECIES_SEEDB", f, {"known_by": 20})
    d.set_pattern("SPECIES_SEEDB", finals[1], fd.PATTERN_OWN_LATE)
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick([f])
    want = [s.move for s in dlg.slots[f]]
    assert "MOVE_SLAM" in want and "MOVE_BITE" not in want
    assert dlg.p_slots.count() == len(want) and not dlg.p_slots.isHidden()
    assert dlg.cell(f, "MOVE_SLAM").background().color() == ld._INK.slot_bg
    assert "move of its own" in dlg._rows_of[f].toolTip(2)
    dlg.ask_move = lambda *a, **k: (1, "MOVE_EMBER")
    dlg.pick_slot(f, next(s for s in dlg.slots[f] if s.move == "MOVE_SLAM"))
    dlg.refresh()
    assert len(dlg.slots[f]) == len(want) - 1
    # An added move fills the nearest slot, at the level offered.
    g = finals[1]
    before = dlg.slots[g]
    assert before[0].level == 1 and all(not s.move for s in before)
    asked = []
    dlg.ask_move = lambda t, lv, mv, **k: asked.append(lv) or (lv, "MOVE_INK")
    dlg.pick_slot(g, before[-1])
    dlg.refresh()
    assert asked == [before[-1].level] and dlg.slots[g] == before[:-1]
    # Hints only: nothing is forced, and a progressive column has none.
    assert dlg.slots[finals[2]] == []
    again, _f = _branchy()
    again.load_dict(d.to_dict())
    assert again.links[("SPECIES_SEEDB", f)].pattern == fd.PATTERN_SPLIT
    dlg.tick([finals[2]])
    assert dlg.p_slots.isHidden()
    dlg.close()


def test_a_high_base_list_is_delayed_and_stacked_at_the_end():
    """A base list that already passes the latest level still gets the full
    delay; what would pass the highest level goes in order at the end."""
    seed = [(1, "MOVE_POUND"), (30, "MOVE_SLAM"), (70, "MOVE_THRASH"),
            (80, "MOVE_BITE"), (90, "MOVE_OUTRAGE"), (90, "MOVE_CUT")]
    d, finals = _branchy()
    d.current["SPECIES_SEEDA"] = seed
    link = d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")]
    link.top_level, link.relearn = 64, 0
    prop = d.generate()["SPECIES_SEEDB"]
    assert prop.pairs == [(1, "MOVE_POUND"), (37, "MOVE_SLAM"),
                          (97, "MOVE_THRASH"), (98, "MOVE_BITE"),
                          (99, "MOVE_OUTRAGE"), (100, "MOVE_CUT")]
    assert any("stacked at Lv" in w for w in prop.warnings)
    assert "lowered" not in prop.basis and not prop.over_cap
    # Every further stage still fits, in the same order.
    for f in finals:
        got = d.generate()[f]
        assert not got.over_cap
        assert [m for lv, m in got.pairs if lv > 60] == \
            ["MOVE_THRASH", "MOVE_BITE", "MOVE_OUTRAGE", "MOVE_CUT"]
    # The user can move a stacked one.
    d.add_op("SPECIES_SEEDB", fd.Op(fd.OP_LEVEL, "MOVE_CUT", level=93))
    assert (93, "MOVE_CUT") in d.generate()["SPECIES_SEEDB"].pairs


def test_item_evolutions_are_not_copies_of_their_parent():
    """Many item evolutions selected together with a higher delay: every
    move after level 1 comes later than the parent's, not only those after a
    made-up level (each used to equal the parent up to Lv 36)."""
    import logging
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy(17)
    d.current["SPECIES_SEEDA"] = [
        (1, "MOVE_POUND"), (5, "MOVE_BITE"), (11, "MOVE_CUT"),
        (15, "MOVE_THIEF"), (25, "MOVE_SLAM"), (31, "MOVE_AGILITY")]
    # A design stored before this: the made-up start is not carried over.
    d.load_dict({"links": {f"SPECIES_SEEDB>{f}": {
        "pattern": "progressive", "anchor": 36} for f in finals}})
    lines = []
    handler = logging.Handler()
    handler.emit = lambda rec: lines.append(rec.getMessage())
    ld._log.addHandler(handler)
    try:
        dlg = ld.FamilyLearnsetDesigner(None, d)
        dlg.tick(finals)
        dlg.boxes["factor"].setValue(1.68)
        dlg.refresh()
    finally:
        ld._log.removeHandler(handler)
    mid = {m: lv for lv, m in dlg.proposals["SPECIES_SEEDB"].pairs if lv > 1}
    assert mid["MOVE_BITE"] == 5                # built from SEEDA at Lv 16
    assert d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")].factor != 1.68
    for f in finals:
        got = {m: lv for lv, m in dlg.proposals[f].pairs if lv > 1}
        assert set(got) == set(mid)
        assert all(got[m] > mid[m] for m in mid), got
        assert "5 of 5 moves after level 1 come later" in \
            dlg.proposals[f].basis
    text = "\n".join(lines)
    assert "==== opened" in text and "factor = 1.68 for" in text
    assert f"column {finals[-1]} (0 of 5 same as SPECIES_SEEDB)" in text
    dlg.close()


def test_the_delay_start_reaches_other_levels_only_when_changed():
    import ui.dialogs.family_learnset_designer as ld
    sp = ["SPECIES_SEEDA", "SPECIES_FINALA", "SPECIES_FINALB"]
    d = _synthetic(sp, {"SPECIES_SEEDA": [
        _evo("EVO_ITEM", "ITEM_STONE", "SPECIES_FINALA"),
        _evo("EVO_LEVEL", 20, "SPECIES_FINALB")]},
        {s: BRANCH_SEED for s in sp})
    a, b = (d.links[("SPECIES_SEEDA", s)] for s in sp[1:])
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(sp[1:])
    dlg.boxes["factor"].setValue(1.7)
    assert (a.delay_after, b.delay_after, b.factor) == (1, 20, 1.7)
    dlg.refresh()
    assert dlg.boxes["delay_after"].text() == "different"
    dlg.boxes["delay_after"].setValue(8)
    assert (a.delay_after, b.delay_after) == (8, 8)
    assert b.to_dict()["delay_after"] == 8         # a changed one is stored


def test_a_move_already_at_the_end_says_why_it_cannot_move():
    d, finals = _branchy()
    d.current["SPECIES_SEEDA"] = [(1, "MOVE_POUND"), (80, "MOVE_BITE"),
                                  (90, "MOVE_OUTRAGE")]
    prop = d.generate()[finals[0]]
    assert any("cannot come later than" in w for w in prop.warnings)


def test_every_evolution_starts_progressive_whatever_its_method():
    d, finals = _branchy()
    assert all(d.links[("SPECIES_SEEDB", f)].pattern ==
               fd.PATTERN_PROGRESSIVE for f in finals)    # item evolutions
    d.reset_link("SPECIES_SEEDB", finals[0])
    assert d.links[("SPECIES_SEEDB", finals[0])].pattern == \
        fd.PATTERN_PROGRESSIVE


def _press(dlg, sp=None, branch=None, box=False, mod=None):
    """A real mouse click on a row of the family list: its name or box."""
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtTest import QTest
    it = dlg._branch_of[branch] if branch else dlg._rows_of[sp]
    r = dlg.tree.visualItemRect(it)
    QTest.mouseClick(dlg.tree.viewport(), Qt.MouseButton.LeftButton,
                     mod or Qt.KeyboardModifier.NoModifier,
                     QPoint(r.left() + (8 if box else 60), r.center().y()))


def test_one_rate_for_the_middle_stage_another_for_all_its_evolutions():
    """The owner's case, with real clicks and typing: the second stage at
    1.53, then its 17 evolutions at another rate, then another style."""
    import ui.dialogs.family_learnset_designer as ld
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    d, finals = _branchy(17)
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.show()
    _APP.processEvents()
    try:
        # It opens with the settings on show, for the second stage.
        assert dlg.ticked == ["SPECIES_SEEDB"]
        rate = dlg.boxes["factor"]
        assert dlg.style_box.isVisible() and rate.isVisible()

        def type_rate(text):
            edit = rate.lineEdit()
            QTest.mouseClick(edit, Qt.MouseButton.LeftButton)
            QTest.mouseDClick(edit, Qt.MouseButton.LeftButton)
            QTest.keyClicks(rate, text)        # replaces, never 1.17
            _APP.processEvents()
        type_rate("1.40")
        mid = d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")]
        assert mid.factor == 1.40
        _press(dlg, branch="SPECIES_SEEDB")    # "17 evolutions of ..."
        assert dlg.ticked == finals
        assert "17 Pokémon" in dlg.p_title.text()
        type_rate("1.70")
        links = [d.links[("SPECIES_SEEDB", f)] for f in finals]
        assert {ln.factor for ln in links} == {1.70} and mid.factor == 1.40
        assert dlg._rows_of[finals[16]].text(1) == "Progressive ×1.70"
        assert dlg._rows_of["SPECIES_SEEDB"].text(1) == "Progressive ×1.40"
        dlg.style_box.setCurrentIndex(
            dlg.style_box.findData(fd.PATTERN_SPLIT))
        _APP.processEvents()
        assert {ln.pattern for ln in links} == {fd.PATTERN_SPLIT}
        assert mid.pattern == fd.PATTERN_PROGRESSIVE
        dlg.undo_btn.click()                   # one step for all 17
        assert {d.links[("SPECIES_SEEDB", f)].pattern for f in finals} == \
            {fd.PATTERN_PROGRESSIVE}
        dlg.undo_btn.click()                   # the typed rate: one step
        assert {d.links[("SPECIES_SEEDB", f)].factor for f in finals} == \
            {1.53}
    finally:
        dlg.hide()
        dlg.deleteLater()


def test_the_ticks_are_the_one_selection():
    import ui.dialogs.family_learnset_designer as ld
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QTextBrowser
    ctrl = Qt.KeyboardModifier.ControlModifier
    shift = Qt.KeyboardModifier.ShiftModifier
    d, finals = _branchy(5)
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.show()
    _APP.processEvents()
    try:
        branch = dlg._branch_of["SPECIES_SEEDB"]
        dlg.all_btn.click()
        assert dlg.ticked == dlg.members
        assert branch.checkState(0) == Qt.CheckState.Checked
        dlg.none_btn.click()
        assert dlg.ticked == [] and "Nobody" in dlg.p_title.text()
        assert not dlg.style_box.isVisible()
        assert not dlg.apply_btn.isEnabled()
        _press(dlg, finals[0], box=True)       # boxes add and take away
        _press(dlg, finals[2], box=True)
        assert dlg.ticked == [finals[0], finals[2]]
        assert branch.checkState(0) == Qt.CheckState.PartiallyChecked
        _press(dlg, finals[0], box=True)
        assert dlg.ticked == [finals[2]]
        _press(dlg, finals[1])                 # a name: only that one
        assert dlg.ticked == [finals[1]]
        _press(dlg, finals[3], mod=shift)
        assert dlg.ticked == finals[1:4]
        _press(dlg, finals[4], mod=ctrl)
        assert dlg.ticked == finals[1:]
        _press(dlg, branch="SPECIES_SEEDB", box=True)
        assert dlg.ticked == finals
        # Looking at, or clicking in, the table never changes the ticks.
        dlg.table.setCurrentCell(3, 1)
        assert dlg.ticked == finals
        # Values they do not share say so; choosing one gives it to all.
        d.links[("SPECIES_SEEDB", finals[0])].factor = 2.0
        d.set_pattern("SPECIES_SEEDB", finals[1], fd.PATTERN_IDENTICAL)
        dlg.refresh()
        before = d.to_dict()
        assert dlg.boxes["factor"].text().endswith("different")
        assert dlg.style_box.currentIndex() == -1
        assert d.to_dict() == before           # showing it writes nothing
        dlg.boxes["factor"].setValue(1.6)
        assert d.links[("SPECIES_SEEDB", finals[4])].factor == 1.6
        assert d.links[("SPECIES_SEEDB", finals[1])].factor == 1.53  # unused
        # A move can go to all of them at once.
        dlg.ask_move = lambda *a, **k: (33, "MOVE_EMBER")
        dlg.p_add.click()
        assert all((33, "MOVE_EMBER") in dlg.design.generate()[f].pairs
                   for f in finals)
        assert "MOVE_EMBER" not in [
            m for _l, m in d.generate()["SPECIES_SEEDB"].pairs]
        # A first stage has no style and says why.
        dlg.tick(["SPECIES_SEEDA"])
        assert "starts the family" in dlg.p_title.text()
        # How it works: a resizable window that scrolls.
        orig = ld.QDialog.exec
        ld.QDialog.exec = lambda self: 0
        try:
            dlg._how()
        finally:
            ld.QDialog.exec = orig
        how = dlg._how_dialog
        assert how.isSizeGripEnabled() and how.width() >= 700
        assert "Nincada style" in how.findChild(QTextBrowser).toPlainText()
    finally:
        dlg.hide()
        dlg.deleteLater()


def test_closing_asks_only_when_something_changed(monkeypatch):
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy(3)
    asked, answer = [], [""]

    class _Box(ld.QMessageBox):
        def exec(self):
            asked.append(self.text())
            self._hit = next(b for b in self.buttons()
                             if b.text() == answer[0])

        def clickedButton(self):
            return self._hit
    monkeypatch.setattr(ld, "QMessageBox", _Box)
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.reject()
    assert not asked and not dlg.keep_design   # nothing changed
    for answer[0], kept, open_ in (("Go back", False, True),
                                   ("Throw away", False, False),
                                   ("Keep for later", True, False)):
        dlg = ld.FamilyLearnsetDesigner(None, d)
        dlg.show()
        dlg.boxes["factor"].setValue(dlg.boxes["factor"].value() + 0.1)
        dlg.reject()
        assert (dlg.keep_design, dlg.isVisible()) == (kept, open_)
        dlg.hide()
    assert len(asked) == 3
    # The third way out: apply what was changed here, and nothing else.
    given = []
    dlg = ld.FamilyLearnsetDesigner(
        None, d, on_apply=lambda sugs: given.extend(sugs) or True)
    dlg.show()
    dlg.typed_level(finals[0], "MOVE_THRASH", 77)
    dlg.refresh()
    answer[0] = "Apply to " + dlg.name(finals[0]) + " and close"
    dlg.reject()
    assert [g.species for g in given] == [finals[0]] and not dlg.isVisible()


def test_member_tables_scroll_sideways_instead_of_squeezing(tmp_path):
    """A large family's columns keep a readable width and the table scrolls
    left and right; a small one still fills the width (2026-12-28)."""
    import ui.family_tab as ft
    tab, _root, _m = _tab(tmp_path, [])
    tab.load_species("SPECIES_EEVEE")            # six members
    tab._pages.setCurrentWidget(tab._lvl_page)
    tab.refresh()
    # The table itself is made narrow: how far the whole tab can shrink
    # depends on the font, which an earlier test may have changed.
    tab._lvl_grid.setFixedWidth(420)
    tab.show()
    _APP.processEvents()
    try:
        for grid in (tab._lvl_grid, tab._grid, tab._matrix):
            hh = grid.horizontalHeader()
            assert hh.minimumSectionSize() == ft.MEMBER_COLUMN_MIN
        g = tab._lvl_grid
        assert g.columnCount() >= 6
        _APP.processEvents()
        assert all(g.horizontalHeader().sectionSize(c) >= ft.MEMBER_COLUMN_MIN
                   for c in range(g.columnCount()))
        assert g.horizontalScrollBar().maximum() > 0
    finally:
        tab.hide()


def test_a_delay_set_by_hand_is_used_exactly():
    """The latest level must not cut back a delay the user typed."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    link = d.links[("SPECIES_SEEDA", "SPECIES_SEEDB")]
    link.top_level = 64                    # SEEDA's list reaches Lv 90
    dlg = ld.FamilyLearnsetDesigner(None, d)
    assert dlg.ticked == ["SPECIES_SEEDB"]
    # A starting limit that does nothing is not shown as if it did …
    assert dlg.boxes["top_level"].text() == "No limit"
    assert link.top_level == 64            # … and looking changes nothing
    dlg.boxes["factor"].setValue(1.1)
    dlg.refresh()
    assert dlg.boxes["top_level"].text() == "No limit"
    props = d.generate()
    assert (97, "MOVE_OUTRAGE") in props["SPECIES_SEEDB"].pairs    # 16+74x1.1
    # Only that evolution changed.
    assert all(d.links[("SPECIES_SEEDB", f)].factor != 1.1 for f in finals)


def test_one_pokemon_can_be_applied_alone_and_the_window_stays():
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    given = []
    dlg = ld.FamilyLearnsetDesigner(
        None, d, names={"SPECIES_SEEDB": "Seedb"},
        on_apply=lambda sugs: given.append([s.species for s in sugs]) or True)
    dlg.show()
    try:
        assert dlg.apply_btn.text() == "Apply to Seedb only"
        dlg.apply_btn.click()
        assert given == [["SPECIES_SEEDB"]] and dlg.isVisible()
        assert dlg._rows_of["SPECIES_SEEDB"].text(2).endswith("applied")
        assert "suggested" in dlg._rows_of[finals[0]].text(2)
        # Then the rest: only what is not applied yet is handed over.
        dlg.apply_all_btn.click()
        assert given[1:] == [finals]
        assert not dlg.pending(dlg.members)
        # A style that strips moves from later stages is said at once.
        dlg.style_box.setCurrentIndex(
            dlg.style_box.findData(fd.PATTERN_RESTRICTED))
        assert "now learn fewer too" in dlg.status.text()
        dlg.undo()
        # Refused by the program: said so, and still not applied.
        dlg._on_apply = lambda sugs: False
        dlg.boxes["factor"].setValue(1.9)
        dlg.apply(dlg.ticked)
        assert "Nothing was applied" in dlg.status.text()
        assert "SPECIES_SEEDB" in dlg.pending(dlg.members)
    finally:
        dlg.hide()
        dlg.deleteLater()


@pytest.mark.parametrize("shared", [False, True])
def test_apply_gives_a_species_without_its_own_list_one(tmp_path, shared):
    """No row in the level-up table, or a row pointing at another species'
    list: File > Save gives it its own and leaves the others alone."""
    import os
    root = H.make_project(tmp_path / "p")
    base = os.path.join(root, "src", "data", "pokemon")
    ptr = os.path.join(base, "level_up_learnset_pointers.h")
    lvl = os.path.join(base, "level_up_learnsets.h")
    text = open(ptr, encoding="utf-8", newline="").read()
    row = "[SPECIES_IVYSAUR] = sIvysaurLevelUpLearnset"
    line = next(x for x in text.splitlines(True) if row in x)
    text = text.replace(line, line.replace(
        "sIvysaur", "sMewtwo") if shared else "")
    open(ptr, "w", encoding="utf-8", newline="").write(text)
    lists = open(lvl, encoding="utf-8", newline="").read()
    m = H.load_manager(root)
    w, MW = H.save_window(root, m)
    assert "SPECIES_IVYSAUR" in sj.ProjectFacts(root).level_up_species
    doc = sj.export_species(m, root, ["SPECIES_IVYSAUR"])
    doc["species"]["SPECIES_IVYSAUR"]["level_up_moves"] = [
        {"level": 1, "move": "MOVE_TACKLE"}, {"level": 9, "move": "MOVE_CUT"}]
    plan = sj.plan_import(m, root, doc)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sj.apply_import(m, root, plan) == ["SPECIES_IVYSAUR"]
    H.run_save(w, MW)
    assert w._write_failures == []
    after = open(lvl, encoding="utf-8", newline="").read()
    assert after.startswith(lists.rstrip())        # no existing list touched
    # sIvysaurLevelUpLearnset still exists, so the new list gets a new name.
    assert "static const u16 sIvysaur2LevelUpLearnset[]" in after
    new = open(ptr, encoding="utf-8", newline="").read()
    old_rows, new_rows = text.splitlines(), new.splitlines()
    want = "[SPECIES_IVYSAUR] = sIvysaur2LevelUpLearnset,"
    assert [r for r in new_rows if r not in old_rows] == ["    " + want]
    assert new.count("SPECIES_IVYSAUR]") == 1
    again = sj.export_species(H.load_manager(root), root,
                              ["SPECIES_IVYSAUR", "SPECIES_MEWTWO"])
    got = again["species"]["SPECIES_IVYSAUR"]["level_up_moves"]
    assert [(e["level"], e["move"]) for e in got] == [
        (1, "MOVE_TACKLE"), (9, "MOVE_CUT")]
    assert len(again["species"]["SPECIES_MEWTWO"]["level_up_moves"]) > 2


def test_learnset_row_is_added_whatever_the_table_ends_like():
    t = "const u16 *const gLevelUpLearnsets[NUM_SPECIES] =\n{\n    " \
        "[SPECIES_A] = sALevelUpLearnset%s\n};\n"
    add = fl.point_learnset_at
    for tail in (",", "", " // last one", ", // last one"):
        out = add(t % tail, "SPECIES_B", "sBLevelUpLearnset")
        assert out.endswith("\n    [SPECIES_B] = sBLevelUpLearnset,\n};\n")
        assert "sALevelUpLearnset," in out
        assert add(out, "SPECIES_B", "sX") == \
            out.replace("sBLevelUpLearnset", "sX")
    two = t % ",\n#if A\n[SPECIES_B] = x,\n#else\n[SPECIES_B] = y,\n#endif"
    assert add(two, "SPECIES_B", "sX") is None
    assert add("", "SPECIES_B", "sX") is None


# ── options of the first designers, restored (2026-12-29) ───────────────────

def test_a_stage_can_be_built_from_another_member():
    d, finals = _branchy()
    a, b = finals[:2]
    d.links[("SPECIES_SEEDB", a)].build_from = "SPECIES_SEEDA"
    d.links[("SPECIES_SEEDB", a)].factor = 1.0
    got = d.generate()
    assert [e.move for e in got[a].entries if e.level > 1] == \
        [e.move for e in got["SPECIES_SEEDA"].entries if e.level > 1]
    # A change that stays on, or reaches from, the skipped stage is not in it.
    d.add_op("SPECIES_SEEDB", fd.Op(fd.OP_ADD, "MOVE_CUT", level=9))
    got = d.generate()
    assert "MOVE_CUT" not in [e.move for e in got[a].entries]
    assert "MOVE_CUT" in [e.move for e in got[b].entries]
    # Nobody can build on something that builds on it, stored or chosen.
    assert b not in d.sources("SPECIES_SEEDB")
    assert a in d.sources("SPECIES_SEEDB")       # it no longer does
    other, _f = _branchy()
    stored = d.to_dict()
    stored["links"]["SPECIES_SEEDA>SPECIES_SEEDB"]["build_from"] = b
    assert other.load_dict(stored)
    assert other.source("SPECIES_SEEDB") == "SPECIES_SEEDA"
    assert other.source(a) == "SPECIES_SEEDA"
    other.generate()


def test_levels_can_be_kept_apart_and_present_moves_kept():
    d, finals = _branchy()
    f = finals[0]
    plan = d.links[("SPECIES_SEEDB", f)]
    d.current[f] = [(1, "MOVE_POUND"), (33, "MOVE_CUT")]
    before = d.generate()[f].pairs
    assert "MOVE_CUT" not in dict((m, l) for l, m in before)
    plan.keep_own, plan.min_gap = True, 6
    pairs = d.generate()[f].pairs
    assert any(m == "MOVE_CUT" for _l, m in pairs)
    assert {m for _l, m in before} <= {m for _l, m in pairs}
    levels = sorted({l for l, _m in pairs if l > 1})
    low = [b - a for a, b in zip(levels, levels[1:]) if b < 90]
    assert low and min(low) >= 6 and max(levels) <= 100
    d.links[("SPECIES_SEEDB", f)].keep_own = False
    assert not any(m == "MOVE_CUT" for _l, m in d.generate()[f].pairs)


def test_a_latest_level_the_user_sets_is_always_kept():
    """It used to be passed over when the stage before learns later."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()                 # the first stage goes up to 90
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(finals)
    dlg.set_setting("top_level", 60)
    dlg.refresh()
    for f in finals:
        assert max(l for l, _m in dlg.proposals[f].pairs) == 60
    assert dlg.boxes["top_level"].value() == 60
    dlg.set_setting("factor", 1.5)         # a rate by hand leaves it on …
    dlg.refresh()
    assert dlg.boxes["top_level"].value() == 60
    # … and is really used: only the end is squeezed.
    parent = {m: l for l, m in dlg.proposals["SPECIES_SEEDB"].pairs}
    upto, n = dlg.proposals[finals[0]].squeezed
    assert n < sum(l > 1 for l in parent.values())
    for e in dlg.proposals[finals[0]].entries:
        if 1 < e.level <= upto:
            assert e.level > parent[e.move]


def test_only_the_end_is_squeezed_to_a_last_level():
    rate = [8, 11, 18, 25, 35, 50, 65, 83, 95, 96, 97, 98, 99, 100]
    lv = list(rate)
    assert fd._squeeze_end(lv, 70) == (35, 9)
    assert lv[:5] == rate[:5] and lv[-1] == 70
    assert min(b - a for a, b in zip(lv, lv[1:])) >= 3
    lv = [4, 10, 57, 80]                    # one move too late: only that one
    assert fd._squeeze_end(lv, 65) == (57, 1) and lv == [4, 10, 57, 65]
    lv = [4, 10, 57]
    assert fd._squeeze_end(lv, 65) is None and lv == [4, 10, 57]
    lv = list(range(2, 12))                 # hardly any room
    assert fd._squeeze_end(lv, 6) and max(lv) <= 6


def test_a_kept_move_can_be_changed_like_any_other():
    """Changing the level of a move kept from its present list deleted it."""
    d, finals = _branchy()
    f = finals[0]
    d.current[f] = [(7, "MOVE_CUT")]
    d.links[("SPECIES_SEEDB", f)].keep_own = True
    assert (7, "MOVE_CUT") in d.generate()[f].pairs
    d.add_op(f, fd.Op(fd.OP_LEVEL, "MOVE_CUT", level=10, propagate=False))
    assert [l for l, m in d.generate()[f].pairs if m == "MOVE_CUT"] == [10]
    d.ops[f] = []
    d.add_op(f, fd.Op(fd.OP_ADD, "MOVE_CUT", level=30, propagate=False))
    assert [l for l, m in d.generate()[f].pairs if m == "MOVE_CUT"] == [7, 30]
    d.ops[f] = []
    d.add_op(f, fd.Op(fd.OP_REMOVE, "MOVE_CUT", propagate=False))
    assert not [1 for _l, m in d.generate()[f].pairs if m == "MOVE_CUT"]


def test_one_move_is_changed_on_every_ticked_pokemon_at_once():
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(finals)
    dlg._op(finals, fd.Op(fd.OP_REPLACE, "MOVE_LEER", new_move="MOVE_CUT"))
    dlg.refresh()
    for f in finals:
        moves = [m for _l, m in dlg.proposals[f].pairs]
        assert "MOVE_CUT" in moves and "MOVE_LEER" not in moves
    assert "MOVE_LEER" in [m for _l, m in dlg.proposals["SPECIES_SEEDB"].pairs]
    # The whole family: a stage that got it from the one before is not
    # changed twice, so no change is left finding nothing.
    dlg.tick(dlg.members)
    dlg._op(dlg.members, fd.Op(fd.OP_REPLACE, "MOVE_BITE",
                               new_move="MOVE_FLY"))
    dlg.refresh()
    assert not any(p.unused for p in dlg.proposals.values())
    assert all("MOVE_BITE" not in [m for _l, m in p.pairs]
               for p in dlg.proposals.values())
    dlg.undo()
    assert all("MOVE_BITE" in [m for _l, m in p.pairs]
               for p in dlg.proposals.values())
    dlg.tick(finals)
    dlg._drop_all()
    dlg.refresh()
    assert not any(d.ops[f] for f in finals)


def test_typing_in_the_table_sets_and_adds_levels():
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.show()
    f, t = finals[0], dlg.table
    col = 1 + dlg.members.index(f)

    def at(mv):
        return next(r for r in range(1, t.rowCount())
                    if t.item(r, 0).data(ld._ROLE) == mv)
    t.setCurrentCell(at("MOVE_SLAM"), col)
    QTest.keyClick(t, "5")                 # opens the cell …
    ed = t.findChild(ld.QLineEdit)
    assert ed.text() == "5"                # … replacing what was there
    QTest.keyClick(ed, "2")
    QTest.keyClick(ed, Qt.Key.Key_Return)
    _APP.processEvents()                   # the cell commits
    dlg.refresh()
    assert 52 in [l for l, m in dlg.proposals[f].pairs if m == "MOVE_SLAM"]
    assert t.currentRow() == at("MOVE_SLAM")     # follows its move
    t.setCurrentCell(at("MOVE_SLAM"), col)
    QTest.keyClick(t, Qt.Key.Key_Delete)
    dlg.refresh()
    assert not [1 for _l, m in dlg.proposals[f].pairs if m == "MOVE_SLAM"]
    dlg.hide()


def test_the_window_fits_the_screen():
    import ui.dialogs.family_learnset_designer as ld
    d, _finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    room = dlg.screen().availableGeometry()
    assert dlg.height() + 40 <= max(room.height(), dlg.minimumSizeHint()
                                    .height() + 40)


def test_a_wanted_distance_between_moves_is_kept_or_said():
    """It left two moves on one level, ran past the latest level and broke
    again when an earlier stage changed, all without a word."""
    assert fd._spaced([5, 6, 7], [False] * 3, 3, None) == [5, 8, 11]
    assert fd._spaced([68, 69, 70], [False] * 3, 5, 70) == [60, 65, 70]
    assert fd._spaced([20, 49, 50], [False, False, True], 5, 70) == \
        [20, 55, 50]                                   # yours stays
    assert fd._spaced([20, 49, 50], [False, False, True], 5, 52) == \
        [20, 45, 50]                                   # no room after it
    assert fd._spaced([6, 7], [False, True], 4, None) == [11, 7]   # later
    assert fd._spaced([49, 50], [True, True], 5, 70) is None
    d, finals = _branchy()
    f = finals[0]
    plan = d.links[("SPECIES_SEEDB", f)]
    plan.top_level, plan.top_exact, plan.min_gap = 60, True, 9

    def gaps():
        lv = [l for l, _m in d.generate()[f].pairs if l > 1]
        assert max(lv) <= 60
        return min(b - a for a, b in zip(lv, lv[1:]))
    assert gaps() >= 9
    d.add_op("SPECIES_SEEDA", fd.Op(fd.OP_ADD, "MOVE_CUT", level=13))
    assert gaps() >= 9
    d.add_op(f, fd.Op(fd.OP_LEVEL, "MOVE_SLAM", level=40, propagate=False))
    assert gaps() >= 9
    assert (40, "MOVE_SLAM") in d.generate()[f].pairs
    plan.min_gap = 20                                  # impossible: said
    prop = d.generate()[f]
    said = [w for w in prop.warnings if "do not fit" in w]
    assert said and not any(w in prop.notes for w in said)


def test_a_limit_that_brings_moves_forward_says_earlier():
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(finals)
    dlg.set_setting("top_level", 50)
    dlg.refresh()
    prop = dlg.proposals[finals[0]]
    assert prop.used_rate is None and prop.squeezed is not None
    assert {e.source for e in prop.entries if e.level > 1} >= {
        fd.SRC_EARLIER}
    assert "to 50" in dlg.style_text(finals[0])
    assert "squeezed in to end by Lv 50" in dlg.p_note.text()
    lv = [l for l, _m in prop.pairs if l > 1]
    assert len(set(lv)) == len(lv)                     # none piled up


def test_a_typed_move_name_counts_at_once():
    from PyQt6.QtWidgets import QPushButton
    from PyQt6.QtWidgets import QComboBox
    from ui.dialogs.family_move_entry import MoveEntryDialog

    def combo(move="MOVE_NONE"):
        c = QComboBox()
        c.setEditable(True)
        for label, mv in (("-$$$", "MOVE_NONE"), ("Cut", "MOVE_CUT"),
                          ("Fly", "MOVE_FLY")):
            c.addItem(label, mv)
        c.setCurrentIndex(max(0, c.findData(move)))
        return c
    dlg = MoveEntryDialog(None, "x", move_combo=combo, level=3)
    ok = [b for b in dlg.findChildren(QPushButton) if b.isDefault()
          or "OK" in b.text()][0]
    assert dlg.move.currentText() == "" and not ok.isEnabled()
    dlg.move.setEditText("fly")
    assert ok.isEnabled() and dlg.value() == (3, "MOVE_FLY")
    dlg.move.setEditText("fl")
    assert not ok.isEnabled()
    # A move the project's list does not have stays itself.
    dlg = MoveEntryDialog(None, "x", move="MOVE_ODD", move_combo=lambda m: (
        lambda c: (c.setEditText("Odd"), c)[1])(combo()), level=3)
    assert dlg.value() == (3, "MOVE_ODD")


def test_colours_follow_the_final_levels_and_dialogs_never_guess():
    """Levels moved by the wanted distance kept the colour of the limit
    ("earlier" on a later level); Remove opened on a move clicked in another
    Pokémon's column."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    f = finals[0]
    plan = d.links[("SPECIES_SEEDB", f)]
    plan.top_level, plan.top_exact, plan.min_gap = 60, True, 9
    parent = d.generate()["SPECIES_SEEDB"]
    at = {}
    for lv, mv in parent.pairs:
        at.setdefault(mv, set()).add(lv)
    want = {fd.SRC_DELAYED: lambda a, b: a > b,
            fd.SRC_EARLIER: lambda a, b: a < b,
            fd.SRC_INHERITED: lambda a, b: a == b}
    seen = 0
    for e in d.generate()[f].entries:
        if e.source in want and e.level > 1 and len(at[e.move]) == 1:
            assert want[e.source](e.level, next(iter(at[e.move]))), e
            seen += 1
    assert seen >= 2
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick([f])
    known = [(e.move, 1) for e in dlg.proposals[f].entries]
    from PyQt6.QtWidgets import QDialogButtonBox
    for move, ready in (("", False), (known[0][0], True)):
        box = ld._TickedMoveDialog(dlg, "Remove a move", "Remove:", known, 1,
                                   move, fd.OP_REMOVE)
        ok = box.findChild(QDialogButtonBox).button(
            QDialogButtonBox.StandardButton.Ok)
        assert ok.isEnabled() is ready


def test_a_change_says_what_else_it_moved():
    """A move at a level of its own pushed others away, and finished
    evolutions swapped a starting move, without a word."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    f = finals[0]
    dlg.tick([f])
    dlg.set_setting("min_gap", 5)
    dlg.refresh()
    assert "Moved: " in dlg.status.text()            # a setting says so too
    lv = {m: l for l, m in dlg.proposals[f].pairs if l > 1}
    a, b = sorted(lv, key=lv.get)[:2]
    dlg.typed_level(f, a, lv[b])                 # right on top of the next
    assert "Also moved: " in dlg.status.text()
    assert dlg.move_label(b) in dlg.status.text()
    p = d.source(f)                              # finished: a full four
    d.set_pattern(p, f, fd.PATTERN_RESTRICTED)
    dlg.refresh()
    before = {m for _l, m in dlg.proposals[f].pairs}
    dlg._op([p], fd.Op(fd.OP_ADD, "MOVE_CUT",
                       level=d.links[(p, f)].known_by))
    gone = before - {m for _l, m in dlg.proposals[f].pairs}
    assert gone and "No longer learned by" in dlg.status.text()


def test_two_ways_to_evolve_into_one_pokemon():
    """Built from its other parent, it still went by the first one's level,
    and nothing said there was a choice."""
    import ui.dialogs.family_learnset_designer as ld
    sp = ["SPECIES_SEEDA", "SPECIES_SEEDB", "SPECIES_SEEDC"]
    d = _synthetic(sp, {
        "SPECIES_SEEDA": [_evo("EVO_LEVEL", 16, "SPECIES_SEEDC")],
        "SPECIES_SEEDB": [_evo("EVO_LEVEL", 36, "SPECIES_SEEDC")]},
        {"SPECIES_SEEDA": BRANCH_SEED, "SPECIES_SEEDB": BRANCH_SEED,
         "SPECIES_SEEDC": [(1, "MOVE_FLY"), (9, "MOVE_CUT")]})
    c = "SPECIES_SEEDC"
    p = d.parent[c]
    q = next(m for m in sp if m not in (c, p))
    level = {"SPECIES_SEEDA": 16, "SPECIES_SEEDB": 36}
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick([c])
    assert "also evolves from" in dlg.p_note.text()
    assert "learns them now" in dlg.p_note.text()      # Fly and Cut
    assert d.links[(p, c)].delay_after == level[p]
    d.set_link_settings(p, c, {"build_from": q})
    assert d.links[(p, c)].delay_after == level[q]
    e = copy.deepcopy(d)
    e.reset_link(p, c)
    e.load_dict(json.loads(json.dumps(d.to_dict())))
    assert e.links[(p, c)].delay_after == level[q]
    d.set_link_settings(p, c, {"delay_after": level[p]})   # by hand: stays
    e.load_dict(json.loads(json.dumps(d.to_dict())))
    assert e.links[(p, c)].delay_after == level[p]
    d.set_link_settings(p, c, {"keep_own": True})
    assert not d.lost(c, d.generate()[c])


def test_a_setting_typed_in_steps_is_told_as_one_change():
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick([finals[0]])
    dlg.refresh()
    was = dlg.proposals[finals[0]].pairs
    for v in (1.0, 1.0, 1.4):                    # typing 1 . 4
        dlg.set_setting("factor", v)
        dlg.refresh()
    now = dlg.proposals[finals[0]].pairs
    old = {m: max(l for l, x in was if x == m) for _l, m in was}
    new = {m: max(l for l, x in now if x == m) for _l, m in now}
    first = next(m for _l, m in was if old[m] != new[m])
    assert f"{old[first]} → {new[first]}" in dlg.status.text()


def test_saving_from_the_window_names_who_is_saved():
    """Its question named files only; nobody could tell whether plans that
    were not applied would be written too."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    asked = []
    dlg = ld.FamilyLearnsetDesigner(
        None, d, on_apply=lambda sugs: True,
        on_save=lambda note: asked.append(note) or len(asked) > 1)
    assert not dlg.save_btn.isEnabled()
    dlg.apply([finals[0]])
    assert dlg.save_btn.isEnabled()
    dlg.save()                                  # cancelled: still unsaved
    assert dlg.save_btn.isEnabled() and dlg._unsaved
    dlg.save()
    assert not dlg.save_btn.isEnabled() and not dlg._unsaved
    assert dlg.name(finals[0]) in asked[0] and "stay plans" in asked[0]


def test_a_set_limit_stays_on_the_label_and_kept_moves_stay_put():
    """The label dropped "to 65" when the limit had nothing to squeeze: it
    looked wiped. A kept move was pushed a level by its neighbour. A family
    nobody planned read "planned"."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    f = finals[0]
    dlg = ld.FamilyLearnsetDesigner(None, d)
    assert dlg._rows_of[f].text(2).endswith("suggested")
    assert "suggested moves" in dlg.status.text()
    dlg.tick([f])
    dlg.set_setting("factor", 1.0)
    dlg.set_setting("top_level", 100)
    dlg.set_setting("min_gap", 2)
    dlg.refresh()
    assert dlg.proposals[f].used_rate is None
    assert dlg.style_text(f) == "Progressive ×1.00 to 100, 2 apart"
    assert dlg._rows_of[f].text(2).endswith("planned")
    kept = [fd.Entry(7, "MOVE_A", fd.SRC_INHERITED),
            fd.Entry(7, "MOVE_B", fd.SRC_KEPT)]
    d.links[("SPECIES_SEEDB", f)].min_gap = 1
    out = {e.move: e.level for e in d._space(f, kept)}
    assert out == {"MOVE_A": 8, "MOVE_B": 7}


def test_each_style_says_what_it_does_to_the_list():
    """The names meant little, and two descriptions called moves "its own"
    that stay the parent's until the user picks others. What each says is
    checked against the list it makes."""
    import ui.dialogs.family_learnset_designer as ld
    from PyQt6.QtWidgets import QStyleOptionViewItem
    d, finals = _branchy()
    f, b = finals[0], "SPECIES_SEEDB"
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick([f])
    assert set(ld.PATTERN_LINE) == set(fd.PATTERNS)
    label = dlg.form.labelForField(dlg.boxes["known_by"])
    rows = dlg.style_box.itemDelegate()
    option = QStyleOptionViewItem()
    for i, pat in enumerate(fd.PATTERNS):
        dlg.style_box.setCurrentIndex(i)
        dlg.refresh()
        d.set_link_settings(b, f, {"relearn": 0, "known_by": 20})
        dlg.refresh()
        text = ld.PATTERN_LINE[pat]
        assert dlg.style_line.text() == text
        # … and it is under the name in the open list, before picking.
        index = dlg.style_box.model().index(i, 0)
        name, top, line, below = rows._parts(option, index)
        assert (name, line) == (fd.PATTERN_LABELS[pat], text)
        assert rows.sizeHint(option, index).height() >= top + below > top
        old = dlg.proposals[b].pairs
        new = dlg.proposals[f].pairs
        later = [x for x in new if x[0] > 1]
        slots = dlg.slots[f]
        if "every move of the stage before" in text:
            assert {m for _l, m in new} == {m for _l, m in old} and not slots
        if "at the same levels." in text:
            assert later == [x for x in old if x[0] > 1]
        if "move of the stage before stays" in text:
            assert slots and all((s.level, s.move) in old and
                                 (s.level, s.move) in new for s in slots)
        if "missing until you pick" in text:
            assert slots and not any(s.move for s in slots)
            assert len(slots) == (3 if "Those two and one" in text else 1)
        if "learns nothing more" in text or "only two more" in text:
            assert new and not later
        if "only the last move of the stage before" in text:
            assert later == [old[-1]]
        if "Takes nothing" in text:
            assert new == [x for x in d.current[f]]
        if dlg.form.isRowVisible(dlg.boxes["known_by"]):
            assert label.text() == ("Its own moves start after level:"
                                    if pat == fd.PATTERN_SPLIT else
                                    "Starting moves known by level:")


def test_how_it_works_names_everything_as_the_window_does():
    """It named a button that no longer existed and left out most settings."""
    import re
    import ui.dialogs.family_learnset_designer as ld
    from PyQt6.QtWidgets import QCheckBox, QPushButton
    d, finals = _branchy()
    dlg = ld.FamilyLearnsetDesigner(None, d)
    told = re.sub(r"<[^>]+>", "", ld.HOW_IT_WORKS)
    names = {b.text() for b in dlg.findChildren(QPushButton)
             if b is not dlg.apply_btn} - {"How it works…", "Close"}
    names |= {b.text() for b in dlg.findChildren(QCheckBox)}
    for pat in fd.PATTERNS:
        dlg.tick([finals[0]])
        dlg.style_box.setCurrentIndex(dlg.style_box.findData(pat))
        dlg.refresh()
        assert fd.PATTERN_LABELS[pat] in told
        for key, box in dlg.boxes.items():
            label = dlg.src_lbl if key == "build_from" else \
                dlg.form.labelForField(box)
            if dlg.form.isRowVisible(box) and label is not None:
                names.add(label.text().rstrip(":"))
    assert {"Rate (higher = later)", "Its own moves start after level",
            "Save All…"} <= names
    missing = sorted(n for n in names if n and n not in told)
    assert not missing, missing


def test_evolutions_can_build_on_the_moves_a_middle_stage_has_now():
    """A middle stage with a finished list of its own (imported or edited by
    hand) can be what its evolutions are built from: owner, 2026-12-29."""
    import ui.dialogs.family_learnset_designer as ld
    d, finals = _branchy()
    mid = "SPECIES_SEEDB"
    real = [(1, "MOVE_POUND"), (16, "MOVE_BONE_CLUB"), (40, "MOVE_THRASH")]
    d.current[mid] = list(real)
    d.add_op(mid, fd.Op(fd.OP_ADD, "MOVE_CUT", level=9))
    dlg = ld.FamilyLearnsetDesigner(None, d)
    dlg.tick(finals)
    box = dlg.boxes["build_from"]
    names = [box.itemText(i) for i in range(box.count())]
    mid_name = dlg.name(mid)
    assert names[:2] == [f"{mid_name} as planned here",
                         f"{mid_name} as it is now"]
    assert box.currentIndex() == 0
    old = {m: dlg.proposals[m].pairs for m in dlg.members}
    assert "MOVE_BONE_CLUB" not in dict((m, l) for l, m in old[finals[0]])
    rates = {f: d.links[(mid, f)].factor for f in finals}

    box.setCurrentIndex(1)
    # The middle stage keeps exactly its list, so applying the whole family
    # cannot replace it, and every evolution is made from it.
    assert dlg.proposals[mid].pairs == real
    assert mid not in dlg.pending(dlg.members)
    for f in finals:
        got = {e.move: e.level for e in dlg.proposals[f].entries
               if e.level > 1}
        assert set(got) == {"MOVE_BONE_CLUB", "MOVE_THRASH"}
        assert got["MOVE_BONE_CLUB"] > 16
        assert d.links[(mid, f)].factor == rates[f]
        assert d.links[(mid, f)].pattern == fd.PATTERN_PROGRESSIVE
    assert mid_name in dlg.status.text()
    head = dlg.table.horizontalHeaderItem(1 + dlg.members.index(mid))
    assert head.text() == f"{mid_name}\na list of its own"
    assert "nothing comes from" in head.toolTip()
    assert box.currentText() == f"{mid_name} (the stage before)"

    # It is remembered, and follows the list the stage has next time.
    again, _f = _branchy()
    again.current[mid] = [(1, "MOVE_POUND"), (20, "MOVE_CUT")]
    assert not again.load_dict(json.loads(json.dumps(d.to_dict())))
    assert "MOVE_CUT" in [e.move for e in again.generate()[finals[0]].entries]

    dlg.undo()
    assert {m: dlg.proposals[m].pairs for m in dlg.members} == old


def test_keeping_the_present_moves_uses_what_was_applied_here():
    d, finals = _branchy()
    mid = "SPECIES_SEEDB"
    d.current[mid] = [(5, "MOVE_CUT")]
    d.applied[mid] = [(7, "MOVE_FLY")]
    d.keep_now(mid)
    assert d.generate()[mid].pairs == [(7, "MOVE_FLY")]
