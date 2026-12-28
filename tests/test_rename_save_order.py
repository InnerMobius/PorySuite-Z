"""Save All writes constant renames after the Event and Shop editors
(2026-12-23).

It used to write them inside the PorySuite save, before those two. The Event
Editor then found its files changed underneath it and offered to lose either
the user's edits or the rename; the Shop editor wrote its old item constants
back without asking.

The real Save All, Event Editor, Shop editor and rename service run on a
private copy of the read-only vanilla reference.
"""
import os
import re
import shutil
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_app = QApplication.instance() or QApplication([])

import ui.unified_mainwindow as um  # noqa: E402
from ui.mainwindow import MainWindow  # noqa: E402
from ui.shop_editor_tab import ShopEditorTab  # noqa: E402
from tests.test_eventide_borrowed_scripts import (  # noqa: E402
    _insert_before_end, _open, _select,
)
from tests.test_project_plugins import _save_stand  # noqa: E402
from tests.test_rename_sets_the_name import _service  # noqa: E402

GYM = "data/maps/PewterCity_Gym/scripts.inc"
MART = "data/maps/PewterCity_Mart/scripts.inc"
CAMPER, NEW_CAMPER = "TRAINER_CAMPER_LIAM", "TRAINER_CAMPER_ROWAN"
ROPE, NEW_ROPE = "ITEM_ESCAPE_ROPE", "ITEM_LONG_ROPE"


class _Porysuite:
    """PorySuite's window: the real rename step, around an empty save."""
    _rename_and_reload = getattr(MainWindow, "_rename_and_reload", None)
    _apply_staged_renames = MainWindow._apply_staged_renames
    apply_deferred_renames = getattr(MainWindow, "apply_deferred_renames", None)
    _save_failures = MainWindow._save_failures

    def __init__(self, svc, order):
        self.source_data = types.SimpleNamespace(refactor_service=svc)
        self.project_info = {}
        self._write_failures = []
        self.order, self.modified, self.finished = order, False, 0

    def update_save(self, defer_renames=False):
        self._write_failures = []
        if not defer_renames:
            self._apply_staged_renames(self._make_save_dialog())

    def _make_save_dialog(self):
        nothing = lambda *_a, **_k: None  # noqa: E731
        return types.SimpleNamespace(show=nothing, raise_=nothing, step=nothing,
                                     finish=nothing, close=nothing,
                                     log_line=nothing)

    def _finish_save_bookkeeping(self):
        self.finished += 1

    def load_data(self, _info):
        self.order.append("reload")

    def setWindowModified(self, on):
        self.modified = on

    def log(self, *_a):
        pass

    centralWidget = update = _restore_species_edits = _load_trainers_editor = \
        load_moves_defs_table = lambda self: None


@pytest.fixture
def work(vanilla_mirror, tmp_path, monkeypatch):
    """A trainer edit open in the Event Editor, a shop edit in the Shop
    editor, and a rename staged for a name each of them holds."""
    root = tmp_path / "game"
    shutil.copytree(vanilla_mirror, root)
    answers = types.SimpleNamespace(prompts=[], warned=[], order=[])
    yes = QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *a, **k: yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(
        lambda *a, **k: answers.warned.append(a[2])))

    tab = _open(root, root / "data/maps/PewterCity_Gym")
    flag = {"modified": False}
    tab._mw.isWindowModified = lambda: flag["modified"]
    tab._mw.setWindowModified = lambda on: flag.update(modified=on)
    # "Save anyway", if the editor asks
    monkeypatch.setattr(tab, "_confirm_overwrite_external",
                        lambda stale: answers.prompts.append(stale) or True)
    _insert_before_end(tab, _select(tab, "PewterCity_Gym_EventScript_Liam"),
                       ("setflag", "FLAG_TEMP_1"))
    flag["modified"] = True     # what the window does on that edit

    shops = ShopEditorTab()
    shops.set_project(str(root))
    shops._select_label_in_list("PewterCity_Mart_Items")
    shops._on_shop_selected(shops._shop_list.currentItem())
    shops._items_list.setCurrentRow(0)
    shops._on_remove_item()
    assert shops.has_unsaved_changes()

    svc = _service(root, tmp_path)
    svc.rename_trainer(CAMPER, NEW_CAMPER)
    svc.rename_item(ROPE, NEW_ROPE, "")

    w = _save_stand()
    for name in ("_apply_constant_renames", "_reload_after_constant_rename"):
        fn = getattr(um.UnifiedMainWindow, name, None)
        if fn is not None:
            setattr(w, name, fn.__get__(w))
    w.project_info = {"dir": str(root)}
    w._porysuite_window = _Porysuite(svc, answers.order)
    tab._mw.event_editor_tab = tab
    w._eventide_window = tab._mw
    w._shop_editor = shops
    return types.SimpleNamespace(root=root, w=w, tab=tab, shops=shops, svc=svc,
                                 seen=answers)


def _read(work, rel):
    return (work.root / rel).read_text(encoding="utf-8")


def _has(text, const):
    return re.search(rf"\b{const}\b", text) is not None


def test_edits_and_renames_both_reach_the_scripts(work):
    assert work.w._on_save_all() is True
    assert work.seen.prompts == [], "the rename got in the Event Editor's way"
    gym, mart = _read(work, GYM), _read(work, MART)
    assert "FLAG_TEMP_1" in gym, "the Event Editor's edit was lost"
    assert _has(gym, NEW_CAMPER) and not _has(gym, CAMPER)
    assert "ITEM_POKE_BALL" not in mart, "the Shop editor's edit was lost"
    assert _has(mart, NEW_ROPE) and not _has(mart, ROPE)
    assert work.svc.pending == []
    assert work.seen.order == ["reload"]
    assert work.w._porysuite_window.finished == 1


def test_the_editors_hold_the_new_names_afterwards(work):
    """A later edit must not write the old names back either."""
    work.w._on_save_all()
    page = _select(work.tab, "PewterCity_Gym_EventScript_Liam")["_pages"][0]
    assert any(NEW_CAMPER in str(c) for c in page["commands"])
    assert work.tab._changed_on_disk() == []
    assert not work.tab.has_unsaved_changes()
    items = str(vars(work.shops._by_label["PewterCity_Mart_Items"]))
    assert _has(items, NEW_ROPE) and not _has(items, ROPE)


def test_a_failed_save_keeps_the_renames_waiting(work, monkeypatch):
    from ui import shop_editor_tab as sh

    def _boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(sh.shop_data, "save_shop", _boom)
    assert work.w._on_save_all() is False
    assert _has(_read(work, GYM), CAMPER) and _has(_read(work, MART), ROPE)
    assert "FLAG_TEMP_1" in _read(work, GYM)
    assert len(work.svc.pending) == 2 and work.seen.order == []
    assert work.w._porysuite_window.modified is True
    assert "Constant rename" in work.seen.warned[0]
    # The cause is gone: the next Save finishes the job.
    monkeypatch.undo()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *a, **k: QMessageBox.StandardButton.Yes))
    assert work.w._on_save_all() is True
    assert _has(_read(work, GYM), NEW_CAMPER) and _has(_read(work, MART), NEW_ROPE)


def test_a_save_with_no_rename_runs_no_rename_step(work):
    work.svc.pending = []
    assert work.w._on_save_all() is True
    assert work.seen.order == [] and work.w._porysuite_window.finished == 0
