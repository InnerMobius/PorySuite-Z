"""Renaming a trainer's constant updates the scripts that battle them, and the
Trainers tab says so (2026-12-23).

The rename is staged and written by File > Save. The tab used to look for the
old constant right after staging it, before Save had run, and announced every
script it found as "need manual updates" in red, although Save rewrites all
of them. Save, for its part, ignored a rename step that failed.

Everything runs on a private copy of the read-only vanilla reference.
"""
import json
import os
import re
import shutil
import stat
import sys
import types
from pathlib import Path

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

import _project_mirror as pm  # noqa: E402
from tests.test_rename_sets_the_name import (  # noqa: E402,F401
    quiet, _script_dialog, _select_trainer, _trainer_window,
)

OLD, NEW = "TRAINER_LASS_JANICE", "TRAINER_LASS_MARIGOLD"
OTHER = "TRAINER_BUG_CATCHER_JAMES"
WHOLE_OLD = re.compile(rf"\b{OLD}\b")
SCRIPTS = "data/scripts/trainers.inc"


@pytest.fixture
def game(vanilla_mirror, tmp_path):
    """Scripts and headers of the reference, its C sources, and the app's own
    trainer cache (which the reference does not ship)."""
    root = tmp_path / "game"
    shutil.copytree(vanilla_mirror, root)
    for name in ("vs_seeker.c", "battle_setup.c", "data/trainers.h",
                 "data/trainer_parties.h"):
        dst = root / "src" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(pm.VANILLA) / "src" / name, dst)
    (root / "src/data/trainers.json").write_text(json.dumps({
        c: {"trainerClass": "TRAINER_CLASS_LASS", "trainerName": '_("JANICE")',
            "trainerPic": "TRAINER_PIC_LASS", "items": "{}",
            "doubleBattle": "FALSE", "aiFlags": "AI_SCRIPT_CHECK_BAD_MOVE",
            "party": f"NO_ITEM_DEFAULT_MOVES({p})"}
        for c, p in ((OLD, "sParty_LassJanice"),
                     (OLD + "_2", "sParty_LassJanice2"),
                     (OTHER, "sParty_BugCatcherJames"))}, indent=2),
        encoding="utf-8")
    return root


def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def _stage(monkeypatch, game, tmp_path):
    trainers = json.loads((game / "src/data/trainers.json").read_text("utf-8"))
    main, win, tab, svc, _calls = _trainer_window(game, tmp_path, trainers)
    _select_trainer(tab, OLD)
    _script_dialog(monkeypatch, suffix=NEW[len("TRAINER_"):])
    main._on_trainer_rename_from_panel(win, OLD)
    assert svc.staged_rename("trainer", OLD) == NEW
    return main, win, tab, svc


def test_the_banner_says_save_updates_the_scripts(game, tmp_path, monkeypatch,
                                                  quiet):
    before = _snapshot(game)
    _main, _win, tab, _svc = _stage(monkeypatch, game, tmp_path)
    text = tab._warn_lbl.text()
    assert not tab._warn_lbl.isHidden()
    assert "manual" not in text and "yourself" not in text
    assert OLD in text and NEW in text and SCRIPTS in text
    assert _snapshot(game) == before, "staging a rename wrote to the project"


def test_the_banner_follows_its_trainer_and_goes_when_cancelled(
        game, tmp_path, monkeypatch, quiet):
    main, win, tab, _svc = _stage(monkeypatch, game, tmp_path)
    _select_trainer(tab, OTHER)
    assert tab._warn_lbl.isHidden()
    _select_trainer(tab, OLD)
    assert NEW in tab._warn_lbl.text() and not tab._warn_lbl.isHidden()
    main._cancel_staged_rename(win, "trainer", OLD, NEW)
    assert tab._warn_lbl.isHidden()


def test_save_renames_every_reference_and_nothing_else(game, tmp_path,
                                                       monkeypatch, quiet):
    # Trainer battles kept in places vanilla does not use.
    for rel in ("data/maps/Route3/scripts.inc", "src/battles.inc",
                "asm/macros/battles.inc"):
        path = game / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "ab") as fh:
            fh.write(f"\ttrainerbattle_single {OLD}, A, B\n"
                     f"\tcheck {OLD}_2\n".encode())
    before = _snapshot(game)
    _main, _win, _tab, svc = _stage(monkeypatch, game, tmp_path)
    assert [op["new"] for op in svc.apply_pending()] == [NEW]
    after = _snapshot(game)

    assert [n for n, b in after.items()
            if WHOLE_OLD.search(b.decode("utf-8", "replace"))] == []
    assert after.keys() == before.keys()
    changed = {n for n in before if before[n] != after[n]}
    assert {SCRIPTS, "include/constants/opponents.h", "src/vs_seeker.c",
            "src/data/trainers.h", "src/battles.inc",
            "asm/macros/battles.inc"} <= changed
    for name in changed - {"src/data/trainers.json"}:
        want = re.sub(rb"\b" + OLD.encode() + rb"\b", NEW.encode(), before[name])
        want = re.sub(rb"\bsParty_LassJanice\b", b"sParty_LassMarigold", want)
        assert after[name] == want, f"{name}: more than the names changed"
    cache = json.loads(after["src/data/trainers.json"])
    assert list(cache) == [NEW, OLD + "_2", OTHER]
    assert "sParty_LassMarigold)" in cache[NEW]["party"]


def test_files_the_rename_does_not_reach_are_named(game, tmp_path, monkeypatch,
                                                   quiet):
    (game / "mods").mkdir()
    (game / "mods/extra.c").write_text(f"int a = {OLD};\nint b = {OLD}_2;\n")
    _main, _win, tab, _svc = _stage(monkeypatch, game, tmp_path)
    missed = tab._warn_lbl.text().split("Edit them yourself")[1]
    assert "mods/extra.c, line 1" in missed and "line 1," not in missed
    assert SCRIPTS not in missed


def test_a_file_that_cannot_be_written_stops_the_whole_rename(
        game, tmp_path, monkeypatch, quiet):
    _main, _win, _tab, svc = _stage(monkeypatch, game, tmp_path)
    before = _snapshot(game)
    locked = game / SCRIPTS
    os.chmod(locked, stat.S_IREAD)
    try:
        assert svc.apply_pending() == []
    finally:
        os.chmod(locked, stat.S_IREAD | stat.S_IWRITE)
    assert _snapshot(game) == before
    assert SCRIPTS in svc.rename_problems[0]
    assert svc.staged_rename("trainer", OLD) == NEW, "the rename was forgotten"
    assert len(svc.apply_pending()) == 1 and svc.rename_problems == []


def test_an_error_part_way_puts_the_files_back(game, tmp_path, monkeypatch,
                                               quiet):
    _main, _win, _tab, svc = _stage(monkeypatch, game, tmp_path)
    before = _snapshot(game)

    def _boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(svc, "_rename_in_json", _boom)
    assert svc.apply_pending() == []
    assert _snapshot(game) == before
    assert "disk full" in svc.rename_problems[0]
    assert svc.staged_rename("trainer", OLD) == NEW


@pytest.mark.parametrize("crash", [False, True])
def test_save_reports_a_rename_it_could_not_write(game, tmp_path, monkeypatch,
                                                  quiet, crash):
    main, win, _tab, svc = _stage(monkeypatch, game, tmp_path)

    def _boom(*_a, **_k):
        raise OSError("disk full")
    monkeypatch.setattr(svc, "apply_pending" if crash else "_rename_in_json",
                        _boom)
    win._write_failures = []
    win.log = lambda *_a: None
    dlg = types.SimpleNamespace(log_line=lambda *_a: None)
    assert main._apply_staged_renames(win, dlg) == []
    assert len(win._write_failures) == 1
    assert "disk full" in win._write_failures[0]
