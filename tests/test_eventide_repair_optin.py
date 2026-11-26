"""File repair is opt-in: an untouched save never fixes damage silently.

Phase 1 pre-work (docs/EVENTIDE_PAGES_REDESIGN_PLAN.md). Before this, the
save path silently removed two kinds of known damage an older version left
behind — leftover ``NULL::`` stub blocks and text blocks duplicated between
scripts.inc and text.inc. Repairing is good; doing it as a side effect of
"opened the map and pressed Save" is not: it changes content the user never
touched and hides what happened inside a log line.

The contract pinned here:
1. An untouched save leaves known damage exactly as it is on disk.
2. The damage is DETECTED at load and explained (banner + log).
3. A deliberate Repair action — confirmed by the user — removes exactly the
   listed damage, logs it, and is idempotent.
4. Declining the confirmation changes nothing.
5. A duplicate text block introduced BY the current save (the paste flow)
   is still cleaned up — only pre-existing damage is left alone.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


MAP = {
    'name': 'Woods',
    'object_events': [
        {'graphics_id': 'OBJ_EVENT_GFX_MAN', 'x': 1, 'y': 1,
         'script': 'Woods_EventScript_Man'},
    ],
}

SCRIPTS_CLEAN = (
    'Woods_EventScript_Man::\n'
    '\tmsgbox Woods_Text_Hello\n'
    '\trelease\n'
    '\tend\n'
)

# The NULL:: stub an older EVENTide wrote for a no-script event.
SCRIPTS_WITH_STUB = SCRIPTS_CLEAN + (
    '\n'
    'NULL::\n'
    '\tnop\n'
    '\tend\n'
)

# Woods_Text_Hello is defined in text.inc AND (as pure text) in scripts.inc —
# a duplicate symbol that stops the build.
SCRIPTS_WITH_DUP_TEXT = SCRIPTS_CLEAN + (
    '\n'
    'Woods_Text_Hello::\n'
    '\t.string "Hi there!$"\n'
)

TEXT_INC = (
    'Woods_Text_Hello::\n'
    '\t.string "Hi there!$"\n'
)


def _make_tab(qapp, tmp_path, scripts_text, monkeypatch, *,
              text_text=TEXT_INC, answer=QMessageBox.StandardButton.Yes):
    for name in ('information', 'warning', 'critical'):
        monkeypatch.setattr(eet.QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)
    monkeypatch.setattr(
        eet.QMessageBox, 'question',
        staticmethod(lambda *a, **k: answer),
        raising=False)

    class _StubMW:
        def __init__(self):
            self.logs = []

        def log_message(self, msg, *a, **k):
            self.logs.append(str(msg))

        def isWindowModified(self):
            return False

        def setWindowModified(self, *a):
            pass

    (tmp_path / 'asm' / 'macros').mkdir(parents=True, exist_ok=True)
    (tmp_path / 'asm' / 'macros' / 'event.inc').write_text(
        "\t.macro msgbox text:req, type=0\n\t.endm\n", encoding='utf-8')
    d = tmp_path / 'data' / 'maps' / 'Woods'
    d.mkdir(parents=True, exist_ok=True)
    (d / 'map.json').write_text(json.dumps(MAP), encoding='utf-8')
    (d / 'scripts.inc').write_text(scripts_text, encoding='utf-8',
                                   newline='\n')
    (d / 'text.inc').write_text(text_text, encoding='utf-8', newline='\n')

    from eventide.backend.macro_params import clear_cache
    clear_cache()
    t = eet.EventEditorTab(_StubMW())
    t._root_dir = tmp_path
    t._load_map(d)
    return t, d


def _select_man(tab):
    for i, o in enumerate(tab._objects):
        if o.get('script') == 'Woods_EventScript_Man':
            tab.obj_combo.setCurrentIndex(i)
            tab._display_object(i)
            tab._loading = False
            return i
    raise AssertionError('Man not found')


# ── 1. untouched saves leave the damage alone ────────────────────────────

def test_untouched_save_leaves_the_null_stub_alone(qapp, tmp_path,
                                                   monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_STUB, monkeypatch)
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before, (
        'an untouched save silently removed the NULL:: stub — repair must '
        'be a deliberate user action, not a save side effect')


def test_untouched_save_leaves_a_preexisting_duplicate_text(qapp, tmp_path,
                                                            monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_DUP_TEXT, monkeypatch)
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before, (
        'an untouched save silently removed a pre-existing duplicate text '
        'block — repair must be a deliberate user action')


def test_edited_save_still_leaves_preexisting_damage_alone(qapp, tmp_path,
                                                           monkeypatch):
    """A real edit rewrites the edited script — but the stub and the old
    duplicate survive; they are unrelated to the edit."""
    tab, d = _make_tab(
        qapp, tmp_path, SCRIPTS_WITH_STUB + '\n' + (
            'Woods_Text_Hello::\n\t.string "Hi there!$"\n'),
        monkeypatch)
    _select_man(tab)
    tab._add_list_item(('setflag', 'FLAG_0x009'), -1)
    tab._mark_dirty()
    tab._on_save()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'setflag FLAG_0x009' in text, 'the edit must land'
    assert 'NULL::' in text, 'the stub is not the edit\'s business'
    assert text.count('Woods_Text_Hello::') == 1, (
        'the pre-existing duplicate text block is not the edit\'s business')


# ── 2. the damage is detected and explained ──────────────────────────────

def test_damage_is_detected_and_explained_at_load(qapp, tmp_path,
                                                  monkeypatch):
    tab, _ = _make_tab(qapp, tmp_path, SCRIPTS_WITH_STUB, monkeypatch)
    issues = tab._detect_repairable_issues()
    assert issues and any('NULL' in s for s in issues)
    assert not tab.repair_banner.isHidden()
    assert any('NULL' in line for line in tab._mw.logs)


def test_a_clean_map_shows_no_repair_banner(qapp, tmp_path, monkeypatch):
    tab, _ = _make_tab(qapp, tmp_path, SCRIPTS_CLEAN, monkeypatch)
    assert tab._detect_repairable_issues() == []
    assert tab.repair_banner.isHidden()


def test_duplicate_text_is_detected(qapp, tmp_path, monkeypatch):
    tab, _ = _make_tab(qapp, tmp_path, SCRIPTS_WITH_DUP_TEXT, monkeypatch)
    issues = tab._detect_repairable_issues()
    assert any('Woods_Text_Hello' in s for s in issues)
    assert not tab.repair_banner.isHidden()


# ── 3./4. the deliberate repair action ───────────────────────────────────

def test_repair_removes_the_stub_once_confirmed(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_STUB, monkeypatch)
    tab._on_repair_script_issues()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'NULL::' not in text
    assert 'Woods_EventScript_Man::' in text, 'only the stub goes'
    assert any('repair' in line.lower() for line in tab._mw.logs)
    # Idempotent: nothing left to find, banner gone, save stays stable.
    assert tab._detect_repairable_issues() == []
    assert tab.repair_banner.isHidden()
    before = (d / 'scripts.inc').read_bytes()
    tab._on_save()
    assert (d / 'scripts.inc').read_bytes() == before


def test_repair_removes_a_duplicate_text_block(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_DUP_TEXT, monkeypatch)
    tab._on_repair_script_issues()
    text = (d / 'scripts.inc').read_text(encoding='utf-8')
    assert 'Woods_Text_Hello::' not in text
    assert 'msgbox Woods_Text_Hello' in text, 'the REFERENCE stays'
    assert tab._detect_repairable_issues() == []


def test_declining_the_repair_changes_nothing(qapp, tmp_path, monkeypatch):
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_STUB, monkeypatch,
                       answer=QMessageBox.StandardButton.No)
    before = (d / 'scripts.inc').read_bytes()
    tab._on_repair_script_issues()
    assert (d / 'scripts.inc').read_bytes() == before
    assert not tab.repair_banner.isHidden(), 'still damaged, still shown'


# ── 5. a duplicate introduced by THIS save is still cleaned up ───────────

def test_save_passes_preexisting_duplicates_as_ignore_set(qapp, tmp_path,
                                                          monkeypatch):
    """The save path still strips duplicates the save itself introduced
    (the paste flow) — it tells the stripper to skip exactly the ones that
    were already on disk at load."""
    tab, d = _make_tab(qapp, tmp_path, SCRIPTS_WITH_DUP_TEXT, monkeypatch)
    calls = []
    import eventide.backend.eventide_utils as eu

    real = eu.strip_duplicate_text_blocks

    def spy(path, owned, ignore_labels=None):
        calls.append(set(ignore_labels or ()))
        return real(path, owned, ignore_labels=ignore_labels)

    monkeypatch.setattr(eu, 'strip_duplicate_text_blocks', spy)
    _select_man(tab)
    tab._add_list_item(('setflag', 'FLAG_0x009'), -1)
    tab._mark_dirty()
    tab._on_save()
    assert calls, 'an edited save must still run the duplicate stripper'
    assert 'Woods_Text_Hello' in calls[0], (
        'the pre-existing duplicate must be in the ignore set, or an '
        'ordinary edit would silently repair unrelated damage')


def test_strip_helper_honors_ignore_labels(tmp_path):
    from eventide.backend.eventide_utils import strip_duplicate_text_blocks
    p = tmp_path / 'scripts.inc'
    p.write_text(
        'A_Text::\n\t.string "a$"\n\n'
        'B_Text::\n\t.string "b$"\n',
        encoding='utf-8', newline='\n')
    removed = strip_duplicate_text_blocks(
        p, {'A_Text', 'B_Text'}, ignore_labels={'A_Text'})
    assert removed == ['B_Text']
    text = p.read_text(encoding='utf-8')
    assert 'A_Text::' in text and 'B_Text::' not in text


def test_find_duplicates_is_detection_only(tmp_path):
    from eventide.backend.eventide_utils import find_duplicate_text_blocks
    p = tmp_path / 'scripts.inc'
    body = 'A_Text::\n\t.string "a$"\n'
    p.write_text(body, encoding='utf-8', newline='\n')
    assert find_duplicate_text_blocks(p, {'A_Text'}) == ['A_Text']
    assert p.read_text(encoding='utf-8') == body, 'detection must not write'
