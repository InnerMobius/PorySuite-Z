"""Recognising an ability's effect must not depend on one exact code layout.

Projects refactor their engine: a table of sound moves becomes a move flag, a
long speed condition is spread over more lines, a new ability is mentioned near
code that has nothing to do with redirecting moves. The Abilities tab reads the
project's source, so each of those shapes has to be understood.
"""
import pytest

from core.ability_effect_templates import (
    WEATHER_CHOICES, detect_battle_effect, generate_battle_code,
    weather_choices, weather_condition_choices)


def _project(tmp_path, **files):
    src = tmp_path / "src"
    src.mkdir()
    for name, text in files.items():
        (src / f"{name}.c").write_text(text, encoding="utf-8")
    return str(tmp_path)


@pytest.mark.parametrize("check", [
    "for (i = 0; sSoundMovesTable[i] != SOUND_MOVES_END; i++)",
    "if (gBattleMoves[move].flags & FLAG_SOUND_MOVE)",
    "if (gBattleMoves[move].flags & FLAG_SOUND)",
])
def test_sound_block_by_list_or_by_flag(tmp_path, check):
    root = _project(tmp_path, battle_util=f"""
        case ABILITYEFFECT_MOVES_BLOCK:
            if (gLastUsedAbility == ABILITY_SOUNDPROOF)
            {{
                {check}
                    effect = 1;
            }}
            break;
        """, battle_script_commands="""
        if (gBattleMons[gBattlerAttacker].ability != ABILITY_SOUNDPROOF)
        {
            gBattleMons[gBattlerAttacker].status1 = 0;
        }
        """)
    assert detect_battle_effect(root, "ABILITY_SOUNDPROOF") == ("sound_block", {})


def test_weather_speed_in_a_long_condition(tmp_path):
    root = _project(tmp_path, battle_main="""
    if (WEATHER_HAS_EFFECT
     && ((HasAbility(battler, ABILITY_SWIFT_SWIM) && gBattleWeather & B_WEATHER_RAIN)
      || (HasAbility(battler, ABILITY_CHLOROPHYLL) && gBattleWeather & B_WEATHER_SUN)
      || (HasAbility(battler, ABILITY_THIRD) && gBattleWeather & B_WEATHER_HAIL)
      || (HasAbility(battler, ABILITY_FOURTH) && gBattleWeather & B_WEATHER_SANDSTORM)))
        speed *= 2;
    """)
    assert detect_battle_effect(root, "ABILITY_SWIFT_SWIM") == (
        "weather_speed", {"weather": "B_WEATHER_RAIN"})
    assert detect_battle_effect(root, "ABILITY_CHLOROPHYLL") == (
        "weather_speed", {"weather": "B_WEATHER_SUN"})


def test_weather_without_speed_is_not_a_speed_ability(tmp_path):
    root = _project(tmp_path, battle_main="""
    if (HasAbility(battler, ABILITY_CUSTOM) && gBattleWeather & B_WEATHER_RAIN)
        healing = TRUE;
    a = 1;
    b = 2;
    speed = 3;
    """)
    assert detect_battle_effect(root, "ABILITY_CUSTOM") is None


def test_only_choosing_a_new_target_is_redirection(tmp_path):
    nearby = """
        if (gBattleMons[gBattlerTarget].status1 & STATUS1_FREEZE
         && moveType == TYPE_FIRE
         && HasAbility(gBattlerAttacker, ABILITY_CUSTOM))
            BattleScriptPush(BS_TARGET);
        """
    redirect = """
        if (moveType == TYPE_WATER && HasAbility(i, ABILITY_CUSTOM))
            gBattlerTarget = i; // redirect
        """
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert detect_battle_effect(
        _project(tmp_path / "a", battle_script_commands=nearby),
        "ABILITY_CUSTOM") is None
    assert detect_battle_effect(
        _project(tmp_path / "b", battle_script_commands=redirect),
        "ABILITY_CUSTOM") == ("lightning_rod", {"type": "TYPE_WATER"})


# ── An ability's own condition decides, never the text around its name ──────

_PINCH = """
    if (type == TYPE_GRASS && HasAbility(user, ABILITY_FIRST) && attacker->hp <= (attacker->maxHP / 3))
        gBattleMovePower = (150 * gBattleMovePower) / 100;
    if (type == TYPE_FIRE && HasAbility(user, ABILITY_SECOND) && attacker->hp <= (attacker->maxHP / 3))
        gBattleMovePower = (150 * gBattleMovePower) / 100;
    if (HasAbility(user, ABILITY_THIRD))
        attack *= 2;
    if (HasAbility(foe, ABILITY_FOURTH) && (type == TYPE_FIRE || type == TYPE_ICE))
        spAttack /= 2;
"""


@pytest.mark.parametrize("ability, expected", [
    ("ABILITY_FIRST", ("pinch_type_boost", {"type": "TYPE_GRASS"})),
    ("ABILITY_SECOND", ("pinch_type_boost", {"type": "TYPE_FIRE"})),
    ("ABILITY_THIRD", ("stat_double", {"stat": "STAT_ATK"})),
    ("ABILITY_FOURTH", ("multi_type_resist",
                        {"type1": "TYPE_FIRE", "type2": "TYPE_ICE"})),
])
def test_helper_calls_in_damage_code(tmp_path, ability, expected):
    assert detect_battle_effect(_project(tmp_path, pokemon=_PINCH),
                                ability) == expected


def test_neighbouring_code_gives_no_effect(tmp_path):
    root = _project(tmp_path, battle_script_commands="""
        if (HasAbility(gBattlerAttacker, ABILITY_CUSTOM))
            critStage++;
        if (gBattleMons[gBattlerTarget].ability == ABILITY_OTHER)
        {
            gMoveResultFlags |= MOVE_RESULT_MISSED;
            gBattlescriptCurrInstr = BattleScript_SturdyPreventsOHKO;
        }
        if (!(HasAbility(gBattlerTarget, ABILITY_CUSTOM)) && move == 3)
            gBattlescriptCurrInstr = BattleScript_FlinchPrevention;
        """)
    assert detect_battle_effect(root, "ABILITY_CUSTOM") is None
    assert detect_battle_effect(root, "ABILITY_OTHER") == (
        "ohko_prevention", {})


def test_immunity_in_a_file_of_its_own(tmp_path):
    root = _project(tmp_path, battle_custom="""
        if (HasAbility(target, ABILITY_CUSTOM) && moveType == TYPE_GROUND)
            flags = MOVE_RESULT_MISSED | MOVE_RESULT_DOESNT_AFFECT_FOE;
        """)
    assert detect_battle_effect(root, "ABILITY_CUSTOM") == (
        "type_immunity", {"type": "TYPE_GROUND"})


def test_a_name_alone_is_not_an_effect(tmp_path):
    """A standard name in a project whose code never asks for the ability."""
    root = _project(tmp_path, battle_util="int a;")
    for const in ("ABILITY_LIQUID_OOZE", "ABILITY_STENCH", "ABILITY_DAMP",
                  "ABILITY_LIGHTNING_ROD"):
        assert detect_battle_effect(root, const) is None


def test_where_an_ability_is_used(tmp_path):
    from core.ability_code_usage import ability_uses, describe_uses
    root = _project(
        tmp_path,
        battle_extra="""
static const u16 sTable[] = {
    ABILITY_LISTED,
};
static bool8 CanAct(u8 battler)
{
    // ABILITY_COMMENTED does nothing
    gLastUsedAbility = ABILITY_NOTED;
    RecordAbilityBattle(battler, ABILITY_NOTED);
    return HasAbility(battler, ABILITY_CUSTOM);
}
""",
        battle_ai_extra="""
s32 Score(u8 battler)
{
    return HasAbility(battler, ABILITY_CUSTOM) ? 1 : 0;
}
""",
        wild_encounter="""
void Roll(void)
{
    if (ability == ABILITY_OUTSIDE)
        rate /= 2;
}
""")

    def found(const):
        return [(u.file, u.routine, u.area) for u in ability_uses(root, const)]

    assert found("ABILITY_CUSTOM") == [
        ("src/battle_ai_extra.c", "Score", "ai"),
        ("src/battle_extra.c", "CanAct", "battle")]
    assert found("ABILITY_LISTED") == [("src/battle_extra.c", "", "battle")]
    assert found("ABILITY_OUTSIDE") == [
        ("src/wild_encounter.c", "Roll", "field")]
    assert found("ABILITY_COMMENTED") == found("ABILITY_NOTED") == []
    assert describe_uses(ability_uses(root, "ABILITY_CUSTOM"), "battle") == (
        "  CanAct (src/battle_extra.c)")
    # an edited file is read again
    (tmp_path / "src" / "battle_extra.c").write_text("int nothing;\n")
    assert found("ABILITY_LISTED") == []


@pytest.fixture(scope="module")
def unmodified(tmp_path_factory):
    """A copy of the unmodified game's battle code."""
    import shutil
    import _project_mirror as pm
    if not pm.has_vanilla():
        pytest.skip("needs the vanilla FireRed reference tree")
    from pathlib import Path
    vanilla = Path(pm.VANILLA)
    root = tmp_path_factory.mktemp("unmodified")
    (root / "src").mkdir()
    for path in (vanilla / "src").glob("*.c"):
        if path.name.startswith("battle") or path.name == "pokemon.c":
            shutil.copy(path, root / "src")
    (root / "data").mkdir()
    for path in (vanilla / "data").glob("battle*.s"):
        shutil.copy(path, root / "data")
    return str(root)


@pytest.mark.parametrize("ability, expected", [
    ("STATIC", ("contact_status", {"status": "MOVE_EFFECT_PARALYSIS",
                                   "chance": 3})),
    ("LEVITATE", ("type_immunity", {"type": "TYPE_GROUND"})),
    ("STURDY", ("ohko_prevention", {})),
    ("BATTLE_ARMOR", ("crit_prevention", {})),
    ("COMPOUND_EYES", ("accuracy_boost", {})),
    ("SAND_VEIL", ("evasion_weather", {"weather": "B_WEATHER_SANDSTORM"})),
    ("INNER_FOCUS", ("block_flinch", {})),
    ("KEEN_EYE", ("block_specific_stat", {"stat": "STAT_ACC"})),
    ("CLEAR_BODY", ("block_stat_reduction", {})),
    ("NATURAL_CURE", ("natural_cure", {})),
    ("MAGNET_PULL", ("type_trap", {"type": "TYPE_STEEL"})),
    ("ARENA_TRAP", ("prevent_escape", {})),
    ("PRESSURE", ("pressure", {})),
    ("HUSTLE", ("hustle", {})),
    ("PLUS", ("plus_minus", {"partner": "ABILITY_MINUS"})),
    ("MINUS", ("plus_minus", {"partner": "ABILITY_PLUS"})),
    ("CACOPHONY", None),   # named in the game, used by no code
    ("NONE", None),
])
def test_unmodified_game(unmodified, ability, expected):
    assert detect_battle_effect(unmodified,
                                "ABILITY_" + ability) == expected


# --------------------------------------------------------------------------- chances that are not one in N

_CONTACT = """
            case ABILITY_STATIC:
                if (TARGET_TURN_DAMAGED
                 && (gBattleMoves[move].flags & FLAG_MAKES_CONTACT)
                 && %s)
                {
                    gBattleCommunication[MOVE_EFFECT_BYTE] = %s;
                }
                break;
"""


@pytest.mark.parametrize("test, chance", [
    ("(Random() % 3) == 0", 3),
    ("!(Random() % 3)", 3),
    ("(Random() % 100) < 30", "30/100"),    # old code: 100, "one in 100"
    ("Random() % 10 < 3", "3/10"),
    ("(Random() % 100) < 20", 5),
    ("(Random() % 100) < 1", 100),
])
def test_contact_chances_are_read_as_written(tmp_path, test, chance):
    root = _project(tmp_path, battle_util=_CONTACT % (
        test, "MOVE_EFFECT_AFFECTS_USER | MOVE_EFFECT_PARALYSIS"))
    assert detect_battle_effect(root, "ABILITY_STATIC") == (
        "contact_status", {"status": "MOVE_EFFECT_PARALYSIS",
                           "chance": chance})


@pytest.mark.parametrize("template, params", [
    ("contact_status", {"status": "MOVE_EFFECT_BURN"}),
    ("contact_status", {"status": "INFATUATION"}),
    ("shed_skin", {}), ("contact_flinch", {}),
])
@pytest.mark.parametrize("chance", [3, 10, "30/100", "3/10"])
def test_a_written_chance_is_read_back(tmp_path, template, params, chance):
    params = {**params, "chance": chance}
    code = generate_battle_code(template, "ABILITY_STATIC", params)[0][1]
    assert (") < " in code) == isinstance(chance, str)
    root = _project(tmp_path, battle_util=code)
    assert detect_battle_effect(root, "ABILITY_STATIC")[1].get(
        "chance") == chance


def test_every_chance_label_is_the_true_chance():
    from core import ability_effect_templates as aet
    param = aet.EffectParam("chance", "Chance", [])
    for label, value in aet.CHANCE_CHOICES:
        a, b = (1, value) if isinstance(value, int) else map(
            int, value.split("/"))
        assert int(label.rstrip("%")) == 100 * a // b
    assert aet.value_label(param, "15/100") == "15%"
    assert aet.value_label(param, 7) == "1 in 7"


# --------------------------------------------------------------------------- a new weather ability follows the project

_WEATHER_BY_FUNCTION = """
            case ABILITY_DRIZZLE:
                effect = StartWeatherOnEntry(battler, B_WEATHER_RAIN, BattleScript_DrizzleActivates);
                break;
            case ABILITY_DROUGHT:
                effect = StartWeatherOnEntry(battler, B_WEATHER_SUN, BattleScript_DroughtActivates);
                break;
"""


def _weather_code(root, weather="Sun"):
    return generate_battle_code("weather_switchin", "ABILITY_NEW",
                                {"weather": weather}, str(root))[0][1]


def test_new_weather_ability_uses_the_projects_function(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "battle_util.c").write_text(_WEATHER_BY_FUNCTION, encoding="utf-8")
    code = _weather_code(tmp_path)
    assert code.splitlines()[0].strip() == "case ABILITY_NEW:"
    assert "StartWeatherOnEntry(battler, B_WEATHER_SUN, BattleScript_DroughtActivates)" in code
    assert "gBattleWeather" not in code and code.rstrip().endswith("break;")
    # Nothing in the project starts a sandstorm: the usual code.
    assert "gBattleWeather = " in _weather_code(tmp_path, "Sandstorm")


def test_new_weather_ability_in_the_unmodified_game(unmodified):
    for weather in ("Rain", "Sun", "Sandstorm"):
        assert _weather_code(unmodified, weather) == generate_battle_code(
            "weather_switchin", "ABILITY_NEW", {"weather": weather})[0][1]


def test_new_weather_ability_is_written_and_recognised(tmp_path):
    from core.ability_effect_templates import apply_battle_effect
    src = tmp_path / "src"
    src.mkdir()
    (src / "battle_util.c").write_text(_WEATHER_BY_FUNCTION, encoding="utf-8")
    assert apply_battle_effect(str(tmp_path), "weather_switchin", "ABILITY_NEW",
                               {"weather": "Rain"}) == 1
    text = (src / "battle_util.c").read_text(encoding="utf-8")
    assert text.count("StartWeatherOnEntry(battler, B_WEATHER_RAIN") == 2
    assert detect_battle_effect(str(tmp_path), "ABILITY_NEW") == (
        "weather_switchin", {"weather": "Rain"})


SNOW_HEADER = """
#define B_WEATHER_RAIN (1 << 0)
#define B_WEATHER_HAIL (1 << 7)
#define B_WEATHER_SNOW (1 << 8)
#define B_WEATHER_ICY  (B_WEATHER_HAIL | B_WEATHER_SNOW)
"""


def _snow_project(tmp_path, header=SNOW_HEADER, announces="STRINGID_ITSNOWS"):
    root = _project(tmp_path, battle_util="""
            case ABILITY_SNOW_WARNING:
                effect = StartIt(battler, BattleScript_SnowWarningActivates);
                break;
            case ABILITY_ICE_BODY:
                if ((gBattleWeather & B_WEATHER_ICY))
                {
                    gBattleMoveDamage = gBattleMons[battler].maxHP / 16;
                    gBattleMoveDamage *= -1;
                }
                break;
        """, battle_main="""
        if ((ability == ABILITY_SLUSH_RUSH && gBattleWeather & B_WEATHER_ICY)
         || (ability == ABILITY_SNOW_RUN && gBattleWeather & B_WEATHER_SNOW))
            speedMultiplier = 2;
        """)
    (tmp_path / "include" / "constants").mkdir(parents=True)
    (tmp_path / "include" / "constants" / "battle.h").write_text(header)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "battle_scripts_1.s").write_text(
        "BattleScript_SnowWarningActivates::\n"
        f"\tprintstring {announces}\n\tend3\n\nBattleScript_Next::\n\tend\n")
    return root


def test_snow_warning_is_snow_where_the_project_has_snow(tmp_path):
    root = _snow_project(tmp_path)
    assert detect_battle_effect(root, "ABILITY_SNOW_WARNING") == (
        "weather_switchin", {"weather": "Snow"})
    names = [name for name, _info in weather_choices(root)]
    assert names == ["Rain", "Sandstorm", "Sun", "Snow"]
    code = generate_battle_code("weather_switchin", "ABILITY_NEW",
                                {"weather": "Snow"}, root)[0][1]
    assert "StartIt(battler, BattleScript_SnowWarningActivates)" in code
    shown = generate_battle_code("weather_switchin", "ABILITY_SNOW_WARNING",
                                 {"weather": "Snow"}, root)[0][1]
    assert "StartIt(battler, BattleScript_SnowWarningActivates)" in shown


@pytest.mark.parametrize("header, announces", [
    ("#define B_WEATHER_HAIL (1 << 7)\n", "STRINGID_STARTEDHAIL"),
    (SNOW_HEADER, "STRINGID_STARTEDHAIL"),
])
def test_snow_warning_stays_hail_where_it_hails(tmp_path, header, announces):
    root = _snow_project(tmp_path, header, announces)
    assert detect_battle_effect(root, "ABILITY_SNOW_WARNING") == (
        "weather_switchin", {"weather": "Hail"})
    assert weather_choices(root) is WEATHER_CHOICES


def test_abilities_that_depend_on_hail_snow_or_both(tmp_path):
    root = _snow_project(tmp_path)
    assert detect_battle_effect(root, "ABILITY_SLUSH_RUSH") == (
        "weather_speed", {"weather": "B_WEATHER_ICY"})
    assert detect_battle_effect(root, "ABILITY_SNOW_RUN") == (
        "weather_speed", {"weather": "B_WEATHER_SNOW"})
    assert detect_battle_effect(root, "ABILITY_ICE_BODY")[1]["weather"] == (
        "B_WEATHER_ICY")
    assert weather_condition_choices(root)[-3:] == [
        ("Hail", "B_WEATHER_HAIL"), ("Snow", "B_WEATHER_SNOW"),
        ("Hail / Snow", "B_WEATHER_ICY")]
