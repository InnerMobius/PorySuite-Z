"""Data preservation for the Pokemon Graphics tab's C-table writers.

Covers ``ui/graphics_data.py``: Player Y / Enemy Y (pic coordinates), Altitude
(enemy elevation) and the icon palette index. Runs on copies of the vanilla
reference, never on a real project.

Guards two bugs fixed 2026-12-05:
  * the writers read strict UTF-8 text and wrote ``newline="\\n"``, so one edit
    turned a CRLF file into LF throughout, and a file holding one non-UTF-8
    byte could not be edited at all;
  * ``save_all`` cleared every dirty set even for species whose write failed,
    so a failed edit was reported once and then forgotten.
"""

from __future__ import annotations

import os
import shutil
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import graphics_data as gd  # noqa: E402

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

TABLES = [gd.FRONT_COORDS_REL, gd.BACK_COORDS_REL, gd.ELEVATION_REL,
          gd.ICON_PAL_IDX_REL]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    for rel in TABLES:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    return str(root)


def _path(root, rel):
    return os.path.join(root, rel)


def _read(root, rel) -> bytes:
    with open(_path(root, rel), "rb") as f:
        return f.read()


def _write(root, rel, data: bytes) -> None:
    with open(_path(root, rel), "wb") as f:
        f.write(data)


def _to_crlf(root, rel) -> bytes:
    data = _read(root, rel).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    _write(root, rel, data)
    return data


def _cache(root) -> gd.GraphicsDataCache:
    c = gd.GraphicsDataCache(root)
    c.load()
    return c


def test_save_with_no_edits_changes_no_bytes(project):
    before = {rel: _read(project, rel) for rel in TABLES}
    c = _cache(project)
    assert c.front and c.elevation and c.icon_idx
    assert c.save_all()[1] == []
    assert {rel: _read(project, rel) for rel in TABLES} == before


def test_y_offset_edit_keeps_crlf(project):
    before = _to_crlf(project, gd.FRONT_COORDS_REL)
    c = _cache(project)
    assert c.get_front_y("SPECIES_BULBASAUR") == 16
    c.set_front_y("SPECIES_BULBASAUR", 17)
    ok, errs = c.save_all()
    assert errs == [] and ok == 1
    expect = before.replace(
        b"[SPECIES_BULBASAUR] =\r\n    {\r\n"
        b"        .size = MON_COORDS_SIZE(40, 40),\r\n        .y_offset = 16,",
        b"[SPECIES_BULBASAUR] =\r\n    {\r\n"
        b"        .size = MON_COORDS_SIZE(40, 40),\r\n        .y_offset = 17,", 1)
    assert expect != before
    assert _read(project, gd.FRONT_COORDS_REL) == expect


def test_elevation_edit_works_on_a_non_utf8_file(project):
    raw = _read(project, gd.ELEVATION_REL)
    assert "Pokémon".encode("utf-8") in raw
    # a Latin-1 é: not valid UTF-8, must survive untouched
    raw = raw.replace("Pokémon".encode("utf-8"), b"Pok\xe9mon", 1)
    _write(project, gd.ELEVATION_REL, raw)
    c = _cache(project)
    assert c.get_elevation("SPECIES_BEEDRILL") == 8     # still readable
    c.set_elevation("SPECIES_BEEDRILL", 9)
    assert c.save_all() == (1, [])
    assert _read(project, gd.ELEVATION_REL) == raw.replace(
        b"[SPECIES_BEEDRILL] = 8,", b"[SPECIES_BEEDRILL] = 9,", 1)


def test_elevation_add_and_remove_keep_crlf(project):
    before = _to_crlf(project, gd.ELEVATION_REL)
    c = _cache(project)
    assert c.get_elevation("SPECIES_BULBASAUR") == 0
    c.set_elevation("SPECIES_BULBASAUR", 4)           # new line
    c.set_elevation("SPECIES_BEEDRILL", 0)            # line removed
    assert c.save_all() == (2, [])
    after = _read(project, gd.ELEVATION_REL)
    assert b"[SPECIES_BEEDRILL]" not in after
    assert b"    [SPECIES_BULBASAUR] = 4,\r\n};" in after
    assert after.count(b"\n") == after.count(b"\r\n")   # no bare LF
    assert after.replace(b"    [SPECIES_BULBASAUR] = 4,\r\n", b"") == \
        before.replace(b"    [SPECIES_BEEDRILL] = 8,\r\n", b"")


def test_icon_palette_edit_keeps_crlf(project):
    before = _to_crlf(project, gd.ICON_PAL_IDX_REL)
    c = _cache(project)
    assert c.get_icon_idx("SPECIES_BULBASAUR") == 1
    c.set_icon_idx("SPECIES_BULBASAUR", 2)
    assert c.save_all() == (1, [])
    expect = before.replace(b"[SPECIES_BULBASAUR]   = 1,",
                            b"[SPECIES_BULBASAUR]   = 2,", 1)
    assert expect != before
    assert _read(project, gd.ICON_PAL_IDX_REL) == expect


def test_failed_write_stays_pending_and_retries(project, monkeypatch):
    c = _cache(project)
    c.set_front_y("SPECIES_BULBASAUR", 17)
    c.set_back_y("SPECIES_BULBASAUR", 5)
    c.set_elevation("SPECIES_BEEDRILL", 9)
    c.set_icon_idx("SPECIES_BULBASAUR", 2)
    real = gd._write_text
    monkeypatch.setattr(gd, "_write_text", lambda p, t: False)
    ok, errs = c.save_all()
    assert ok == 0 and len(errs) == 4
    assert c.has_pending_changes()                    # nothing forgotten
    monkeypatch.setattr(gd, "_write_text", real)
    ok, errs = c.save_all()
    assert errs == [] and ok == 4
    assert not c.has_pending_changes()
    fresh = _cache(project)
    assert fresh.get_front_y("SPECIES_BULBASAUR") == 17
    assert fresh.get_back_y("SPECIES_BULBASAUR") == 5
    assert fresh.get_elevation("SPECIES_BEEDRILL") == 9
    assert fresh.get_icon_idx("SPECIES_BULBASAUR") == 2


def test_failed_write_leaves_the_file_whole(project):
    before = _read(project, gd.ELEVATION_REL)
    c = _cache(project)
    c.set_elevation("SPECIES_BEEDRILL", 9)
    p = _path(project, gd.ELEVATION_REL)
    os.chmod(p, 0o444)                                # replace is refused
    try:
        ok, errs = c.save_all()
    finally:
        os.chmod(p, 0o666)
    # The refusal names the row AND says why (2026-12-24: it named only the
    # row, so a locked file looked like a bug in the edit).
    assert len(errs) == 1 and ok == 0
    assert errs[0].startswith("elev:SPECIES_BEEDRILL (") and errs[0].endswith(")")
    assert _read(project, gd.ELEVATION_REL) == before
    assert not os.path.exists(p + ".porysuite-tmp")
    assert c.has_pending_changes()
