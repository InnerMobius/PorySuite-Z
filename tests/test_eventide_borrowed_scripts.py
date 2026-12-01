"""An event whose script lives in ANOTHER FILE can be read and edited.

THE BUG (reported 2026-11-30, with screenshots). A shop on one map pointed
its clerk at the clerk script another map's ``scripts.inc`` defines. The
event opened as a Raw Page whose message promised "You can read it below —
and edit it as text with Edit Raw Code". The box below was EMPTY and Edit
Raw Code answered "Nothing to edit for this event."

Three rules met. Scripts a map does not own were looked up in
``data/scripts/*.inc`` and ``data/event_scripts.s`` only, never in another
map's ``scripts.inc``, so the script was not loaded. Saving would then have
created a label the map's file does not have, so the event became a Raw
Page. And a Raw Page kept only labels found in THIS map's file and read only
THIS map's ``scripts.inc`` — zero labels, no text, "Nothing to edit".

Measured on the vanilla reference: 62 of 2572 events were Raw Pages and 45
of those 62 showed an empty box (Trainer Tower's floors, the bike signs
outside the Cerulean bike shop, the Dotted Hole braille signs, one script in
a shared file).

THE RULES pinned here:

* a script another map owns is LOADED, like any other shared script;
* a Raw Page shows every block its event enters, from the file that owns it,
  and says which file that is;
* Edit Raw Code always has the script to show when the script exists;
* an edit lands in the file that owns the script — exactly as typed for a
  Raw Page — and nothing else in the project changes, line endings included;
* the dialogue an event merely PRINTS is never copied into this map.
"""
from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets')

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

import eventide.ui.event_editor_tab as eet  # noqa: E402
from eventide.backend.eventide_utils import (  # noqa: E402
    parse_raw_script_text,
)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


# ── a small project: a mart, and a stall that borrows from it ────────────

MART_SCRIPTS = (
    'Mart_MapScripts::\n'
    '\t.byte 0\n'
    '\n'
    'Mart_EventScript_Clerk::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tmessage Text_MayIHelpYou\n'
    '\twaitmessage\n'
    '\tpokemart Mart_Items\n'
    '\tmsgbox Text_PleaseComeAgain\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    '\t.align 2\n'
    'Mart_Items::\n'
    '\t.2byte ITEM_POTION\n'
    '\t.2byte ITEM_NONE\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Mart_EventScript_Sign::\n'
    '\tmsgbox Mart_Text_Sign, MSGBOX_SIGN\n'
    '\tend\n'
)

# A shared file. The first script is the inline guard chain the page
# pipeline cannot rebuild as written, so it stays a Raw Page; its second
# block is a real (double-colon) label of its own. The second script keeps
# its dialogue under local single-colon labels in the SAME block, the way
# vanilla's mystery_event_club.inc is written.
CLUB = (
    'Club_EventScript_Host::\n'
    '\tgoto_if_set FLAG_0x001, Club_EventScript_Host_Done\n'
    '\tgoto_if_set FLAG_0x002, Club_EventScript_Host_Done\n'
    '@ hand-written comment that must survive\n'
    '\tsetflag  FLAG_0x003\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Club_EventScript_Host_Done::\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Club_EventScript_Woman::\n'
    '\tlock\n'
    '\tfaceplayer\n'
    '\tgoto_if_eq VAR_TEMP_1, TRUE, EventScript_ClubAlready\n'
    '\tgoto_if_set FLAG_0x004, EventScript_ClubBefore\n'
    '\tmsgbox Club_Text_Welcome\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'EventScript_ClubAlready:\n'
    '\tmsgbox Club_Text_Again\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'EventScript_ClubBefore:\n'
    '\tmsgbox Club_Text_Again\n'
    '\trelease\n'
    '\tend\n'
    '\n'
    'Club_Text_Welcome:\n'
    '\t.string "Welcome!$"\n'
    '\n'
    'Club_Text_Again:\n'
    '\t.string "Again!$"\n'
)


def _npc(script, x):
    return {'type': 'object', 'graphics_id': 'OBJ_EVENT_GFX_MAN',
            'x': x, 'y': 1, 'elevation': 3,
            'movement_type': 'MOVEMENT_TYPE_FACE_DOWN',
            'movement_range_x': 0, 'movement_range_y': 0,
            'trainer_type': 'TRAINER_TYPE_NONE',
            'trainer_sight_or_berry_tree_id': '0',
            'script': script, 'flag': '0'}


def _sign(script, x):
    return {'type': 'sign', 'x': x, 'y': 5, 'elevation': 0,
            'player_facing_dir': 'BG_EVENT_PLAYER_FACING_ANY',
            'script': script}


STALL_MAP = {
    'name': 'Stall',
    'object_events': [
        _npc('Mart_EventScript_Clerk', 1),
        _npc('Club_EventScript_Host', 2),
        _npc('Club_EventScript_Woman', 3),
    ],
    'warp_events': [], 'coord_events': [],
    'bg_events': [_sign('Mart_EventScript_Sign', x) for x in (1, 2, 3)],
}

MART_MAP = {
    'name': 'Mart',
    'object_events': [_npc('Mart_EventScript_Clerk', 1)],
    'warp_events': [], 'coord_events': [],
    'bg_events': [_sign('Mart_EventScript_Sign', 1)],
}


def _write(path, text, newline='\n'):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace('\n', newline).encode('utf-8'))


def _project(root, newline='\n'):
    _write(root / 'asm' / 'macros' / 'event.inc',
           '\t.macro msgbox text:req, type=0\n\t.endm\n')
    maps = root / 'data' / 'maps'
    _write(maps / 'Mart' / 'map.json', json.dumps(MART_MAP, indent=2) + '\n')
    _write(maps / 'Mart' / 'scripts.inc', MART_SCRIPTS, newline)
    _write(maps / 'Mart' / 'text.inc',
           'Mart_Text_Sign::\n\t.string "MART$"\n')
    _write(maps / 'Stall' / 'map.json',
           json.dumps(STALL_MAP, indent=2) + '\n')
    _write(maps / 'Stall' / 'scripts.inc', 'Stall_MapScripts::\n\t.byte 0\n')
    _write(maps / 'Stall' / 'text.inc', '\n')
    _write(root / 'data' / 'text' / 'poke_mart.inc',
           'Text_MayIHelpYou::\n'
           '\t.string "Hi, there!\\nMay I help you?$"\n')
    _write(root / 'data' / 'event_scripts.s',
           'Common_EventScript_Nop::\n\treturn\n\n'
           'Text_PleaseComeAgain::\n\t.string "Please come again!$"\n')
    _write(root / 'data' / 'scripts' / 'club.inc', CLUB, newline)
    return maps / 'Stall'


class _StubMW:
    def __init__(self):
        self.logs = []

    def log_message(self, msg, *a, **k):
        self.logs.append(str(msg))

    def isWindowModified(self):
        return False

    def setWindowModified(self, *a):
        pass


@pytest.fixture
def boxes(monkeypatch):
    """Every message box the editor raises, instead of a real dialog."""
    seen: list = []

    def _box(kind):
        def f(*a, **k):
            seen.append((kind, ' | '.join(str(x) for x in a[1:3])))
            return QMessageBox.StandardButton.Yes
        return staticmethod(f)

    for name in ('information', 'warning', 'critical', 'question'):
        monkeypatch.setattr(eet.QMessageBox, name, _box(name), raising=False)
    return seen


def _open(root, map_dir):
    from eventide.backend.macro_params import clear_cache
    clear_cache()
    mw = _StubMW()
    mw.project_dir = str(root)
    tab = eet.EventEditorTab(mw)
    tab._root_dir = root
    tab._load_map(map_dir)
    return tab


@pytest.fixture
def stall(qapp, tmp_path, boxes):
    d = _project(tmp_path)
    return _open(tmp_path, d), tmp_path


def _select(tab, script, nth=0):
    hits = [i for i, o in enumerate(tab._objects)
            if o.get('script') == script]
    assert hits, f'{script} is not on this map'
    i = hits[nth]
    tab.obj_combo.setCurrentIndex(i)
    tab._display_object(i)
    tab._loading = False
    return tab._objects[i]


def _tree(root):
    out = {}
    for dp, _dn, fn in os.walk(root):
        for f in fn:
            p = os.path.join(dp, f)
            with open(p, 'rb') as fh:
                out[os.path.relpath(p, root).replace('\\', '/')] = fh.read()
    return out


def _changed(before, after):
    return sorted(p for p in set(before) | set(after)
                  if before.get(p) != after.get(p))


def _insert_before_end(tab, obj, cmd):
    """What adding a command in the list does: it goes into the page."""
    page = obj['_pages'][0]
    cmds = list(page['commands'])
    idx = next(i for i, c in enumerate(cmds) if c and c[0] == 'end')
    cmds.insert(idx, cmd)
    page['commands'] = cmds
    tab._display_object(tab._current_obj_idx)
    tab._loading = False
    tab._mark_dirty()


MARK = ('setvar', 'VAR_0x8004, 77')
MARK_LINE = '\tsetvar VAR_0x8004, 77\n'

MART_INC = 'data/maps/Mart/scripts.inc'
CLUB_INC = 'data/scripts/club.inc'


# ── 1. the script is loaded, shown, and never "Nothing to edit" ──────────

def test_a_script_another_map_owns_is_loaded(stall):
    tab, root = stall
    obj = _select(tab, 'Mart_EventScript_Clerk')
    assert not obj.get('_raw_mode'), (
        'a plain script is not a Raw Page just because another map owns it')
    assert tab._right_stack.currentIndex() == 0, 'the command list shows'
    heads = [c[0] for c in obj['_pages'][0]['commands'] if c]
    assert heads[:5] == ['lock', 'faceplayer', 'message', 'waitmessage',
                         'pokemart']
    assert 'Mart_EventScript_Clerk' in tab._external_script_labels
    owner = tab._external_script_files['Mart_EventScript_Clerk']
    assert owner == root / 'data' / 'maps' / 'Mart' / 'scripts.inc'


def test_edit_raw_code_always_has_the_script_to_show(stall):
    """Every event whose script exists has text behind Edit Raw Code —
    visual or raw, wherever the script lives. "Nothing to edit" for a
    script that is right there in the project was the bug."""
    tab, _ = stall
    for i, obj in enumerate(tab._objects):
        script = str(obj.get('script') or '')
        if obj.get('_event_type') == 'map_script' or not script:
            continue
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
        raw = tab._render_event_raw(obj)
        assert raw and f'{script}::' in raw, (
            f'{script}: Edit Raw Code would say "Nothing to edit"')


def test_edit_raw_code_button_opens_instead_of_refusing(stall, boxes,
                                                        monkeypatch):
    """The button itself, end to end: no "Nothing to edit" box."""
    tab, _ = stall
    monkeypatch.setattr(eet.QDialog, 'exec',
                        lambda self: eet.QDialog.DialogCode.Rejected)
    for script in ('Mart_EventScript_Clerk', 'Club_EventScript_Host',
                   'Club_EventScript_Woman', 'Mart_EventScript_Sign'):
        _select(tab, script)
        boxes.clear()
        tab._on_edit_raw_code()
        assert not [b for b in boxes if 'Nothing to edit' in b[1]], script


def test_a_maps_own_clerk_stays_an_ordinary_event(qapp, tmp_path, boxes):
    """A clerk whose script IS this map's own prints a line that lives in
    data/event_scripts.s. Resolving that text at load made the "would saving
    rewrite this?" check see a difference and turned every mart clerk into a
    Raw Page (37 vanilla events). Borrowing support must not do that."""
    _project(tmp_path)
    tab = _open(tmp_path, tmp_path / 'data' / 'maps' / 'Mart')
    obj = _select(tab, 'Mart_EventScript_Clerk')
    assert 'Mart_EventScript_Clerk' not in tab._external_script_labels
    assert not obj.get('_raw_mode')
    assert tab._right_stack.currentIndex() == 0


# ── 2. a Raw Page shows the script, from the file that owns it ───────────

@pytest.mark.parametrize('script,also', [
    ('Club_EventScript_Host', 'Club_EventScript_Host_Done::'),
    ('Club_EventScript_Woman', 'EventScript_ClubAlready:'),
])
def test_a_raw_page_in_another_file_shows_its_text(stall, script, also):
    tab, _ = stall
    obj = _select(tab, script)
    assert obj.get('_raw_mode'), 'fixture: this shape must stay a Raw Page'
    assert tab._right_stack.currentIndex() == 2
    shown = tab._raw_view.toPlainText()
    assert f'{script}::' in shown, 'the Raw Page box was empty'
    assert also in shown, 'the blocks the entry jumps to are shown too'


def test_a_raw_page_in_another_file_says_which_file(stall):
    tab, _ = stall
    _select(tab, 'Club_EventScript_Host')
    msg = tab._raw_explain.text()
    assert 'preserved' in msg
    assert CLUB_INC in msg, 'the user must know where an edit will land'


def test_a_local_raw_page_does_not_claim_another_file(qapp, tmp_path, boxes):
    """The file sentence belongs to borrowed scripts only."""
    d = _project(tmp_path)
    _write(d / 'scripts.inc',
           'Stall_MapScripts::\n\t.byte 0\n\n'
           + CLUB.split('Club_EventScript_Woman::')[0].replace(
               'Club_EventScript_Host', 'Stall_EventScript_Host'))
    data = json.loads((d / 'map.json').read_text(encoding='utf-8'))
    data['object_events'][1]['script'] = 'Stall_EventScript_Host'
    _write(d / 'map.json', json.dumps(data, indent=2) + '\n')
    tab = _open(tmp_path, d)
    obj = _select(tab, 'Stall_EventScript_Host')
    assert obj.get('_raw_mode') and not obj.get('_raw_files')
    assert tab._raw_explain.text() == tab._RAW_EXPLAIN_TEXT
    assert 'Stall_EventScript_Host::' in tab._raw_view.toPlainText()


# ── 3. looking changes nothing ───────────────────────────────────────────

def test_looking_at_every_event_and_saving_changes_no_file(stall):
    tab, root = stall
    before = _tree(root)
    for i in range(len(tab._objects)):
        tab.obj_combo.setCurrentIndex(i)
        tab._display_object(i)
        tab._loading = False
    tab._on_save()
    assert _changed(before, _tree(root)) == []


def test_bookkeeping_never_reaches_the_map_file(stall):
    tab, root = stall
    _select(tab, 'Club_EventScript_Host')
    tab._on_save()
    saved = (root / 'data' / 'maps' / 'Stall' / 'map.json').read_text(
        encoding='utf-8')
    assert '_raw' not in saved


# ── 4. an edit lands in the file that owns the script, and only there ────

def test_a_list_edit_of_a_borrowed_script_is_saved_to_its_owner(stall):
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Mart_EventScript_Clerk')
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [MART_INC]
    text = after[MART_INC].decode('utf-8')
    assert MARK_LINE in text.split('Mart_EventScript_Clerk::')[1].split(
        'Mart_Items::')[0]
    # Everything else in the owning file is exactly as it was.
    for block in ('Mart_MapScripts::\n\t.byte 0\n',
                  'Mart_Items::\n\t.2byte ITEM_POTION\n\t.2byte ITEM_NONE\n'
                  '\trelease\n\tend\n',
                  'Mart_EventScript_Sign::\n'
                  '\tmsgbox Mart_Text_Sign, MSGBOX_SIGN\n\tend\n'):
        assert block in text


def test_a_raw_code_edit_of_a_borrowed_script_is_saved_to_its_owner(stall):
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Mart_EventScript_Clerk')
    raw = tab._render_event_raw(obj)
    new = raw.replace('\trelease\n', MARK_LINE + '\trelease\n', 1)
    assert tab._apply_raw_edit(obj, 'Mart_EventScript_Clerk', new)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [MART_INC], (
        'only the file that owns the script may change')
    assert MARK_LINE in after[MART_INC].decode('utf-8')


def test_a_raw_code_edit_does_not_copy_shared_dialogue_into_this_map(stall):
    """Applying ANY raw edit used to write every text the event prints into
    this map's text.inc: a second definition of labels the project already
    defines, which stops the build."""
    tab, root = stall
    obj = _select(tab, 'Mart_EventScript_Clerk')
    raw = tab._render_event_raw(obj)
    assert 'Text_MayIHelpYou::' in raw, 'the wording is listed for editing'
    new = raw.replace('\trelease\n', MARK_LINE + '\trelease\n', 1)
    assert tab._apply_raw_edit(obj, 'Mart_EventScript_Clerk', new)
    tab._on_save()
    own_text = (root / 'data' / 'maps' / 'Stall' / 'text.inc').read_text(
        encoding='utf-8')
    assert 'Text_MayIHelpYou' not in own_text
    assert 'Text_PleaseComeAgain' not in own_text


def test_rewording_shared_dialogue_in_raw_code_changes_its_own_file(stall):
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Mart_EventScript_Clerk')
    raw = tab._render_event_raw(obj)
    new = raw.replace('May I help you?', 'What will it be?')
    assert new != raw
    assert tab._apply_raw_edit(obj, 'Mart_EventScript_Clerk', new)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == ['data/text/poke_mart.inc']
    assert b'What will it be?' in after['data/text/poke_mart.inc']


def test_rewording_a_text_from_the_common_script_file_changes_that_file(
        stall):
    """Every clerk's goodbye line is defined in data/event_scripts.s. Typing
    new words for it must change it THERE, never define it a second time in
    this map."""
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Mart_EventScript_Clerk')
    raw = tab._render_event_raw(obj)
    head, sep, tail = raw.partition('Text_PleaseComeAgain::\n')
    assert sep, 'the text is listed for editing'
    first_line, _nl, rest = tail.partition('\n')
    assert '.string' in first_line
    new = head + sep + '    .string "See you!$"\n' + rest
    assert tab._apply_raw_edit(obj, 'Mart_EventScript_Clerk', new)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == ['data/event_scripts.s']
    assert b'See you!' in after['data/event_scripts.s']
    assert b'Common_EventScript_Nop::' in after['data/event_scripts.s']


@pytest.mark.parametrize('nth', [0, 1, 2])
def test_an_edit_made_through_any_of_several_events_is_kept(stall, nth):
    """Three signs share one script. Each holds its own copy from load, and
    the last event's copy used to win — so an edit made through the first or
    second sign was replaced by an untouched copy and silently dropped."""
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Mart_EventScript_Sign', nth)
    _insert_before_end(tab, obj, MARK)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [MART_INC], (
        f'the edit made through sign {nth + 1} never reached the file')
    assert MARK_LINE in after[MART_INC].decode('utf-8')


# ── 5. a Raw Page edit in another file is spliced in exactly as typed ────

def test_a_raw_page_edit_in_another_file_is_kept_exactly_as_typed(stall):
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Club_EventScript_Host')
    raw = tab._on_disk_text_of(obj)
    typed = raw.replace('\tsetflag  FLAG_0x003\n',
                        '\tsetflag  FLAG_0x003\n'
                        '   @ my   own   spacing\n' + MARK_LINE)
    assert typed != raw
    assert tab._apply_raw_edit(obj, 'Club_EventScript_Host', typed)
    assert MARK_LINE in tab._raw_view.toPlainText(), 'shown before saving'
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [CLUB_INC]
    expected = CLUB.replace('\tsetflag  FLAG_0x003\n',
                            '\tsetflag  FLAG_0x003\n'
                            '   @ my   own   spacing\n' + MARK_LINE)
    assert after[CLUB_INC].decode('utf-8') == expected, (
        'one block changed, as typed; every other byte of the file stays')
    # ...and the save's own reload shows it again.
    again = _select(tab, 'Club_EventScript_Host')
    assert again.get('_raw_mode')
    assert MARK_LINE in tab._raw_view.toPlainText()


def test_a_script_that_carries_its_own_strings_can_be_edited(stall, boxes):
    """A block that opens with commands and later reaches .string lines is a
    script. Reading it as "text" threw the script away and refused the edit
    with "Main Label Missing"."""
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Club_EventScript_Woman')
    raw = tab._on_disk_text_of(obj)
    typed = raw.replace('\tmsgbox Club_Text_Welcome\n',
                        '\tmsgbox Club_Text_Welcome\n' + MARK_LINE)
    boxes.clear()
    assert tab._apply_raw_edit(obj, 'Club_EventScript_Woman', typed), boxes
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [CLUB_INC]
    assert after[CLUB_INC].decode('utf-8') == CLUB.replace(
        '\tmsgbox Club_Text_Welcome\n',
        '\tmsgbox Club_Text_Welcome\n' + MARK_LINE)


def test_a_block_in_another_file_is_never_pruned_from_here(stall, boxes):
    """Cutting a block out of the raw text does not delete it from a file
    other maps build from — and the user is told so before applying."""
    tab, root = stall
    obj = _select(tab, 'Club_EventScript_Host')
    raw = tab._on_disk_text_of(obj)
    cut = raw.split('Club_EventScript_Host_Done::')[0].replace(
        'Club_EventScript_Host_Done', 'Common_EventScript_Nop')
    boxes.clear()
    assert tab._apply_raw_edit(obj, 'Club_EventScript_Host', cut)
    asked = [b for b in boxes if b[0] == 'question']
    assert asked and CLUB_INC in asked[0][1], asked
    tab._on_save()
    text = (root / CLUB_INC).read_text(encoding='utf-8')
    assert ('Club_EventScript_Host_Done::\n\trelease\n\tend\n' in text), (
        'the block was removed from a file this map does not own')


def test_a_new_block_typed_into_a_borrowed_script_goes_beside_it(stall):
    tab, root = stall
    before = _tree(root)
    obj = _select(tab, 'Club_EventScript_Host')
    raw = tab._on_disk_text_of(obj)
    typed = (raw.replace('\tsetflag  FLAG_0x003\n',
                         '\tsetflag  FLAG_0x003\n'
                         '\tcall Club_EventScript_Host_Extra\n')
             + '\nClub_EventScript_Host_Extra::\n' + MARK_LINE + '\treturn\n')
    assert tab._apply_raw_edit(obj, 'Club_EventScript_Host', typed)
    tab._on_save()
    after = _tree(root)
    assert _changed(before, after) == [CLUB_INC], (
        'a new block of a borrowed script belongs in that script\'s file')
    assert 'Club_EventScript_Host_Extra::' in after[CLUB_INC].decode('utf-8')
    again = _select(tab, 'Club_EventScript_Host')
    assert 'Club_EventScript_Host_Extra::' in tab._raw_view.toPlainText()
    assert again.get('_raw_mode')


# ── 6. changing one block keeps the rest of the file's line endings ──────

@pytest.mark.parametrize('newline', ['\n', '\r\n'])
@pytest.mark.parametrize('script,path', [
    ('Mart_EventScript_Clerk', MART_INC),      # re-rendered block
    ('Club_EventScript_Host', CLUB_INC),       # spliced Raw Page block
])
def test_one_edit_does_not_convert_the_files_line_endings(
        qapp, tmp_path, boxes, newline, script, path):
    d = _project(tmp_path, newline)
    tab = _open(tmp_path, d)
    obj = _select(tab, script)
    if obj.get('_raw_mode'):
        raw = tab._on_disk_text_of(obj)
        assert tab._apply_raw_edit(
            obj, script, raw.replace('\trelease\n',
                                     MARK_LINE + '\trelease\n', 1))
    else:
        _insert_before_end(tab, obj, MARK)
    tab._on_save()
    data = (tmp_path / path).read_bytes()
    assert b'VAR_0x8004, 77' in data, 'fixture: the edit must have landed'
    crlf = data.count(b'\r\n')
    assert crlf == (data.count(b'\n') if newline == '\r\n' else 0), (
        'changing one script rewrote the line endings of the whole file')


# ── 7. the raw-text parser: text block or script block ───────────────────

def test_a_block_opening_with_commands_is_a_script_even_with_strings():
    scripts, texts, _ = parse_raw_script_text(
        'Club_EventScript_Woman::\n'
        '\tmsgbox Club_Text_Welcome\n'
        '\tend\n'
        '\n'
        'Club_Text_Welcome:\n'
        '\t.string "Welcome!$"\n', {})
    assert 'Club_EventScript_Woman' in scripts
    assert 'Club_EventScript_Woman' not in texts


def test_a_block_opening_with_its_string_is_still_text():
    scripts, texts, _ = parse_raw_script_text(
        'Stall_EventScript_Man::\n'
        '\tmsgbox Stall_Text_Hello\n'
        '\tend\n'
        '\n'
        '@ ==== Text ====\n'
        '\n'
        'Stall_Text_Hello::\n'
        '    @ a comment first\n'
        '    .string "Hello!\\n"\n'
        '    .string "Again.$"\n', {})
    assert list(scripts) == ['Stall_EventScript_Man']
    assert texts == {'Stall_Text_Hello': 'Hello!\nAgain.$'}


# ── 8. the real thing: vanilla events that used to show an empty box ─────

_VANILLA = os.environ.get(
    'EVENTIDE_VANILLA_ROOT', r'C:\GBA\READONLYREFERENCE\pokefirered')

requires_vanilla = pytest.mark.skipif(
    not os.path.isdir(os.path.join(_VANILLA, 'data', 'maps')),
    reason='needs the vanilla FireRed reference tree')


# `vanilla_mirror` (a private copy of the reference) comes from conftest.py.


@requires_vanilla
@pytest.mark.parametrize('map_name,script', [
    ('TrainerTower_2F', 'TrainerTower_EventScript_Owner'),
    ('CeruleanCity', 'CeruleanCity_BikeShop_EventScript_Bicycle'),
    ('SixIsland_DottedHole_B1F',
     'SixIsland_DottedHole_B1F_EventScript_BrailleUp'),
    ('MtEmber_RubyPath_B5F', 'MtEmber_RubyPath_B5F_EventScript_Ruby'),
    ('PewterCity_PokemonCenter_1F', 'MysteryEventClub_EventScript_Woman'),
])
def test_vanilla_events_that_showed_an_empty_box(qapp, boxes, vanilla_mirror,
                                                 map_name, script):
    before = _tree(vanilla_mirror)
    tab = _open(vanilla_mirror, vanilla_mirror / 'data' / 'maps' / map_name)
    obj = _select(tab, script)
    raw = tab._render_event_raw(obj)
    assert raw and f'{script}::' in raw, 'Edit Raw Code had nothing to show'
    if obj.get('_raw_mode'):
        assert f'{script}::' in tab._raw_view.toPlainText()
    # ...and looking at it, then saving, changes nothing anywhere.
    tab._on_save()
    assert _changed(before, _tree(vanilla_mirror)) == []
