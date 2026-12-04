"""The Trainers editor never changes trainer data the user did not edit.

Found by the 2026-12 destructive-save audit, all reproduced through the REAL
TrainersTabWidget (offscreen, never shown — exactly the state it is in when
another page is in front) and the REAL MainWindow._save_trainers_editor, which
the page switch calls with no Save pressed:

* Merely VIEWING a trainer whose party holds items, then moving on, rewrote
  that party with every held item set to ITEM_NONE: the slot read the held
  item only while its row ``isVisible()``, which is False for a hidden page.
* A regenerated party dropped every member field the editor has no control
  for (a project's own ``.nature`` / ``.evs``).
* The trainer's ``party`` field was rebuilt from the constant's spelling
  (TRAINER_RS_AROMA_LADY -> sParty_RsAromaLady, while vanilla names
  sParty_RSAromaLady), aiFlags was rebuilt from the nine checkboxes (custom
  flags gone), an unknown music constant kept the PREVIOUS trainer's music,
  and ``doubleBattle = 1`` became FALSE — all on a click-through.
* The VS Seeker rematch table and tier-gate function were regenerated whole,
  losing comments, ``#if`` lines, ``[N] =`` indices and extra gate conditions.

Every test runs on copies of the read-only vanilla reference in tmp_path.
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
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.trainers_tab_widget as ttw  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

CUSTOM_PARTY = """
static const struct TrainerMonItemCustomMoves sParty_CustomAce[] = {
    {
        .iv = 255,
        .lvl = 40, // ace
        .species = SPECIES_PIDGEOT,
        .heldItem = ITEM_SHARP_BEAK,
        .moves = {MOVE_GUST, MOVE_QUICK_ATTACK, MOVE_NONE, MOVE_NONE},
        .nature = NATURE_CUSTOM_X,
        .evs = {1, 2, 3, 4, 5, 6},
    },
    {
        .iv = 255,
        .lvl = 41,
        .species = SPECIES_RATICATE,
        .heldItem = ITEM_NONE,
        .moves = {MOVE_TACKLE, MOVE_NONE, MOVE_NONE, MOVE_NONE},
    },
};
"""


def _trainer(cls, pic, name, party, *, music="TRAINER_ENCOUNTER_MUSIC_MALE",
             double="FALSE", ai="AI_SCRIPT_CHECK_BAD_MOVE", items="{}"):
    return {
        "trainerClass": cls, "encounterMusic_gender": music, "trainerPic": pic,
        "trainerName": f'_("{name}")', "items": items, "doubleBattle": double,
        "aiFlags": ai, "party": party,
    }


TRAINERS = {
    "TRAINER_BLACK_BELT_KOICHI": _trainer(
        "TRAINER_CLASS_BLACK_BELT", "TRAINER_PIC_BLACK_BELT", "KOICHI",
        "ITEM_DEFAULT_MOVES(sParty_BlackBeltKoichi)",
        music="TRAINER_ENCOUNTER_MUSIC_INTENSE"),
    "TRAINER_RS_AROMA_LADY": _trainer(
        "TRAINER_CLASS_RS_AROMA_LADY", "TRAINER_PIC_RS_AROMA_LADY", "ROSE",
        "NO_ITEM_DEFAULT_MOVES(sParty_RSAromaLady)",
        music="MUSIC_CUSTOM_THEME | F_TRAINER_FEMALE", double="1",
        ai="AI_SCRIPT_CUSTOM_FIRST | AI_SCRIPT_CHECK_BAD_MOVE | (1 << 30)"),
    "TRAINER_CUSTOM_ACE": _trainer(
        "TRAINER_CLASS_BLACK_BELT", "TRAINER_PIC_BLACK_BELT", "ACE",
        "ITEM_CUSTOM_MOVES(sParty_CustomAce)"),
}


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    (root / "src" / "data").mkdir(parents=True)
    parties = (open(os.path.join(REF, "src", "data", "trainer_parties.h"),
                    encoding="utf-8").read() + CUSTOM_PARTY)
    (root / "src" / "data" / "trainer_parties.h").write_text(
        parties, encoding="utf-8", newline="")
    return str(root)


def _tab(root):
    tab = ttw.TrainersTabWidget()
    trainers = {k: dict(v) for k, v in TRAINERS.items()}
    tab.load(trainers, root,
             species_list=[("SPECIES_NONE", "None"), ("SPECIES_PIDGEOT", "Pidgeot")],
             items_list=[("ITEM_NONE", "None")],
             moves_list=[("MOVE_NONE", "None"), ("MOVE_TACKLE", "Tackle")])
    return tab


def _select(tab, const):
    for i in range(tab._list.count()):
        item = tab._list.item(i)
        if item.data(Qt.ItemDataRole.UserRole) == const:
            tab._list.setCurrentItem(item)
            return
    raise AssertionError(f"{const} not in the list")


def _page_switch_save(tab, root):
    """What switching away from the Trainers page runs (no Save pressed)."""
    import mainwindow as mw
    data = SimpleNamespace(data=dict(TRAINERS))
    fake = SimpleNamespace(
        source_data=SimpleNamespace(data={"pokemon_trainers": data}),
        trainers_editor=tab, project_info={"dir": root}, log=lambda *_: None)
    mw.MainWindow._save_trainers_editor(fake)
    return data.data


def _parties_bytes(root):
    with open(os.path.join(root, "src", "data", "trainer_parties.h"), "rb") as f:
        return f.read()


def test_clicking_through_trainers_changes_nothing(project):
    before = _parties_bytes(project)
    tab = _tab(project)
    for const in ("TRAINER_BLACK_BELT_KOICHI", "TRAINER_RS_AROMA_LADY",
                  "TRAINER_CUSTOM_ACE", "TRAINER_BLACK_BELT_KOICHI"):
        _select(tab, const)
    assert tab.get_pending_party_writes() == {}
    saved = _page_switch_save(tab, project)
    assert saved == TRAINERS, "a trainer field changed without an edit"
    assert _parties_bytes(project) == before


def test_editing_one_level_keeps_held_items_and_custom_fields(project):
    before = _parties_bytes(project).decode("utf-8")
    tab = _tab(project)
    _select(tab, "TRAINER_CUSTOM_ACE")
    slot = tab._detail_panel._party_slots[1]
    slot._lvl_spin.setValue(42)
    _select(tab, "TRAINER_BLACK_BELT_KOICHI")
    _page_switch_save(tab, project)
    after = _parties_bytes(project).decode("utf-8")
    old_block = before[before.index("sParty_CustomAce[]"):]
    new_block = after[after.index("sParty_CustomAce[]"):]
    assert ".lvl = 42," in new_block
    for kept in (".heldItem = ITEM_SHARP_BEAK,", ".nature = NATURE_CUSTOM_X,",
                 ".evs = {1, 2, 3, 4, 5, 6},", ".lvl = 40,",
                 ".moves = {MOVE_GUST, MOVE_QUICK_ATTACK, MOVE_NONE, MOVE_NONE},"):
        assert kept in new_block, kept
    # Nothing outside the edited party moved.
    assert after[:after.index("static const struct TrainerMonItemCustomMoves sParty_CustomAce")] \
        == before[:before.index("static const struct TrainerMonItemCustomMoves sParty_CustomAce")]
    assert old_block != new_block


def test_changing_party_type_keeps_the_disk_symbol(project):
    tab = _tab(project)
    _select(tab, "TRAINER_RS_AROMA_LADY")
    panel = tab._detail_panel
    panel._party_type_cb.setCurrentIndex(
        panel._party_type_cb.findData("ITEM_DEFAULT_MOVES"))
    trainer, _party, _tier = panel.collect()
    assert trainer["party"] == "ITEM_DEFAULT_MOVES(sParty_RSAromaLady)"


def test_custom_trainer_fields_survive_an_unrelated_edit(project):
    tab = _tab(project)
    _select(tab, "TRAINER_BLACK_BELT_KOICHI")
    _select(tab, "TRAINER_RS_AROMA_LADY")
    panel = tab._detail_panel
    assert panel._music_cb.currentData() == "MUSIC_CUSTOM_THEME"
    assert panel._double_cb.isChecked()
    panel._ai_checks["AI_SCRIPT_CHECK_BAD_MOVE"].setChecked(False)
    first_box = next(c for c in panel._ai_checks if c != "AI_SCRIPT_CHECK_BAD_MOVE")
    panel._ai_checks[first_box].setChecked(True)
    trainer, _party, _tier = panel.collect()
    assert trainer["aiFlags"] == f"AI_SCRIPT_CUSTOM_FIRST | (1 << 30) | {first_box}"
    assert trainer["encounterMusic_gender"] == "MUSIC_CUSTOM_THEME | F_TRAINER_FEMALE"
    assert trainer["doubleBattle"] == "1"


def test_member_parser_keeps_nested_values():
    m = ttw._parse_member_fields(
        "\n .iv = 0, // note, with comma\n .lvl = MAX_LEVEL - 1,\n"
        " .evs = {1, 2, 3},\n .moves = {MOVE_TACKLE, MOVE_GROWL},\n")
    assert m == {"iv": "0", "lvl": "MAX_LEVEL - 1", "evs": "{1, 2, 3}",
                 "moves": ["MOVE_TACKLE", "MOVE_GROWL"]}


# ── VS Seeker ────────────────────────────────────────────────────────────────

def _vs_seeker(tmp_path):
    src = open(os.path.join(REF, "src", "vs_seeker.c"), encoding="utf-8").read()
    src = src.replace(
        "   { {TRAINER_YOUNGSTER_CALVIN, TRAINER_YOUNGSTER_CALVIN}, MAP(MAP_ROUTE3) },",
        "#if CUSTOM_OPTION\n   [1] = { {TRAINER_YOUNGSTER_CALVIN, TRAINER_YOUNGSTER_CALVIN},"
        " MAP(MAP_ROUTE3) }, // note\n#endif")
    src = src.replace("         if (!FlagGet(FLAG_WORLD_MAP_CELADON_CITY))",
                      "         if (!FlagGet(FLAG_WORLD_MAP_CELADON_CITY) && VarGet(VAR_TEMP_1))")
    root = tmp_path / "vs"
    (root / "src").mkdir(parents=True)
    (root / "src" / "vs_seeker.c").write_text(src, encoding="utf-8", newline="")
    return str(root), src


def test_rematch_table_add_keeps_everything_else(tmp_path):
    root, src = _vs_seeker(tmp_path)
    entries, raw = ttw._parse_rematch_table(root)
    assert "".join(ttw._write_rematch_table(raw, entries)) == src
    entries.append({"trainers": ["TRAINER_CUSTOM_ACE", ""], "map": "MAP_ROUTE1"})
    out = "".join(ttw._write_rematch_table(raw, entries))
    assert out.replace("   { {TRAINER_CUSTOM_ACE}, MAP(MAP_ROUTE1) },\n", "", 1) == src


def test_tier_gate_edit_keeps_extra_conditions(tmp_path):
    root, src = _vs_seeker(tmp_path)
    _entries, raw = ttw._parse_rematch_table(root)
    flags = ttw._parse_tier_gate_flags(root)
    assert "".join(ttw._rewrite_vs_seeker_tier_gates(raw, flags, len(flags))) == src
    flags2 = list(flags)
    flags2[3] = "FLAG_CUSTOM_GATE"
    out = "".join(ttw._rewrite_vs_seeker_tier_gates(raw, flags2, len(flags2)))
    assert "FlagGet(FLAG_WORLD_MAP_CELADON_CITY) && VarGet(VAR_TEMP_1)" in out
    assert out == src.replace("FlagGet(FLAG_WORLD_MAP_FUCHSIA_CITY)",
                              "FlagGet(FLAG_CUSTOM_GATE)")
    # Removing the customised tier's gate would lose its code: refused.
    flags3 = list(flags)
    flags3[2] = ""
    with pytest.raises(ValueError):
        ttw._rewrite_vs_seeker_tier_gates(raw, flags3, len(flags3))
