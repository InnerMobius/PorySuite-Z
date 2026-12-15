"""Item Animation Positions never rewrites what it was not asked to change.

The editor (Pokemon > Graphics > "Item Animation Positions...") edits the
per-species positions of the special item-use scene - stock FireRed's
``sMonPosAttributes`` in ``src/menu2.c``. These tests run the real parser,
staging cache, editor window and Graphics-tab save path on COPIES of the
vanilla reference and check that:

* opening the window, browsing species, switching modes and zoom levels and
  closing it stages nothing and writes nothing;
* Save with nothing staged (or with edits put back) changes no bytes;
* one edited value changes exactly that number token - comments, alignment,
  other rows, CRLF line endings and non-UTF-8 bytes keep their bytes;
* a value written as an expression, a row duplicated across #if branches and
  extra unknown columns are kept, refused edits stay pending and are reported;
* a species without a row gets one new row in the right place;
* the scene maths reproduces the engine's integer results.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, "core"), os.path.join(_ROOT, "ui")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from core.special_anim_positions import (  # noqa: E402
    SpecialAnimPositions, SceneGeometry,
    ROLE_ITEM_X, ROLE_ITEM_Y, ROLE_TMHM_X, ROLE_TMHM_Y, ROLE_Y_OFFSET,
)

REF = r"C:\GBA\READONLYREFERENCE\pokefirered"
if not os.path.isdir(REF):
    pytestmark = pytest.mark.skip(reason="vanilla reference not present")

FILES = [
    "config.mk",
    "src/menu2.c",
    "src/pokemon_special_anim_scene.c",
    "src/data/item_icon_table.h",
    "src/data/graphics/items.h",
    "include/constants/menu.h",
    "include/constants/species.h",
    "include/constants/items.h",
]
DIRS = [
    "graphics/pokemon_special_anim",
    "graphics/items/icons",
    "graphics/items/icon_palettes",
    "graphics/pokemon/bulbasaur",
    "graphics/pokemon/charizard",
    "graphics/pokemon/butterfree",
]
MENU2 = "src/menu2.c"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    for rel in FILES:
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(os.path.join(REF, rel), dst)
    for rel in DIRS:
        shutil.copytree(os.path.join(REF, rel), root / rel)
    return str(root)


def _read(root, rel=MENU2) -> bytes:
    with open(os.path.join(root, rel), "rb") as f:
        return f.read()


def _write(root, data: bytes, rel=MENU2) -> None:
    with open(os.path.join(root, rel), "wb") as f:
        f.write(data)


def _store(root) -> SpecialAnimPositions:
    st = SpecialAnimPositions(root)
    st.load()
    assert st.available, st.table.error
    return st


def _changed_lines(before: bytes, after: bytes):
    b, a = before.split(b"\n"), after.split(b"\n")
    return [(x, y) for x, y in zip(b, a) if x != y], len(a) - len(b)


# ── reading ─────────────────────────────────────────────────────────────────

def test_table_is_read_from_the_project(project):
    st = _store(project)
    lay = st.table.layout
    assert lay.table_name == "sMonPosAttributes"
    assert lay.accessor_found and lay.index_minus == 1
    assert lay.default_value == 32
    assert st.table.columns == ["TMHM_X_POS", "TMHM_Y_POS", "Y_OFFSET",
                                "ITEM_X_POS", "ITEM_Y_POS"]
    # [SPECIES_BULBASAUR - 1] = {22, 27, 48, 22, 41}
    vals = [st.value("SPECIES_BULBASAUR", r) for r in
            (ROLE_TMHM_X, ROLE_TMHM_Y, ROLE_Y_OFFSET, ROLE_ITEM_X,
             ROLE_ITEM_Y)]
    assert vals == [22, 27, 48, 22, 41]


def test_column_order_follows_the_enum(project):
    """A project that reorders PSA_MON_ATTR_* is read in its own order."""
    p = os.path.join(project, "include/constants/menu.h")
    text = open(p, encoding="utf-8").read()
    text = text.replace("    PSA_MON_ATTR_TMHM_X_POS,\n    PSA_MON_ATTR_TMHM_Y_POS,",
                        "    PSA_MON_ATTR_TMHM_Y_POS,\n    PSA_MON_ATTR_TMHM_X_POS,")
    open(p, "w", encoding="utf-8", newline="\n").write(text)
    st = _store(project)
    assert st.value("SPECIES_BULBASAUR", ROLE_TMHM_Y) == 22
    assert st.value("SPECIES_BULBASAUR", ROLE_TMHM_X) == 27


# ── untouched saves ─────────────────────────────────────────────────────────

def test_save_with_no_edits_changes_no_bytes(project):
    before = _read(project)
    st = _store(project)
    assert st.save() == (0, [])
    st.set("SPECIES_IVYSAUR", ROLE_ITEM_X, 99)
    st.set("SPECIES_IVYSAUR", ROLE_ITEM_X, 21)     # put back
    assert not st.has_pending_changes()
    assert st.save() == (0, [])
    assert _read(project) == before


def test_opening_and_browsing_the_window_changes_nothing(project):
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    before = _read(project)
    st = _store(project)
    species = [("SPECIES_BULBASAUR", "Bulbasaur"),
               ("SPECIES_CHARIZARD", "Charizard"),
               ("SPECIES_BUTTERFREE", "Butterfree"),
               ("SPECIES_DEOXYS", "Deoxys"),          # read-only (#if rows)
               ("SPECIES_CASTFORM", "Castform")]      # no graphics in copy
    front = lambda s: os.path.join(project, "graphics", "pokemon",
                                   s[len("SPECIES_"):].lower(), "front.png")
    dlg = ItemAnimPositionsDialog(project, st, species, "SPECIES_BULBASAUR",
                                  front)
    dlg.show()
    for _ in range(len(species) + 1):
        for mode in (dlg._mode_item, dlg._mode_tm):
            mode.setChecked(True)
            for z in range(dlg._zoom_combo.count()):
                dlg._zoom_combo.setCurrentIndex(z)
        dlg._shiny_cb.toggle()
        dlg._bounds_cb.toggle()
        dlg._step_species(1)
    assert dlg.unapplied_count() == 0
    dlg.reject()
    assert not st.has_pending_changes()
    assert st.save() == (0, [])
    assert _read(project) == before


# ── edits change only what was edited ──────────────────────────────────────

def test_one_edit_changes_only_that_token(project):
    before = _read(project)
    st = _store(project)
    assert st.set("SPECIES_CHARIZARD", ROLE_TMHM_Y, 9)
    ok, errs = st.save()
    assert (ok, errs) == (1, [])
    after = _read(project)
    lines, grew = _changed_lines(before, after)
    assert grew == 0
    assert lines == [(b"    [SPECIES_CHARIZARD       - 1] = {27,  7, 40, 26, 25},",
                      b"    [SPECIES_CHARIZARD       - 1] = {27,  9, 40, 26, 25},")]
    assert len(after) == len(before)


def test_crlf_and_non_utf8_bytes_survive_an_edit(project):
    raw = _read(project).replace(b"\n", b"\r\n")
    raw = raw.replace(b"// TMHM_X, TMHM_Y", b"// \xe9\xff TMHM_X, TMHM_Y", 1)
    _write(project, raw)
    st = _store(project)
    st.set("SPECIES_BULBASAUR", ROLE_ITEM_Y, 40)
    assert st.save() == (1, [])
    after = _read(project)
    assert after.count(b"\r\n") == raw.count(b"\r\n")
    assert after.count(b"\n") == raw.count(b"\n")          # no bare LF added
    assert b"\xe9\xff TMHM_X" in after
    assert after == raw.replace(b"{22, 27, 48, 22, 41}",
                                b"{22, 27, 48, 22, 40}", 1)


def test_expression_field_is_kept_and_refused(project):
    raw = _read(project).replace(b"{20, 27, 48, 21, 42}",
                                 b"{20, 27, MY_OFFSET, 21, 42}", 1)
    _write(project, raw)
    st = _store(project)
    assert st.value("SPECIES_IVYSAUR", ROLE_Y_OFFSET) is None
    assert st.written_as("SPECIES_IVYSAUR", ROLE_Y_OFFSET) == "MY_OFFSET"
    assert st.check_edit("SPECIES_IVYSAUR", ROLE_Y_OFFSET)
    assert not st.set("SPECIES_IVYSAUR", ROLE_Y_OFFSET, 40)
    # the plain numbers in the same row are still editable
    assert st.set("SPECIES_IVYSAUR", ROLE_ITEM_X, 25)
    assert st.save() == (1, [])
    assert _read(project) == raw.replace(b"{20, 27, MY_OFFSET, 21, 42}",
                                         b"{20, 27, MY_OFFSET, 25, 42}", 1)


def test_refused_species_stays_pending_and_is_reported(project):
    """The file changes under the editor (someone else turned a value into a
    macro): that species is refused and kept pending, the rest saves."""
    st = _store(project)
    st.set("SPECIES_IVYSAUR", ROLE_ITEM_X, 25)
    st.set("SPECIES_BULBASAUR", ROLE_ITEM_X, 23)
    raw = _read(project).replace(b"{20, 27, 48, 21, 42}",
                                 b"{20, 27, 48, IVY_X, 42}", 1)
    _write(project, raw)
    ok, errs = st.save()
    assert ok == 1 and len(errs) == 1 and "SPECIES_IVYSAUR" in errs[0]
    assert st.pending() == {"SPECIES_IVYSAUR": {ROLE_ITEM_X: 25}}
    assert _read(project) == raw.replace(b"{22, 27, 48, 22, 41}",
                                         b"{22, 27, 48, 23, 41}", 1)


FR_ROW = b"[SPECIES_DEOXYS          - 1] = {27,  8, 40, 28, 22},"
LG_ROW = b"[SPECIES_DEOXYS          - 1] = {26,  9, 40, 26, 23},"


def _set_config(root, text: bytes) -> None:
    _write(root, text, rel="config.mk")


def test_version_block_edits_the_row_this_build_uses(project):
    """Vanilla Deoxys has a FIRERED row and a LEAFGREEN row; the FireRed
    build (config.mk) edits only the FIRERED row."""
    before = _read(project)
    st = _store(project)
    assert st.table.layout.game_version == "FIRERED"
    assert st.check_edit("SPECIES_DEOXYS", ROLE_ITEM_X) == ""
    assert "FIRERED" in st.row_note("SPECIES_DEOXYS")
    assert st.saved_value("SPECIES_DEOXYS", ROLE_ITEM_X) == 28
    assert st.set("SPECIES_DEOXYS", ROLE_ITEM_X, 30)
    assert st.save() == (1, [])
    assert _read(project) == before.replace(
        FR_ROW, b"[SPECIES_DEOXYS          - 1] = {27,  8, 40, 30, 22},", 1)
    assert LG_ROW in _read(project)


def test_leafgreen_build_edits_the_leafgreen_row(project):
    cfg = _read(project, "config.mk").replace(
        b"GAME_VERSION  ?= FIRERED", b"GAME_VERSION  ?= LEAFGREEN", 1)
    _set_config(project, cfg)
    before = _read(project)
    st = _store(project)
    assert st.saved_value("SPECIES_DEOXYS", ROLE_ITEM_X) == 26
    assert st.set("SPECIES_DEOXYS", ROLE_TMHM_Y, 10)
    assert st.save() == (1, [])
    assert _read(project) == before.replace(
        LG_ROW, b"[SPECIES_DEOXYS          - 1] = {26,  10, 40, 26, 23},", 1)


def test_game_version_is_read_the_way_make_reads_it(project):
    from core.special_anim_positions import read_game_version
    cfg = _read(project, "config.mk")
    assert read_game_version(project) == "FIRERED"
    # a later top-level := wins over the ?= default
    _set_config(project, cfg + b"\nGAME_VERSION := LEAFGREEN\n")
    assert read_game_version(project) == "LEAFGREEN"
    # an assignment inside an ifeq block is not the default build's
    _set_config(project, cfg + b"\nifeq ($(X),1)\nGAME_VERSION := LEAFGREEN"
                b"\nendif\n")
    assert read_game_version(project) == "FIRERED"
    # a second ?= does not override the first
    _set_config(project, cfg + b"\nGAME_VERSION ?= LEAFGREEN\n")
    assert read_game_version(project) == "FIRERED"
    _set_config(project, b"GAME_VERSION ?= EMERALD\n")
    assert read_game_version(project) is None


def test_version_block_is_refused_without_config(project):
    os.remove(os.path.join(project, "config.mk"))
    before = _read(project)
    st = _store(project)
    assert "config.mk" in st.check_edit("SPECIES_DEOXYS", ROLE_ITEM_X)
    assert not st.set("SPECIES_DEOXYS", ROLE_ITEM_X, 1)
    assert st.save() == (0, [])
    assert _read(project) == before


BLOCK = (b"#if defined(FIRERED)\n" + b"    " + FR_ROW + b"\n"
         b"#elif defined(LEAFGREEN)\n" + b"    " + LG_ROW + b"\n#endif\n")


def test_merge_keeps_only_the_built_row(project):
    before = _read(project)
    assert before.count(BLOCK) == 1
    st = _store(project)
    assert st.can_merge("SPECIES_DEOXYS") == ""
    assert st.can_merge("SPECIES_BULBASAUR")          # nothing to merge
    assert st.stage_merge("SPECIES_DEOXYS")
    assert st.has_pending_changes()
    assert st.save() == (1, [])
    assert _read(project) == before.replace(BLOCK, b"    " + FR_ROW + b"\n")
    assert not st.has_pending_changes()
    assert st.check_edit("SPECIES_DEOXYS", ROLE_ITEM_X) == ""
    assert st.row_note("SPECIES_DEOXYS") == ""        # one plain row now


def test_merge_and_edit_in_one_save_keep_crlf(project):
    raw = _read(project).replace(b"\n", b"\r\n")
    _write(project, raw)
    st = _store(project)
    assert st.stage_merge("SPECIES_DEOXYS")
    assert st.set("SPECIES_DEOXYS", ROLE_ITEM_X, 30)
    assert st.save() == (1, [])
    crlf_block = BLOCK.replace(b"\n", b"\r\n")
    assert _read(project) == raw.replace(
        crlf_block,
        b"    [SPECIES_DEOXYS          - 1] = {27,  8, 40, 30, 22},\r\n")


def test_merge_is_refused_when_the_block_holds_more(project):
    raw = _read(project).replace(
        b"#elif defined(LEAFGREEN)\n",
        b"    [SPECIES_JIRACHI         - 1] = {28, 21,  8, 30, 34},\n"
        b"#elif defined(LEAFGREEN)\n", 1)
    _write(project, raw)
    st = _store(project)
    assert "other lines" in st.can_merge("SPECIES_DEOXYS")
    assert not st.stage_merge("SPECIES_DEOXYS")
    assert st.save() == (0, [])
    assert _read(project) == raw


def test_merge_is_refused_without_a_known_game_version(project):
    os.remove(os.path.join(project, "config.mk"))
    st = _store(project)
    assert st.can_merge("SPECIES_DEOXYS")
    assert not st.stage_merge("SPECIES_DEOXYS")


def test_merge_button_stages_on_apply_and_cancel_discards(project,
                                                          monkeypatch):
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    before = _read(project)
    st = _store(project)
    species = [("SPECIES_BULBASAUR", "Bulbasaur"), ("SPECIES_DEOXYS", "Deoxys")]
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    # merge chosen, then the window is cancelled: nothing staged
    dlg = ItemAnimPositionsDialog(project, st, species, "SPECIES_DEOXYS",
                                  lambda s: "")
    assert not dlg._merge_btn.isHidden()
    dlg._merge_btn.click()
    assert dlg.unapplied_count() == 1 and not st.has_pending_changes()
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Discard)
    dlg.reject()
    assert not st.has_pending_changes()
    # merge chosen and applied: staged, written by save
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    dlg = ItemAnimPositionsDialog(project, st, species, "SPECIES_DEOXYS",
                                  lambda s: "")
    seen = []
    dlg.applied.connect(seen.append)
    dlg._merge_btn.click()
    assert dlg._merge_btn.text() == "Merge staged"
    dlg._on_apply()
    assert seen == [["SPECIES_DEOXYS"]]
    assert st.merge_pending("SPECIES_DEOXYS")
    dlg._step_species(-1)                              # Bulbasaur
    assert dlg._merge_btn.isHidden()
    dlg.reject()
    assert _read(project) == before                    # nothing until Save
    assert st.save() == (1, [])
    assert _read(project) == before.replace(BLOCK, b"    " + FR_ROW + b"\n")


def test_non_version_block_stays_read_only(project):
    raw = _read(project)
    i = raw.index(b"[SPECIES_BULBASAUR")
    line_start = raw.rindex(b"\n", 0, i) + 1
    line_end = raw.index(b"\n", i) + 1
    raw = (raw[:line_start] + b"#ifdef BUGFIX\n" + raw[line_start:line_end]
           + b"#endif\n" + raw[line_end:])
    _write(project, raw)
    st = _store(project)
    assert "game version" in st.check_edit("SPECIES_BULBASAUR", ROLE_ITEM_X)
    assert not st.set("SPECIES_BULBASAUR", ROLE_ITEM_X, 1)
    assert st.save() == (0, [])
    assert _read(project) == raw


def test_extra_columns_are_kept(project):
    raw = _read(project).replace(b"{22, 27, 48, 22, 41}",
                                 b"{22, 27, 48, 22, 41, 7 /* mine */}", 1)
    _write(project, raw)
    st = _store(project)
    assert st.extra_fields("SPECIES_BULBASAUR") == ["7"]
    st.set("SPECIES_BULBASAUR", ROLE_TMHM_X, 21)
    assert st.save() == (1, [])
    assert _read(project) == raw.replace(
        b"{22, 27, 48, 22, 41, 7 /* mine */}",
        b"{21, 27, 48, 22, 41, 7 /* mine */}", 1)


def test_species_without_a_row_gets_one_new_row(project):
    sp_h = os.path.join(project, "include/constants/species.h")
    text = open(sp_h, encoding="utf-8").read()
    text = text.replace("#define SPECIES_EGG 412",
                        "#define SPECIES_EGG 412\n#define SPECIES_PRIZEMON 413")
    open(sp_h, "w", encoding="utf-8", newline="\n").write(text)
    before = _read(project)
    st = _store(project)
    assert not st.has_row("SPECIES_PRIZEMON")
    assert st.value("SPECIES_PRIZEMON", ROLE_ITEM_X) == 0
    assert st.set("SPECIES_PRIZEMON", ROLE_ITEM_X, 30)
    assert st.set("SPECIES_PRIZEMON", ROLE_ITEM_Y, 40)
    # a name the project does not define is never written
    assert not st.set("SPECIES_NOT_DEFINED", ROLE_ITEM_X, 1)
    assert st.save() == (1, [])
    after = _read(project)
    old_last = b"    [SPECIES_OLD_UNOWN_QMARK - 1] = {32, 35,  8, 32, 45}\n"
    new = (b"    [SPECIES_OLD_UNOWN_QMARK - 1] = {32, 35,  8, 32, 45},\n"
           b"    [SPECIES_PRIZEMON - 1] = {0, 0, 0, 30, 40},\n")
    assert old_last in before
    assert after == before.replace(old_last, new, 1)
    # and it is read back as a normal row
    st2 = _store(project)
    assert st2.value("SPECIES_PRIZEMON", ROLE_ITEM_Y) == 40


# ── the real save path ─────────────────────────────────────────────────────

def test_graphics_tab_flush_writes_only_the_staged_value(project):
    from ui.graphics_tab_widget import GraphicsTabWidget
    before = _read(project)
    w = GraphicsTabWidget(os.path.join(_ROOT, "res", "images"))
    w.set_project_root(project)
    assert not w.has_unsaved_changes()
    seen = []
    w.item_anim_positions_applied.connect(seen.append)

    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    dlg = ItemAnimPositionsDialog(
        project, w._data.special_anim,
        [("SPECIES_BULBASAUR", "Bulbasaur"), ("SPECIES_CHARIZARD", "Charizard")],
        "SPECIES_BULBASAUR", lambda s: "")
    dlg.applied.connect(w.item_anim_positions_applied.emit)
    dlg._mode_item.setChecked(True)
    dlg._nudge_mode("item", 1, 0)            # ITEM_X 22 -> 23
    dlg._step_species(1)
    dlg._spins[ROLE_Y_OFFSET].setValue(41)   # Charizard 40 -> 41
    assert not w.has_unsaved_changes()       # nothing staged before Apply
    dlg._on_apply()
    assert seen == [["SPECIES_BULBASAUR", "SPECIES_CHARIZARD"]]
    assert w.has_unsaved_changes()
    dlg.reject()

    ok, errs = w.flush_to_disk()
    assert errs == [] and ok >= 1
    assert not w.has_unsaved_changes()
    expect = before.replace(b"{22, 27, 48, 22, 41}", b"{22, 27, 48, 23, 41}", 1)
    expect = expect.replace(b"{27,  7, 40, 26, 25}", b"{27,  7, 41, 26, 25}", 1)
    assert _read(project) == expect
    # F5 / project reload drops staged state
    w._data.special_anim.set("SPECIES_BULBASAUR", ROLE_ITEM_X, 50)
    w.set_project_root(project)
    assert not w.has_unsaved_changes()


def test_cancel_discards_unapplied_edits(project, monkeypatch):
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    st = _store(project)
    dlg = ItemAnimPositionsDialog(project, st,
                                  [("SPECIES_BULBASAUR", "Bulbasaur")],
                                  "SPECIES_BULBASAUR", lambda s: "")
    dlg._nudge_mode("tmhm", 0, -1)
    assert dlg.unapplied_count() == 1
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Discard)
    dlg.reject()
    assert not st.has_pending_changes()


def test_reset_puts_back_the_saved_values(project):
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    st = _store(project)
    st.set("SPECIES_BULBASAUR", ROLE_TMHM_X, 30)      # applied earlier
    dlg = ItemAnimPositionsDialog(project, st,
                                  [("SPECIES_BULBASAUR", "Bulbasaur")],
                                  "SPECIES_BULBASAUR", lambda s: "")
    assert dlg._spins[ROLE_TMHM_X].value() == 30
    dlg._on_reset()
    assert dlg._spins[ROLE_TMHM_X].value() == 22
    dlg._on_apply()
    assert not st.has_pending_changes()


def test_changed_marking_never_resizes_the_boxes(project):
    """Editing a value, restoring it and switching mode keep every spin box
    the same size. The old amber stylesheet (and the active-mode group
    stylesheet) switched the boxes to Qt's stylesheet renderer, which is
    shorter than the native style, so the boxes shrank and grew back."""
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    st = _store(project)
    dlg = ItemAnimPositionsDialog(project, st,
                                  [("SPECIES_BULBASAUR", "Bulbasaur")],
                                  "SPECIES_BULBASAUR", lambda s: "")

    def sizes():
        out = {}
        for role, sp in dlg._spins.items():
            sp.ensurePolished()
            out[role] = (sp.sizeHint(), sp.minimumSizeHint(),
                         bool(sp.styleSheet()))
        return out

    base = sizes()
    assert not any(ss for _h, _m, ss in base.values())
    yoff = dlg._spins[ROLE_Y_OFFSET]
    saved = yoff.value()
    yoff.setValue(saved - 1)
    assert sizes() == base
    assert yoff.property("dirty") is True       # still marked as changed
    yoff.setValue(saved)
    assert not yoff.property("dirty")
    assert sizes() == base
    dlg._mode_item.setChecked(True)
    assert dlg._groups["item"].is_active()
    assert not dlg._groups["tmhm"].is_active()
    assert not any(g.styleSheet() for g in dlg._groups.values())
    assert sizes() == base
    assert dlg.unapplied_count() == 0
    dlg.reject()


def test_item_opacity_blends_and_full_opacity_is_unchanged():
    from ui.item_anim_positions_dialog import _blit_affine, SCREEN_W
    from core.special_anim_positions import SceneGeometry
    pa = SceneGeometry.matrix_pa(0x100)
    src = [0xFFFF0000] * (32 * 32)                    # solid red sprite
    def draw(opacity):
        dst = [0xFF0000FF] * (SCREEN_W * 160)         # blue background
        _blit_affine(dst, src, 32, 32, 0, 0, pa, opacity)
        return dst
    centre = 32 * SCREEN_W + 32                       # inside the sprite
    assert draw(1.0)[centre] == 0xFFFF0000
    assert draw(0.0)[centre] == 0xFF0000FF
    half = draw(0.5)[centre]
    assert (half >> 16) & 0xFF == 0x7F and half & 0xFF == 0x7F   # 50/50
    assert draw(0.5)[0] == 0xFF0000FF                 # outside: untouched


def test_item_opacity_is_ram_only_and_starts_at_half(project):
    from ui.item_anim_positions_dialog import ItemAnimPositionsDialog
    before = _read(project)
    st = _store(project)
    assert st.view_item_opacity == 0.5
    sp = [("SPECIES_BULBASAUR", "Bulbasaur")]
    dlg = ItemAnimPositionsDialog(project, st, sp, "SPECIES_BULBASAUR",
                                  lambda s: "")
    assert dlg._opacity_slider.isHidden()             # TM/HM mode
    assert not dlg._preview.item_crosshair
    dlg._mode_item.setChecked(True)
    assert not dlg._opacity_slider.isHidden()
    assert dlg._opacity_slider.value() == 50
    assert dlg._preview.item_crosshair
    dlg._opacity_slider.setValue(80)
    assert st.view_item_opacity == 0.8
    assert dlg.unapplied_count() == 0 and not st.has_pending_changes()
    dlg.reject()
    # same project session: the window opens at the chosen value
    dlg = ItemAnimPositionsDialog(project, st, sp, "SPECIES_BULBASAUR",
                                  lambda s: "")
    assert dlg._opacity_slider.value() == 80
    dlg.reject()
    # project opened again: back to 50%; nothing written anywhere
    assert _store(project).view_item_opacity == 0.5
    assert st.save() == (0, [])
    assert _read(project) == before


# ── the scene maths ─────────────────────────────────────────────────────────

def test_scene_geometry_matches_the_engine(project):
    g = SceneGeometry.from_project(project)
    assert g.not_found == []
    assert (g.mon_x, g.y1, g.y2_add, g.item_x, g.item_x_add) == \
        (120, 72, 48, 120, 4)
    assert g.scales == [0x100, 0x155, 0x1AA, 0x200]
    # ConvertScaleParam
    assert [g.matrix_pa(s) for s in g.scales] == [256, 192, 153, 128]
    # GetYPosByScale with Y1 = 72, Y2 = 48 + 48 = 96
    assert [g.y_pos_by_scale(72, 96, s) for s in g.scales] == [72, 79, 87, 96]
    # negative span (Y offset 8 -> Y2 = 56): floor of an arithmetic shift
    assert [g.y_pos_by_scale(72, 56, s) for s in g.scales] == [72, 66, 61, 56]
    # Bulbasaur, ordinary item (22, 41): x = 124 + ((22-32)*s >> 8)
    assert [g.item_center(c, 48, 22, 41) for c in range(4)] == \
        [(114, 81), (110, 90), (107, 101), (104, 114)]
    # 0xFF Y offset falls back to monSpriteY2 = 96
    assert g.mon_y_pair(0xFF) == (72, 96)
    # dragging never produces 255 (the "default" marker)
    assert g.value_from_drag(250, 40, 0) == 254


def test_default_marker_resolves_to_the_accessor_default(project):
    raw = _read(project).replace(b"{22, 27, 48, 22, 41}",
                                 b"{22, 27, 0xFF, 22, 41}", 1)
    _write(project, raw)
    st = _store(project)
    assert st.value("SPECIES_BULBASAUR", ROLE_Y_OFFSET) == 255
    assert st.table.resolved(255) == 32
