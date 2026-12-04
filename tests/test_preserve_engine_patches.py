"""Engine patchers keep the project's own code they do not understand.

Each test builds a small project tree in the test sandbox (or copies one
file of the read-only reference into it), puts project-owned content next
to or inside what a patcher rewrites, runs the patcher's real entry point
and checks that the project's content survives byte for byte — or that the
patcher refuses and leaves the file untouched.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _project_mirror as pm                                # noqa: E402

needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason='needs the vanilla FireRed reference')


def _copy_ref(rel, root):
    """Copy one file of the read-only reference into the sandbox *root*."""
    src = Path(pm.VANILLA) / rel
    dst = Path(root) / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def _write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


# ── battle_economy_patch (Config tab: trainer prize multiplier) ──────────

_BS_LINE = ('    moneyReward = 4 * lastMonLevel * gBattleStruct->moneyMultiplier'
            ' * gTrainerMoneyTable[i].value;\n')


def _economy_project(tmp_path, config_h):
    root = tmp_path / 'proj'
    _write(root / 'include' / 'config.h', config_h)
    _write(root / 'src' / 'battle_script_commands.c',
           '#include "global.h"\nvoid f(void)\n{\n' + _BS_LINE + '}\n')
    return root


def test_prize_multiplier_with_trailing_comment_is_read_and_kept(tmp_path):
    from core import battle_economy_patch as bep
    cfg = ('#ifndef GUARD_CONFIG_H\n#define GUARD_CONFIG_H\n'
           '#define TRAINER_PRIZE_BASE_MULTIPLIER 10 // tuned for CUSTOM_ coins\n'
           '#endif\n')
    root = _economy_project(tmp_path, cfg)
    assert bep.read_prize_multiplier(str(root)) == 10
    # Saving the value it shows changes nothing.
    ok, _ = bep.write_prize_multiplier(str(root), 10)
    assert ok
    assert (root / 'include' / 'config.h').read_text(encoding='utf-8') == cfg
    # Changing it edits only the number; the comment and the single define stay.
    bep.write_prize_multiplier(str(root), 12)
    after = (root / 'include' / 'config.h').read_text(encoding='utf-8')
    assert after == cfg.replace(' 10 //', ' 12 //')
    assert after.count('TRAINER_PRIZE_BASE_MULTIPLIER') == 1


def test_prize_multiplier_expression_is_left_alone(tmp_path):
    from core import battle_economy_patch as bep
    cfg = '#define TRAINER_PRIZE_BASE_MULTIPLIER (CUSTOM_BASE * 2)\n'
    root = _economy_project(tmp_path, cfg)
    ok, msg = bep.write_prize_multiplier(str(root), 4)
    assert ok and 'left unchanged' in msg
    assert (root / 'include' / 'config.h').read_text(encoding='utf-8') == cfg


def test_prize_multiplier_unreadable_config_is_never_overwritten(tmp_path):
    from core import battle_economy_patch as bep
    root = _economy_project(tmp_path, '')
    cfg = root / 'include' / 'config.h'
    raw = b'#define CUSTOM_NAME "\xff\xfe"\n'   # not valid UTF-8
    cfg.write_bytes(raw)
    ok, _ = bep.write_prize_multiplier(str(root), 7)
    assert not ok
    assert cfg.read_bytes() == raw


def test_prize_multiplier_keeps_crlf(tmp_path):
    from core import battle_economy_patch as bep
    cfg = '#define FOO 1\r\n#define TRAINER_PRIZE_BASE_MULTIPLIER 4\r\n'
    root = _economy_project(tmp_path, '')
    (root / 'include' / 'config.h').write_bytes(cfg.encode())
    bep.write_prize_multiplier(str(root), 5)
    assert (root / 'include' / 'config.h').read_bytes() == \
        cfg.replace(' 4\r', ' 5\r').encode()


# ── text_coloring_patch (Config tab: gender-tinted dialogue) ─────────────

@needs_vanilla
def test_gender_dialogue_off_on_round_trip_is_byte_identical(tmp_path):
    from core import text_coloring_patch as tcp
    f = _copy_ref('src/new_menu_helpers.c', tmp_path)
    before = f.read_bytes()
    ok, _ = tcp.write_gender_dialogue_enabled(str(tmp_path), False)
    assert ok and _PATCH_MARK in f.read_text(encoding='utf-8')
    ok, msg = tcp.write_gender_dialogue_enabled(str(tmp_path), True)
    assert ok, msg
    # The old restore stopped at the "}" of "{COLOR}" in the patched
    # comment and left the rest of the function behind as stray code.
    assert f.read_bytes() == before


_PATCH_MARK = 'PorySuite-Z: gender-tinted NPC dialogue disabled'


@needs_vanilla
def test_gender_dialogue_off_refuses_a_customised_function(tmp_path):
    from core import text_coloring_patch as tcp
    f = _copy_ref('src/new_menu_helpers.c', tmp_path)
    text = f.read_text(encoding='utf-8').replace(
        '    color = ContextNpcGetTextColor();\n',
        '    color = ContextNpcGetTextColor();\n    CustomDialogueHook();\n', 1)
    f.write_bytes(text.encode())
    ok, _ = tcp.write_gender_dialogue_enabled(str(tmp_path), False)
    assert not ok
    assert f.read_text(encoding='utf-8') == text


@needs_vanilla
def test_gender_dialogue_on_refuses_an_edited_patched_function(tmp_path):
    from core import text_coloring_patch as tcp
    f = _copy_ref('src/new_menu_helpers.c', tmp_path)
    tcp.write_gender_dialogue_enabled(str(tmp_path), False)
    text = f.read_text(encoding='utf-8').replace(
        'TEXT_COLOR_LIGHT_GRAY);\n}', 'TEXT_COLOR_LIGHT_GRAY);\n'
        '    CustomDialogueHook();\n}', 1)
    assert 'CustomDialogueHook' in text
    f.write_bytes(text.encode())
    ok, _ = tcp.write_gender_dialogue_enabled(str(tmp_path), True)
    assert not ok
    assert f.read_text(encoding='utf-8') == text


# ── music_override_patch (Tools → Engine Patches → Music Override) ───────

@needs_vanilla
def test_music_override_keeps_quest_log_guard_and_round_trips(tmp_path):
    from core import music_override_patch as mop
    f = _copy_ref('src/scrcmd.c', tmp_path)
    before = f.read_bytes()
    mop.ensure_music_override_support(str(tmp_path))
    body = mop._function_body(f.read_text(encoding='utf-8'), 'fadedefaultbgm')
    assert 'QL_IS_PLAYBACK_STATE' in body
    assert 'Overworld_ClearSavedMusic' in body
    mop.remove_music_override_support(str(tmp_path))
    assert f.read_bytes() == before


@needs_vanilla
def test_music_override_refuses_handler_with_project_lines(tmp_path):
    from core import music_override_patch as mop
    f = _copy_ref('src/scrcmd.c', tmp_path)
    text = f.read_text(encoding='utf-8').replace(
        '    Overworld_SetSavedMusic(ScriptReadHalfword(ctx));\n',
        '    Overworld_SetSavedMusic(ScriptReadHalfword(ctx));\n'
        '    CustomMusicLog();\n', 1)
    f.write_bytes(text.encode())
    with pytest.raises(mop.MusicOverridePatchError):
        mop.ensure_music_override_support(str(tmp_path))
    assert f.read_text(encoding='utf-8') == text


@needs_vanilla
def test_music_override_remove_refuses_edited_fenced_block(tmp_path):
    from core import music_override_patch as mop
    f = _copy_ref('src/scrcmd.c', tmp_path)
    mop.ensure_music_override_support(str(tmp_path))
    text = f.read_text(encoding='utf-8').replace(
        '        PlayNewMapMusic(songId);\n',
        '        PlayNewMapMusic(songId);\n    CustomMusicLog();\n', 1)
    f.write_bytes(text.encode())
    with pytest.raises(mop.MusicOverridePatchError):
        mop.remove_music_override_support(str(tmp_path))
    assert f.read_text(encoding='utf-8') == text


# ── form_change_patch / form_system_patch (Species → Form Changes save) ──

def _form_project(tmp_path):
    root = tmp_path / 'proj'
    for rel in ('include/pokemon.h', 'include/constants/species.h'):
        _copy_ref(rel, root)
    return root


@needs_vanilla
def test_form_change_types_keeps_project_triggers(tmp_path):
    from core.form_change_patch import apply_form_change_system
    root = _form_project(tmp_path)
    apply_form_change_system(str(root))
    types_h = root / 'include' / 'constants' / 'form_change_types.h'
    text = types_h.read_text(encoding='utf-8').replace(
        '#endif', '// project trigger\n#define FORM_CHANGE_CUSTOM_TRIGGER 40\n#endif')
    # The project also dropped one stock trigger; only that line comes back.
    text = text.replace(
        [l for l in text.splitlines(keepends=True)
         if l.startswith('#define FORM_CHANGE_BATTLE_HP_ABOVE')][0], '')
    types_h.write_bytes(text.encode())
    apply_form_change_system(str(root))
    after = types_h.read_text(encoding='utf-8')
    assert '#define FORM_CHANGE_CUSTOM_TRIGGER 40\n' in after
    assert '// project trigger\n' in after
    assert '#define FORM_CHANGE_BATTLE_HP_ABOVE' in after
    assert after.startswith(text[:text.index('// project trigger')])
    # A second save changes nothing.
    snap = types_h.read_bytes()
    apply_form_change_system(str(root))
    assert types_h.read_bytes() == snap


@needs_vanilla
@pytest.mark.parametrize('rel', ['src/form_change.c', 'src/in_battle_forms.c',
                                 'src/form_species.c'])
def test_generated_form_file_edited_by_project_is_kept(tmp_path, rel):
    from core.form_change_patch import apply_form_change_system
    from core.form_system_patch import GeneratedFileEdited
    root = _form_project(tmp_path)
    apply_form_change_system(str(root))
    f = root / rel
    edited = f.read_text(encoding='utf-8') + '\n// project note\nvoid CustomHook(void) {}\n'
    f.write_bytes(edited.encode())
    snapshot = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    with pytest.raises(GeneratedFileEdited):
        apply_form_change_system(str(root))
    # Refused before anything was written — every file is unchanged.
    assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == snapshot


@needs_vanilla
def test_generated_form_file_project_owned_same_name_is_kept(tmp_path):
    from core.form_system_patch import apply_form_system, GeneratedFileEdited
    root = _form_project(tmp_path)
    own = _write(root / 'src' / 'form_species.c',
                 '// the project\'s own file\nvoid CustomForms(void) {}\n')
    with pytest.raises(GeneratedFileEdited):
        apply_form_system(str(root))
    assert own.read_text(encoding='utf-8').startswith("// the project's own")


@needs_vanilla
def test_generated_form_files_unedited_are_idempotent(tmp_path):
    from core.form_change_patch import apply_form_change_system
    root = _form_project(tmp_path)
    apply_form_change_system(str(root))
    snapshot = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    r = apply_form_change_system(str(root))
    assert not any(v for k, v in r.items() if not k.startswith('_'))
    assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == snapshot


# ── trainer_class_flags_patch (Trainers / Trainer Classes save) ──────────

def _class_flags_project(tmp_path):
    root = tmp_path / 'proj'
    for rel in ('include/constants/trainers.h', 'include/battle.h',
                'src/pokemon.c'):
        _copy_ref(rel, root)
    (root / 'src' / 'data').mkdir()
    th = root / 'include' / 'constants' / 'trainers.h'
    text = th.read_text(encoding='utf-8').replace(
        '#define TRAINER_CLASS_PAINTER             106\n',
        '#define TRAINER_CLASS_PAINTER             106\n'
        '#define TRAINER_CLASS_CUSTOM_HEX          0x6B\n'
        '#define TRAINER_CLASS_CUSTOM_NEXT         (TRAINER_CLASS_CUSTOM_HEX + 1)\n')
    th.write_bytes(text.encode())
    return root


@needs_vanilla
def test_class_flags_table_sizes_hex_and_expression_classes(tmp_path):
    from core import trainer_class_flags_patch as tcf
    root = _class_flags_project(tmp_path)
    classes = tcf.parse_classes(str(root))
    assert classes['TRAINER_CLASS_CUSTOM_HEX'] == 0x6B
    assert classes['TRAINER_CLASS_CUSTOM_NEXT'] == 0x6C
    ok, _ap, errs = tcf.set_flags(str(root), {'TRAINER_CLASS_CUSTOM_NEXT': 1})
    table = (root / 'src' / 'data' / 'trainer_class_flags.h').read_text(encoding='utf-8')
    assert 'gTrainerClassFlags[109]' in table
    assert '[TRAINER_CLASS_CUSTOM_NEXT] = TRAINER_CLASS_FLAG_GYM_LEADER,' in table


@needs_vanilla
def test_class_flags_keep_project_bits_and_cleared_choices(tmp_path):
    from core import trainer_class_flags_patch as tcf
    root = _class_flags_project(tmp_path)
    tcf.apply(str(root))
    table_p = root / 'src' / 'data' / 'trainer_class_flags.h'
    text = table_p.read_text(encoding='utf-8').replace(
        '[TRAINER_CLASS_BOSS] = TRAINER_CLASS_FLAG_BOSS,',
        '[TRAINER_CLASS_BOSS] = TRAINER_CLASS_FLAG_BOSS | (1 << 6),')
    table_p.write_bytes(text.encode())
    # The editor: untick LEADER's gym-leader role (its full merged map).
    flags = tcf.get_flags(str(root))
    flags['TRAINER_CLASS_LEADER'] = 0
    tcf.set_flags(str(root), flags)
    # A later Trainers save re-runs detection.
    tcf.apply(str(root))
    after = table_p.read_text(encoding='utf-8')
    assert '[TRAINER_CLASS_BOSS] = TRAINER_CLASS_FLAG_BOSS | (1 << 6),' in after
    assert '[TRAINER_CLASS_LEADER] = 0,' in after


@needs_vanilla
def test_class_flags_refuse_unsizable_table(tmp_path):
    from core import trainer_class_flags_patch as tcf
    root = _class_flags_project(tmp_path)
    tcf.apply(str(root))
    table_p = root / 'src' / 'data' / 'trainer_class_flags.h'
    before = table_p.read_bytes()
    th = root / 'include' / 'constants' / 'trainers.h'
    th.write_bytes(th.read_bytes() + b'#define TRAINER_CLASS_FROM_ELSEWHERE CUSTOM_BASE_CLASS\n')
    ok, _ap, errs = tcf.apply(str(root))
    assert not ok and any('TRAINER_CLASS_FROM_ELSEWHERE' in e for e in errs)
    assert table_p.read_bytes() == before


# ── innate_patch (species save: innate abilities table) ──────────────────

def test_innate_slot_count_in_parentheses_keeps_fourth_slot(tmp_path):
    from core import innate_patch
    _write(tmp_path / 'include' / 'pokemon.h',
           '#define NUM_INNATE_SLOTS (4) // project has four\n')
    slots = innate_patch.get_num_innate_slots(str(tmp_path))
    assert slots == 4
    text = innate_patch.render_innate_table(
        {'SPECIES_BULBASAUR': ['ABILITY_A', 'ABILITY_B', 'ABILITY_C', 'ABILITY_D']},
        slots)
    assert 'ABILITY_D' in text


# ── legacy_forme_patch (Species → retire / modernize legacy formes) ──────

_LF_FILES = ('src/pokemon.c', 'include/pokemon.h', 'src/battle_main.c',
             'src/decompress.c', 'src/data/graphics/pokemon.h')


def _lf_project(tmp_path):
    root = tmp_path / 'proj'
    for rel in _LF_FILES:
        _copy_ref(rel, root)
    return root


@needs_vanilla
def test_strip_legacy_forme_prototype_comment_and_unrelated_ifdef(tmp_path):
    from core.legacy_forme_patch import strip_legacy_forme
    root = _lf_project(tmp_path)
    pc = root / 'src' / 'pokemon.c'
    text = pc.read_text(encoding='utf-8')
    proto = 'static u16 GetDeoxysStat(struct Pokemon *mon, s32 statId);\n'
    assert proto in text
    text = text.replace(proto, proto[:-1] + ' // forme stats\n', 1)
    # The project's own debug block sits before the stat arrays; the arrays
    # are made unconditional (no #if around them any more).
    debug = '#ifdef CUSTOM_DEBUG\nstatic const u8 sCustomDebugTable[] = {1, 2};\n#endif\n'
    text = text.replace('#if defined(FIRERED)\n// Attack forme\n',
                        debug + '// Attack forme\n', 1)
    text = text.replace('#elif defined(LEAFGREEN)\n// Defense forme\n'
                        'static const u16 sDeoxysBaseStats[] =',
                        '// Defense forme\nstatic const u16 sDeoxysUnusedStats[] =', 1)
    i = text.index('static const u16 sDeoxysUnusedStats')
    text = text[:i] + text[i:].replace('};\n#endif\n', '};\n', 1)
    pc.write_bytes(text.encode())
    strip_legacy_forme(str(root), 'SPECIES_DEOXYS')
    after = pc.read_text(encoding='utf-8')
    assert debug in after
    assert 'GetDeoxysStat' not in after
    # Every function the old regex swallowed is still there.
    for name in ('CalculateMonStats', 'GetMonData', 'SetMonData'):
        assert name in after


@needs_vanilla
def test_strip_legacy_forme_keeps_project_code_sharing_the_block(tmp_path):
    from core.legacy_forme_patch import strip_legacy_forme
    root = _lf_project(tmp_path)
    pc = root / 'src' / 'pokemon.c'
    text = pc.read_text(encoding='utf-8').replace(
        '#elif defined(LEAFGREEN)\n',
        'static const u8 sCustomFireRedOnly[] = {3};\n#elif defined(LEAFGREEN)\n', 1)
    pc.write_bytes(text.encode())
    strip_legacy_forme(str(root), 'SPECIES_DEOXYS')
    assert 'sCustomFireRedOnly' in pc.read_text(encoding='utf-8')


@needs_vanilla
def test_collapse_graphics_leaves_an_earlier_ifdef_alone(tmp_path):
    from core.legacy_forme_patch import _collapse_base_graphics
    root = _lf_project(tmp_path)
    gp = root / 'src' / 'data' / 'graphics' / 'pokemon.h'
    alt = ('#ifdef CUSTOM_ALT_ART\nconst u32 gCustomAltArt[] = '
           'INCBIN_U32("graphics/custom/alt.4bpp.lz");\n#endif\n')
    text = gp.read_text(encoding='utf-8')
    i = text.index('#ifdef FIRERED\nconst u32 gMonFrontPic_Deoxys')
    j = text.rfind('\n', 0, i - 200) + 1       # a line start a few lines above
    text = text[:j] + alt + text[j:]
    gp.write_bytes(text.encode())
    assert _collapse_base_graphics(str(root), 'Deoxys')
    after = gp.read_text(encoding='utf-8')
    assert alt in after
    assert after.count('#endif') == text.count('#endif') - 2


# ── wild_encounter_tod_patch (Encounters save with a time-aware map) ─────

class _FakeCap:
    present = True
    slot_count = 2
    source_header = 'include/time_of_day.h'

    class _Ph:
        def __init__(self, name, slot):
            self.name, self.slot = name, slot
    active_phases = [_Ph('TIME_DAY', 0), _Ph('TIME_NIGHT', 1)]


def _tod_project(tmp_path):
    root = tmp_path / 'proj'
    for rel in ('src/data/wild_encounters.json.txt', 'src/wild_encounter.c'):
        _copy_ref(rel, root)
    return root


@needs_vanilla
def test_tod_patch_refuses_a_customised_template(tmp_path):
    from core import wild_encounter_tod_patch as tod
    root = _tod_project(tmp_path)
    tmpl = root / 'src' / 'data' / 'wild_encounters.json.txt'
    text = tmpl.read_text(encoding='utf-8').replace(
        '{% if existsIn(encounter, "fishing_mons") %}\n',
        '{# project: custom hidden encounters #}\n'
        '{% if existsIn(encounter, "hidden_mons") %}\n'
        'const struct WildPokemon {{ encounter.base_label }}_HiddenMons[] = {};\n'
        '{% endif %}\n'
        '{% if existsIn(encounter, "fishing_mons") %}\n', 1)
    tmpl.write_bytes(text.encode())
    snapshot = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    with pytest.raises(tod.TodPatchError):
        tod.apply(str(root), _FakeCap())
    assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == snapshot


@needs_vanilla
def test_tod_patch_installs_on_the_stock_template(tmp_path):
    from core import wild_encounter_tod_patch as tod
    root = _tod_project(tmp_path)
    assert tod.apply(str(root), _FakeCap())
    assert tod.is_applied(str(root))


# ── field_effect_palette_refactor (Overworld Graphics: dynamic palettes) ─

def test_fldeff_repair_leaves_project_palette_loads_alone(tmp_path):
    from core import field_effect_palette_refactor as fer
    own = ('void CustomEffect(void)\n{\n'
           '    LoadSpritePalette(&gSpritePalette_FldEff_Custom);\n'
           '    DoSomethingElse();\n}\n\n'
           'void Other(void)\n{\n'
           '    u8 spriteId = CreateSprite(&sTemplate, 0, 0, 0);\n}\n')
    injected = ('void Injected(void)\n{\n'
                '    extern const struct SpritePalette gSpritePalette_FldEff_Ash;\n'
                '    LoadSpritePalette(&gSpritePalette_FldEff_Ash);\n'
                '    extern const struct SpritePalette gSpritePalette_FldEff_Ash;\n'
                '    LoadSpritePalette(&gSpritePalette_FldEff_Ash);\n'
                '    u8 spriteId = CreateSprite(&sAsh, 0, 0, 0);\n}\n')
    f = _write(tmp_path / 'src' / 'custom.c', own + injected)
    fer._repair_legacy_c_palette_loads(str(tmp_path))
    after = f.read_text(encoding='utf-8')
    assert after.startswith(own)          # the project's own code is untouched
    assert after[len(own):] == (
        'void Injected(void)\n{\n'
        '    extern const struct SpritePalette gSpritePalette_FldEff_Ash;\n'
        '    u8 spriteId = (LoadSpritePalette(&gSpritePalette_FldEff_Ash), '
        'CreateSprite(&sAsh, 0, 0, 0));\n}\n')


def test_fldeff_define_repair_keeps_commented_define():
    from core import field_effect_palette_refactor as fer
    text = ('//#define FLDEFF_PAL_TAG_CUSTOM 0x1310\n'
            '#define FLDEFF_PAL_TAG_A 0x100F#define FLDEFF_PAL_TAG_B 0x1010\n')
    assert fer._self_repair_concatenated_defines(text) == (
        '//#define FLDEFF_PAL_TAG_CUSTOM 0x1310\n'
        '#define FLDEFF_PAL_TAG_A 0x100F\n#define FLDEFF_PAL_TAG_B 0x1010\n')


def test_fldeff_allocator_skips_tags_the_project_already_uses(tmp_path):
    from core import field_effect_palette_refactor as fer
    _write(tmp_path / 'include' / 'constants' / 'field_effects.h',
           '#define FLDEFF_PAL_TAG_FLDEFF_FIRST   0x1302\n'
           '#define FLDEFF_PAL_TAG_CUSTOM_GLOW   0x1303 // the project\'s own\n')
    assert fer._FldeffTagAllocator(str(tmp_path)).allocate() == 0x1304


def test_fldeff_reapply_keeps_earlier_auto_state(tmp_path):
    from core import field_effect_palette_refactor as fer
    fer._save_auto_state(str(tmp_path), [{'name': 'First'}, {'name': 'Second'}])
    fer._save_auto_state(str(tmp_path), [{'name': 'Third'}])
    assert [r['name'] for r in fer._load_auto_state(str(tmp_path))] == [
        'First', 'Second', 'Third']


# ── emoticons_palette_refactor (dynamic palettes on / off) ───────────────

_EMO_FILES = ('src/trainer_see.c', 'src/event_object_movement.c',
              'src/data/object_events/object_event_graphics.h',
              'graphics/misc/emoticons.png')


@needs_vanilla
def test_emoticons_reapply_and_remove_keep_project_declarations(tmp_path):
    pytest.importorskip('PyQt6.QtGui')
    from core import emoticons_palette_refactor as epr
    root = tmp_path / 'proj'
    for rel in _EMO_FILES:
        _copy_ref(rel, root)
    ts = root / 'src' / 'trainer_see.c'
    own_extern = 'extern void LoadObjectEventPalette(u16 paletteTag);\n'
    text = ts.read_text(encoding='utf-8').replace(
        '#include "global.h"\n', '#include "global.h"\n// project\n' + own_extern, 1)
    ts.write_bytes(text.encode())
    eom = root / 'src' / 'event_object_movement.c'
    own_tag = '#define OBJ_EVENT_PAL_TAG_EMOTICONS 0x1140 // the project\'s own\n'
    etext = eom.read_text(encoding='utf-8').replace(
        '#define OBJ_EVENT_PAL_TAG_NONE', own_tag + '#define OBJ_EVENT_PAL_TAG_NONE', 1)
    eom.write_bytes(etext.encode())

    ok, _ap, failed = epr.apply(str(root))
    assert ok, failed
    ok, _ap, failed = epr.apply(str(root))          # re-apply used to crash
    assert ok, failed
    epr.remove(str(root))
    assert own_extern in ts.read_text(encoding='utf-8')
    assert own_tag in eom.read_text(encoding='utf-8')
    assert 'gObjectEventPal_Emoticons' not in eom.read_text(encoding='utf-8')


# ── deunown_patch / footprint_engine_patch ───────────────────────────────

@needs_vanilla
def test_deunown_battle_anim_keeps_project_personality_lines(tmp_path):
    from core import deunown_patch as du
    text = (Path(pm.VANILLA) / 'src' / 'battle_anim_mons.c').read_text(encoding='utf-8')
    own = ('\nu32 CustomGetPersonality(u8 battlerId)\n{\n    u32 personality;\n'
           '    {\n        {\n'
           '            personality = GetMonData(&gPlayerParty[gBattlerPartyIndexes'
           '[battlerId]], MON_DATA_PERSONALITY);\n'
           '        }\n    }\n    return personality;\n}\n')
    after = du._patch_battle_anim(text + own)
    assert after.endswith(own)


@needs_vanilla
def test_deunown_species_h_keeps_unrelated_spacing():
    from core import deunown_patch as du
    text = (Path(pm.VANILLA) / 'include' / 'constants' / 'species.h').read_text(encoding='utf-8')
    spaced = '#define CUSTOM_A 1\n\n\n\n#define CUSTOM_B 2\n'
    after = du._patch_species_h(spaced + text)
    assert after.startswith(spaced)
    assert 'SPECIES_UNOWN_B' not in after


def test_footprint_header_not_written_by_porysuite_is_kept(tmp_path):
    from core import footprint_engine_patch as fep
    own = _write(tmp_path / 'include' / 'object_footprint.h',
                 '// the project\'s own footprint header\n#define CUSTOM_FOOTPRINT 1\n')
    ok, msgs = fep.ensure_footprint_engine_support(str(tmp_path))
    assert not ok and any('object_footprint.h' in m for m in msgs)
    assert own.read_text(encoding='utf-8').startswith("// the project's own")
    assert sorted(p.name for p in tmp_path.rglob('*') if p.is_file()) == [
        'object_footprint.h']
