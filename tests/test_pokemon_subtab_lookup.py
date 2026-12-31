"""The Pokémon editor finds its Moves (learnset) sub-tab by widget, not by a
position cached at start-up: the Forms sub-tab is inserted before Moves after
that point, and a cached position pointed at Forms (fixed 2026-12-28)."""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])


def test_learnset_tab_is_found_by_widget_after_forms_is_inserted():
    import ui.mainwindow as mw
    w = mw.MainWindow()
    try:
        tabs = w.ui.tab_pokemon_data
        moves = tabs.indexOf(w.ui.tab_pokemon_moves)
        forms = [i for i in range(tabs.count()) if tabs.tabText(i) == "Forms"]
        assert forms and forms[0] < moves      # Forms really sits before Moves
        assert w._is_learnset_tab(moves)
        assert not w._is_learnset_tab(forms[0])
        assert not w._is_learnset_tab(-1) and not w._is_learnset_tab(None)
        assert not hasattr(w, "moves_tab_index")
        assert not hasattr(w, "learnset_tab_index")
    finally:
        w.deleteLater()


def test_switching_sub_tabs_loads_the_learnset_only_on_moves(monkeypatch):
    import ui.mainwindow as mw
    w = mw.MainWindow()
    try:
        tabs = w.ui.tab_pokemon_data
        loads, saves = [], []
        monkeypatch.setattr(w, "load_species_learnset_table",
                            lambda *a, **k: loads.append(1))
        monkeypatch.setattr(w, "save_species_learnset_table",
                            lambda *a, **k: saves.append(1))
        moves = tabs.indexOf(w.ui.tab_pokemon_moves)
        forms = [i for i in range(tabs.count())
                 if tabs.tabText(i) == "Forms"][0]
        w.previous_pokemon_tab = 0
        w.on_pokemon_tab_changed(forms)
        assert loads == [] and saves == []
        w.on_pokemon_tab_changed(moves)
        assert loads == [1]
        w.on_pokemon_tab_changed(0)
        assert saves == [1]                   # leaving Moves saves it
    finally:
        w.deleteLater()
