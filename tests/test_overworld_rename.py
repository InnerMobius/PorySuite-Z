"""Renaming an overworld, or a whole set of them (core/overworld_rename.py).

The rule under test: every mention of an overworld's OWN names changes, shared
art included, and nothing else that shares the word does. Runs on copies of
the read-only vanilla reference inside tmp_path.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import core.overworld_rename as owr  # noqa: E402
from core.overworld_rename import (  # noqa: E402
    GFX, Rename, apply_plan, build_plan, clean_name, set_choices)

REF = r'C:\GBA\READONLYREFERENCE\pokefirered'
PEOPLE = 'graphics/object_events/pics/people/'

pytestmark = pytest.mark.skipif(
    not os.path.isdir(os.path.join(REF, 'src', 'data', 'object_events')),
    reason='needs the read-only vanilla reference')


@pytest.fixture(scope='module')
def pristine(tmp_path_factory):
    dst = tmp_path_factory.mktemp('vanilla') / 'game'
    for sub in ('src', 'include', 'data', 'graphics/object_events'):
        shutil.copytree(os.path.join(REF, sub), dst / sub)
    for f in ('Makefile', 'spritesheet_rules.mk'):
        shutil.copyfile(os.path.join(REF, f), dst / f)
    return dst


@pytest.fixture
def game(pristine, tmp_path):
    shutil.copytree(pristine, tmp_path / 'game')
    return tmp_path / 'game'


def _tree(root) -> dict:
    return {os.path.relpath(os.path.join(d, f), root).replace(os.sep, '/'):
            hashlib.sha256(open(os.path.join(d, f), 'rb').read()).hexdigest()
            for d, _x, fs in os.walk(root) for f in fs}


def _text(root, rel) -> str:
    return (root / rel).read_bytes().decode('utf-8', 'surrogateescape')


def _consts(root) -> dict:
    return dict(re.findall(r'#define (OBJ_EVENT_GFX_\w+)\s+(\d+)',
                           _text(root, 'include/constants/event_objects.h')))


def _words(root) -> set:
    out = set()
    for d, _x, fs in os.walk(root):
        for f in fs:
            if f.endswith(('.c', '.h', '.inc', '.s', '.json', '.mk')):
                out |= set(re.findall(rb'\w+', open(os.path.join(d, f),
                                                    'rb').read()))
    return {w.decode('utf-8', 'replace') for w in out}


def _apply(root, *renames, **kw):
    plan = build_plan(str(root), list(renames), **kw)
    assert plan.problems == []
    apply_plan(str(root), plan)
    return plan


def test_one_overworld_changes_and_the_creature_does_not(game):
    before, ids = _tree(game), _consts(game)
    plan = _apply(game, Rename('PIKACHU', 'Raichu Doll'))
    after = _tree(game)
    words = _words(game)
    assert GFX + 'PIKACHU' not in words and GFX + 'RAICHU_DOLL' in words
    assert 'gObjectEventGraphicsInfo_RaichuDoll' in words
    # the creature, its cry, its pictures
    assert {'SPECIES_PIKACHU', 'gMonFrontPic_Pikachu'} <= words
    # same number: nothing stored in a save file moves
    assert _consts(game)[GFX + 'RAICHU_DOLL'] == ids[GFX + 'PIKACHU']
    # only planned files changed, and in them only the planned names
    changed = {p for p in before if after.get(p) != before[p]}
    assert changed == set(plan.edits) | {a for a, _ in plan.files}
    back = {v: k for k, v in plan.names.items()}
    for rel, (old, new, _n) in plan.edits.items():
        undone = re.sub(rb'\w+', lambda m: back.get(
            m.group(0).decode('latin1'), m.group(0).decode('latin1')
        ).encode('latin1'), new).replace(b'/raichu_doll.', b'/pikachu.')
        assert undone == old, rel
    assert 'SaffronCity_CopycatsHouse_2F' in plan.maps


def test_map_dialogue_naming_the_creature_is_untouched(game):
    texts = [p for p in _tree(game) if p.endswith('/text.inc')]
    before = {p: _text(game, p) for p in texts}
    assert any('PIKACHU' in t for t in before.values())
    _apply(game, Rename('PIKACHU', 'RAICHU'))
    assert {p: _text(game, p) for p in texts} == before


def test_a_whole_set_moves_together_with_its_shared_art(game):
    ids = _consts(game)
    _apply(game, Rename('RED', 'LINK', whole_set=True))
    now = _consts(game)
    words = _words(game)
    reds = [c for c in ids if c.startswith(GFX + 'RED_')]
    assert len(reds) == 7
    for c in reds:
        assert now[c.replace('_RED_', '_LINK_')] == ids[c]
        assert c not in words
    # art no overworld is named after, and the palette tag with a later word
    assert {'gObjectEventPic_LinkSurfRun', 'gObjectEventPic_LinkItem',
            'OBJ_EVENT_PAL_TAG_PLAYER_LINK',
            'OBJ_EVENT_PAL_TAG_PLAYER_LINK_REFLECTION'} <= words
    left = [w for w in words if re.match(
        r'(gObjectEvent(GraphicsInfo|Pic|Pal)_|sPicTable_)Red(?![a-z])', w)]
    assert left == []
    assert not [f for f in os.listdir(game / PEOPLE) if f.startswith('red_')]
    # the player's name, trainers and colours called red are not overworlds
    assert 'gTrainerBackPic_Red' in words or 'TRAINER_BACK_PIC_RED' in words


def test_every_picture_the_code_includes_still_exists(game):
    _apply(game, Rename('RED', 'LINK', True), Rename('OLD_MAN', 'ELDER', True))
    gfx = _text(game, 'src/data/object_events/object_event_graphics.h')
    missing = []
    for path in re.findall(r'INCBIN_U16\("(graphics/object_events/[^"]+)"', gfx):
        stem = path.rsplit('.', 1)[0]
        if not any((game / (stem + e)).is_file() for e in ('.png', '.pal')) \
                and not (game / path).is_file():
            missing.append(path)
    pristine_missing = []
    ref = open(os.path.join(REF, 'src/data/object_events/'
                            'object_event_graphics.h'), encoding='utf8').read()
    for path in re.findall(r'INCBIN_U16\("(graphics/object_events/[^"]+)"', ref):
        stem = path.rsplit('.', 1)[0]
        if not any(os.path.isfile(os.path.join(REF, stem + e))
                   for e in ('.png', '.pal', '.' + path.rsplit('.', 1)[1])):
            pristine_missing.append(path)
    assert missing == pristine_missing
    rules = _text(game, 'spritesheet_rules.mk')
    assert '/people/link_normal.4bpp' in rules
    assert '/people/red_' not in rules


def test_one_member_of_a_set_leaves_the_others_alone(game):
    plan = _apply(game, Rename('RED_BIKE', 'RED_HORSE'))
    words = _words(game)
    assert {GFX + 'RED_HORSE', GFX + 'RED_NORMAL',
            'OBJ_EVENT_PAL_TAG_PLAYER_RED'} <= words
    assert plan.overworlds == [GFX + 'RED_BIKE']


def test_a_word_inside_another_word_is_not_a_match():
    assert owr._span('Redeads', owr._CAMEL_WORD, 'RED', True) is None
    assert owr._span('RedVSSeeker', owr._CAMEL_WORD, 'RED_VS_SEEKER', False)
    assert owr._span('OldMan1', owr._CAMEL_WORD, 'OLD_MAN_1', False)
    assert owr._span('RED_BIKE', owr._UPPER_WORD, 'RED', False) is None


def test_sets_are_offered_only_when_shared():
    consts = [GFX + n for n in ('RED_NORMAL', 'RED_VS_SEEKER',
                                'RED_VS_SEEKER_BIKE', 'PIKACHU')]
    assert [s for s, _ in set_choices(consts[1], consts)] == [
        'RED', 'RED_VS', 'RED_VS_SEEKER']
    assert set_choices(consts[3], consts) == []


@pytest.mark.parametrize('typed,made', [
    ('Hero link', 'HERO_LINK'), (' old-man 2 ', 'OLD_MAN_2'),
    ('2fast', ''), ('', ''), ('***', '')])
def test_typed_names(typed, made):
    assert clean_name(typed) == made


def test_a_clash_is_refused_and_nothing_is_written(game):
    before = _tree(game)
    for r in (Rename('PIKACHU', 'CLEFAIRY'), Rename('PIKACHU', '!!'),
              Rename('NOT_THERE', 'ANYTHING')):
        plan = build_plan(str(game), [r])
        assert plan.problems
        with pytest.raises(ValueError):
            apply_plan(str(game), plan)
    assert _tree(game) == before


def test_a_failure_half_way_puts_everything_back(game, monkeypatch):
    before = _tree(game)
    plan = build_plan(str(game), [Rename('RED', 'LINK', True)])
    real, calls = owr._write, []

    def failing(path, data):
        calls.append(path)
        if len(calls) == 4:
            raise OSError('disk full')
        real(path, data)
    monkeypatch.setattr(owr, '_write', failing)
    with pytest.raises(OSError):
        apply_plan(str(game), plan)
    assert _tree(game) == before


def test_a_file_changed_since_the_plan_is_not_overwritten(game):
    plan = build_plan(str(game), [Rename('PIKACHU', 'RAICHU')])
    p = game / 'include/constants/event_objects.h'
    p.write_bytes(p.read_bytes() + b'// mine\n')
    before = _tree(game)
    with pytest.raises(RuntimeError):
        apply_plan(str(game), plan)
    assert _tree(game) == before


def test_line_endings_and_odd_bytes_survive(game):
    p = game / 'src' / 'custom_thing.c'
    p.write_bytes(b'// caf\xe9 OBJ_EVENT_GFX_PIKACHU\r\nint x;\r\n')
    _apply(game, Rename('PIKACHU', 'RAICHU'))
    assert p.read_bytes() == b'// caf\xe9 OBJ_EVENT_GFX_RAICHU\r\nint x;\r\n'


def test_saved_templates_change_only_when_agreed(game):
    p = game / owr.TEMPLATES
    body = b'{"a": "OBJ_EVENT_GFX_PIKACHU", "b": "PIKACHU says hi"}'
    p.write_bytes(body)
    plan = _apply(game, Rename('PIKACHU', 'RAICHU'))
    assert plan.template_places == 1 and p.read_bytes() == body
    p.write_bytes(body.replace(b'PIKACHU"', b'RAICHU"'))
    _apply(game, Rename('RAICHU', 'DOLL'), change_templates=True)
    assert p.read_bytes() == \
        b'{"a": "OBJ_EVENT_GFX_DOLL", "b": "PIKACHU says hi"}'


# ── the dialog, the tab and Save All ───────────────────────────────────────

def test_dialog_previews_and_stages(game):
    from ui.overworld_rename_dialog import OverworldRenameDialog
    before = _tree(game)
    consts = list(_consts(game))
    d = OverworldRenameDialog(str(game), GFX + 'RED_BIKE', consts, [], False)
    assert not d.ok.isEnabled()                 # nothing typed yet
    d.scope.setCurrentIndex(1)
    assert d.scope.currentText() == 'The whole RED set (7 overworlds)'
    assert d.name.text() == 'RED'
    d.name.setText('link')
    d._check()
    assert d.ok.isEnabled() and 'RED_BIKE  →  LINK_BIKE' in \
        d.preview.toPlainText()
    assert d.renames() == [Rename('RED', 'LINK', True)]
    # reopened on another member: the same rename, editable and cancellable
    e = OverworldRenameDialog(str(game), GFX + 'RED_SURF', consts,
                              d.renames(), False)
    assert e.name.text() == 'LINK' and e.scope.currentData() == ('RED', True)
    e._drop()
    assert e.renames() == []
    assert _tree(game) == before


def _tab(game):
    from ui.overworld_graphics_tab import OverworldGraphicsTab
    tab = OverworldGraphicsTab()
    tab.load(str(game))
    return tab


def test_staged_rename_marks_its_sprites_and_f5_drops_it(game):
    tab = _tab(game)
    assert not tab.has_unsaved_changes()
    tab.restore_staged_renames(([Rename('RED', 'LINK', True)], False))
    assert tab.has_unsaved_changes()
    assert tab._is_rename_staged(GFX + 'RED_BIKE')
    assert not tab._is_rename_staged(GFX + 'PIKACHU')
    assert 'RED becomes LINK' in tab._rename_note.text()
    tab.load(str(game))
    assert not tab.has_unsaved_changes() and tab._rename_note.text() == ''
    assert not tab._rename_sprite_btn.isEnabled()


def test_after_a_rename_only_overworld_holders_reload(game):
    import types
    import ui.unified_mainwindow as um
    from core.sprite_palette_bus import CAT_OVERWORLD, CAT_POKEMON, get_bus
    from ui import overworld_graphics_tab as ogt
    calls, log = [], []

    class Window:
        def __getattr__(self, name):        # anything else it reaches for
            raise AssertionError(f'reload touched {name}')

    w = Window()
    w.project_info = {'dir': str(game)}
    w._porysuite_window = types.SimpleNamespace(
        overworld_graphics_tab=types.SimpleNamespace(
            load=lambda r: calls.append('overworld')),
        _sync_fame_checker_tab=lambda r: 1 / 0)
    w._eventide_window = types.SimpleNamespace(
        project_info=w.project_info, load_data=lambda i: calls.append('ev'))
    w._plugin_host = types.SimpleNamespace(
        reload=lambda: calls.append('plugins'))
    w.set_page_dirty = lambda s, on: None
    w.log_message = log.append
    black = [(0, 0, 0)] * 16
    bus = get_bus()
    bus.set_palette(CAT_OVERWORLD, 'OLD', black)
    bus.set_palette(CAT_POKEMON, 'KEEP', black)
    ogt.read_overworld_data(str(game))
    um.UnifiedMainWindow._reload_after_overworld_rename(w)
    assert calls == ['overworld', 'ev', 'plugins']   # one failure stops none
    assert len(log) == 1 and 'Fame Checker' in log[0]
    assert bus.get_palette(CAT_OVERWORLD, 'OLD') is None
    assert bus.get_palette(CAT_POKEMON, 'KEEP') == black
    assert not ogt._READONLY_CACHE
    bus.forget(CAT_POKEMON, 'KEEP')


class _Porysuite:
    """PorySuite's window as Save All sees it: one save, one tab."""
    def __init__(self, tab, errors=()):
        self.overworld_graphics_tab = tab
        self._write_failures = list(errors)

    def update_save(self):
        pass

    def setWindowModified(self, _on):
        pass


@pytest.mark.parametrize('errors', [[], ['Items: disk full']])
def test_save_all_renames_last_or_keeps_it_waiting(game, monkeypatch, errors):
    from test_project_plugins import _save_stand
    import ui.unified_mainwindow as um
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    warned = []
    monkeypatch.setattr(QMessageBox, 'warning',
                        staticmethod(lambda *a, **k: warned.append(a[2])))
    tab = _tab(game)
    tab.restore_staged_renames(([Rename('RED', 'LINK', True)], False))
    before = _tree(game)
    w = _save_stand()
    w._porysuite_window = _Porysuite(tab, errors)
    w.project_info = {'dir': str(game)}
    refreshed = []
    w._refresh_project = lambda: pytest.fail(
        'a rename must not reload the whole project (20 s freeze)')
    w._reload_after_overworld_rename = lambda: refreshed.append(1)
    w._apply_overworld_renames = \
        um.UnifiedMainWindow._apply_overworld_renames.__get__(w)
    ok = w._on_save_all()
    if errors:
        assert ok is False and _tree(game) == before and not refreshed
        assert tab.has_unsaved_changes() and w.dots['overworld'] is True
        assert 'Overworld rename' in warned[0]
    else:
        assert ok is True and refreshed == [1] and warned == []
        assert GFX + 'LINK_BIKE' in _consts(game)
        tab.load(str(game))
        assert GFX + 'LINK_BIKE' in tab._all_sprites
        from PyQt6.QtGui import QImage
        assert not QImage(tab._all_sprites[GFX + 'LINK_BIKE'].png_path).isNull()
