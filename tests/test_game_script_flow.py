"""Script-flow checks of vanilla's "already done" gates — walked, not
text-compared.

WHY. On 2026-11-25..28 a PorySuite test, run against the live game, made
EVENTide strip opening condition checks out of shared scripts
(``move_tutors.inc``, ``cable_club.inc``, ``event_scripts.s``). Every file
stayed valid text and the ROM still built; the game simply handed out a
one-time reward forever. Comparing text or building cannot see that. This
walks each script through ``tests/_script_sim.py`` for the scenarios that
matter and checks WHERE it goes.

These run against a private copy of the read-only vanilla reference ONLY.
They check the simulator and the scenarios, which are reusable on any
project: ``check(program, constants, ...)`` with ``sim.load_project(root)``.
They deliberately do not assert anything about a user's own game — what a
user's scripts say is their content. What protects a user's shared scripts
from the editor is a test on the CODE: the whole-tree untouched-save sweep
(tests/test_eventide_untouched_save_sweep.py).

These are statements about SCRIPT FLOW. The simulator does not run the
game's C code; it is not an in-game test.
"""
from __future__ import annotations

import pytest

import _script_sim as sim


@pytest.fixture(scope='module')
def world(vanilla_mirror):
    """(program, constants) of a private copy of the vanilla reference."""
    root = str(vanilla_mirror)
    return sim.load_project(root), sim.load_constants(root)


# ── scenarios: (entry, scenario kwargs, labels that MUST be visited,
#                labels that must NOT be visited, items that must NOT be
#                given) ─────────────────────────────────────────────────────

_TUTORS = [
    ('VictoryRoad_2F_EventScript_DoubleEdgeTutor', 'DOUBLE_EDGE', 'DoubleEdge'),
    ('RockTunnel_B1F_EventScript_RockSlideTutor', 'ROCK_SLIDE', 'RockSlide'),
    ('MtEmber_Exterior_EventScript_ExplosionTutor', 'EXPLOSION', 'Explosion'),
    ('Route4_EventScript_MegaPunchTutor', 'MEGA_PUNCH', 'MegaPunch'),
    ('Route4_EventScript_MegaKickTutor', 'MEGA_KICK', 'MegaKick'),
    ('FuchsiaCity_EventScript_SubstituteTutor', 'SUBSTITUTE', 'Substitute'),
    ('SevenIsland_EventScript_SwordsDanceTutor', 'SWORDS_DANCE',
     'SwordsDance'),
    ('PewterCity_Museum_1F_EventScript_SeismicTossTutor', 'SEISMIC_TOSS',
     'SeismicToss'),
    ('FourIsland_House1_EventScript_BodySlamTutor', 'BODY_SLAM', 'BodySlam'),
]


def _scenarios():
    out = []
    for entry, flag, stem in _TUTORS:
        # Already taught: straight to the "taught" branch, no offer.
        out.append((f'{stem} tutor, already taught', entry,
                    dict(flags={f'FLAG_TUTOR_{flag}'}),
                    [f'EventScript_{stem}Taught'],
                    [], f'Text_{stem}Teach'))
        # First meeting, player says no: the offer IS made.
        out.append((f'{stem} tutor, first meeting', entry,
                    dict(answers=['NO']),
                    [f'EventScript_{stem}Declined'],
                    [f'EventScript_{stem}Taught'], None))
    out += [
        ('Cape Brink tutor, all moves taught',
         'TwoIsland_CapeBrink_House_EventScript_StarterTutor',
         dict(flags={'FLAG_LEARNED_ALL_MOVES_AT_CAPE_BRINK'}),
         ['CapeBrinkTutor_EventScript_TaughtAllMoves'], [], None),
        ('Cape Brink tutor, move just taught',
         'TwoIsland_CapeBrink_House_EventScript_StarterTutor',
         dict(flags={'FLAG_TEMP_2'}),
         ['CapeBrinkTutor_EventScript_MoveJustTaught'],
         ['CapeBrinkTutor_EventScript_TaughtAllMoves'], None),
        ('VS Seeker woman, already given',
         'VermilionCity_PokemonCenter_1F_EventScript_VSSeekerWoman',
         dict(flags={'FLAG_GOT_VS_SEEKER'}),
         ['VermilionCity_PokemonCenter_1F_EventScript_ExplainVSSeeker'],
         [], 'giveitem:ITEM_VS_SEEKER'),
        ('Profile Lady, profile given this visit',
         'MysteryEventClub_EventScript_Woman',
         dict(variables={'VAR_TEMP_1': 1}),
         ['EventScript_AlreadyGaveProfile'], ['EventScript_AskForProfile'],
         None),
        ('Profile Lady, profile given before',
         'MysteryEventClub_EventScript_Woman',
         dict(flags={'FLAG_SYS_SET_TRAINER_CARD_PROFILE'}, answers=['NO']),
         ['EventScript_GivenProfileBefore'], ['EventScript_AlreadyGaveProfile'],
         None),
    ]
    for state, handler in (
            ('USING_SINGLE_BATTLE', 'EventScript_OnLoadFromColosseum'),
            ('USING_DOUBLE_BATTLE', 'EventScript_OnLoadFromColosseum'),
            ('USING_MULTI_BATTLE', 'EventScript_OnLoadFromColosseum'),
            ('USING_TRADE_CENTER', 'EventScript_OnLoadFromTradeCenter'),
            ('USING_UNION_ROOM', 'EventScript_OnLoadFromUnionRoom'),
            ('USING_BERRY_CRUSH', 'EventScript_OnLoadFromBerryCrush'),
            ('USING_MINIGAME', 'EventScript_OnLoadFromGameCorner')):
        out.append((f'Cable Club load, returning ({state})',
                    'CableClub_OnLoad',
                    dict(variables={'VAR_CABLE_CLUB_STATE': state}),
                    [handler], [], None))
    out.append(('Cable Club load, ordinary entry', 'CableClub_OnLoad',
                dict(variables={'VAR_CABLE_CLUB_STATE': 0}), [],
                ['EventScript_OnLoadFromColosseum',
                 'EventScript_OnLoadFromTradeCenter',
                 'EventScript_OnLoadFromUnionRoom',
                 'EventScript_OnLoadFromBerryCrush',
                 'EventScript_OnLoadFromGameCorner',
                 'CableClub_EventScript_OpenDirectCornerBarrier'], None))
    return out


SCENARIOS = _scenarios()


def check(program, constants, entry, scenario, must, must_not, never):
    """Walk *entry*; return a list of problems (empty = as expected)."""
    if entry not in program.labels:
        return [f'script {entry} does not exist']
    run = sim.Run(program, constants, **scenario)
    try:
        run.run(entry)
    except sim.SimError as exc:
        return [f'walk failed: {exc} (visited {run.visited})']
    problems = []
    for label in must:
        if label not in run.visited:
            problems.append(f'did not reach {label}; went {run.visited}')
    for label in must_not:
        if label in run.visited:
            problems.append(f'reached {label}, which it must not')
    if never:
        if never.startswith('giveitem:'):
            if never.split(':', 1)[1] in run.items_given():
                problems.append(f'gave {never.split(":", 1)[1]} again')
        elif never in run.messages():
            problems.append(f'showed {never}, which it must not')
    return problems


@pytest.mark.parametrize(
    'name,entry,scenario,must,must_not,never', SCENARIOS,
    ids=[s[0] for s in SCENARIOS])
def test_the_gate_still_gates(world, name, entry, scenario, must, must_not,
                              never):
    program, constants = world
    problems = check(program, constants, entry, scenario, must, must_not,
                     never)
    assert not problems, f'{name}: ' + '; '.join(problems)


def test_vs_seeker_is_given_once_then_never_again(world):
    """First talk gives it and sets the flag; a second talk, with the flags
    the first left behind, does not give it again."""
    program, constants = world
    entry = 'VermilionCity_PokemonCenter_1F_EventScript_VSSeekerWoman'
    first = sim.Run(program, constants).run(entry)
    assert 'ITEM_VS_SEEKER' in first.items_given()
    assert 'FLAG_GOT_VS_SEEKER' in first.flags
    second = sim.Run(program, constants, flags=first.flags).run(entry)
    assert 'ITEM_VS_SEEKER' not in second.items_given(), (
        'the VS Seeker is handed out on every talk')


def test_a_removed_gate_is_caught(world):
    """The checks can see the damage they exist for: the same script with
    its opening check deleted (simulated, nothing written) fails."""
    import pathlib
    program, constants = world
    path = program.label_files['FuchsiaCity_EventScript_SubstituteTutor']
    text = pathlib.Path(path).read_text(encoding='utf-8').replace('\r\n', '\n')
    gate = '\tgoto_if_set FLAG_TUTOR_SUBSTITUTE, EventScript_SubstituteTaught\n'
    assert gate in text, 'premise: vanilla has the gate'
    root = str(pathlib.Path(path).parents[2])
    damaged = sim.load_project(root, {path: text.replace(gate, '')})
    problems = check(damaged, constants,
                     'FuchsiaCity_EventScript_SubstituteTutor',
                     dict(flags={'FLAG_TUTOR_SUBSTITUTE'}),
                     ['EventScript_SubstituteTaught'], [],
                     'Text_SubstituteTeach')
    assert problems, 'a deleted gate went unnoticed'


def test_the_simulator_follows_equ_aliases():
    """`.equ GAVE_PROFILE, VAR_TEMP_1` (the Profile Lady) — a scenario that
    sets VAR_TEMP_1 must be seen by a check written against GAVE_PROFILE."""
    prog = sim.Program()
    prog.add_text('.equ DONE, VAR_TEMP_1\n'
                  'Entry::\n\tgoto_if_eq DONE, 1, Yes\n\tend\n'
                  'Yes::\n\tsetvar DONE, 2\n\tend\n')
    run = sim.Run(prog, {}, variables={'VAR_TEMP_1': 1}).run('Entry')
    assert 'Yes' in run.visited
    assert run.vars['VAR_TEMP_1'] == 2
