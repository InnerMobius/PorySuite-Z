"""Family configuration (Family Balance Assistant, phase 2):
core/family_config.py and the Pokémon editor's Family tab (ui/family_tab.py).

Synthetic projects only (vanilla-style names); the settings file is written in
a temp folder."""
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

from core import family_config as fc  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def evo(method, param, target):
    return {"method": method, "param": param, "targetSpecies": target}


SPECIES = ["SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_VENUSAUR",
           "SPECIES_EEVEE", "SPECIES_VAPOREON", "SPECIES_JOLTEON",
           "SPECIES_ODDISH", "SPECIES_GLOOM", "SPECIES_BELLSPROUT",
           "SPECIES_WEEPINBELL", "SPECIES_TAUROS", "SPECIES_PORYGON",
           "SPECIES_PORYGON2"]

EVOS = {
    "SPECIES_BULBASAUR": [evo("EVO_LEVEL", 16, "SPECIES_IVYSAUR")],
    "SPECIES_IVYSAUR": [evo("EVO_LEVEL", 32, "SPECIES_VENUSAUR"),
                        evo("EVO_ITEM", "ITEM_TIME_SHARD",
                            "SPECIES_BULBASAUR")],
    "SPECIES_VENUSAUR": [evo("EVO_ITEM", "ITEM_TIME_SHARD",
                             "SPECIES_IVYSAUR")],
    "SPECIES_EEVEE": [evo("EVO_ITEM", "ITEM_WATER_STONE", "SPECIES_VAPOREON"),
                      evo("EVO_ITEM", "ITEM_THUNDER_STONE",
                          "SPECIES_JOLTEON")],
    "SPECIES_VAPOREON": [evo("EVO_ITEM", "ITEM_TIME_SHARD", "SPECIES_EEVEE")],
    "SPECIES_JOLTEON": [evo("EVO_ITEM", "ITEM_TIME_SHARD", "SPECIES_EEVEE")],
    # Gloom is reachable from two separate lines: a cross-family link.
    "SPECIES_ODDISH": [evo("EVO_LEVEL", 21, "SPECIES_GLOOM")],
    "SPECIES_BELLSPROUT": [evo("EVO_LEVEL", 21, "SPECIES_WEEPINBELL"),
                           evo("EVO_ITEM", "ITEM_LEAF_STONE",
                               "SPECIES_GLOOM")],
    "SPECIES_GLOOM": [evo("EVO_ITEM", "ITEM_TIME_SHARD", "SPECIES_ODDISH")],
    "SPECIES_WEEPINBELL": [evo("EVO_ITEM", "ITEM_TIME_SHARD",
                               "SPECIES_BELLSPROUT")],
    # A circular transformation by two different items (and devolution
    # elsewhere in the project, so it is not ambiguous).
    "SPECIES_PORYGON": [evo("EVO_ITEM", "ITEM_UP_GRADE", "SPECIES_PORYGON2")],
    "SPECIES_PORYGON2": [evo("EVO_ITEM", "ITEM_DUBIOUS_DISC",
                             "SPECIES_PORYGON")],
}


def net(config=None):
    return fc.FamilyNetwork(SPECIES, EVOS, config)


def members(n, sp):
    return n.family_of(sp).members


# ── automatic recognition ────────────────────────────────────────────────────

def test_link_kinds():
    n = net()
    kinds = {(ln.parent, ln.child): ln.kind for ln in n.links}
    assert kinds[("SPECIES_BULBASAUR", "SPECIES_IVYSAUR")] == "evolution"
    assert kinds[("SPECIES_IVYSAUR", "SPECIES_BULBASAUR")] == "devolution"
    assert kinds[("SPECIES_PORYGON", "SPECIES_PORYGON2")] == "cyclic"
    assert kinds[("SPECIES_PORYGON2", "SPECIES_PORYGON")] == "cyclic"
    assert len(n.links) == sum(len(v) for v in EVOS.values())


def test_ordinary_branching_and_single_families():
    n = net()
    assert members(n, "SPECIES_IVYSAUR") == [
        "SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_VENUSAUR"]
    fam = n.family_of("SPECIES_VENUSAUR")
    assert fam.stages == {"SPECIES_BULBASAUR": 0, "SPECIES_IVYSAUR": 1,
                          "SPECIES_VENUSAUR": 2}
    assert fam.stage_key("SPECIES_VENUSAUR") == "2/2"
    eevee = n.family_of("SPECIES_EEVEE")
    assert eevee.stages == {"SPECIES_EEVEE": 0, "SPECIES_VAPOREON": 1,
                            "SPECIES_JOLTEON": 1}
    assert any("branches" in note for note in eevee.notes)
    assert any("devolution" in note for note in eevee.notes)
    assert members(n, "SPECIES_TAUROS") == ["SPECIES_TAUROS"]
    assert n.family_of("SPECIES_TAUROS").stage_key("SPECIES_TAUROS") == \
        "single"
    assert n.family_of("SPECIES_UNKNOWN") is None


def test_merge_point_joins_families_and_is_reported():
    n = net()
    fam = n.family_of("SPECIES_GLOOM")
    assert set(fam.members) == {"SPECIES_ODDISH", "SPECIES_GLOOM",
                                "SPECIES_BELLSPROUT", "SPECIES_WEEPINBELL"}
    assert any("can be reached from" in note for note in fam.notes)


def test_circular_family_has_notes_and_terminates():
    fam = net().family_of("SPECIES_PORYGON")
    assert set(fam.members) == {"SPECIES_PORYGON", "SPECIES_PORYGON2"}
    assert any("circular" in note for note in fam.notes)


# ── overrides ────────────────────────────────────────────────────────────────

def test_excluding_a_cross_family_link_splits_the_family():
    cfg = fc.FamilyConfig()
    cfg.set_link_excluded("SPECIES_BELLSPROUT", "SPECIES_GLOOM", True)
    n = net(cfg)
    assert members(n, "SPECIES_GLOOM") == ["SPECIES_ODDISH", "SPECIES_GLOOM"]
    assert members(n, "SPECIES_BELLSPROUT") == [
        "SPECIES_BELLSPROUT", "SPECIES_WEEPINBELL"]
    assert n.link("SPECIES_BELLSPROUT", "SPECIES_GLOOM").excluded
    # Still relevant to move inheritance.
    assert "SPECIES_BELLSPROUT" in n.inheritance_sources("SPECIES_GLOOM")


def test_devolution_counts_for_move_inheritance():
    n = net()
    # Venusaur devolves into Ivysaur, keeping its moves.
    assert "SPECIES_VENUSAUR" in n.inheritance_sources("SPECIES_IVYSAUR")
    assert n.inheritance_sources("SPECIES_IVYSAUR")[0] in (
        "SPECIES_BULBASAUR", "SPECIES_VENUSAUR")


def test_manual_group_and_stage_overrides():
    cfg = fc.FamilyConfig()
    cfg.add_group("Lab line", ["SPECIES_PORYGON", "SPECIES_TAUROS"])
    cfg.set_stage("SPECIES_PORYGON2", 3)
    n = net(cfg)
    g = n.family_of("SPECIES_TAUROS")
    assert g.manual and g.name == "Lab line"
    assert set(g.members) == {"SPECIES_PORYGON", "SPECIES_TAUROS"}
    rest = n.family_of("SPECIES_PORYGON2")
    assert rest.members == ["SPECIES_PORYGON2"]
    assert rest.stages["SPECIES_PORYGON2"] == 3
    assert rest.auto_stages["SPECIES_PORYGON2"] == 0
    cfg.set_stage("SPECIES_PORYGON2", None)
    cfg.remove_group_of("SPECIES_TAUROS")
    assert cfg.is_empty()
    assert members(net(cfg), "SPECIES_PORYGON") == [
        "SPECIES_PORYGON", "SPECIES_PORYGON2"]


def test_a_species_belongs_to_one_group():
    cfg = fc.FamilyConfig()
    cfg.add_group("A", ["SPECIES_TAUROS", "SPECIES_EEVEE"])
    cfg.add_group("B", ["SPECIES_EEVEE"])
    assert [g["members"] for g in cfg.groups()] == [
        ["SPECIES_TAUROS"], ["SPECIES_EEVEE"]]


def test_network_never_changes_evolution_data():
    before = json.dumps(EVOS, sort_keys=True)
    cfg = fc.FamilyConfig()
    cfg.set_link_excluded("SPECIES_BULBASAUR", "SPECIES_IVYSAUR", True)
    cfg.add_group("x", ["SPECIES_IVYSAUR"])
    net(cfg)
    assert json.dumps(EVOS, sort_keys=True) == before


def test_stale_references_are_reported_and_kept():
    cfg = fc.FamilyConfig({"format_version": 1,
                           "stages": {"SPECIES_GONE": 1},
                           "excluded_links": [["SPECIES_GONE",
                                               "SPECIES_TAUROS"]]})
    n = net(cfg)
    assert n.stale_references == ["SPECIES_GONE"]
    assert cfg.doc["stages"] == {"SPECIES_GONE": 1}


def test_vanilla_reference_families_match():
    """The project-side rules give vanilla's 202 families."""
    from core.family_profiles import load_vanilla_reference
    ref = load_vanilla_reference()
    evos = {c: [evo(m, p, t) for m, p, t in s.evolutions]
            for c, s in ref.species.items() if s.evolutions}
    n = fc.FamilyNetwork(list(ref.species), evos)
    assert len(n.families) == 202
    assert all(ln.kind == "evolution" for ln in n.links)
    assert n.family_of("SPECIES_ESPEON").stages["SPECIES_ESPEON"] == 1


# ── the settings file ────────────────────────────────────────────────────────

def _store(tmp_path):
    return fc.FamilyConfigStore(str(tmp_path))


def test_store_missing_file_and_empty_save_writes_nothing(tmp_path):
    st = _store(tmp_path)
    cfg = st.load()
    assert cfg.is_empty() and not st.error
    assert st.save(cfg) == (False, "")
    assert not os.path.exists(st.path)


def test_store_round_trip_keeps_unknown_keys_and_skips_unchanged(tmp_path):
    st = _store(tmp_path)
    os.makedirs(os.path.dirname(st.path))
    original = ('{\r\n  "format_version": 1,\r\n  "custom": {"keep": [1, 2]},'
                '\r\n  "groups": [{"name": "G", "members": ["SPECIES_TAUROS"],'
                ' "colour": "red"}]\r\n}\r\n')
    with open(st.path, "w", encoding="utf-8", newline="") as fh:
        fh.write(original)
    cfg = st.load()
    assert st.save(cfg) == (False, "")              # unchanged: no write
    with open(st.path, encoding="utf-8", newline="") as fh:
        assert fh.read() == original
    cfg.set_stage("SPECIES_TAUROS", 1)
    assert st.save(cfg) == (True, "")
    with open(st.path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    assert "\r\n" in text
    doc = json.loads(text)
    assert doc["custom"] == {"keep": [1, 2]}
    assert doc["groups"][0]["colour"] == "red"
    assert doc["stages"] == {"SPECIES_TAUROS": 1}
    assert list(doc)[:3] == ["format_version", "custom", "groups"]


def test_store_refuses_to_overwrite_an_unreadable_file(tmp_path):
    st = _store(tmp_path)
    os.makedirs(os.path.dirname(st.path))
    with open(st.path, "w", encoding="utf-8") as fh:
        fh.write("{ not json")
    cfg = st.load()
    assert st.error
    cfg.set_stage("SPECIES_TAUROS", 1)
    written, problem = st.save(cfg)
    assert not written and "not saved" in problem
    with open(st.path, encoding="utf-8") as fh:
        assert fh.read() == "{ not json"


# ── the Family tab ───────────────────────────────────────────────────────────

class _Manager:
    def get_pokemon_data(self):
        return {sp: {"name": sp[len("SPECIES_"):].title()} for sp in SPECIES}

    def get_evolutions(self, sp):
        return EVOS.get(sp, [])


@pytest.fixture
def tab(tmp_path):
    from ui.family_tab import FamilyTab
    from ui.dialogs.species_json_dialog import SpeciesEntry
    entries = [SpeciesEntry(sp, sp[8:].title(), i + 1, None, None)
               for i, sp in enumerate(SPECIES)]
    t = FamilyTab(lambda: entries, _Manager)
    t.load(str(tmp_path))
    t.load_species("SPECIES_GLOOM")
    t.refresh()
    return t


def _link_row(t, parent, child):
    from PyQt6.QtCore import Qt
    for r in range(t._links.rowCount()):
        it = t._links.item(r, 4)
        if it.data(Qt.ItemDataRole.UserRole) == (parent, child):
            return it
    raise AssertionError("link not shown")


def test_tab_shows_family_and_link_toggle_is_an_unsaved_edit(tab, tmp_path):
    from PyQt6.QtCore import Qt
    assert tab._members.rowCount() == 4
    assert "Family of" in tab._title.text()
    hits = []
    tab.modified.connect(lambda: hits.append(1))
    _link_row(tab, "SPECIES_BELLSPROUT", "SPECIES_GLOOM").setCheckState(
        Qt.CheckState.Unchecked)
    assert hits and tab.has_unsaved_changes()
    tab.refresh()
    assert tab._members.rowCount() == 2
    path = os.path.join(str(tmp_path), fc.CONFIG_RELPATH)
    assert not os.path.exists(path)               # nothing written yet
    assert tab.flush_to_disk() == (1, [])
    assert not tab.has_unsaved_changes()
    with open(path, encoding="utf-8") as fh:
        assert json.load(fh)["excluded_links"] == [
            ["SPECIES_BELLSPROUT", "SPECIES_GLOOM"]]


def test_tab_load_discards_unsaved_settings(tab):
    from PyQt6.QtCore import Qt
    _link_row(tab, "SPECIES_BELLSPROUT", "SPECIES_GLOOM").setCheckState(
        Qt.CheckState.Unchecked)
    assert tab.has_unsaved_changes()
    tab.load(tab._root)                           # F5
    assert not tab.has_unsaved_changes()
    tab.refresh()
    assert tab._members.rowCount() == 4
    assert tab._head.styleSheet() == ""


def test_tab_devolution_links_cannot_be_toggled(tab):
    from PyQt6.QtCore import Qt
    it = _link_row(tab, "SPECIES_GLOOM", "SPECIES_ODDISH")
    assert not it.flags() & Qt.ItemFlag.ItemIsUserCheckable


def test_tab_leading_page_flushes_on_leaving_and_has_no_family_marks(tab):
    """A page put in front of the family pages (the Evolutions editor) is
    not a family page: it is never disabled or tinted, leaving it puts the
    species page into the data first, and the family header stays shown on
    every page so the sub-tabs never move when switching."""
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtWidgets import QWidget
    calls = []
    tab._before_read = lambda: calls.append(1)
    lead = QWidget()
    tab.add_leading_page(lead, "Evolutions")
    assert tab._pages.widget(0) is lead and tab._pages.currentWidget() is lead
    tab.resize(900, 600)
    tab.show()
    bar_y = lambda: tab._pages.tabBar().mapTo(tab, QPoint(0, 0)).y()
    on_lead = bar_y()
    assert not tab._head.isHidden()
    tab._pages.setCurrentWidget(tab._links_page)
    assert calls == [1] and not tab._head.isHidden()
    assert bar_y() == on_lead
    tab._pages.setCurrentWidget(lead)
    assert bar_y() == on_lead and "Oddish" in tab._title.text()
    tab._pages.setCurrentWidget(tab._links_page)
    assert calls == [1, 1]
    calls.clear()
    calls.append(1)
    tab.hide()
    assert tab._members.rowCount() == 4
    tab._pages.setCurrentWidget(tab._cmp_page)
    assert calls == [1]                     # only leaving the leading page
    tab._show_nothing()
    assert lead.isEnabled() and not tab._links_page.isEnabled()
    tab.refresh()
    _link_row(tab, "SPECIES_BELLSPROUT", "SPECIES_GLOOM").setCheckState(
        Qt.CheckState.Unchecked)
    bar = tab._pages.tabBar()
    assert bar.tabTextColor(tab._pages.indexOf(tab._links_page)).name() \
        == "#ffb74d"
    assert not bar.tabTextColor(0).isValid() \
        or bar.tabTextColor(0).name() != "#ffb74d"
    tab.load(tab._root)                     # F5 clears every mark
    assert tab._head.styleSheet() == ""
    assert bar.tabTextColor(tab._pages.indexOf(tab._links_page)).name() \
        != "#ffb74d"


def test_tab_small_family_tables_show_every_row_without_scrolling(tab):
    """Shown on a normal-size page, a small family's tables show every row
    whole (no scroll bar) and the spare room is left below them; with too
    little room they shrink and scroll instead."""
    tab._pages.setCurrentWidget(tab._links_page)
    tab.resize(900, 700)
    tab.show()
    from PyQt6.QtWidgets import QApplication
    QApplication.processEvents()
    for t in (tab._members, tab._links):
        need = t._height(t.rowCount())
        assert t.height() >= need, (t.height(), need)
        assert not t.verticalScrollBar().isVisible()
    spare = tab._links_page.height() - tab._links.geometry().bottom()
    assert spare > 100                       # the room is below, not inside
    for t in (tab._members, tab._links):     # may shrink to three rows
        assert t.minimumSizeHint().height() == t._height(3) \
            < t.sizeHint().height()
    tab.hide()


def test_editor_has_one_evo_family_tab_where_evolutions_was():
    """Evolutions and Family are one "Evo Family" sub-tab in the place the
    Evolutions tab had: the Evolutions editor itself (its widgets and method
    reference, not a copy) is the first page, then the family pages, and
    Forms still follows it. Its construction is guarded, so a failure would
    otherwise only show in the log."""
    import ui.mainwindow as mw
    from PyQt6.QtWidgets import QLabel, QMainWindow
    from ui.ui_mainwindow import Ui_MainWindow
    class _Slots(QMainWindow):               # setupUi wires main-window slots
        def __getattr__(self, name):
            return lambda *a, **k: None
    stock_win = _Slots()
    stock = Ui_MainWindow()
    stock.setupUi(stock_win)
    evo_place = stock.tab_pokemon_data.indexOf(stock.tab_pokemon_evos)
    stock_win.deleteLater()
    w = mw.MainWindow()
    try:
        tabs = w.ui.tab_pokemon_data
        fam = w.family_tab
        assert fam is not None
        names = [tabs.tabText(i) for i in range(tabs.count())]
        assert tabs.indexOf(fam) == evo_place
        assert names[evo_place] == "Evo Family"
        assert names[evo_place + 1] == "Forms"
        assert "Evolutions" not in names and "Family" not in names
        assert [fam._pages.tabText(i) for i in range(fam._pages.count())] == [
            "Evolutions", "Members && Links", "Compare", "Level-up Moves",
            "Compatibility", "Analysis"]
        assert fam._pages.widget(0) is w.ui.tab_pokemon_evos
        assert w.ui.evolutions.window() is w
        assert any(lbl.text() == "Method Reference" for lbl in
                   w.ui.tab_pokemon_evos.findChildren(QLabel))
        assert w._pokemon_subtab_of(w.ui.evolutions) is fam
        assert fam.receivers(fam.modified) == 1
    finally:
        w.deleteLater()
