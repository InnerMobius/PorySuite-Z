"""Family Balance Assistant phase 4: learnsets and move compatibility.

Runs on a COPY of the vanilla reference. Covers the project limits being read
from the project itself, the level-up comparison, the TM/HM / tutor / egg
helpers, applying through the species JSON import path, and the Family tab's
compatibility page. The family learnset designer has its own file,
``tests/test_family_designer.py``.
"""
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
from core import family_learnsets as fl  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.family_config import FamilyConfig, network_from_manager  # noqa: E402

_APP = QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def proj(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("fl") / "proj")
    m = H.load_manager(root)
    facts = sj.ProjectFacts(root)
    return root, m, facts


def _ctx(proj, species):
    root, m, facts = proj
    net = network_from_manager(m, FamilyConfig())
    fam = net.family_of(species)
    view = fb.family_view(fam, net, sj.current_groups(m, root, fam.members,
                                                      facts=facts))
    return net, view, fl.limits_from_facts(facts)


def _pairs(objs):
    return [(o["level"], o["move"]) for o in objs]


def test_limits_come_from_the_open_project(proj):
    _root, _m, facts = proj
    lim = fl.limits_from_facts(facts)
    assert (lim.max_level, lim.egg_moves_max) == (100, 10)
    readers = lim.level_up_readers
    assert (readers.relearner, readers.relearner_counts,
            readers.breeding) == (20, "rows", 20)
    assert len(lim.machines) == 58 and lim.machines["TM06"] == "MOVE_TOXIC"
    assert len(lim.tutor_table) == 15
    assert fl.available(fl.KIND_TMHM, "SPECIES_BULBASAUR", lim)
    # Unread limits refuse nothing here (the import check still applies).
    assert fl.Limits().max_level is None


def test_level_up_grid_shows_relations_to_the_previous_stage(proj):
    _net, view, _lim = _ctx(proj, "SPECIES_BULBASAUR")
    grid = fl.level_up_grid(view)
    cells = [(lab, {m: (c.move, c.relation) for m, c in row.items()})
             for lab, row in grid.rows]
    razor = [c for lab, c in cells if lab == "22"][0]
    assert razor["SPECIES_IVYSAUR"] == ("MOVE_RAZOR_LEAF", fl.REL_LATER)
    first = [c for lab, c in cells if lab == "1"]
    assert ("MOVE_GROWL", fl.REL_EARLIER) in [
        c.get("SPECIES_IVYSAUR") for c in first]
    assert grid.lost == {m: [] for m in view.members}
    view.groups["SPECIES_IVYSAUR"]["level_up_moves"] = [
        o for o in view.groups["SPECIES_IVYSAUR"]["level_up_moves"]
        if o["move"] != "MOVE_SWEET_SCENT"]
    assert fl.level_up_grid(view).lost["SPECIES_IVYSAUR"] == \
        ["MOVE_SWEET_SCENT"]


def test_kept_entries_keep_their_stored_objects(proj):
    net, view, lim = _ctx(proj, "SPECIES_BULBASAUR")
    objs = view.groups["SPECIES_IVYSAUR"]["level_up_moves"]
    tackle = next(o for o in objs if o["move"] == "MOVE_TACKLE")
    tackle["comment"] = "kept"                    # an unknown extra key
    pairs = [(1, "MOVE_TACKLE"), (30, "MOVE_GROWL")]
    ivy = fl.reuse_entries(objs, pairs)
    assert any(o is tackle and o["comment"] == "kept" for o in ivy)
    assert [(o["level"], o["move"]) for o in ivy] == pairs


def test_compatibility_helpers(proj):
    _net, view, lim = _ctx(proj, "SPECIES_BULBASAUR")
    sets = fl.current_sets(view, fl.KIND_TMHM)
    staged = {m: set(v) for m, v in sets.items()}
    staged["SPECIES_BULBASAUR"].add("MOVE_ROAR")      # TM05
    down = fl.inherit_down(staged, view)
    assert all("MOVE_ROAR" in down[m] for m in view.members)
    sug, _ = fl.matrix_suggestions(view, fl.KIND_TMHM, down, lim)
    assert {s.species for s in sug} == {"SPECIES_BULBASAUR",
                                        "SPECIES_IVYSAUR"}
    ivy = next(s for s in sug if s.species == "SPECIES_IVYSAUR")
    old = view.groups["SPECIES_IVYSAUR"]["tm_hm_moves"]
    assert ivy.after[:len(old)] == old         # kept objects, same order
    assert ivy.after[len(old):] == [{"machine": "TM05", "move": "MOVE_ROAR"}]
    rows = fl.matrix_rows(fl.KIND_TMHM, lim, sets)
    assert rows[0] == "MOVE_FOCUS_PUNCH" and len(rows) == 58
    # A member with no table entry, and the egg-move cap, are skipped.
    lim2 = fl.Limits(machines=lim.machines,
                     tmhm_species={"SPECIES_BULBASAUR"}, egg_moves_max=1)
    sug, skipped = fl.matrix_suggestions(view, fl.KIND_TMHM, down, lim2)
    assert {s.species for s in sug} == {"SPECIES_BULBASAUR"}
    assert {k.species for k in skipped} == {"SPECIES_IVYSAUR"}
    eggs = {"SPECIES_IVYSAUR": {"MOVE_PETAL_DANCE", "MOVE_SKULL_BASH"}}
    _sug, skipped = fl.matrix_suggestions(view, fl.KIND_EGG, eggs, lim2)
    assert "at most 1" in skipped[0].reason
    # A project without a readable tutor table: tutor changes are skipped,
    # never guessed.
    tut = {"SPECIES_IVYSAUR": {"MOVE_MEGA_PUNCH"}}
    sug, skipped = fl.matrix_suggestions(
        view, fl.KIND_TUTOR, tut, fl.Limits(tutor_readable=False))
    assert not sug and "could not be read" in skipped[0].reason


def test_generated_and_ticked_changes_apply_through_the_import(tmp_path):
    root = H.make_project(tmp_path / "apply")
    m = H.load_manager(root)
    before = H.tree_hashes(root)
    net = network_from_manager(m, FamilyConfig())
    fam = net.family_of("SPECIES_BULBASAUR")
    view = fb.family_view(fam, net, sj.current_groups(m, root, fam.members))
    lim = fl.limits_from_facts(sj.ProjectFacts(root))
    from core import family_designer as fd
    from core.family_profiles import vanilla_profiles
    design = fd.FamilyDesign(view, net, vanilla_profiles(), lim)
    props = design.generate()
    sug = [design.suggestion(m_, props[m_]) for m_ in design.members[1:]]
    sets = fl.current_sets(view, fl.KIND_TMHM)
    sets["SPECIES_IVYSAUR"].add("MOVE_ROAR")
    tm, _ = fl.matrix_suggestions(view, fl.KIND_TMHM, sets, lim)
    chosen = [s for s in sug if s.species == "SPECIES_VENUSAUR"] + tm
    doc, species, groups = fb.build_document(
        sj.export_species(m, root, view.members), chosen)
    plan = sj.plan_import(m, root, doc, species=species, groups=groups)
    assert plan.ok, [p.text() for p in plan.errors]
    assert sorted(sj.apply_import(m, root, plan)) == [
        "SPECIES_IVYSAUR", "SPECIES_VENUSAUR"]
    now = sj.current_groups(m, root, view.members)
    assert now["SPECIES_VENUSAUR"]["level_up_moves"] == chosen[0].after
    assert {"machine": "TM05", "move": "MOVE_ROAR"} in \
        now["SPECIES_IVYSAUR"]["tm_hm_moves"]
    assert now["SPECIES_BULBASAUR"] == view.groups["SPECIES_BULBASAUR"]
    assert H.tree_hashes(root) == before


def test_change_text_describes_learnset_edits():
    s = fb.Suggestion("SPECIES_X", fb.F_LEVEL_UP,
                      [{"level": 1, "move": "MOVE_TACKLE"},
                       {"level": 9, "move": "MOVE_GROWL"}],
                      [{"level": 1, "move": "MOVE_TACKLE"},
                       {"level": 12, "move": "MOVE_GROWL"},
                       {"level": 20, "move": "MOVE_CUT"}], "")
    assert fb.change_text(s) == "Growl 9→12, +Cut 20"
    t = fb.Suggestion("SPECIES_X", fb.F_EGG, [{"move": "MOVE_A"}],
                      [{"move": "MOVE_B"}], "")
    assert fb.change_text(t) == "+B, −A"


# ── the Family tab ──────────────────────────────────────────────────────────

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


def test_compatibility_ticks_are_scratch_until_review(tmp_path, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QDialog
    import ui.dialogs.family_suggestion_table as st
    applied = []
    tab, root, m = _tab(tmp_path, applied)
    tab._pages.setCurrentWidget(tab._mx_page)
    tab.refresh()
    t = tab._matrix
    assert t.columnCount() == 3 and t.rowCount() == 58
    labels = [t.verticalHeaderItem(r).text() for r in range(t.rowCount())]
    r = next(i for i, x in enumerate(labels) if x.startswith("TM05"))
    it = t.item(r, 1)
    assert it.checkState() == Qt.CheckState.Unchecked
    it.setCheckState(Qt.CheckState.Checked)
    _APP.processEvents()
    assert t.item(r, 1).background().color().name() == "#3d2e00"
    assert not tab.has_unsaved_changes()          # scratch, not an edit
    assert not applied

    class _Dlg(st.SuggestionDialog):
        def exec(self):
            assert [s.species for s in self.selected()] == ["SPECIES_IVYSAUR"]
            return QDialog.DialogCode.Accepted
    monkeypatch.setattr(st, "SuggestionDialog", _Dlg)
    tab._mx_review()
    doc, species, groups = applied[0]
    assert species == ["SPECIES_IVYSAUR"] and groups == ["tm_hm_moves"]
    assert sj.plan_import(m, root, doc, species=species, groups=groups).ok


def test_compatibility_ticks_are_centred_and_toggle_from_the_centre():
    """The tick box is drawn and clicked in the middle of its cell (under
    the Pokémon's heading); a click elsewhere in the cell only selects."""
    from PyQt6.QtCore import QEvent, QPointF, Qt
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtWidgets import (QStyleOptionViewItem, QTableWidget,
                                 QTableWidgetItem)
    from ui.delegates.centered_check_delegate import CenteredCheckDelegate
    t = QTableWidget(1, 1)
    t.resize(300, 100)
    d = CenteredCheckDelegate(t)
    t.setItemDelegate(d)
    it = QTableWidgetItem()
    it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
    it.setCheckState(Qt.CheckState.Unchecked)
    t.setItem(0, 0, it)
    t.setColumnWidth(0, 200)
    opt = QStyleOptionViewItem()
    opt.rect = t.visualItemRect(it)
    opt.widget = t
    box = d.check_rect(opt)
    assert abs(box.center().x() - opt.rect.center().x()) <= 1

    def click(x, y):
        ev = QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(x, y),
                         QPointF(x, y), Qt.MouseButton.LeftButton,
                         Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier)
        return d.editorEvent(ev, t.model(), opt, t.indexFromItem(it))
    assert not click(opt.rect.left() + 3, opt.rect.center().y())
    assert it.checkState() == Qt.CheckState.Unchecked
    assert click(box.center().x(), box.center().y())
    assert it.checkState() == Qt.CheckState.Checked
