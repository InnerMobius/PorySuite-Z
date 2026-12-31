"""Warnings when an edit leaves Egg Species settings out of step.

Covers ``core.egg_species.egg_issues`` (the shared check), the review
dialog's three answers, the Evo Family tab's guarded edit, the Balance
Report findings and the "keep it as it is" record in the family settings.
Everything runs on copies of the read-only vanilla reference in the test's
temp folder. A project with stock breeding is never asked anything.
"""
from __future__ import annotations

import copy
import json
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt6.QtWidgets import QApplication  # noqa: E402

import _species_json_helpers as H  # noqa: E402
from core import egg_species as es  # noqa: E402
from core import family_analysis as fa  # noqa: E402
from core import species_json as sj  # noqa: E402
from core.family_config import (FamilyConfig, FamilyConfigStore,  # noqa: E402
                                network_from_manager)

BULBA, IVY, VENU = "SPECIES_BULBASAUR", "SPECIES_IVYSAUR", "SPECIES_VENUSAUR"
CHARM = "SPECIES_CHARMANDER"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def vanilla(tmp_path_factory):
    root = H.make_project(tmp_path_factory.mktemp("eggwarn") / "proj")
    m = H.load_manager(root)
    net = network_from_manager(m, FamilyConfig())
    return root, m, net


def _kinds(issues):
    return {(i.species, i.kind, i.suggested) for i in issues}


def _without_evolution(net, parent, child):
    rows = [r for r in net.evolution_rows.get(parent, [])
            if r.get("targetSpecies") != child]
    return es.network_with(net, evolutions={parent: rows})


# ── the shared check ────────────────────────────────────────────────────────

def test_a_table_that_matches_its_families_has_no_issues(vanilla):
    _root, _m, net = vanilla
    start = es.starting_mappings(net)
    assert es.egg_issues(net, start.mapping) == []


def test_issues_name_what_disagrees_and_what_to_suggest(vanilla):
    _root, _m, net = vanilla
    mapping = dict(es.starting_mappings(net).mapping)
    del mapping[IVY]                          # no entry: hatches as itself
    mapping[VENU] = CHARM                     # another family
    mapping["SPECIES_CHARIZARD"] = "SPECIES_GONE"   # not in the project
    mapping["SPECIES_GONE_TOO"] = BULBA       # entry for a missing species
    got = _kinds(es.egg_issues(net, mapping))
    assert (IVY, es.ISSUE_NO_ENTRY, BULBA) in got
    assert (VENU, es.ISSUE_OTHER_FAMILY, BULBA) in got
    assert ("SPECIES_CHARIZARD", es.ISSUE_TARGET_GONE, CHARM) in got
    assert ("SPECIES_GONE_TOO", es.ISSUE_KEY_GONE, None) in got
    assert len(got) == 4


def test_removing_an_evolution_is_a_new_issue_for_the_split_off_species(
        vanilla):
    _root, _m, net = vanilla
    mapping = es.starting_mappings(net).mapping
    after_net = _without_evolution(net, IVY, VENU)
    new = es.new_issues(es.egg_issues(net, mapping),
                        es.egg_issues(after_net, mapping))
    # Venusaur is alone now, but its eggs still hatch as Bulbasaur: the
    # suggestion is to remove its entry (hatch as itself).
    assert _kinds(new) == {(VENU, es.ISSUE_OTHER_FAMILY, VENU)}
    # The network the check was given is unchanged.
    assert net.family_of(VENU) is net.family_of(BULBA)


def test_a_kept_issue_stays_quiet_until_something_changes(vanilla):
    _root, _m, net = vanilla
    mapping = dict(es.starting_mappings(net).mapping)
    mapping[VENU] = CHARM
    cfg = FamilyConfig({"some_future_key": {"x": 1}})
    assert cfg.set_egg_kept(VENU, CHARM, BULBA)
    assert es.egg_issues(net, mapping, cfg.egg_kept()) == []
    mapping[VENU] = "SPECIES_SQUIRTLE"        # the choice changed
    assert _kinds(es.egg_issues(net, mapping, cfg.egg_kept())) == {
        (VENU, es.ISSUE_OTHER_FAMILY, BULBA)}
    # Blocking issues can never be kept quiet.
    mapping[VENU] = "SPECIES_GONE"
    cfg.set_egg_kept(VENU, "SPECIES_GONE", BULBA)
    assert _kinds(es.egg_issues(net, mapping, cfg.egg_kept())) == {
        (VENU, es.ISSUE_TARGET_GONE, BULBA)}
    assert cfg.set_egg_kept(VENU, None)
    assert "egg_species_kept" not in cfg.doc
    assert cfg.doc["some_future_key"] == {"x": 1}


def test_kept_entries_round_trip_and_keep_unknown_keys(tmp_path):
    root = str(tmp_path / "proj")
    os.makedirs(os.path.join(root, "src", "data"))
    path = os.path.join(root, "src", "data", "family_balance.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"format_version": 1, "mine": [1, 2],
                   "egg_species_kept": {"SPECIES_A": ["SPECIES_B", None],
                                        "SPECIES_ODD": "not a pair"}}, fh)
    store = FamilyConfigStore(root)
    cfg = store.load()
    assert cfg.egg_kept() == {"SPECIES_A": ["SPECIES_B", None]}
    cfg.set_egg_kept("SPECIES_C", "SPECIES_D", "SPECIES_E")
    ok, problem = store.save(cfg)
    assert not problem
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    assert doc["mine"] == [1, 2]
    assert doc["egg_species_kept"]["SPECIES_ODD"] == "not a pair"
    assert doc["egg_species_kept"]["SPECIES_C"] == ["SPECIES_D",
                                                    "SPECIES_E"]


# ── the dialog's three answers ──────────────────────────────────────────────

class _Model:
    def __init__(self, mapping):
        self.map = dict(mapping)

    def mapping(self):
        return dict(self.map)

    def set(self, sp, target):
        if target in (None, sp):
            self.map.pop(sp, None)
        else:
            self.map[sp] = target
        return True


def _split_case(net):
    mapping = es.starting_mappings(net).mapping
    before = es.egg_issues(net, mapping)
    after = es.egg_issues(_without_evolution(net, IVY, VENU), mapping)
    return mapping, before, after


def _answer(choice, pick=None):
    def run(dlg):
        if pick:
            for sp, target in pick.items():
                assert dlg.set_choice(sp, target)
        {"update": dlg.update_btn, "keep": dlg.keep_btn,
         "cancel": dlg.cancel_btn}[choice].click()
    return run


@pytest.mark.parametrize("choice", ["update", "keep", "cancel"])
def test_review_does_exactly_what_was_chosen(app, vanilla, choice):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    mapping, before, after = _split_case(net)
    model, cfg = _Model(mapping), FamilyConfig({"other": True})
    names = {s: net.display(s) for s in net.species}
    got = rd.review(None, before, after, "You removed an evolution.", model,
                    cfg, names, lambda s: None, net.species,
                    _dialog=_answer(choice))
    assert got == choice
    if choice == "update":
        assert VENU not in model.map          # hatches as itself now
        assert "egg_species_kept" not in cfg.doc
    elif choice == "keep":
        assert model.map == mapping
        assert cfg.egg_kept() == {VENU: [BULBA, VENU]}
    else:
        assert model.map == mapping
        assert cfg.doc == {"other": True}


def test_review_lets_the_user_pick_another_species(app, vanilla):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    mapping, before, after = _split_case(net)
    model = _Model(mapping)
    rd.review(None, before, after, "x", model, FamilyConfig(),
              {}, lambda s: None, net.species,
              _dialog=_answer("update", {VENU: CHARM}))
    assert model.map[VENU] == CHARM


def test_review_asks_nothing_when_no_new_issue(app, vanilla):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    mapping = es.starting_mappings(net).mapping
    issues = es.egg_issues(net, mapping)

    def never(_dlg):
        raise AssertionError("asked without reason")
    assert rd.review(None, issues, issues, "x", _Model(mapping),
                     FamilyConfig(), {}, lambda s: None, net.species,
                     _dialog=never) is None


def test_blocking_issues_cannot_be_kept_and_explanations_are_plain(
        app, vanilla):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    gone = es.EggIssue(VENU, es.ISSUE_TARGET_GONE, "SPECIES_GONE", BULBA,
                       (BULBA,), (BULBA, IVY, VENU))
    moved = es.EggIssue(VENU, es.ISSUE_OTHER_FAMILY, BULBA, VENU, (VENU,),
                        (VENU,))
    dlg = rd.EggSpeciesReviewDialog(None, [gone], "x", {}, lambda s: None,
                                    net.species)
    assert not dlg.keep_btn.isEnabled()
    assert dlg.choices() == {VENU: BULBA}
    text = rd.explain(moved, net.display)
    assert text.startswith("You changed this Pokémon's evolutionary family")
    assert "unless you update its Egg Species setting" in text


# ── the Evo Family tab's guarded edit ───────────────────────────────────────

def _fake_tab(net, model, cfg):
    from PyQt6.QtWidgets import QWidget
    from ui import family_tab as ft
    emitted = []
    tab = QWidget()                 # the dialog's parent must be a widget
    tab._config, tab._net, tab._rules, tab._entries = cfg, net, "cached", {}
    tab._label = net.display
    tab.eggSpeciesChanged = SimpleNamespace(emit=lambda: emitted.append(1))
    tab._egg_model = lambda: model
    tab._egg_icon = lambda s: None
    return tab, ft.FamilyTab._guarded_edit, emitted


def test_family_tab_cancel_undoes_the_settings_edit(app, vanilla,
                                                     monkeypatch):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    mapping = es.starting_mappings(net).mapping
    cfg = FamilyConfig({"stages": {CHARM: 0}})
    before_doc = copy.deepcopy(cfg.doc)
    tab, guarded, emitted = _fake_tab(net, _Model(mapping), cfg)
    monkeypatch.setattr(rd.EggSpeciesReviewDialog, "exec",
                        lambda self: self.cancel_btn.click())
    ok = guarded(tab, "You stopped counting a link.",
                 lambda: cfg.set_link_excluded(IVY, VENU, True))
    assert ok is False
    assert cfg.doc == before_doc and not emitted


def test_family_tab_update_changes_the_table_and_says_so(app, vanilla,
                                                          monkeypatch):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    model = _Model(es.starting_mappings(net).mapping)
    cfg = FamilyConfig()
    tab, guarded, emitted = _fake_tab(net, model, cfg)
    monkeypatch.setattr(rd.EggSpeciesReviewDialog, "exec",
                        lambda self: self.update_btn.click())
    assert guarded(tab, "x", lambda: cfg.set_link_excluded(IVY, VENU, True))
    assert cfg.is_excluded(IVY, VENU)
    assert VENU not in model.map and emitted == [1]
    assert tab._rules is None


def test_family_tab_asks_nothing_with_stock_breeding(app, vanilla,
                                                      monkeypatch):
    from ui.dialogs import egg_species_review_dialog as rd
    _root, _m, net = vanilla
    cfg = FamilyConfig()
    tab, guarded, _e = _fake_tab(net, None, cfg)

    def never(self):
        raise AssertionError("a stock-breeding project was asked")
    monkeypatch.setattr(rd.EggSpeciesReviewDialog, "exec", never)
    assert guarded(tab, "x", lambda: cfg.set_link_excluded(IVY, VENU, True))
    assert cfg.is_excluded(IVY, VENU)


def test_the_page_check_is_off_without_a_table(vanilla):
    """The Pokémon page only checks evolution edits and deletions when the
    project's engine reads an Egg Species table."""
    from ui.mainwindow import MainWindow
    root, m, _net = vanilla
    model = es.EggSpeciesModel()
    model.load(root)
    assert not model.editable
    fake = SimpleNamespace(_egg_model=model, source_data=m)
    assert MainWindow._egg_check_context(fake) is None


# ── the Balance Report ──────────────────────────────────────────────────────

def test_balance_report_lists_unresolved_issues_and_skips_kept_ones(
        tmp_path):
    dst = H.make_project(tmp_path / "with_table")
    es.install(dst, {VENU: CHARM, "SPECIES_CHARIZARD": "SPECIES_GONE"})
    m = H.load_manager(dst)
    facts = sj.ProjectFacts(dst)
    rules = fa.read_engine_rules(dst, facts, m.get_pokemon_moves())
    cfg = FamilyConfig()
    net = network_from_manager(m, cfg)
    groups = sj.current_groups(m, dst, net.species, facts=facts)

    def codes(config):
        an = fa.Analyzer(net, groups, m.get_pokemon_moves(), rules,
                         config=config)
        found = (an.analyse_family(net.family_of(BULBA))
                 + an.analyse_family(net.family_of(CHARM)))
        return {(f.species, f.code): f for f in found
                if f.code.startswith("egg_table")}

    got = codes(cfg)
    assert got[(VENU, "egg_table_choice")].severity == fa.SEV_ADVICE
    assert got[("SPECIES_CHARIZARD", "egg_table_gone")].severity == \
        fa.SEV_ISSUE
    assert (IVY, "egg_table_missing") in got
    cfg.set_egg_kept(VENU, CHARM, BULBA)
    assert (VENU, "egg_table_choice") not in codes(cfg)


# ── the Pokémon page: evolution edits ───────────────────────────────────────

def _fake_page(root, m, model):
    from types import MethodType
    from PyQt6.QtWidgets import QWidget
    from ui.mainwindow import MainWindow
    page = QWidget()
    page._egg_model, page.source_data = model, m
    page.project_info, page.family_tab = {"dir": root}, None
    page._evo_species_shown, page._egg_current = IVY, IVY
    page._evo_species_label = lambda c: c
    page._species_list_icon = lambda s, f=None: None
    page.shown = []
    page._show_egg_species = lambda c: page.shown.append(c)
    page._on_species_field_edited = lambda: page.shown.append("dirty")
    for name in ("_egg_check_context", "_egg_review", "_egg_name",
                 "_egg_review_evolutions"):
        setattr(page, name, MethodType(getattr(MainWindow, name), page))
    return page


@pytest.mark.parametrize("button", ["cancel_btn", "update_btn"])
def test_removing_an_evolution_on_the_page_asks_first(app, tmp_path,
                                                      monkeypatch, button):
    from ui.dialogs import egg_species_review_dialog as rd
    dst = H.make_project(tmp_path / "proj")
    m = H.load_manager(dst)
    net = network_from_manager(m, FamilyConfig())
    es.install(dst, es.starting_mappings(net).mapping)
    model = es.EggSpeciesModel()
    model.load(dst)
    page = _fake_page(dst, m, model)
    monkeypatch.setattr(rd.EggSpeciesReviewDialog, "exec",
                        lambda self: getattr(self, button).click())
    before = [dict(r) for r in net.evolution_rows[IVY]]
    after = [r for r in before if r["targetSpecies"] != VENU]
    go = page._egg_review_evolutions(before, after, "You removed ...")
    if button == "cancel_btn":
        assert go is False
        assert model.egg_species(VENU) == BULBA and not model.dirty()
    else:
        assert go is True
        assert model.egg_species(VENU) == VENU and model.dirty()
        assert "dirty" in page.shown
    # Nothing is written to the project before Save.
    assert es.EggTable.load(dst).get(VENU) == BULBA


def test_the_page_asks_nothing_for_an_unrelated_evolution_edit(
        app, tmp_path, monkeypatch):
    from ui.dialogs import egg_species_review_dialog as rd
    dst = H.make_project(tmp_path / "proj")
    m = H.load_manager(dst)
    net = network_from_manager(m, FamilyConfig())
    es.install(dst, es.starting_mappings(net).mapping)
    model = es.EggSpeciesModel()
    model.load(dst)
    page = _fake_page(dst, m, model)

    def never(self):
        raise AssertionError("asked about an edit that changes no family")
    monkeypatch.setattr(rd.EggSpeciesReviewDialog, "exec", never)
    rows = [dict(r) for r in net.evolution_rows[IVY]]
    changed = [dict(r, param=40) for r in rows]   # only the level changes
    assert page._egg_review_evolutions(rows, changed, "x") is True
