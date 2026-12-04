"""The repo-wide rename helper changes only the names it was asked to change
(preserve-unknown-data audit, 2026-12-04).

`replace_in_file` backs every map, layout, tileset and section rename. It read
files with `errors='ignore'` and wrote them with LF, so renaming one name
silently dropped every non-UTF-8 byte and turned every Windows-line-ending
file it touched into Unix line endings.
"""
from __future__ import annotations

from eventide.backend.file_utils import replace_in_file


def test_rename_keeps_line_endings_and_foreign_bytes(tmp_path):
    p = tmp_path / "scripts.inc"
    before = (b"Route1_EventScript_Sign::\r\n"
              b"\tmsgbox Route1_Text_Sign, MSGBOX_SIGN\r\n"
              b"\t@ caf\xe9 note in another encoding\r\n"
              b"\tend\r\n")
    p.write_bytes(before)
    replace_in_file(str(p), [("Route1", "RouteOne")], whole_word=False)
    assert p.read_bytes() == before.replace(b"Route1", b"RouteOne")


def test_whole_word_rename_keeps_line_endings(tmp_path):
    p = tmp_path / "map.json"
    before = b'{\r\n  "id": "MAP_ROUTE1",\r\n  "x": "MAP_ROUTE10"\r\n}\r\n'
    p.write_bytes(before)
    replace_in_file(str(p), [("MAP_ROUTE1", "MAP_ROUTE_ONE")], whole_word=True)
    assert p.read_bytes() == (b'{\r\n  "id": "MAP_ROUTE_ONE",\r\n'
                              b'  "x": "MAP_ROUTE10"\r\n}\r\n')


def test_nothing_to_rename_writes_nothing(tmp_path):
    p = tmp_path / "text.inc"
    p.write_bytes(b"Other_Text::\r\n\t.string \"Hi$\"\r\n")
    mtime = p.stat().st_mtime_ns
    replace_in_file(str(p), [("Route1", "RouteOne")])
    assert p.stat().st_mtime_ns == mtime
