"""The Event Editor's left properties panel must never be narrower than its
widest row.

Regression guard for the 2026-11-25 report: on load the left panel came up
squished, clipping the right edge of its rows (Browse button, X/Y spinners,
"Find unused" buttons) with no horizontal scrollbar to reveal them. The same
panel squished VERTICALLY in July 2026; the fix then wrapped it in a
QScrollArea with a hardcoded ``setMinimumWidth(360)``. That explicit minimum
OVERRIDES any minimumSizeHint, and QScrollArea's own minimumSizeHint ignores
its content entirely (measured: 68px for a form needing 620px), so once the
panel's rows outgrew 360px the splitter was free to clip them silently.

The fix is ``_ContentWidthScrollArea``: the scroll area reports its content's
minimum width (plus frame and vertical scrollbar) as its own minimum, so the
splitter honours it on the initial layout and on handle drags alike.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PyQt6.QtWidgets import QApplication, QScrollArea, QSplitter  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


class _StubMW:
    def log_message(self, *a, **k):
        pass

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


MAP = {
    "object_events": [
        {"graphics_id": "OBJ_EVENT_GFX_LASS", "x": 3, "y": 4,
         "elevation": 3, "movement_type": "MOVEMENT_TYPE_NONE",
         "movement_range_x": 0, "movement_range_y": 0,
         "trainer_type": "TRAINER_TYPE_NONE", "trainer_sight_or_berry_tree_id": "0",
         "script": "Woods_EventScript_Lass", "flag": "0"},
    ],
    "warp_events": [], "coord_events": [], "bg_events": [],
}

SCRIPTS = (
    "Woods_EventScript_Lass::\n"
    "\tend\n"
)


@pytest.fixture
def tab(qapp, tmp_path):
    (tmp_path / 'asm' / 'macros').mkdir(parents=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text(SCRIPTS, encoding='utf-8')
    (d / 'text.inc').write_text('', encoding='utf-8')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    t._display_object(0)
    t._loading = False
    yield t
    t.deleteLater()
    qapp.processEvents()


def _left_scroll(tab):
    sa = tab.findChild(QScrollArea, 'event_left_scroll')
    assert sa is not None, 'left properties panel scroll area not found'
    return sa


def test_panel_minimum_tracks_its_content(qapp, tab):
    """The scroll area's reported minimum must cover the content's minimum.

    This is the mechanism: QScrollArea's stock minimumSizeHint ignores the
    widget, and any explicit setMinimumWidth would override the subclass hint,
    so either regression shows up here as a minimum below the content's.
    """
    sa = _left_scroll(tab)
    inner = sa.widget()
    qapp.processEvents()
    assert sa.minimumSizeHint().width() >= inner.minimumSizeHint().width()


def test_panel_is_not_clipped_on_load(qapp, tab):
    """At a realistic window size the initial layout must give the panel at
    least its content's minimum width — no row clipped on the right."""
    tab.resize(1900, 950)
    tab.show()
    qapp.processEvents()
    sa = _left_scroll(tab)
    inner = sa.widget()
    assert sa.viewport().width() >= inner.minimumSizeHint().width(), (
        'left panel viewport is narrower than its rows need: '
        f'{sa.viewport().width()} < {inner.minimumSizeHint().width()} — '
        'row edges are being clipped with no scrollbar to reveal them')


def test_splitter_cannot_squish_the_panel(qapp, tab):
    """Forcing the splitter small (what a bad initial distribution or a saved
    splitter state would do) must clamp at the content minimum, not clip."""
    tab.resize(1900, 950)
    tab.show()
    qapp.processEvents()
    sa = _left_scroll(tab)
    inner = sa.widget()
    splitter = sa.parentWidget()
    assert isinstance(splitter, QSplitter)
    splitter.setSizes([50, 1800])
    qapp.processEvents()
    assert sa.viewport().width() >= inner.minimumSizeHint().width()
