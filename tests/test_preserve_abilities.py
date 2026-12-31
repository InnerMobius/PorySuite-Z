"""The Abilities editor never deletes ability code it did not write.

Found by the 2026-12 destructive-save audit. Reproduced through the REAL
AbilitiesTabWidget on copies of the vanilla battle / field C files:

* Editing only an ability's DESCRIPTION stashed the effect dropdowns on
  save_current(). For abilities whose detected effect does not round-trip
  through the dropdowns (Drizzle, Cute Charm, ...) Save then called
  remove_battle_effect, and the remover deleted every `case ABILITY_X:` block
  and every if/else-if naming the ability anywhere in the battle files (the
  game's own code).
* Removing an effect deleted code PorySuite never wrote.

Now an effect is only stashed when its selection changed, PorySuite fences
every block it inserts, and removal only deletes fenced blocks; anything else
is refused with a message and no file is touched.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

import ui.abilities_tab_widget as atw  # noqa: E402
import core.ability_effect_templates as aet  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

FILES = ["src/battle_util.c", "src/pokemon.c", "src/battle_script_commands.c",
         "src/battle_main.c", "src/wild_encounter.c", "src/daycare.c"]

VANILLA_ABILITIES = ["ABILITY_DRIZZLE", "ABILITY_LIMBER", "ABILITY_CUTE_CHARM",
                     "ABILITY_LEVITATE", "ABILITY_INTIMIDATE", "ABILITY_PICKUP",
                     "ABILITY_ILLUMINATE", "ABILITY_STENCH", "ABILITY_RUN_AWAY"]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    for rel in FILES:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    return str(root)


def _digest(root):
    return {rel: hashlib.sha256(open(os.path.join(root, rel), "rb").read()).hexdigest()
            for rel in FILES}


def _tab(root, consts):
    tab = atw.AbilitiesTabWidget()
    data = {c: {"id": i + 1, "name": c[len("ABILITY_"):], "display_name": c[8:].title(),
                "description": "Old text."} for i, c in enumerate(consts)}
    tab.load_abilities(data, {}, root)
    return tab


def _select(tab, const):
    for i in range(tab._list.count()):
        if tab._list.item(i).data(0x0100) == const:
            tab._list.setCurrentRow(i)
            return
    raise AssertionError(const)


def test_description_edit_never_touches_effect_code(project, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    before = _digest(project)
    tab = _tab(project, VANILLA_ABILITIES)
    for const in VANILLA_ABILITIES:
        _select(tab, const)
        tab._detail.edit_desc.setPlainText("New text.")
        tab._on_detail_changed()
        tab.save_current()
        assert "_battle_effect" not in tab._abilities_data[const], const
        assert "_field_effect" not in tab._abilities_data[const], const
    tab.apply_effect_changes()
    assert _digest(project) == before


def test_removing_a_vanilla_effect_is_refused(project):
    before = _digest(project)
    for const in VANILLA_ABILITIES:
        for remover in (aet.remove_battle_effect, aet.remove_field_effect):
            try:
                remover(project, const)
            except aet.AbilityEffectRefused:
                pass
    assert _digest(project) == before


def test_written_effect_is_fenced_and_removed_exactly(project):
    before = _digest(project)
    n = aet.apply_battle_effect(project, "status_immunity", "ABILITY_CUSTOM_GUARD",
                                {"status": "Poison"})
    assert n == 1
    text = open(os.path.join(project, "src/battle_util.c"), encoding="utf-8").read()
    assert "// porysuite-ability-effect begin CUSTOM_GUARD" in text
    assert "case ABILITY_CUSTOM_GUARD:" in text
    assert aet.remove_battle_effect(project, "ABILITY_CUSTOM_GUARD") == 1
    assert _digest(project) == before


def test_template_clashing_with_vanilla_case_is_refused(project):
    before = _digest(project)
    with pytest.raises(aet.AbilityEffectRefused):
        aet.apply_battle_effect(project, "status_immunity", "ABILITY_LIMBER",
                                {"status": "Poison"})
    assert _digest(project) == before


def test_an_ability_used_only_as_an_innate_counts_as_used(monkeypatch):
    """The usage list is also what Delete checks, so an innate that is not in
    it could be deleted while species still carry it."""
    tab = atw.AbilitiesTabWidget()
    data = {c: {"id": i, "name": c[8:], "display_name": c[8:].title(),
                "description": "Some words."}
            for i, c in enumerate(["ABILITY_LEVITATE", "ABILITY_LIMBER"], 1)}
    tab.load_abilities(data, {
        "SPECIES_ZUBAT": {"name": "Zubat", "innates": ["ABILITY_LEVITATE"],
                          "abilities": ["ABILITY_NONE", "ABILITY_NONE"]},
        "SPECIES_DITTO": {"name": "Ditto",
                          "abilities": ["ABILITY_LIMBER", "ABILITY_LIMBER"]},
    }, project_root="")
    assert tab._get_species_usage("ABILITY_LEVITATE") == [
        ("Zubat", "Innate", "SPECIES_ZUBAT")]
    told = []
    monkeypatch.setattr(QMessageBox, "warning",
                        staticmethod(lambda *a, **k: told.append(a[2])))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *a, **k: pytest.fail("offered to delete an ability in use")))
    for row in range(tab._list.count()):
        tab._list.setCurrentRow(row)
        if tab._current_ability == "ABILITY_LEVITATE":
            break
    assert "1 innate" in tab._detail.lbl_usage_count.text()
    assert "11/" in tab._detail.lbl_desc_counter.text()     # counted on load
    assert not tab._dirty                                   # looking is not editing
    tab._on_delete()
    assert told and "Zubat" in told[0] and "ABILITY_LEVITATE" in tab._abilities_data


def test_snow_and_unlisted_weathers_are_shown_as_they_are(project):
    """A project with its own snow, and one weather the tool has no name for."""
    root = os.path.join(project, "")
    os.makedirs(root + "include/constants")
    os.makedirs(root + "data")
    with open(root + "include/constants/battle.h", "w") as f:
        f.write("#define B_WEATHER_HAIL (1 << 7)\n#define B_WEATHER_SNOW (1 << 8)\n")
    with open(root + "data/battle_scripts_1.s", "w") as f:
        f.write("BattleScript_SnowWarningActivates::\n"
                "\tprintstring STRINGID_ITSNOWS\n\tend3\n")
    with open(root + "src/battle_util.c", "a") as f:
        f.write("""
void Extra(void)
{
    switch (gLastUsedAbility)
    {
    case ABILITY_SNOW_WARNING:
        BattleScriptPushCursorAndCallback(BattleScript_SnowWarningActivates);
        break;
    }
}
""")
    before = _digest(project)
    tab = _tab(project, ["ABILITY_SNOW_WARNING", "ABILITY_DRIZZLE"])

    def weathers():
        combo = tab._detail._battle_param_combos["weather"]
        return combo.currentText(), [combo.itemText(i) for i in range(combo.count())]

    _select(tab, "ABILITY_SNOW_WARNING")
    assert weathers() == ("Snow", ["Rain", "Sandstorm", "Sun", "Snow"])
    _select(tab, "ABILITY_DRIZZLE")
    assert weathers()[0] == "Rain"
    tab._detail._rebuild_battle_params("weather_speed", {"weather": "B_WEATHER_ODD"})
    assert weathers()[0] == "B_WEATHER_ODD"
    tab.apply_effect_changes()
    assert _digest(project) == before
