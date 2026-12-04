"""Config-tab writers keep what they do not edit.

* ``set_pc_items`` rebuilt the whole gNewGamePCItems body: comments, ``#if``
  lines, rows with a macro quantity and rows after the ITEM_NONE terminator
  were lost on every PC-items change.
* ``set_run_indoors`` replaced the rest of the ``allowRunning`` line, so a
  trailing ``{`` or the project's own comment vanished.
"""
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
for _p in (ROOT_DIR, os.path.join(ROOT_DIR, "core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import core.new_game_config as ngc  # noqa: E402

PC = """static const struct ItemSlot gNewGamePCItems[] = {
    // CUSTOM comment
    { ITEM_POTION, 1 },
#if CUSTOM_FLAG
    { ITEM_ANTIDOTE, CUSTOM_QTY },
#endif
    { ITEM_REPEL, 2 },
    { ITEM_NONE,   0 },
    { ITEM_CUSTOM_AFTER, 9 }
};
"""


def _pc_project(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "player_pc.c").write_text("// head\n" + PC + "// tail\n", encoding="utf-8")
    return str(tmp_path), src / "player_pc.c"


def test_pc_items_edit_keeps_unmodelled_rows(tmp_path):
    root, path = _pc_project(tmp_path)
    assert ngc.get_pc_items(root) == [("ITEM_POTION", 1), ("ITEM_REPEL", 2)]
    ngc.set_pc_items(root, [("ITEM_POTION", 1), ("ITEM_REPEL", 5),
                            ("ITEM_ESCAPE_ROPE", 3)])
    out = path.read_text(encoding="utf-8")
    for marker in ("// CUSTOM comment", "#if CUSTOM_FLAG",
                   "{ ITEM_ANTIDOTE, CUSTOM_QTY },", "#endif",
                   "{ ITEM_CUSTOM_AFTER, 9 }", "// head", "// tail"):
        assert marker in out, marker
    assert "{ ITEM_REPEL, 5 }," in out
    assert out.index("ITEM_ESCAPE_ROPE") < out.index("ITEM_NONE")
    assert ngc.get_pc_items(root) == [("ITEM_POTION", 1), ("ITEM_REPEL", 5),
                                      ("ITEM_ESCAPE_ROPE", 3)]


def test_pc_items_same_list_changes_nothing(tmp_path):
    root, path = _pc_project(tmp_path)
    before = path.read_bytes()
    ngc.set_pc_items(root, ngc.get_pc_items(root))
    assert path.read_bytes() == before


def test_pc_items_shorter_list(tmp_path):
    root, path = _pc_project(tmp_path)
    ngc.set_pc_items(root, [("ITEM_REPEL", 2)])
    out = path.read_text(encoding="utf-8")
    assert "ITEM_POTION" not in out
    assert "{ ITEM_ANTIDOTE, CUSTOM_QTY }," in out
    assert ngc.get_pc_items(root) == [("ITEM_REPEL", 2)]


def test_run_indoors_keeps_rest_of_line(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    bike = src / "bike.c"
    original = "    if (!gMapHeader.allowRunning) { // CUSTOM note\n        return TRUE;\n    }\n"
    bike.write_text(original, encoding="utf-8")
    ngc.set_run_indoors(str(tmp_path), True)
    on = bike.read_text(encoding="utf-8")
    assert "allowRunning && 0) { // CUSTOM note" in on
    assert ngc.get_run_indoors(str(tmp_path)) is True
    ngc.set_run_indoors(str(tmp_path), False)
    assert bike.read_text(encoding="utf-8") == original
