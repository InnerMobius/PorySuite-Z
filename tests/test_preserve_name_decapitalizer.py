"""The name decapitalizer changes letter case and nothing else.

Found by the 2026-12 destructive-save audit (ui/name_decapitalizer.py):

* species_names.h was written with every new name cut to 10 characters — a
  project that raised its name length lost the end of its longer names.
* Refreshing the Trainers editor after Apply looked the open trainer's party
  up by the trainer CONSTANT (parties are keyed by their array symbol), so the
  panel showed an empty party, which the next page switch wrote over the
  trainer's real team.
"""
from __future__ import annotations

import os
import shutil
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.name_decapitalizer as nd  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")


def test_long_species_names_are_not_cut(tmp_path):
    path = tmp_path / "src" / "data" / "text" / "species_names.h"
    path.parent.mkdir(parents=True)
    src = open(os.path.join(REF, "src", "data", "text", "species_names.h"),
               encoding="utf-8").read()
    src = src.replace('_("BULBASAUR")', '_("BULBASAURXYZ")').replace("\n", "\r\n")
    path.write_bytes(src.encode("utf-8"))
    fake = SimpleNamespace(_ps=SimpleNamespace(project_info={"dir": str(tmp_path)}))
    assert nd.NameDecapitalizerDialog._write_species_names_header(
        fake, {"SPECIES_BULBASAUR": "Bulbasaurxyz"}) == 1
    out = path.read_bytes().decode("utf-8")
    assert out == src.replace('_("BULBASAURXYZ")', '_("Bulbasaurxyz")')


def test_trainer_refresh_loads_the_real_party(tmp_path):
    import ui.trainers_tab_widget as ttw
    root = tmp_path / "proj"
    (root / "src" / "data").mkdir(parents=True)
    shutil.copyfile(os.path.join(REF, "src", "data", "trainer_parties.h"),
                    root / "src" / "data" / "trainer_parties.h")
    tab = ttw.TrainersTabWidget()
    tab.load({"TRAINER_BLACK_BELT_KOICHI": {
        "trainerClass": "TRAINER_CLASS_BLACK_BELT",
        "encounterMusic_gender": "TRAINER_ENCOUNTER_MUSIC_INTENSE",
        "trainerPic": "TRAINER_PIC_BLACK_BELT", "trainerName": '_("KOICHI")',
        "items": "{}", "doubleBattle": "FALSE", "aiFlags": "AI_SCRIPT_CHECK_BAD_MOVE",
        "party": "ITEM_DEFAULT_MOVES(sParty_BlackBeltKoichi)"}}, str(root))
    assert tab._current_const == "TRAINER_BLACK_BELT_KOICHI"
    tab._trainers["TRAINER_BLACK_BELT_KOICHI"]["trainerName"] = '_("Koichi")'
    ps = SimpleNamespace(items_editor=None, trainer_class_editor=None,
                         ui=SimpleNamespace(), trainers_editor=tab,
                         abilities_tab=None)
    nd.NameDecapitalizerDialog._refresh_editors(SimpleNamespace(_ps=ps))
    assert len(tab._detail_panel._party_slots) == 2
    tab._flush_current()
    assert tab.get_pending_party_writes() == {}
