"""Round 2 of the preserve-unknown audit: Save must not lose what could not be
written yet.

* Form-change rules for a species the user left while they could not be
  written (refused or cancelled) used to be thrown away by the reload of the
  next species, and Save All never wrote the Forms sub-tab at all. They are
  now kept, shown again when the user returns, and retried by Save.
* Section save errors that were only logged (trainer graphics, overworld
  graphics, battle animations, ability effects) now reach the failure list
  Save All reports, instead of a "saved" message over a partial save.

Stand-ins carry the REAL MainWindow methods; nothing touches a project.
"""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtWidgets import QApplication
    _QT = True
except Exception:
    _QT = False
if _QT:
    _APP = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.skipif(not _QT, reason="PyQt6 not available")


class _Panel:
    def __init__(self):
        self.rows = []

    def entries(self):
        return [dict(e) for e in self.rows]

    def load(self, who, choices, opts, entries, methods, fields, notes):
        self.rows = [dict(e) for e in entries]


class _Source:
    def get_pokemon_data(self):
        return {"SPECIES_PIKACHU": {}, "SPECIES_EEVEE": {}}


def _stand(write_ok):
    import ui.mainwindow as mwmod
    MW = mwmod.MainWindow

    class Stand:
        _load_forms_tab = MW._load_forms_tab
        _flush_form_rules_for_save = MW._flush_form_rules_for_save
        _record_flush_errors = MW._record_flush_errors
        _form_change_fields = MW._form_change_fields
        _form_method_notes = staticmethod(MW._form_method_notes)

        def __init__(self):
            self.project_info = {}          # no folder: nothing is read
            self.source_data = _Source()
            self._form_changes_panel = _Panel()
            self.written = []

        def _form_change_param_options(self, proj):
            return {}

        def _form_change_methods(self, proj):
            return []

        def _save_form_changes(self, notify=True, species=None, entries=None):
            if species is None:
                species = self._forms_tab_species
                entries = self._form_changes_panel.entries()
            if not write_ok[0]:
                return False
            self.written.append((species, entries))
            self._pending_form_rules.pop(species, None)
            if species == self._forms_tab_species:
                self._form_rules_dirty = False
            return True

    s = Stand()
    s._pending_form_rules = {}
    return s


RULE = {"method": "FORM_CHANGE_ITEM_HOLD", "target": "SPECIES_PIKACHU",
        "param": "ITEM_LIGHT_BALL"}


def test_unwritable_rules_survive_leaving_the_species_and_save_retries_them():
    ok = [False]
    s = _stand(ok)
    s._load_forms_tab("SPECIES_PIKACHU")
    s._form_changes_panel.rows = [dict(RULE)]
    s._form_rules_dirty = True

    s._load_forms_tab("SPECIES_EEVEE")            # write refused
    assert s._pending_form_rules == {"SPECIES_PIKACHU": [RULE]}  # old: lost
    assert s._form_rules_dirty is False

    s._load_forms_tab("SPECIES_PIKACHU")          # coming back shows them
    assert s._form_changes_panel.rows == [RULE]
    assert s._form_rules_dirty is True            # ...still unsaved

    s._load_forms_tab("SPECIES_EEVEE")            # refused again: kept again
    ok[0] = True
    s._flush_form_rules_for_save()                # Save All writes them
    assert s.written == [("SPECIES_PIKACHU", [RULE])]
    assert s._pending_form_rules == {}


def test_save_all_writes_the_open_species_dirty_rules():
    s = _stand([True])
    s._load_forms_tab("SPECIES_PIKACHU")
    s._form_changes_panel.rows = [dict(RULE)]
    s._form_rules_dirty = True
    s._flush_form_rules_for_save()                # old: never called by Save
    assert s.written == [("SPECIES_PIKACHU", [RULE])]
    s.written.clear()
    s._flush_form_rules_for_save()                # clean: writes nothing
    assert s.written == []


def test_section_errors_reach_the_save_failure_list():
    s = _stand([True])
    s._write_failures = []
    s._record_flush_errors("Trainer graphics", [])
    s._record_flush_errors("Trainer graphics", None)
    assert s._write_failures == []
    s._record_flush_errors("Overworld graphics", ["hero.png: not indexed"])
    s._record_flush_errors("Ability effects", [OSError("battle_util.c locked")])
    assert s._write_failures == [
        "Overworld graphics: hero.png: not indexed",
        "Ability effects: battle_util.c locked"]


def test_kept_ability_refusals_are_listed_for_the_save_report(monkeypatch):
    """'Keep my change for later' used to be logged only; the tab now lists
    it so Save All can say it did not save."""
    import inspect
    import ui.abilities_tab_widget as atw
    import ui.mainwindow as mwmod
    src = inspect.getsource(atw.AbilitiesTabWidget.apply_effect_changes)
    assert "kept_effect_refusals" in src
    mod = inspect.getsource(mwmod)
    assert '_record_flush_errors("Ability effects"' in mod
    assert "_flush_form_rules_for_save()" in inspect.getsource(
        mwmod.MainWindow.update_save)
