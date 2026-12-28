"""A graphics-table save rides out a brief Windows file lock, and says why
when it cannot.

THE BUG (2026-12-24). Changing a species' menu-icon palette and saving
reported "Graphics: icon:SPECIES_..." as not written, with no reason. The
table edit itself was correct (the same update applied to a copy of the
file succeeds); the write to disk was refused, the way map.json saves were
refused while another program held the file open for a moment ("Access is
denied"). The writer swallowed the error and did not retry.

Everything here runs on files in a temp folder.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import ui.graphics_data as gd  # noqa: E402

TABLE = ("const u8 gMonIconPaletteIndices[] = {\n"
         "    [SPECIES_BULBASAUR] = 4,\n"
         "    [SPECIES_IVYSAUR]   = 2,\n"
         "};\n")


def _table(tmp_path):
    p = tmp_path / "pokemon_icon.c"
    p.write_bytes(TABLE.encode())
    return str(p)


def test_a_brief_lock_is_waited_out(tmp_path, monkeypatch):
    path = _table(tmp_path)
    real = os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)

    monkeypatch.setattr(gd.os, "replace", flaky)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert gd.update_icon_palette_index(path, "SPECIES_IVYSAUR", 0)
    text = open(path, encoding="utf-8").read()
    assert "[SPECIES_IVYSAUR]   = 0," in text
    assert "[SPECIES_BULBASAUR] = 4," in text
    assert not os.path.exists(path + ".porysuite-tmp")


def test_a_lasting_lock_is_reported_with_its_reason(tmp_path, monkeypatch):
    path = _table(tmp_path)

    def locked(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(gd.os, "replace", locked)
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert not gd.update_icon_palette_index(path, "SPECIES_IVYSAUR", 0)
    assert "Access is denied" in gd._failure("icon:SPECIES_IVYSAUR")
    # The original file is untouched and no temp file is left behind.
    assert open(path, "rb").read() == TABLE.encode()
    assert not os.path.exists(path + ".porysuite-tmp")


def test_a_missing_entry_is_not_given_a_stale_reason(tmp_path, monkeypatch):
    path = _table(tmp_path)
    monkeypatch.setattr(gd.os, "replace",
                        lambda s, d: (_ for _ in ()).throw(
                            PermissionError(5, "Access is denied")))
    monkeypatch.setattr("time.sleep", lambda s: None)
    gd.update_icon_palette_index(path, "SPECIES_IVYSAUR", 0)
    assert not gd.update_icon_palette_index(path, "SPECIES_MEW", 1)
    assert gd._failure("icon:SPECIES_MEW") == "icon:SPECIES_MEW"
