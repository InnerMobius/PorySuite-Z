"""The Text editor's writers keep what they do not change, and report honestly.

Found by the 2026-12 destructive-save audit (core/text_index.py, the writers
TextIndex.save -> save_dirty_entries calls):

* An edited `.string` block was re-emitted without the `@ ...` comments its
  lines carried.
* A name label split over two `.string` lines had only its first line
  replaced, leaving the old tail after the new name.
* Location names were written to the region-map JSON but the writer never
  returned success, so every save reported them as failed and kept them dirty.
* TextIndex.save threw the list of failed labels away.
"""
from __future__ import annotations

import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import core.text_index as ti  # noqa: E402


def _entry(path, label, content, original, fmt):
    return ti.TextEntry(
        label=label, content=content, original=original, file_path=str(path),
        file_rel="x", line_number=1, category="c", subcategory="s",
        char_limit=36, max_lines=2, is_multiline=True, format=fmt,
        owning_tab="", display_label=label)


INC = (
    "gText_Other::\n"
    "    .string \"Keep me$\" @ untouched\n"
    "\n"
    "gText_Hello:: @ 0x81AD106\n"
    "    .string \"Hello\\n\" @ first line\n"
    "    .string \"there$\" @ second line\n"
    "\n"
    "gNameChoice_Custom::\n"
    "    .string \"AB\"\n"
    "    .string \"CD$\"\n"
)


def test_edited_block_keeps_its_comments_and_neighbours(tmp_path):
    path = tmp_path / "text.inc"
    path.write_text(INC, encoding="utf-8", newline="")
    e = _entry(path, "gText_Hello", "Howdy\\nthere", "Hello\\nthere", "asm_string")
    assert ti.save_dirty_entries([e]) == []
    out = path.read_text(encoding="utf-8")
    assert out == INC.replace("\"Hello\\n\" @ first line", "\"Howdy\\n\" @ first line")


def test_split_name_label_is_replaced_whole(tmp_path):
    path = tmp_path / "text.inc"
    path.write_text(INC, encoding="utf-8", newline="")
    e = _entry(path, "gNameChoice_Custom", "XYZ", "ABCD", "name_label")
    assert ti.save_dirty_entries([e]) == []
    out = path.read_text(encoding="utf-8")
    assert out == INC.replace("    .string \"AB\"\n    .string \"CD$\"\n",
                              "    .string \"XYZ$\"\n")


def test_region_map_names_report_success_and_unknown_ids_fail(tmp_path):
    path = tmp_path / "region_map_sections.json"
    data = {"map_sections": [{"id": "MAPSEC_ROUTE_1", "name": "ROUTE 1", "x": 1}]}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    ok = _entry(path, "MAPSEC_ROUTE_1", "ROAD ONE", "ROUTE 1", "json_region_map")
    gone = _entry(path, "MAPSEC_NOT_THERE", "X", "Y", "json_region_map")
    assert ti.save_dirty_entries([ok, gone]) == ["MAPSEC_NOT_THERE"]
    assert not ok.is_dirty and gone.is_dirty
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"map_sections": [{"id": "MAPSEC_ROUTE_1", "name": "ROAD ONE", "x": 1}]}


def test_textindex_save_returns_failures(tmp_path):
    idx = ti.TextIndex()
    idx.entries = [_entry(tmp_path / "missing.inc", "gText_X", "a", "b", "asm_string")]
    assert idx.save() == ["gText_X"]
