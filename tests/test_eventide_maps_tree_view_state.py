"""Maps tab tree: groups start closed, Expand/Collapse All, and the view
survives a save.

Before 2026-12-23 every rebuild of the map tree ended with "open every
group", and the tree is rebuilt after every Save and every disk operation.
So the tree opened fully expanded, and each Save threw away which groups the
user had open, what they had selected and where they had scrolled.

DO NOT REGRESS:
  * `_populate_tree()` must not call `expandAll()`; groups start closed.
  * `_populate_tree()` keeps the view by default (`keep_view=True`); only a
    different project starts from a closed tree.
  * `load_project()` for the SAME project folder keeps the view: Save All,
    the region map tab and the map_groups.json watcher all reload through it.

Runs on a throwaway copy of the vanilla reference's maps in tmp_path; the
reference is only read.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

import _project_mirror as pm

VAN = Path(pm.VANILLA)


def _make_project(root: Path) -> Path:
    shutil.copytree(VAN / 'data' / 'maps', root / 'data' / 'maps',
                    ignore=shutil.ignore_patterns('*.inc', '*.bin', '*.pory'))
    rm = root / 'src' / 'data' / 'region_map'
    rm.mkdir(parents=True)
    shutil.copyfile(VAN / 'src' / 'data' / 'region_map' /
                    'region_map_sections.json', rm / 'region_map_sections.json')
    return root


@pytest.fixture
def maps_project(tmp_path):
    if not pm.has_vanilla():
        pytest.skip('needs the vanilla FireRed reference')
    return _make_project(tmp_path / 'proj')


class _MW:
    def __init__(self):
        self.logs = []

    def log_message(self, m, *a, **k):
        self.logs.append(str(m))

    def set_page_dirty(self, *a):
        pass


_APP = []     # keeps the QApplication alive; a collected one aborts Qt


def _maps_tab(root, monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PyQt6.QtWidgets')
    from PyQt6.QtWidgets import QApplication
    if not _APP:
        _APP.append(QApplication.instance() or QApplication([]))
    import eventide.ui.maps_tab as mt
    errors = []
    monkeypatch.setattr(mt.QMessageBox, 'critical',
                        staticmethod(lambda *a, **k: errors.append(a)),
                        raising=False)
    tab = mt.MapsTab(_MW())
    tab.resize(900, 700)
    tab.show()
    tab.load_project({'dir': str(root)})
    _APP[0].processEvents()
    return tab, errors


def _groups(tab):
    return [tab.map_tree.topLevelItem(i)
            for i in range(tab.map_tree.topLevelItemCount())]


def _open_names(tab):
    return [g.text(0) for g in _groups(tab) if g.isExpanded()]


def _current_key(tab):
    item = tab.map_tree.currentItem()
    if item is None:
        return None
    d = item.data(0, 0x0100) or {}      # Qt.ItemDataRole.UserRole
    return d.get('folder') or d.get('name')


def test_tree_starts_collapsed(maps_project, monkeypatch):
    tab, _ = _maps_tab(maps_project, monkeypatch)
    assert len(_groups(tab)) > 3, 'premise: vanilla has many map groups'
    assert _open_names(tab) == []


def test_expand_all_and_collapse_all(maps_project, monkeypatch):
    tab, _ = _maps_tab(maps_project, monkeypatch)
    tab.btn_expand_all.click()
    assert all(g.isExpanded() for g in _groups(tab))
    tab.btn_collapse_all.click()
    assert not any(g.isExpanded() for g in _groups(tab))


def test_save_keeps_open_groups_selection_and_scroll(maps_project,
                                                     monkeypatch):
    tab, errors = _maps_tab(maps_project, monkeypatch)
    groups = _groups(tab)
    groups[1].setExpanded(True)
    groups[3].setExpanded(True)
    target = groups[3].child(0)
    folder = target.data(0, 0x0100)['folder']
    section = target.data(0, 0x0100)['section']
    tab.map_tree.setCurrentItem(target)

    # Stage a real section change so save() actually writes and rebuilds.
    other = 'MAPSEC_PALLET_TOWN' if section != 'MAPSEC_PALLET_TOWN' \
        else 'MAPSEC_VIRIDIAN_CITY'
    tab._apply_ingame_assign(folder, other, section)
    assert tab._has_pending(), 'premise: an edit is staged'

    _APP[0].processEvents()
    vbar = tab.map_tree.verticalScrollBar()
    scroll = min(vbar.maximum(), 5)
    vbar.setValue(scroll)
    want_open = _open_names(tab)

    assert tab.save(), errors
    assert not tab._has_pending(), 'premise: the save went through'
    _APP[0].processEvents()

    assert _open_names(tab) == want_open
    assert _current_key(tab) == folder
    assert tab.map_tree.verticalScrollBar().value() == scroll


def test_same_project_reload_keeps_view_new_project_starts_closed(
        maps_project, tmp_path, monkeypatch):
    """Save All, the region map tab and the map_groups.json watcher reload
    through load_project(); the same project keeps its view."""
    tab, _ = _maps_tab(maps_project, monkeypatch)
    _groups(tab)[2].setExpanded(True)
    want_open = _open_names(tab)

    tab.load_project({'dir': str(maps_project)})
    assert _open_names(tab) == want_open

    other = _make_project(tmp_path / 'other')
    tab.load_project({'dir': str(other)})
    assert _open_names(tab) == []


def test_renamed_group_stays_open(maps_project, monkeypatch):
    tab, _ = _maps_tab(maps_project, monkeypatch)
    g = _groups(tab)[2]
    old = g.text(0)
    g.setExpanded(True)
    # Simulate what Rename Group's rebuild sees: the group under a new name.
    groups = tab._renamer.groups
    order = groups['group_order']
    order[order.index(old)] = 'RenamedGroup'
    groups['RenamedGroup'] = groups.pop(old)
    tab._populate_tree(renamed={old: 'RenamedGroup'})
    assert _open_names(tab) == ['RenamedGroup']


def test_search_opens_groups_holding_a_match(maps_project, monkeypatch):
    tab, _ = _maps_tab(maps_project, monkeypatch)
    tab.search_box.setText('PalletTown')
    shown = [g for g in _groups(tab) if not g.isHidden()]
    assert shown and all(g.isExpanded() for g in shown)
