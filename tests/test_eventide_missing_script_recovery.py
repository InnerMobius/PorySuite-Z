"""A map event referencing a script that no file defines (a dangling
reference — the game build fails with "undefined reference to <label>")
must open in the NORMAL visual editor, say what is wrong, and let Save
create the definition.

It used to be force-converted to a Raw Page: the empirical raw detector
saw that saving would "mint a label that is not on disk" and treated the
repair as an unfaithful rewrite; the conversion then kept only labels
that exist in the baseline — none — leaving an event with ZERO pages, an
empty command area, and a message blaming "advanced commands" that do
not exist. And because a Raw Page saves nothing new, the undefined
reference could never be fixed from inside the editor.

Raw Page protection must stay intact for scripts that DO exist in a
shape the pipeline cannot reproduce — the last test pins that.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication  # noqa: E402

from tests.test_eventide_conditions_unified import (  # noqa: E402
    _LIVE_TABS, _make_tab, _select)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _reap(qapp):
    yield
    while _LIVE_TABS:
        _LIVE_TABS.pop().deleteLater()
    qapp.processEvents()


MAP_WITH_DANGLING_TRIGGER = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'elevation': 3, 'script': 'Woods_EventScript_Man', 'flag': '0'},
    ],
    'coord_events': [
        {'type': 'trigger', 'x': 22, 'y': 30, 'elevation': 0,
         'var': 'VAR_0x4050', 'var_value': '0',
         'script': 'Woods_Trigger_Gate'},
    ],
    'bg_events': [],
}


def _trigger(tab, script='Woods_Trigger_Gate'):
    i = next(i for i, o in enumerate(tab._objects)
             if o.get('script') == script)
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab._objects[i]


def test_missing_script_opens_visual_with_an_explanation(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       map_data=MAP_WITH_DANGLING_TRIGGER)
    obj = _trigger(tab)
    assert not obj.get('_raw_mode'), (
        'a MISSING definition is not "advanced commands"')
    pages = obj.get('_pages') or []
    assert len(pages) == 1 and not pages[0].get('commands'), (
        'one empty page, ready for the first command')
    banner = tab.fragile_warn_lbl
    assert not banner.isHidden()
    assert 'not defined' in banner.text()
    assert 'undefined reference' in banner.text()
    assert 'Save' in banner.text(), 'the banner states the way out'


def test_save_defines_the_missing_script_and_fixes_the_reference(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       map_data=MAP_WITH_DANGLING_TRIGGER)
    _trigger(tab)
    tab._mark_dirty()
    tab._on_save()
    saved = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_Trigger_Gate::' in saved, (
        'Save creates the definition — the linker error is gone')
    # Reopen: still visual, still one page; a second save is stable.
    bytes_1 = (d / 'scripts.inc').read_bytes()
    tab._load_map(d)
    obj = _trigger(tab)
    assert not obj.get('_raw_mode')
    assert tab.fragile_warn_lbl.isHidden(), 'the warning is gone'
    tab._mark_dirty()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == bytes_1


def test_first_command_then_more_through_save_reopen_cycles(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch,
                       map_data=MAP_WITH_DANGLING_TRIGGER)
    _trigger(tab)
    # The real Add Command flow: insert, then mark dirty (14503-14505).
    tab._add_list_item(('msgbox', 'Woods_Text_Hello, MSGBOX_DEFAULT'), -1)
    tab._mark_dirty()
    tab._on_save()
    tab._load_map(d)
    obj = _trigger(tab)
    assert not obj.get('_raw_mode')
    cmds = str(obj['_pages'][0].get('commands'))
    assert 'Woods_Text_Hello' in cmds
    # Keep editing after reopening.
    tab._add_list_item(('release',), -1)
    tab._mark_dirty()
    tab._on_save()
    tab._load_map(d)
    obj = _trigger(tab)
    cmds = obj['_pages'][0].get('commands') or []
    assert any(c and c[0] == 'release' for c in cmds)
    assert 'Woods_Text_Hello' in str(cmds)
    # map.json still points at the (now defined) script.
    import json
    mj = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    assert mj['coord_events'][0]['script'] == 'Woods_Trigger_Gate'
    assert mj['coord_events'][0]['var'] == 'VAR_0x4050'


def test_a_missing_npc_script_recovers_the_same_way(qapp, tmp_path,
                                                    monkeypatch):
    map_data = {
        'name': 'Woods',
        'object_events': [
            {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
             'elevation': 3, 'script': 'Woods_EventScript_Ghost',
             'flag': '0'},
        ],
        'bg_events': [],
    }
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=map_data)
    obj = _select(tab, 'Woods_EventScript_Ghost')
    assert not obj.get('_raw_mode')
    tab._add_list_item(('msgbox', 'Woods_Text_Hello, MSGBOX_DEFAULT'), -1)
    tab._on_save()
    assert 'Woods_EventScript_Ghost::' in (d / 'scripts.inc').read_text(
        encoding='utf-8')


def test_a_trigger_created_in_the_editor_defines_its_script(
        qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, monkeypatch)
    _select(tab, 'Woods_EventScript_Man')
    monkeypatch.setattr(tab, '_claim_free_variable', lambda: 'VAR_0x4055')
    idx = tab._add_new_trigger(7, 9, run_once=True)
    assert idx >= 0
    obj = tab._objects[tab._current_obj_idx]
    script = obj.get('script')
    assert script
    tab._on_save()
    assert f'{script}::' in (d / 'scripts.inc').read_text(
        encoding='utf-8'), 'a brand-new trigger saves a real definition'
    tab._load_map(d)
    obj = next(o for o in tab._objects if o.get('script') == script)
    assert not obj.get('_raw_mode')


def test_an_existing_normal_trigger_still_opens_visual(qapp, tmp_path,
                                                       monkeypatch):
    map_data = dict(MAP_WITH_DANGLING_TRIGGER)
    scripts = (
        'Woods_EventScript_Man::\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\trelease\n'
        '\tend\n'
        '\n'
        'Woods_Trigger_Gate::\n'
        '\tlockall\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\treleaseall\n'
        '\tend\n'
    )
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, map_data=map_data,
                       scripts=scripts)
    obj = _trigger(tab)
    assert not obj.get('_raw_mode'), 'the Faron-style case stays visual'
    assert any('Woods_Text_Hello' in str(c)
               for c in obj['_pages'][0].get('commands') or [])


def test_genuinely_unfaithful_scripts_still_go_raw(qapp, tmp_path,
                                                   monkeypatch):
    """The other half of the rule must not loosen: an event whose entry
    EXISTS on disk but whose save would mint a label that is not there
    (here, a selector to a target with no block) keeps its Raw Page
    protection."""
    scripts = (
        'Woods_EventScript_Man::\n'
        '\tgoto_if_eq VAR_0x4050, 1, Woods_EventScript_Missing\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\trelease\n'
        '\tend\n'
        '\n'
        'Woods_EventScript_Sign::\n'
        '\tmsgbox Woods_Text_Hello\n'
        '\tend\n'
    )
    tab, d = _make_tab(qapp, tmp_path, monkeypatch, scripts=scripts)
    obj = next(o for o in tab._objects
               if o.get('script') == 'Woods_EventScript_Man')
    assert obj.get('_raw_mode'), (
        'an on-disk script the pipeline would restructure stays raw')
