"""PorySuite-Z's Porymap patcher against an untouched copy of Porymap's source.

PorySuite-Z does not ship Porymap: the Tools-menu installer clones it, runs
porymap_patches/apply_patches.py on the clone and builds it. These tests run
the patcher on a fresh export of the installer's clone (porymap_src, HEAD) in
the test's temp folder, so the clone itself is never touched. Those are skipped
when no clone exists (Porymap was never installed on this machine); the
Tools-menu tests at the end need none.
"""

import io
import os
import subprocess
import sys
import tarfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLONE = os.path.join(ROOT, "porymap_src")
sys.path.insert(0, os.path.join(ROOT, "porymap_patches"))
import apply_patches as ap  # noqa: E402

needs_clone = pytest.mark.skipif(
    not os.path.isdir(os.path.join(CLONE, ".git")),
    reason="no Porymap clone (Tools -> install Porymap was never run here)")


@pytest.fixture
def stock(tmp_path):
    raw = subprocess.run(["git", "-C", CLONE, "archive", "HEAD"],
                         capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        tar.extractall(tmp_path, filter="data")
    return str(tmp_path)


def _snapshot(d):
    out = {}
    for parts in (("include", "mainwindow.h"), ("src", "mainwindow.cpp"),
                  ("src", "main.cpp")):
        with open(os.path.join(d, *parts), encoding="utf-8") as f:
            out[parts] = f.read()
    return out


@needs_clone
def test_patches_apply_to_stock_porymap_and_record_their_features(stock):
    assert ap.built_features(stock) == [], "stock Porymap has none of them"
    ap.apply_all(stock)
    assert ap.built_features(stock) == ["openMap", "selectEvent"]
    h = _snapshot(stock)[("include", "mainwindow.h")]
    assert "Q_INVOKABLE bool selectEvent(const QString &jsonKey, int index);\n" in h
    assert "Q_INVOKABLE bool openMap(const QString &mapName);" in h


@needs_clone
def test_patching_twice_changes_nothing(stock):
    ap.apply_all(stock)
    once = _snapshot(stock)
    ap.apply_all(stock)
    assert _snapshot(stock) == once


@needs_clone
def test_select_event_uses_porymaps_own_names_only(stock):
    ap.apply_all(stock)
    cpp = _snapshot(stock)[("src", "mainwindow.cpp")]
    body = cpp[cpp.index("bool MainWindow::selectEvent("):]
    body = body[:body.index("\n}\n")]
    # map.json list names come from Porymap itself, never a project
    assert "Event::groupToJsonKey(group)" in body
    assert "selectMapEvent(event)" in body
    # MapView hides QGraphicsView::centerOn(item); ensureVisible is not hidden
    assert "centerOn" not in body


# ── Tools menu: an installed build older than this patcher is flagged ────────
# These need no Porymap clone: the patcher's own FEATURES list is the reference.

def test_every_feature_has_a_menu_name():
    assert set(ap.FEATURE_NAMES) == set(ap.FEATURES)


@pytest.fixture
def launcher(monkeypatch):
    import porymap_bridge.porymap_launcher as pl
    monkeypatch.setattr(pl, "is_porymap_patched", lambda: True)
    return pl


def test_old_build_is_missing_event_selection(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "porymap_features", lambda: {"openMap"})
    assert launcher.porymap_missing_features() == ["event selection"]


def test_current_build_is_missing_nothing(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "porymap_features", lambda: set(ap.FEATURES))
    assert launcher.porymap_missing_features() == []


def test_unpatched_porymap_is_not_flagged(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "is_porymap_patched", lambda: False)
    assert launcher.porymap_missing_features() == []


def _info(**kw):
    info = {"installed": True, "patched": True, "patches_intact": True,
            "built": "2026-04-18 08:23", "commit": "26b919d"}
    info.update(kw)
    return info


def test_menu_label_names_what_an_old_build_lacks(monkeypatch):
    um = pytest.importorskip("ui.unified_mainwindow")
    monkeypatch.setattr(um, "porymap_missing_features",
                        lambda: ["event selection"])
    label, tip = um.UnifiedMainWindow._porymap_install_label(_info())
    assert label == "⚠ Update Porymap (adds event selection)..."
    assert "event selection" in tip and "2026-04-18" in tip


def test_menu_label_is_plain_when_up_to_date(monkeypatch):
    um = pytest.importorskip("ui.unified_mainwindow")
    monkeypatch.setattr(um, "porymap_missing_features", lambda: [])
    assert um.UnifiedMainWindow._porymap_install_label(_info())[0] == \
        "Update Porymap..."
    assert um.UnifiedMainWindow._porymap_install_label(
        _info(patches_intact=False))[0] == "⚠ Re-patch Porymap..."
    assert um.UnifiedMainWindow._porymap_install_label(
        _info(installed=False))[0] == "Install Porymap..."
