"""Round-2 recovery paths: protections that refuse must leave a way forward.

Round 1 made three engine writers refuse rather than destroy project code.
These tests prove each refusal now has a non-destructive way forward, and that
the recovery never deletes or rewrites anything it cannot prove is its own.

* Generated form files (src/form_species.c, src/form_change.c,
  src/in_battle_forms.c): a file an EARLIER PorySuite wrote (no fingerprint,
  older template, other weather.h / ability set) is recognised and upgraded; a
  genuinely customised file is either KEPT (left byte-identical while the rest
  of the form engine still saves) or BACKED UP (verified copy under a name the
  build ignores) and regenerated — only on the user's choice. A cancel reaches
  the save's failure list.
* Ability effects: code PorySuite wrote before the fences existed is recognised
  by its exact generated shape (current templates and every committed earlier
  one) and can be removed / replaced; shapes that also occur in stock
  pokefirered are never claimed (not even under a renamed constant); anything
  unproven is refused with every line listed, and the editor offers to leave
  the current effect.
* NPC-pause and footprint engine patchers keep non-UTF-8 bytes and CRLF.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _project_mirror as pm  # noqa: E402

needs_vanilla = pytest.mark.skipif(not pm.has_vanilla(),
                                   reason="needs the vanilla FireRed reference")


_APP = []


def _keep_app(QApplication):
    """Create the QApplication once and keep a reference (an unreferenced one
    is destroyed at once and the next widget crashes the process)."""
    if not _APP:
        _APP.append(QApplication.instance() or QApplication([]))


def _copy_ref(rel, root):
    src = Path(pm.VANILLA) / rel
    dst = Path(root) / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst


def _tree(root):
    return {p: p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}


def _form_project(tmp_path):
    root = tmp_path / "proj"
    for rel in ("include/pokemon.h", "include/constants/species.h"):
        _copy_ref(rel, root)
    return root


# ═══════════════════════════ G3-a  generated form files ═══════════════════

def _v028_in_battle_forms():
    """in_battle_forms.c exactly as PorySuite v0.1.28b wrote it (from git)."""
    try:
        src = subprocess.run(
            ["git", "-C", _ROOT, "show", "5842c5a:core/form_change_patch.py"],
            capture_output=True, check=True).stdout.decode("utf-8")
    except Exception:
        pytest.skip("git history of core/form_change_patch.py not available")
    import ast
    for node in ast.parse(src).body:
        if (isinstance(node, ast.Assign)
                and getattr(node.targets[0], "id", "") == "_IN_BATTLE_FORMS_C"):
            return ast.literal_eval(node.value)
    pytest.skip("v0.1.28b template not found")


@needs_vanilla
def test_earlier_release_in_battle_forms_is_upgraded_not_refused(tmp_path):
    from core.form_change_patch import apply_form_change_system
    root = _form_project(tmp_path)
    f = root / "src" / "in_battle_forms.c"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(_v028_in_battle_forms().encode("utf-8"))
    apply_form_change_system(str(root))          # old code: GeneratedFileEdited
    text = f.read_text(encoding="utf-8")
    assert text.startswith("// PorySuite-Z generated file (fingerprint ")
    assert "/*__" not in text


@needs_vanilla
def test_unstamped_files_from_other_weather_or_abilities_are_recognised(tmp_path):
    from core import form_change_patch as fcp
    root = _form_project(tmp_path)
    (root / "src").mkdir(parents=True, exist_ok=True)
    # Written by PorySuite when the project had a rain constant and two of
    # the form abilities; both have since been removed from the project.
    wh = root / "include" / "constants" / "weather.h"
    wh.write_text("#define WEATHER_RAIN 3\n#define WEATHER_DOWNPOUR 13\n", encoding="utf-8")
    (root / "src" / "form_change.c").write_bytes(
        fcp._form_change_c_text(str(root)).encode())
    (root / "src" / "in_battle_forms.c").write_bytes(
        fcp._in_battle_forms_c_for({"ABILITY_FORECAST", "ABILITY_GULP_MISSILE"}).encode())
    wh.unlink()
    fcp.apply_form_change_system(str(root))      # old code: GeneratedFileEdited
    for rel in ("src/form_change.c", "src/in_battle_forms.c"):
        assert (root / rel).read_text(encoding="utf-8").startswith(
            "// PorySuite-Z generated file (fingerprint ")


@needs_vanilla
@pytest.mark.parametrize("rel", ["src/form_change.c", "src/in_battle_forms.c",
                                 "src/form_species.c"])
def test_keep_my_file_leaves_it_and_saves_the_rest(tmp_path, rel):
    from core.form_change_patch import apply_form_change_system
    from core.form_system_patch import generated_file_decisions, KEEP_FILE
    root = _form_project(tmp_path)
    custom = root / rel
    custom.parent.mkdir(parents=True, exist_ok=True)
    mine = b"// my own version\r\nvoid CustomHook(void) { }\r\n\xe9\r\n"
    custom.write_bytes(mine)
    pokemon_h = (root / "include" / "pokemon.h").read_bytes()
    with generated_file_decisions({str(custom): KEEP_FILE}):
        apply_form_change_system(str(root))
    assert custom.read_bytes() == mine
    # Everything else of the form engine still went in.
    assert b"formChangeTable" in (root / "include" / "pokemon.h").read_bytes()
    assert (root / "include" / "pokemon.h").read_bytes() != pokemon_h
    assert (root / "include" / "constants" / "form_change_types.h").is_file()
    assert not [p for p in custom.parent.iterdir() if "custom-backup" in p.name]
    # Kept again on the next save, still untouched.
    with generated_file_decisions({str(custom): KEEP_FILE}):
        apply_form_change_system(str(root))
    assert custom.read_bytes() == mine


@needs_vanilla
def test_back_up_and_regenerate_keeps_a_verified_copy(tmp_path):
    from core import form_change_patch as fcp
    from core.form_system_patch import (generated_file_decisions,
                                        BACKUP_AND_REGENERATE)
    root = _form_project(tmp_path)
    fcp.apply_form_change_system(str(root))
    f = root / "src" / "form_change.c"
    mine = (f.read_text(encoding="utf-8") + "\n// my note\n").replace("\n", "\r\n").encode()
    f.write_bytes(mine)
    with generated_file_decisions({str(f): BACKUP_AND_REGENERATE}):
        fcp.apply_form_change_system(str(root))
    backups = [p for p in f.parent.iterdir() if ".custom-backup-" in p.name]
    assert len(backups) == 1
    assert backups[0].read_bytes() == mine
    assert not backups[0].name.endswith(".c")    # the Makefile compiles src/*.c
    regenerated = f.read_bytes()
    assert b"my note" not in regenerated
    assert regenerated.count(b"\r\n") == regenerated.count(b"\n")  # CRLF kept
    # Now PorySuite's own again: the next plain save needs no decision.
    fcp.apply_form_change_system(str(root))


@needs_vanilla
def test_form_save_cancel_reaches_failure_list_and_keep_is_remembered(tmp_path, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QMessageBox
    _keep_app(QApplication)
    import ui.mainwindow as mwmod
    from core.form_change_patch import apply_form_change_system
    from core.form_system_patch import KEEP_FILE

    root = _form_project(tmp_path)
    custom = root / "src" / "in_battle_forms.c"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_bytes(b"// project's own file\n")
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a))
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: warned.append(a))

    class Stand:
        _run_form_engine_patch = mwmod.MainWindow._run_form_engine_patch
        _record_form_failure = mwmod.MainWindow._record_form_failure

        def __init__(self, answer):
            self.answer, self.asked, self.logged = answer, 0, []
            self.logSignal = types.SimpleNamespace(emit=self.logged.append)

        def _ask_generated_form_files(self, title, paths):
            self.asked += 1
            return self.answer

    before = _tree(root)
    cancel = Stand(None)
    assert cancel._run_form_engine_patch(
        "Form Changes", lambda: apply_form_change_system(str(root))) is False
    assert _tree(root) == before
    assert cancel._write_failures and "in_battle_forms.c" in cancel._write_failures[0]
    assert warned

    keep = Stand(KEEP_FILE)
    assert keep._run_form_engine_patch(
        "Form Changes", lambda: apply_form_change_system(str(root))) is True
    assert custom.read_bytes() == b"// project's own file\n"
    assert keep.asked == 1
    assert keep._run_form_engine_patch(
        "Form Changes", lambda: apply_form_change_system(str(root))) is True
    assert keep.asked == 1                       # remembered for the session
    assert not getattr(keep, "_write_failures", [])


# ═══════════════════════════ G3-b  ability effect code ════════════════════

ABILITY_FILES = ["src/battle_util.c", "src/pokemon.c", "src/battle_script_commands.c",
                 "src/battle_main.c", "src/wild_encounter.c", "src/daycare.c"]


@pytest.fixture
def ability_project(tmp_path):
    if not pm.has_vanilla():
        pytest.skip("needs the vanilla FireRed reference")
    root = tmp_path / "proj"
    for rel in ABILITY_FILES:
        _copy_ref(rel, root)
    return root


def _insert_bare(root, rel, after_pattern, snippet):
    """Insert *snippet* unfenced after the first line matching the pattern —
    what PorySuite did before fences existed (lines joined with LF)."""
    path = root / rel
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    i = next(i for i, ln in enumerate(lines) if re.search(after_pattern, ln))
    lines[i + 1:i + 1] = [ln + "\n" for ln in snippet.split("\n")]
    path.write_bytes("".join(lines).encode("utf-8"))


def _vanilla(rel):
    return (Path(pm.VANILLA) / rel).read_bytes()


def _contact_params(chance_label):
    import core.ability_effect_templates as aet
    t = aet.BATTLE_TEMPLATE_MAP["contact_status"]
    pick = {"status": "Poison", "chance": chance_label}
    return {p.id: dict(p.choices)[pick[p.id]] for p in t.params}


def _write_bare_case(root, params):
    """Insert a contact_status case for ABILITY_CUSTOM_GUARD unfenced, after
    the Cute Charm case, exactly as the pre-fence writer did. (Its shape is
    not stock pokefirered code; every status_immunity shape is.)"""
    import core.ability_effect_templates as aet
    path = root / "src/battle_util.c"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    rng = aet._find_case_block_range(lines, "ABILITY_CUTE_CHARM")
    snippet = aet.generate_battle_code("contact_status", "ABILITY_CUSTOM_GUARD",
                                       params)[0][1]
    lines[rng[1] + 1:rng[1] + 1] = [ln + "\n" for ln in snippet.split("\n")]
    path.write_bytes("".join(lines).encode())


def test_pre_fence_block_is_removed_exactly_and_stock_shapes_never_claimed(ability_project):
    import core.ability_effect_templates as aet
    root = ability_project
    # A current-template block written bare (pre-fence) for a custom ability,
    # placed where the old writer put it.
    _write_bare_case(root, _contact_params("10%"))
    # A block from an EARLIER release's template (v0.1.x halving shape).
    _insert_bare(root, "src/pokemon.c", r"^\s*damage /= 2;\s*$",
                 "    // ABILITY_CUSTOM_GUARD: Halves damage from TYPE_FIRE\n"
                 "    if (defender->ability == ABILITY_CUSTOM_GUARD\n"
                 "     && (moveType == TYPE_FIRE))\n"
                 "        damage /= 2;")
    assert aet.remove_battle_effect(str(root), "ABILITY_CUSTOM_GUARD") == 2  # old: refused
    for rel in ABILITY_FILES:
        assert (root / rel).read_bytes() == _vanilla(rel), rel

    # Stock code is never claimed, even when a project renamed the constant
    # so the stock block reads exactly like a template's output.
    bu = root / "src/battle_util.c"
    bu.write_bytes(bu.read_bytes().replace(b"ABILITY_DRIZZLE", b"ABILITY_RAIN_CALL"))
    renamed = bu.read_bytes()
    with pytest.raises(aet.AbilityEffectRefused) as exc:
        aet.remove_battle_effect(str(root), "ABILITY_RAIN_CALL")
    assert bu.read_bytes() == renamed
    assert exc.value.locations and all(
        loc.startswith("src/battle_util.c:") for loc in exc.value.locations)


def test_pre_fence_block_is_replaced_and_refenced(ability_project):
    import core.ability_effect_templates as aet
    root = ability_project
    _write_bare_case(root, _contact_params("10%"))
    new = _contact_params("33%")
    # Old code: the precheck refused (an unfenced `case` of the same ability).
    aet.precheck_battle_effect(str(root), "contact_status", "ABILITY_CUSTOM_GUARD", new)
    aet.remove_battle_effect(str(root), "ABILITY_CUSTOM_GUARD")
    aet.apply_battle_effect(str(root), "contact_status", "ABILITY_CUSTOM_GUARD", new)
    text = (root / "src/battle_util.c").read_text(encoding="utf-8")
    assert text.count("case ABILITY_CUSTOM_GUARD:") == 1
    assert "// porysuite-ability-effect begin CUSTOM_GUARD" in text
    assert aet.remove_battle_effect(str(root), "ABILITY_CUSTOM_GUARD") == 1
    assert (root / "src/battle_util.c").read_bytes() == _vanilla("src/battle_util.c")


def test_refused_effect_change_can_be_left_as_it_is(ability_project, monkeypatch):
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    _keep_app(QApplication)
    import ui.abilities_tab_widget as atw
    root = str(ability_project)
    before = _tree(ability_project)
    tab = atw.AbilitiesTabWidget()
    tab.load_abilities({"ABILITY_LIMBER": {"id": 7, "name": "LIMBER",
                                           "display_name": "Limber",
                                           "description": "x"}}, {}, root)
    # The user cleared Limber's (stock) effect; the remover must refuse.
    tab._abilities_data["ABILITY_LIMBER"]["_battle_effect"] = ("", {})
    shown = []
    monkeypatch.setattr(atw.AbilitiesTabWidget, "_ask_leave_effect",
                        lambda self, exc: shown.append(exc) or True)
    msgs = tab.apply_effect_changes()
    assert _tree(ability_project) == before
    assert shown and shown[0].locations                     # every line listed
    assert "src/battle_util.c:" in str(shown[0])
    assert "_battle_effect" not in tab._abilities_data["ABILITY_LIMBER"]  # old: kept
    assert any("left as it is" in m for m in msgs)
    # Nothing pending any more: the next save asks nothing and writes nothing.
    shown.clear()
    tab.apply_effect_changes()
    assert not shown and _tree(ability_project) == before


# ═══════════════════════════ G3-c  engine patcher IO ══════════════════════

def _foreign_crlf_movement(tmp_path):
    root = tmp_path / "proj"
    dst = _copy_ref("src/event_object_movement.c", root)
    raw = dst.read_bytes().replace(b"\r\n", b"\n")
    raw = raw.replace(b"\n", b"\n// caf\xe9 (latin-1 byte)\n", 1).replace(b"\n", b"\r\n")
    dst.write_bytes(raw)
    return root, dst


@needs_vanilla
def test_footprint_patch_keeps_foreign_bytes_and_crlf(tmp_path):
    import core.footprint_engine_patch as fep
    root, dst = _foreign_crlf_movement(tmp_path)
    assert fep._patch_movement_c(str(root))
    out = dst.read_bytes()
    assert b"caf\xe9 (latin-1 byte)" in out                   # old: U+FFFD
    assert out.count(b"\r\n") == out.count(b"\n")            # old: LF
    assert b"ObjectEventFootprint" in out


@needs_vanilla
def test_npc_pause_patch_keeps_foreign_bytes_and_crlf(tmp_path):
    import core.npc_pause_engine_patch as npp
    root, dst = _foreign_crlf_movement(tmp_path)
    assert npp._patch_npctakestep(str(root))
    out = dst.read_bytes()
    assert b"caf\xe9 (latin-1 byte)" in out
    assert out.count(b"\r\n") == out.count(b"\n")
    assert b"PORYSUITE-NPCPAUSE pause-step" in out


def test_field_refusal_leaves_the_battle_side_untouched(ability_project):
    """Old code removed the battle effect, THEN found the field effect was
    stock code it must not delete, and stopped -- leaving a half-applied
    change on disk. Every check now runs before the first write."""
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication
    _keep_app(QApplication)
    import core.ability_effect_templates as aet
    import ui.abilities_tab_widget as atw
    root = str(ability_project)
    # Pickup: stock field code (removal refused) plus a battle effect
    # PorySuite wrote itself (removable on its own).
    aet.apply_battle_effect(root, "contact_status", "ABILITY_PICKUP",
                            _contact_params("10%"))
    before = _tree(ability_project)
    assert aet.remove_battle_effect(root, "ABILITY_PICKUP", dry_run=True) == 1
    assert _tree(ability_project) == before            # dry run writes nothing
    tab = atw.AbilitiesTabWidget()
    tab._project_root = root
    with pytest.raises(aet.AbilityEffectRefused):
        tab._apply_one_effect_change("ABILITY_PICKUP", ("", {}), ("", {}))
    assert _tree(ability_project) == before
    # Clearing only the battle side still works.
    tab._apply_one_effect_change("ABILITY_PICKUP", ("", {}), None)
    assert (ability_project / "src/battle_util.c").read_bytes() == \
        _vanilla("src/battle_util.c")
