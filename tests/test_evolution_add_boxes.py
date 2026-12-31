"""Evolutions tab: the boxes that add an evolution.

* They list species by NAME, while what is stored stays the constant.
* Clicking away from "Add New Evolution..." keeps what was picked, and Add
  still works. It used to blank every box and switch Add off.

Runs the real methods on the real Ui widgets with real mouse clicks. The
species are invented; no project is read or written.
"""
import contextlib
import inspect
import os
import re
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import (  # noqa: E402
    QApplication, QMainWindow, QTreeWidgetItem)

_APP = QApplication.instance() or QApplication([])

import ui.mainwindow as mw  # noqa: E402

MW = mw.MainWindow
USER = Qt.ItemDataRole.UserRole


def _sp(name, forms=None):
    return {"name": name, "species_info": {"speciesName": name}, "forms": forms or {}}


SPECIES = {
    "SPECIES_BULBASAUR": _sp("Bulbasaur"),
    "SPECIES_IVYSAUR": _sp("Ivysaur"),
    "SPECIES_NIDORAN_F": _sp("Nidoran"),
    "SPECIES_NIDORAN_M": _sp("Nidoran"),
    "SPECIES_DEOXYS": _sp("Deoxys", {"SPECIES_DEOXYS_ATTACK": {"name": "Deoxys Attack"}}),
}


class _Window(QMainWindow):
    """The real evolution methods and widgets, without the rest of the app."""
    # The Egg Species checks (`_egg_*`) run inside add / edit / delete of an
    # evolution row. Without them an AttributeError raised in a button's slot
    # aborts the whole pytest process (PyQt6), not just this test.
    for _n in dir(MW):
        if "evo" in _n.lower() or _n.startswith("_egg_"):
            locals()[_n] = MW.__dict__.get(_n, getattr(MW, _n))
    # Buttons elsewhere in the window that setupUi connects; nothing here uses them.
    for _n in re.findall(r"connect\(MainWindow\.(\w+)\)",
                         inspect.getsource(mw.Ui_MainWindow.setupUi)):
        if _n not in locals() and not hasattr(QMainWindow, _n):
            locals()[_n] = lambda self, *_: None

    def __init__(self):
        super().__init__()
        self.ui = mw.Ui_MainWindow()
        self.ui.setupUi(self)
        self._loading_depth = 0
        self.edits = 0
        self.source_data = types.SimpleNamespace(
            get_pokemon_data=lambda: SPECIES,
            get_pokemon_items=lambda: {"ITEM_MOON_STONE": {"name": "Moon Stone"},
                                       "ITEM_ANTIDOTE": {"name": "Antidote"}})
        u = self.ui
        u.evo_species.clear()
        for const, entry in SPECIES.items():
            u.evo_species.addItem(entry["name"], const)
            for form, info in entry["forms"].items():
                u.evo_species.addItem("    " + info["name"], form)
        u.evo_method.clear()
        u.evo_method.addItem("", None)
        for m in ("EVO_LEVEL", "EVO_ITEM", "EVO_TRADE"):
            u.evo_method.addItem(m.title(), m)
        u.evo_param.setEditable(True)
        u.evolutions.itemSelectionChanged.connect(self.update_evolutions)
        u.pushButton_7.clicked.connect(self.add_evolution)
        u.evo_species.currentTextChanged.connect(self.edit_evolution)
        u.evo_method.currentIndexChanged.connect(self.refresh_evo_param_choices)
        u.evo_method.currentTextChanged.connect(self.edit_evolution)
        u.evo_param.currentTextChanged.connect(self.edit_evolution)
        u.evo_species.lineEdit().editingFinished.connect(self._settle_evo_species)
        self.open_species("SPECIES_BULBASAUR")

    def _on_species_field_edited(self, *_):
        self.edits += 1

    def open_species(self, const, rows=()):
        """What showing a species does to this tab."""
        tree = self.ui.evolutions
        tree.clear()
        self._evo_species_shown = const
        self._relabel_evo_species()
        for target, method, param in rows:
            row = QTreeWidgetItem([self._evo_species_label(target), method.title(), param])
            row.setData(0, USER, target)
            row.setData(1, USER, method)
            tree.addTopLevelItem(row)
        tree.addTopLevelItem(QTreeWidgetItem(["Add New Evolution..."]))
        self.update_evolutions()

    # what the user does
    def click_row(self, i):
        tree = self.ui.evolutions
        at = tree.visualItemRect(tree.topLevelItem(i)).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=at)
        assert tree.topLevelItem(i).isSelected()

    def click_empty_space(self):
        tree = self.ui.evolutions
        at = QPoint(5, tree.viewport().height() - 3)
        assert tree.itemAt(at) is None
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=at)
        assert not tree.selectedItems()

    def pick(self, species, method=None, param=None):
        self.ui.evo_species.setCurrentIndex(self.ui.evo_species.findData(species))
        if method:
            self.ui.evo_method.setCurrentIndex(self.ui.evo_method.findData(method))
        if param:
            self.ui.evo_param.setEditText(param)

    def boxes(self):
        u = self.ui
        return (u.evo_species.currentText(), u.evo_method.currentData(),
                u.evo_param.currentText())

    def rows(self):
        tree = self.ui.evolutions
        return [(r.text(0), r.data(0, USER), r.data(1, USER), r.text(2))
                for r in (tree.topLevelItem(i)
                          for i in range(tree.topLevelItemCount() - 1))]


@pytest.fixture
def win(monkeypatch):
    said = []
    monkeypatch.setattr(mw.QMessageBox, "information",
                        lambda *a, **k: said.append(a[2]))
    w = _Window()
    w.said = said
    p = w.ui.evolutions
    while p.parentWidget() is not None:     # bring its pages to the front
        q = p.parentWidget()
        with contextlib.suppress(AttributeError):
            q.setCurrentWidget(p)
        p = q
    w.resize(1400, 900)
    w.show()
    _APP.processEvents()
    yield w
    w.close()
    w.deleteLater()


def test_species_are_listed_by_name(win):
    box = win.ui.evo_species
    texts = [box.itemText(i) for i in range(box.count())]
    assert texts == ["Bulbasaur", "Ivysaur", "Nidoran (SPECIES_NIDORAN_F)",
                     "Nidoran (SPECIES_NIDORAN_M)", "Deoxys", "    Deoxys Attack"]
    assert box.itemData(1) == "SPECIES_IVYSAUR"


def test_clicking_off_keeps_the_boxes_and_add_still_works(win):
    win.click_row(0)
    win.pick("SPECIES_IVYSAUR", "EVO_LEVEL", "16")
    win.click_empty_space()
    assert win.boxes() == ("Ivysaur", "EVO_LEVEL", "16")
    assert win.ui.pushButton_7.isEnabled() and win.ui.evo_species.isEnabled()
    win.ui.pushButton_7.click()
    assert win.rows() == [("Ivysaur", "SPECIES_IVYSAUR", "EVO_LEVEL", "16")]
    win.click_empty_space()
    assert win.boxes() == ("", None, ""), "an added evolution is not offered again"


@pytest.mark.parametrize("method,param,shown", [
    ("EVO_ITEM", None, "Moon Stone"), ("EVO_TRADE", None, "N/A")])
def test_item_and_no_param_methods_survive_too(win, method, param, shown):
    win.click_row(0)
    win.pick("SPECIES_IVYSAUR", method)
    if method == "EVO_ITEM":
        win.ui.evo_param.setCurrentIndex(win.ui.evo_param.findData("ITEM_MOON_STONE"))
    win.click_empty_space()
    win.click_row(0)
    assert win.boxes() == ("Ivysaur", method, shown)


def test_looking_at_another_row_or_species_and_back_keeps_it(win):
    stored = [("SPECIES_IVYSAUR", "EVO_LEVEL", "16")]
    win.open_species("SPECIES_BULBASAUR", stored)
    win.click_row(1)
    win.pick("SPECIES_DEOXYS_ATTACK", "EVO_LEVEL", "40")
    win.click_row(0)
    assert win.boxes() == ("Ivysaur", "EVO_LEVEL", "16")
    assert not win.ui.pushButton_7.isEnabled()
    win.open_species("SPECIES_DEOXYS")
    assert win.boxes() == ("", None, ""), "it belongs to the other species"
    win.open_species("SPECIES_BULBASAUR", stored)
    assert win.boxes() == ("    Deoxys Attack", "EVO_LEVEL", "40")
    assert win.edits == 0 and len(win.rows()) == 1, "looking is not editing"
    win.ui.pushButton_7.click()
    assert win.rows()[1][:2] == ("Deoxys Attack", "SPECIES_DEOXYS_ATTACK")


def test_a_typed_name_counts_and_half_a_name_does_not(win):
    win.click_row(0)
    win.ui.evo_method.setCurrentIndex(1)
    win.ui.evo_species.setEditText("Ivys")
    win.ui.pushButton_7.click()
    assert win.rows() == [] and win.said
    win.ui.evo_species.setEditText("ivysaur")
    win.ui.pushButton_7.click()
    assert win.rows()[0][:2] == ("Ivysaur", "SPECIES_IVYSAUR")


def test_nothing_picked_adds_nothing(win):
    win.click_row(0)
    assert win.boxes() == ("", None, "")
    win.ui.pushButton_7.click()
    win.pick("SPECIES_IVYSAUR")
    win.ui.pushButton_7.click()
    assert win.rows() == [] and len(win.said) == 2 and win.edits == 0


def test_half_typing_over_a_stored_row_keeps_its_target(win):
    win.open_species("SPECIES_BULBASAUR", [("SPECIES_IVYSAUR", "EVO_LEVEL", "16")])
    win.click_row(0)
    win.ui.evo_species.setEditText("Deo")
    assert win.rows()[0][:2] == ("Ivysaur", "SPECIES_IVYSAUR")
    win.ui.evo_species.lineEdit().editingFinished.emit()
    assert win.ui.evo_species.currentText() == "Ivysaur"


def test_a_target_the_list_does_not_have_is_kept(win):
    win.open_species("SPECIES_BULBASAUR", [("SPECIES_CUSTOM_X", "EVO_LEVEL", "16")])
    win.click_row(0)
    assert win.boxes()[0] == "SPECIES_CUSTOM_X"
    win.ui.evo_param.setEditText("20")
    assert win.rows() == [("SPECIES_CUSTOM_X", "SPECIES_CUSTOM_X", "EVO_LEVEL", "20")]
