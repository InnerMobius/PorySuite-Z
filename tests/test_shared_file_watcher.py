"""The watcher that notices other programs (Porymap, a text editor) changing a
project's shared files must never block PorySuite's own saves.

It used to watch every map's map.json and scripts.inc file by file. On Windows
a Qt watch on a file makes replacing that file fail with "Access is denied" now
and then, and every EVENTide save replaces scripts.inc and map.json (write a
.tmp, swap it in). A user's save of a map's scripts failed that way. It now
watches folders only and compares file times when a folder changes.

Everything runs on a project invented in the test's temp folder.
"""
from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PyQt6.QtCore")

from PyQt6.QtCore import QCoreApplication  # noqa: E402

from core import own_writes  # noqa: E402
from porymap_bridge.shared_file_watcher import SharedFileWatcher  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


def _spin(app, ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


@pytest.fixture
def project(tmp_path):
    town = tmp_path / "data" / "maps" / "Town"
    town.mkdir(parents=True)
    (town / "map.json").write_text('{"name": "Town"}', encoding="utf-8")
    (town / "scripts.inc").write_text("Town_MapScripts::\n\t.byte 0\n",
                                      encoding="utf-8")
    (tmp_path / "data" / "maps" / "map_groups.json").write_text(
        "{}", encoding="utf-8")
    (tmp_path / "data" / "layouts").mkdir(parents=True)
    (tmp_path / "data" / "layouts" / "layouts.json").write_text(
        "{}", encoding="utf-8")
    return tmp_path


@pytest.fixture
def watcher(app, project):
    w = SharedFileWatcher(str(project))
    got = []
    w.scripts_changed.connect(lambda m: got.append(("scripts", m)))
    w.map_json_changed.connect(lambda m: got.append(("map", m)))
    w.map_groups_changed.connect(lambda: got.append(("groups", None)))
    w.layouts_changed.connect(lambda: got.append(("layouts", None)))
    w.start()
    w.got = got
    yield w
    w.stop()


def _external_save(path, text):
    """What another program's save does: rewrite the file in place."""
    time.sleep(0.02)  # a new modification time
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def test_no_shared_file_is_watched_directly(watcher):
    assert watcher._watcher.files() == []
    assert watcher._watcher.directories()


def test_replacing_a_watched_maps_scripts_never_fails(app, project, watcher):
    target = project / "data" / "maps" / "Town" / "scripts.inc"
    failures = 0
    for i in range(150):
        tmp = target.with_name("scripts.inc.tmp")
        tmp.write_text(f"Town_MapScripts::\n\t.byte {i}\n", encoding="utf-8")
        try:
            os.replace(tmp, target)
        except PermissionError:
            failures += 1
            tmp.unlink()
        app.processEvents()
    assert failures == 0


def test_another_programs_script_save_is_noticed(app, project, watcher):
    _external_save(project / "data" / "maps" / "Town" / "scripts.inc",
                   "Town_MapScripts::\n\t.byte 0\n\t.byte 0\n")
    _spin(app, 1500)
    assert ("scripts", "Town") in watcher.got


def test_another_programs_map_save_is_noticed(app, project, watcher):
    _external_save(project / "data" / "maps" / "Town" / "map.json",
                   '{"name": "Town", "object_events": []}')
    _spin(app, 1500)
    assert ("map", "Town") in watcher.got


def _our_save(path, text):
    """What an editor's save does: write, then record what it wrote."""
    _external_save(path, text)
    own_writes.note_written(path)


def test_our_own_save_is_not_reported(app, project, watcher):
    _our_save(project / "data" / "maps" / "Town" / "scripts.inc",
              "Town_MapScripts::\n\t.byte 1\n\t.byte 1\n")
    _our_save(project / "data" / "maps" / "Town" / "map.json",
              '{"name": "Town", "weather": "WEATHER_RAIN"}')
    _spin(app, 1500)
    assert watcher.got == []


def test_our_save_writing_a_file_twice_is_not_reported(app, project, watcher):
    s = project / "data" / "maps" / "Town" / "scripts.inc"
    _our_save(s, "Town_MapScripts::\n\t.byte 1\n")
    app.processEvents()
    _our_save(s, "Town_MapScripts::\n\t.byte 2\n")
    _spin(app, 1500)
    assert watcher.got == []


def test_a_change_right_after_our_save_is_still_reported(app, project,
                                                          watcher):
    s = project / "data" / "maps" / "Town" / "scripts.inc"
    _our_save(s, "Town_MapScripts::\n\t.byte 1\n")
    _external_save(s, "Town_MapScripts::\n\t.byte 9\n")   # inside 500 ms
    _spin(app, 1500)
    assert ("scripts", "Town") in watcher.got


def test_a_change_back_to_our_bytes_is_reported(app, project, watcher):
    """Once something else changed the file, the record is spent: a git
    checkout restoring what we wrote is a change the editor has not seen."""
    s = project / "data" / "maps" / "Town" / "scripts.inc"
    ours = "Town_MapScripts::\n\t.byte 1\n"
    _our_save(s, ours)
    _spin(app, 1500)
    _external_save(s, "Town_MapScripts::\n\t.byte 9\n")
    _spin(app, 1500)
    watcher.got.clear()
    _external_save(s, ours)
    _spin(app, 1500)
    assert ("scripts", "Town") in watcher.got


def test_the_watcher_has_no_name_based_suppression(watcher):
    """A name set or a time window would swallow an outside change landing
    just after our save; the content record does not."""
    assert not hasattr(watcher, "mark_our_save")
    assert not hasattr(watcher, "_our_saves")


def test_group_and_layout_files_are_noticed(app, project, watcher):
    _external_save(project / "data" / "maps" / "map_groups.json",
                   '{"group_order": []}')
    _external_save(project / "data" / "layouts" / "layouts.json",
                   '{"layouts": []}')
    _spin(app, 1500)
    assert ("groups", None) in watcher.got
    assert ("layouts", None) in watcher.got


def test_a_new_maps_scripts_are_noticed(app, project, watcher):
    new = project / "data" / "maps" / "Lake"
    new.mkdir()
    (new / "scripts.inc").write_text("Lake_MapScripts::\n", encoding="utf-8")
    _spin(app, 800)
    _external_save(new / "scripts.inc", "Lake_MapScripts::\n\t.byte 0\n")
    _spin(app, 1500)
    assert ("scripts", "Lake") in watcher.got
