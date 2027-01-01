"""The TM / HM and Tutor tabs, the family table and the windows opened from
them: every machine is listed, looking changes nothing, and a button changes
only the rows shown."""
import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog,  # noqa: E402
                             QMessageBox)

_APP = QApplication.instance() or QApplication([])

import _species_json_helpers as H  # noqa: E402
import _teaching_helpers as T  # noqa: E402
from core import teaching as tt  # noqa: E402
from test_move_labels import _window  # noqa: E402

pytestmark = pytest.mark.skipif(not H.pm.has_vanilla(),
                                reason="needs the vanilla reference tree")
ON, OFF = Qt.CheckState.Checked, Qt.CheckState.Unchecked


@pytest.fixture(params=["vanilla", "listed"])
def tabs(request, tmp_path):
    make = {"vanilla": H.make_project, "listed": T.make_listed_project}
    root = make[request.param](tmp_path / "proj")
    m = H.load_manager(root)
    w = _window(tmp_path)
    w.store = m.data["pokemon_moves"].data
    sm = w.store["species_moves"]
    w.source_data.data["pokemon_moves"].data = w.store
    w.source_data.get_species_moves = sm.get
    w.source_data.set_species_moves = sm.__setitem__
    w.source_data.get_pokemon_moves = lambda: w.store["moves"]
    w.project_info = {"dir": root}
    w._learnset_cache_valid = False
    return w, tt.load_teaching(root), root


def _codes(table, state=None, shown=False):
    return [table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            for r in range(table.rowCount())
            if (state is None or table.item(r, 0).checkState() == state)
            and not (shown and table.isRowHidden(r))]


def test_every_machine_and_tutor_move_is_listed_for_every_species(tabs):
    """Old code: only machines the cache knew, or a fixed 50 + 8."""
    w, t, _root = tabs
    for sp in ("SPECIES_CATERPIE", T.ALL, T.EDGES):
        w.load_species_learnset_table(sp)
        assert _codes(w._tmhm_table) == [m.code for m in t.machines]
        assert _codes(w._tutor_table) == t.tutor_moves
        assert set(_codes(w._tmhm_table, ON)) == {
            e["value"] for e in t.machine_entries(sp)}
        assert set(_codes(w._tutor_table, ON)) == {
            e["move"] for e in t.tutor_entries(sp)}


def test_sorting_filtering_and_looking_change_nothing(tabs):
    w, t, _root = tabs
    stored = copy.deepcopy(w.store)
    w.load_species_learnset_table(T.EDGES)
    for table, bar in ((w._tmhm_table, w._tmhm_filter),
                       (w._tutor_table, w._tutor_filter)):
        for col in range(table.columnCount() - 1):
            table.horizontalHeader().sectionClicked.emit(col)
        table.horizontalHeader().sectionClicked.emit(1)
        table.horizontalHeader().sectionClicked.emit(1)
        bar.compat.setCurrentIndex(1)
        bar.category.setCurrentIndex(1)
        bar.search.setText("a")
    assert w.dirty == []
    assert w.save_species_learnset_table(T.EDGES) is False
    assert w.store == stored


def test_sorting_by_machine_is_by_number_and_filters_agree(tabs):
    w, t, _root = tabs
    w.load_species_learnset_table(T.EDGES)
    table, bar = w._tmhm_table, w._tmhm_filter
    table.horizontalHeader().sectionClicked.emit(4)
    names = [table.item(r, 4).text().casefold()
             for r in range(table.rowCount())]
    assert names == sorted(names)
    table.horizontalHeader().sectionClicked.emit(1)
    assert _codes(table) == [m.code for m in t.machines]
    bar.compat.setCurrentIndex(1)
    assert _codes(table, shown=True) == _codes(table, ON)
    bar.compat.setCurrentIndex(2)
    assert _codes(table, shown=True) == _codes(table, OFF)
    bar.compat.setCurrentIndex(0)
    bar.type.setCurrentIndex(bar.type.findData("TYPE_ELECTRIC"))
    assert _codes(table, shown=True) == [
        m.code for m in t.machines
        if w.store["moves"][m.move]["type"] == "TYPE_ELECTRIC"]


def test_check_all_changes_only_the_rows_shown(tabs):
    w, t, _root = tabs
    w.load_species_learnset_table(T.EDGES)
    others = [e for e in w.store["species_moves"][T.EDGES]
              if e["method"] not in ("TM", "HM")]
    had = set(_codes(w._tmhm_table, ON))
    w._tmhm_filter.type.setCurrentIndex(
        w._tmhm_filter.type.findData("TYPE_ICE"))
    shown = set(_codes(w._tmhm_table, shown=True))
    assert shown
    w._tmhm_set_all_checked(True)
    assert w.dirty
    # Going to another species and back keeps the filter, not the ticks.
    assert w.save_species_learnset_table(T.EDGES) is True
    w.load_species_learnset_table("SPECIES_CATERPIE")
    assert set(_codes(w._tmhm_table, shown=True)) == shown
    got = w.store["species_moves"][T.EDGES]
    machines = [e["value"] for e in got if e["method"] in ("TM", "HM")]
    assert set(machines) == had | shown
    assert machines == sorted(machines, key=tt.machine_sort_key)
    assert [e for e in got if e["method"] not in ("TM", "HM")] == others


def test_family_table_edits_every_member_at_once(tmp_path):
    from test_family_designer import _tab
    tab, root, m = _tab(tmp_path, [])
    tab.open_compatibility("tm_hm_moves")
    t = tt.load_teaching(root)
    assert tab._matrix.rowCount() == len(t.machines)
    before = copy.deepcopy(m.data["pokemon_moves"].data)
    tab._mx_filter.type.setCurrentIndex(
        tab._mx_filter.type.findData("TYPE_ICE"))
    shown = tab._mx_shown()
    assert 0 < len(shown) < len(t.machines)
    _fam, _kind, staged = tab._mx_context()
    old = copy.deepcopy(staged)
    tab._mx_fill_shown(True)
    _fam, _kind, staged = tab._mx_context()
    assert all(staged[sp] == old[sp] | set(shown) for sp in old)
    assert tab._mx_shown() == shown                    # the filter stays
    tab._mx_fill_shown(False)
    assert all(tab._mx_context()[2][sp] == old[sp] - set(shown)
               for sp in old)
    tab._mx_reset()
    tab._mx_filter.type.setCurrentIndex(0)
    tab._matrix.setCurrentCell(0, 2)
    tab._mx_copy_column()
    now = tab._mx_context()[2]
    last = tab._view.members[2]
    assert all(now[sp] == old[last] for sp in old)
    # Nothing reaches the editor before "Review and apply".
    assert m.data["pokemon_moves"].data == before
    tab.open_compatibility("tutor_moves")
    assert tab._matrix.rowCount() == len(t.tutor_moves)


def _combo(_current):
    c = QComboBox()
    for m in ("MOVE_NONE", "MOVE_EMBER"):
        c.addItem(m, m)
    return c


def test_assignment_window_changes_one_machine_and_reloads(
        tmp_path, monkeypatch):
    import ui.dialogs.machine_assignments_dialog as mad
    root = T.make_listed_project(tmp_path / "proj")
    loads = []
    dlg = mad.MachineAssignmentsDialog(
        None, root, lambda m: m[5:].title(), lambda m: ("", "", ""), _combo,
        lambda: loads.append(1), str(tmp_path / "bk"))
    assert dlg.table.rowCount() == T.MACHINES and dlg.add_btn.isEnabled()
    files = H.tree_hashes(root)
    dlg.table.selectRow(6)

    def choose(d):
        d.combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(mad._MoveChoice, "exec", choose)
    answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: answers.pop(0))
    dlg._change()                                      # "No"
    assert H.tree_hashes(root) == files and not loads
    dlg._change()
    t = tt.load_teaching(root)
    assert t.machine("TM07").move == "MOVE_EMBER" and loads == [1]
    assert os.listdir(tmp_path / "bk")
    dlg.close()


def test_distribution_window_filters_and_shows_who(tmp_path):
    from core import move_distribution as md
    from ui.dialogs.move_distribution_dialog import MoveDistributionDialog
    root = H.make_project(tmp_path / "proj")
    m = H.load_manager(root)
    pm = m.data["pokemon_moves"].data
    before = copy.deepcopy(pm)
    teach = tt.load_teaching(root)
    opened = []
    dlg = MoveDistributionDialog(
        None, lambda: md.build_rows(
            pm["moves"], pm["species_moves"], teach, None,
            md.move_numbers(root), lambda mv: mv[5:].title(),
            lambda mv: ("", pm["moves"][mv]["type"][5:].title(), "")),
        lambda sp: sp[8:].title(), opened.append)
    assert len(dlg.shown()) == len(pm["moves"]) - ("MOVE_NONE" in pm["moves"])
    dlg.search.setText("TM06")
    assert [r.move for r in dlg.shown()] == ["MOVE_TOXIC"]
    row = next(r for r in range(dlg.table.rowCount())
               if not dlg.table.isRowHidden(r))
    dlg.table.selectRow(row)
    heads = [dlg.who.topLevelItem(i)
             for i in range(dlg.who.topLevelItemCount())]
    tm = next(h for h in heads if h.text(0).startswith("TM/HM"))
    assert tm.childCount() == len(dlg.shown()[0].machine_species) > 300
    dlg._open_item(tm.child(0), 0)
    assert opened and opened[0].startswith("SPECIES_")
    dlg.search.clear()
    dlg.table.horizontalHeader().sectionClicked.emit(11)
    counts = [len(r.species) for r in dlg.shown()]
    assert counts == sorted(counts)                    # numbers, not text
    assert pm == before
    dlg.close()
