"""
Event Editor tab — visual script editor for pokefirered maps.

Loads ALL event types from map.json — object_events (NPCs),
coord_events (triggers), bg_events (signs/hidden items), and
map_scripts (on-transition/on-frame scripts from scripts.inc).
Provides per-command editing with specialized widgets, modeled after
RPG Maker XP's event editor: RMXP-style text list display,
double-click edit dialogs, 3-page command selector, searchable
constant pickers, and specialized parameter dialogs for every
command type.

Architecture:
  - ConstantsManager provides all dropdown data (items, species, etc.)
  - ConstantPicker / MapPicker are reusable searchable combo widgets
  - Each command type has its own _CommandWidget subclass with to_tuple()
  - Commands display as RMXP-style @> text list in a QListWidget
  - Double-click opens a _CommandEditDialog wrapping the _CommandWidget
  - Sub-labels reachable via goto/call become tabs (like RMXP pages)
  - Save writes back scripts.inc, text.inc, and map.json
"""

import os
import json
import logging
import re
from pathlib import Path
from collections import OrderedDict

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap, QColor, QKeySequence, QAction
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QScrollArea,
    QTreeWidget, QTreeWidgetItem, QComboBox, QPushButton,
    QGroupBox, QLabel, QLineEdit, QSpinBox, QTabWidget,
    QCheckBox, QPlainTextEdit, QSlider, QCompleter,
    QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QMessageBox, QInputDialog,
    QListWidget, QListWidgetItem, QAbstractItemView,
    QMenu, QStackedWidget,
)


# ---------------------------------------------------------------------------
# File logger — writes to porysuite/eventide.log
#
# The Log panel inside the window is not a usable place to report a diagnostic:
# the person who hits a bug is not necessarily looking at it, and cannot be
# asked to find it. A file can be opened afterwards, and sent. Same shape as
# the Sound Editor's logger, including the reasons for them: appended rather
# than overwritten, because importing this module (the test suite, a second
# window) would otherwise wipe the running app's log, and capped at 2 MB with
# one previous file kept.
# ---------------------------------------------------------------------------

_log = logging.getLogger("EVENTide.EventEditor")
_log.setLevel(logging.DEBUG)
from core.app_info import state_path
_log_path = state_path("eventide.log")
try:
    from logging.handlers import RotatingFileHandler as _RFH
    if not any(getattr(h, 'baseFilename', None) == _log_path
               for h in _log.handlers):
        _efh = _RFH(_log_path, mode="a", maxBytes=2_000_000, backupCount=1,
                    encoding="utf-8")
        _efh.setFormatter(
            logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))
        _log.addHandler(_efh)
except Exception:
    # A log file that cannot be opened (read-only folder, no permission) must
    # not stop the editor from running.
    pass

from eventide.backend.constants_manager import ConstantsManager
from eventide.backend import var_flag_manager
from eventide.ui.widgets import (ConstantPicker, MapPicker, SpritePreview,
                                 ValuePicker)
from ui.custom_widgets.scroll_guard import install_scroll_guard_recursive
from ui.custom_widgets.reorderable_list import (
    ReorderableListWidget, move_list_rows, reorder_rows)


# ── "No script" sentinels ───────────────────────────────────────────────────
# In pokefirered an event's script pointer of NULL / 0 / 0x0 all mean the SAME
# thing: no script. NULL is the C null pointer — a RESERVED symbol — so treating
# it as a script NAME and emitting a `NULL::` label breaks the build ("symbol
# NULL is already defined"), and generating a `NULL_Text` alongside. These must
# all be recognised as "no script" everywhere so EVENTide never writes a block
# for one, and so the New Script / rename flows offer to give the event a REAL
# script instead of operating on the sentinel.
_NO_SCRIPT_SENTINELS = frozenset({'', '0', '0x0', '0x00', 'null'})


def _is_no_script(script) -> bool:
    """True if *script* is a null / no-script pointer (NULL, 0, 0x0, empty)."""
    return str(script or '').strip().lower() in _NO_SCRIPT_SENTINELS


# A leftover script/text block whose LABEL is a no-script sentinel — e.g.
# `NULL::` or `NULL_Text::`. These are invalid stubs a prior bug wrote (before
# NULL was recognised as "no script"); `NULL::` is a reserved-symbol hard build
# break. Only the EXACT sentinel names match (NULL / 0 / 0x0 / 0x00, optionally
# `_Text`), so a real label like `NULL_Something::` is never touched.
_SENTINEL_BLOCK_LABEL_RE = re.compile(
    r'^\s*(?:NULL|0|0x0|0x00)(?:_Text)?::\s*$', re.IGNORECASE)


def _strip_sentinel_blocks(path) -> bool:
    """Remove any `NULL::` / `NULL_Text::` (or 0/0x0 equivalent) label block from
    an .inc file so a build isn't broken by a reserved-symbol label. A block runs
    from its label line up to the next `label::` (or EOF). Returns True if the
    file changed."""
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return False
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    changed = False
    _next_label = re.compile(r'^\w+::')
    while i < len(lines):
        if _SENTINEL_BLOCK_LABEL_RE.match(lines[i]):
            changed = True
            i += 1
            # Skip the block body (and trailing blanks) up to the next label.
            while i < len(lines) and not _next_label.match(lines[i]):
                i += 1
        else:
            out.append(lines[i])
            i += 1
    if changed:
        result = re.sub(r'\n{3,}', '\n\n', ''.join(out))
        try:
            from eventide.backend.eventide_utils import write_file_atomically
            # newline='' keeps the file's own line endings (the old plain
            # write_text translated every line to CRLF on Windows) and the
            # atomic swap means a failure can't leave a half-written file.
            write_file_atomically(path, result, newline='')
        except OSError:
            return False
    return changed


def _find_sentinel_blocks(path) -> list[str]:
    """Detection-only twin of ``_strip_sentinel_blocks``: the sentinel label
    names (without ``::``) found in the file, in order, without writing."""
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return []
    found: list[str] = []
    for line in text.splitlines():
        if _SENTINEL_BLOCK_LABEL_RE.match(line):
            found.append(line.strip().rstrip(':'))
    return found


def _strip_label_blocks(path, labels) -> int:
    """Remove the `<label>::` block for each label in *labels* from an .inc file
    (from its label line through the next `<word>::` label or EOF). Used to
    delete an event's script + its sub-labels when the event is deleted. Returns
    the number of blocks removed."""
    labels = {l for l in (labels or ()) if l}
    if not labels:
        return 0
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return 0
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    removed = 0
    label_re = re.compile(r'^(\w+)::')
    while i < len(lines):
        m = label_re.match(lines[i])
        if m and m.group(1) in labels:
            removed += 1
            i += 1
            while i < len(lines) and not label_re.match(lines[i]):
                i += 1
        else:
            out.append(lines[i])
            i += 1
    if removed:
        result = re.sub(r'\n{3,}', '\n\n', ''.join(out))
        try:
            from eventide.backend.eventide_utils import write_file_atomically
            # newline='' keeps the file's own line endings (the old plain
            # write_text CRLF'd every line of scripts.inc after a delete)
            # and the atomic swap means a mid-write failure can't leave a
            # half-stripped file behind a swallowed exception.
            write_file_atomically(path, result, newline='')
        except OSError:
            return 0
    return removed


def _labels_referenced_in_project(root, labels) -> set:
    """Which of *labels* is still referred to by something on disk.

    Finding 0j. A label is "still used" when it appears anywhere in the
    project OTHER than as its own definition line — a `map.json` script field,
    a `goto`/`call` in another script, a trainer battle, anything.

    Deliberately broad. Over-reporting a reference only leaves a harmless
    orphan block behind; under-reporting one deletes a definition something
    still points at, and the project stops linking. Those two errors are not
    equally bad, so this leans to keeping.
    """
    wanted = {l for l in (labels or ()) if l}
    if not wanted or root is None:
        return set()
    found: set = set()
    definition = re.compile(r'^\s*(\w+)::')
    root = Path(root)
    for sub in ('data', 'src', 'include'):
        base = root / sub
        if not base.is_dir():
            continue
        for path in base.rglob('*'):
            if not path.is_file() or path.suffix.lower() not in (
                    '.inc', '.s', '.json', '.c', '.h', '.pory'):
                continue
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            for label in wanted - found:
                if label not in text:
                    continue
                # Ignore the label's OWN definition lines; anything else is a
                # reference that would dangle if the block were removed.
                for line in text.splitlines():
                    if label not in line:
                        continue
                    m = definition.match(line)
                    if m and m.group(1) == label:
                        continue
                    found.add(label)
                    break
            if found == wanted:
                return found
    return found


def _label_reference_sites(root, labels, exclude_dir=None,
                           max_sites=12) -> dict:
    """Where each of *labels* is referenced on disk: {label: [places]}.

    The locations-collecting sibling of ``_labels_referenced_in_project``,
    for telling the USER who else uses a script (cross-map shared-script
    warnings) rather than merely whether anyone does. Files inside
    *exclude_dir* (normally the open map's folder) are skipped — the
    caller already knows about this map. Each place reads like
    ``Route22 (scripts.inc)``. Same definition-line rule as the sibling.
    """
    wanted = {l for l in (labels or ()) if l}
    if not wanted or root is None:
        return {}
    found: dict = {}
    definition = re.compile(r'^\s*(\w+)::')
    root = Path(root)
    exclude_dir = Path(exclude_dir).resolve() if exclude_dir else None
    for sub in ('data', 'src', 'include'):
        base = root / sub
        if not base.is_dir():
            continue
        for path in base.rglob('*'):
            if not path.is_file() or path.suffix.lower() not in (
                    '.inc', '.s', '.json', '.c', '.h', '.pory'):
                continue
            if exclude_dir is not None:
                try:
                    if exclude_dir in path.resolve().parents:
                        continue
                except OSError:
                    pass
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            for label in wanted:
                if label not in text:
                    continue
                sites = found.setdefault(label, [])
                if len(sites) >= max_sites:
                    continue
                for line in text.splitlines():
                    if label not in line:
                        continue
                    m = definition.match(line)
                    if m and m.group(1) == label:
                        continue
                    try:
                        rel = path.relative_to(root).as_posix()
                    except ValueError:
                        rel = path.name
                    if '/maps/' in rel:
                        tail = rel.split('/maps/', 1)[1]
                        map_name, _, fname = tail.partition('/')
                        place = f'{map_name} ({fname})'
                    else:
                        place = rel
                    if place not in sites:
                        sites.append(place)
                    break
    return {k: v for k, v in found.items() if v}


# ── Sound Editor integration callbacks (set by unified_mainwindow) ──────────
# These let the playbgm/playse/playfanfare widgets talk to the Sound Editor
# without threading parent refs through dozens of constructors.
_preview_song_cb = None      # Callable[[str], bool] — constant -> play it
_open_in_sound_editor_cb = None  # Callable[[str], None] — constant -> switch page
_stop_preview_cb = None      # Callable[[], None] — stop any playing preview
_open_ow_sprite_cb = None    # Callable[[str], None] — gfx_const -> select in OW Graphics tab
_open_label_manager_cb = None  # Callable[[str|None, bool], None] — (kind, new) -> switch to Variables & Flags page


# ═════════════════════════════════════════════════════════════════════════════
# Base command widget
# ═════════════════════════════════════════════════════════════════════════════

# Category colors for command header bars (RPG Maker-style visual grouping)
_CATEGORY_COLORS = {
    'dialogue':  '#2980b9',   # Blue — messages, text
    'flag_var':  '#8e44ad',   # Purple — flags, variables, conditions
    'flow':      '#c0392b',   # Red — goto, call, end, return, conditionals
    'movement':  '#8b2252',   # Maroon — warps, NPC control, movement (RMXP style)
    'sound':     '#d35400',   # Orange — audio, music, fanfares
    'screen':    '#16a085',   # Teal — weather, fade, flash, effects
    'battle':    '#e74c3c',   # Bright red — trainer/wild battles
    'pokemon':   '#f39c12',   # Gold — give mon, moves, party checks
    'item':      '#2ecc71',   # Lime — items, money, coins
    'system':    '#7f8c8d',   # Gray — misc, respawn, buffers
    'generic':   '#95a5a6',   # Light gray — unknown/fallback
}

# ── Module-level context for widgets ────────────────────────────────────────
# Populated by EventEditorTab when a map is loaded, so widgets can offer
# dropdowns of objects/labels from the current map without dependency injection.
_SCRIPT_LABELS: list[str] = []     # All script labels in the current file
_OBJECT_LOCAL_IDS: list[str] = []  # Local IDs from current map's object_events
# Same objects, paired with a label saying who each one is, so the command
# dialogs can offer "Joe — Man" instead of a bare "LOCALID_PEWTER_JOE".
_OBJECT_CHOICES: list[tuple[str, str]] = []
_PROJECT_ROOT: str = ''            # Game tree root — read for the project's own
                                   # macro definitions, so a command cannot be
                                   # saved with a required parameter empty.
_MOVEMENT_LABELS: list[str] = []   # Movement labels from the current script file
_ALL_SCRIPTS: dict[str, list] = {} # label → [cmd_tuples] for movement step lookup
_CURRENT_PAGES: list[dict] = []    # Current object's pages — for setflag→page linking

# Set by the editor tab so command widgets built inside a modal dialog can ask
# it for a spare flag. A widget has no parent pointer back to the tab — the
# dialog owns it — and threading one through every widget constructor to serve
# one button would be worse than a single module-level hook, which is the same
# shape as _CURRENT_PAGES and _DIALOG_CONTEXT above.
_FIND_UNUSED_FLAG_CB = None
# Same shape for variables: Callable[[], str] returning a free lasting
# variable or '' (the tab's _claim_free_variable, registered beside the flag
# hook). One rule for every place that hands out variables.
_FIND_UNUSED_VAR_CB = None

# ── Display name resolution ─────────────────────────────────────────────────
# Populated by EventEditorTab.set_display_names() when the unified window
# passes in the shared data layer.  Used by _stringize() and color coding.
#
# Each dict maps a raw constant (e.g. "TRAINER_BROCK") to its display name
# (e.g. "Gym Leader Brock").  If a constant isn't in any dict, _stringize
# falls back to auto-generated names (strip prefix, title-case).
_DISPLAY_NAMES: dict[str, str] = {}   # Combined lookup: any constant → display name
_DISPLAY_TYPES: dict[str, str] = {}   # constant → type tag ('trainer','item','species','move','flag','var')
_LABEL_MANAGER_LABELS: dict[str, str] = {}  # flag/var constant → user-set label from Label Manager


def _set_display_data(species: list[tuple], items: list[tuple],
                      moves: list[tuple], trainers: dict,
                      labels: dict[str, dict] | None = None):
    """Populate module-level display name dicts from shared data.

    Called by EventEditorTab when project data is available.
    Each list is [(constant, display_name), ...].
    trainers is {constant: {trainerClass, trainerName, ...}}.
    labels is {constant: {label, notes}} from the Label Manager.
    """
    global _DISPLAY_NAMES, _DISPLAY_TYPES, _LABEL_MANAGER_LABELS
    _DISPLAY_NAMES = {}
    _DISPLAY_TYPES = {}
    _LABEL_MANAGER_LABELS = {}

    for const, name in species:
        if const != "SPECIES_NONE":
            _DISPLAY_NAMES[const] = name
            _DISPLAY_TYPES[const] = 'species'

    for const, name in items:
        if const != "ITEM_NONE":
            _DISPLAY_NAMES[const] = name
            _DISPLAY_TYPES[const] = 'item'

    for const, name in moves:
        if const != "MOVE_NONE":
            _DISPLAY_NAMES[const] = name
            _DISPLAY_TYPES[const] = 'move'

    # Trainers: build "Class Name" display string
    for const, data in trainers.items():
        cls_name = ""
        tr_name = ""
        if isinstance(data, dict):
            # Extract trainer name from _("NAME") format
            raw_name = data.get('trainerName', '')
            m = re.search(r'_\(\s*"([^"]*)"\s*\)', raw_name)
            if m:
                tr_name = m.group(1).title()
            else:
                tr_name = raw_name.title() if raw_name else ''
            # Extract class display name
            cls_name = data.get('trainerClassName', '')
            if not cls_name:
                cls_name = data.get('trainerClass', '')
                if cls_name:
                    # Strip TRAINER_CLASS_ prefix and title-case
                    cls_name = cls_name.replace('TRAINER_CLASS_', '').replace('_', ' ').title()
        if cls_name and tr_name:
            _DISPLAY_NAMES[const] = f"{cls_name} {tr_name}"
        elif tr_name:
            _DISPLAY_NAMES[const] = tr_name
        elif cls_name:
            _DISPLAY_NAMES[const] = cls_name
        else:
            # Fallback: strip TRAINER_ prefix and title-case
            _DISPLAY_NAMES[const] = const.replace('TRAINER_', '').replace('_', ' ').title()
        _DISPLAY_TYPES[const] = 'trainer'

    # Label Manager labels for flags/vars
    if labels:
        for const, entry in labels.items():
            label_text = entry.get('label', '').strip()
            if label_text:
                _LABEL_MANAGER_LABELS[const] = label_text

    # Register flag/var types (even without labels, so color coding works)
    for flag in ConstantsManager.FLAGS:
        _DISPLAY_TYPES[flag] = 'flag'
    for var in ConstantsManager.VARS:
        _DISPLAY_TYPES[var] = 'var'
    # Also register any labeled constants that might not be in the filtered lists
    if labels:
        for const in labels:
            if const.startswith('FLAG_') and const not in _DISPLAY_TYPES:
                _DISPLAY_TYPES[const] = 'flag'
            elif const.startswith('VAR_') and const not in _DISPLAY_TYPES:
                _DISPLAY_TYPES[const] = 'var'

    # Dropdowns show the same names the command list does. Without this, the
    # list says the project's real item name while the picker derives one from
    # the constant's spelling — two names for one thing, and the derived one
    # is whatever the constant was called before the project renamed the item.
    from eventide.ui import widgets as _w
    _w.set_pretty_names(_DISPLAY_NAMES)


def _two_args(cmd_tuple: tuple) -> tuple:
    """The first two arguments of a command, whichever shape it arrived in.

    Commands reach the UI two ways: the parser and most widgets emit the whole
    argument list as one comma-joined string, ``('setvar', 'VAR_X, 3')``, while
    some callers build one element per argument, ``('setvar', 'VAR_X', '3')``.
    Reading ``cmd_tuple[1]`` and ``cmd_tuple[2]`` blindly puts the entire
    string in the first field and leaves the second empty, so the line renders
    as ``Set Variable: [0X8004, Great Ball] =`` — both arguments crammed into
    the variable slot, nothing after the equals sign.

    Returns ``(first, second)``, both stripped, second ``''`` when absent.
    """
    if len(cmd_tuple) > 2:
        return str(cmd_tuple[1]).strip(), str(cmd_tuple[2]).strip()
    raw = str(cmd_tuple[1]) if len(cmd_tuple) > 1 else ''
    first, _, second = raw.partition(',')
    return first.strip(), second.strip()


def _smart_title(text: str) -> str:
    """Title-case a constant's tail without capitalising after a digit.

    ``str.title()`` turns ``0x8004`` into ``0X8004``, which shows up on every
    VAR_0x80xx the editor displays.
    """
    return re.sub(r"(?<![0-9A-Za-z])[A-Za-z]+",
                  lambda m: m.group(0).capitalize(), text)


def _resolve_name(const: str) -> str:
    """Get the best display name for a constant.

    Priority:
    1. Label Manager label (flags/vars only)
    2. Shared data display name (trainers/items/species/moves)
    3. Auto-generated from constant name (strip prefix, title-case)
    """
    # Label Manager labels take priority for flags/vars
    if const in _LABEL_MANAGER_LABELS:
        return _LABEL_MANAGER_LABELS[const]
    # Rich display name from project data
    if const in _DISPLAY_NAMES:
        return _DISPLAY_NAMES[const]
    # Auto-generate: strip known prefixes and title-case
    for prefix in ('FLAG_', 'VAR_', 'TRAINER_', 'ITEM_', 'SPECIES_', 'MOVE_',
                   'SE_', 'MUS_', 'WEATHER_', 'OBJ_EVENT_GFX_'):
        if const.startswith(prefix):
            return _smart_title(const[len(prefix):].replace('_', ' '))
    return const


def _const_type(const: str) -> str:
    """Return the type tag for a constant ('trainer','item','flag', etc.).

    Falls back to prefix-based detection so that FLAG_TEMP_*, VAR_TEMP_*,
    and other constants excluded from ConstantsManager still get colored.
    """
    t = _DISPLAY_TYPES.get(const, '')
    if t:
        return t
    # Prefix fallback — everything FLAG_ is a flag, everything VAR_ is a var
    if const.startswith('FLAG_'):
        return 'flag'
    if const.startswith('VAR_'):
        return 'var'
    if const.startswith('TRAINER_'):
        return 'trainer'
    if const.startswith('ITEM_'):
        return 'item'
    if const.startswith('SPECIES_'):
        return 'species'
    if const.startswith('MOVE_'):
        return 'move'
    return ''


# ── Color coding for command list items ─────────────────────────────────────
# Default colors per constant type.  Overridable from Settings > Event Colors.
_TYPE_DISPLAY_COLORS: dict[str, str] = {
    'flag':    '#2ecc71',   # Green
    'var':     '#3498db',   # Blue
    'trainer': '#e74c3c',   # Red
    'item':    '#f39c12',   # Gold/amber
    'species': '#9b59b6',   # Purple
    'move':    '#1abc9c',   # Teal
}


_EVENT_TOOLTIPS_ENABLED: bool = True


def _load_color_settings():
    """Load custom colors and tooltip preference from settings.ini."""
    global _EVENT_TOOLTIPS_ENABLED
    try:
        from app_info import get_settings_path
        from PyQt6.QtCore import QSettings
        settings = QSettings(get_settings_path(), QSettings.Format.IniFormat)

        # Tooltip toggle
        _EVENT_TOOLTIPS_ENABLED = bool(
            settings.value("editor/event_tooltips", True, type=bool))

        # Constant type colors
        for key in list(_TYPE_DISPLAY_COLORS.keys()):
            saved = settings.value(f"event_colors/{key}", '')
            if saved:
                _TYPE_DISPLAY_COLORS[key] = saved

        # Category colors
        cat_keys = {
            'dialogue': 'dialogue', 'flag_var': 'flag_var',
            'flow': 'flow', 'movement': 'movement',
            'sound': 'sound', 'screen': 'screen',
            'battle': 'battle', 'pokemon': 'pokemon',
            'item_cmd': 'item', 'system': 'system',
        }
        for settings_key, cat_key in cat_keys.items():
            saved = settings.value(f"event_cat_colors/{settings_key}", '')
            if saved and cat_key in _CATEGORY_COLORS:
                _CATEGORY_COLORS[cat_key] = saved
    except Exception:
        pass  # Settings file may not exist yet


def _tt(tip: str) -> str:
    """Return *tip* if event tooltips are enabled, else empty string.

    At construction time this gates whether a tooltip is set at all.
    After construction, ``reload_tooltip_setting()`` on the editor tab
    can toggle tooltips on/off without restarting.
    """
    return tip if _EVENT_TOOLTIPS_ENABLED else ''


def _apply_tooltip_visibility(root_widget, enabled: bool):
    """Walk *root_widget*'s children, hiding or restoring help tooltips.

    Tooltips that were set via ``_tt()`` are toggled.  Position-override
    tooltips (set dynamically at runtime with no ``_orig_tip`` property)
    are left untouched.
    """
    from PyQt6.QtWidgets import QWidget  # local to avoid circular at module level
    for child in root_widget.findChildren(QWidget):
        tip = child.toolTip()
        stored = child.property('_orig_tip')
        if not enabled:
            # Stash the current tip and clear it
            if tip and stored is None:
                child.setProperty('_orig_tip', tip)
                child.setToolTip('')
        else:
            # Restore previously stashed tip
            if stored:
                child.setToolTip(stored)
                child.setProperty('_orig_tip', None)


# Load on import
_load_color_settings()


def _primary_const_in_cmd(cmd_tuple: tuple) -> str:
    """Extract the primary constant referenced by a command tuple.

    Returns the raw constant name (e.g. 'FLAG_GOT_STARTER', 'TRAINER_BROCK')
    or '' if no recognizable constant is found.
    """
    if not cmd_tuple or len(cmd_tuple) < 2:
        return ''
    cmd = cmd_tuple[0]
    arg1 = cmd_tuple[1] if len(cmd_tuple) > 1 else ''

    # Flags
    if cmd in ('setflag', 'clearflag', 'checkflag'):
        return str(arg1)
    # Vars
    if cmd in ('setvar', 'addvar', 'subvar', 'compare_var_to_value'):
        return str(arg1)
    # Conditionals — flag or var in arg1
    if cmd in ('goto_if_set', 'goto_if_unset', 'call_if_set', 'call_if_unset'):
        return str(arg1)
    if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt', 'goto_if_ge',
               'goto_if_le', 'goto_if_gt', 'call_if_eq', 'call_if_ne',
               'call_if_lt', 'call_if_ge'):
        return str(arg1)
    # Trainer battles — trainer const is first part of comma-separated args
    if cmd in ('trainerbattle', 'trainerbattle_single', 'trainerbattle_no_intro',
               'trainerbattle_earlyrival', 'trainerbattle_double',
               'trainerbattle_rematch', 'trainerbattle_rematch_double'):
        parts = [p.strip() for p in str(arg1).split(',')]
        return parts[0] if parts else ''
    # Wild battle — species
    if cmd == 'wildbattle':
        return str(arg1)
    # Give pokemon — species in first comma part
    if cmd == 'givemon':
        parts = [p.strip() for p in str(arg1).split(',')]
        return parts[0] if parts else ''
    # Items
    if cmd in ('finditem', 'additem', 'giveitem', 'removeitem',
               'checkitem', 'checkitemspace'):
        parts = [p.strip() for p in str(arg1).split(',')]
        return parts[0] if parts else ''
    # Play cry — species
    if cmd == 'playmoncry':
        parts = [p.strip() for p in str(arg1).split(',')]
        return parts[0] if parts else ''
    return ''


def _apply_cmd_color(item: QListWidgetItem, cmd_tuple: tuple):
    """Apply color coding to a list item based on its command type.

    RMXP-style: specific functional commands get their category color,
    plain structural stuff (text, choices, branches) stays default.

    Colored categories (each customisable in Settings → Event Colors):
      - Flow navigation (goto, call) + conditionals
      - Movement block (Set Move Route + steps) — maroon
      - Flag/switch control (setflag, setvar, etc.)
      - Item commands (additem, finditem, pokemart, money, coins)
      - Sound (playbgm, playse, fanfares)
      - Screen effects (fadescreen, weather, delay)
      - Battles (trainerbattle, wildbattle)
      - Pokemon (givemon, giveegg, party checks)
      - Label markers (structural separators)
    Plain (no color): dialogue/text, choices, end/return, lock/release,
      system/buffer commands, and anything else.
    """
    if not cmd_tuple:
        return
    cmd = cmd_tuple[0] if cmd_tuple else ''

    # Label markers — bold orange separator for inline sub-labels
    if cmd == '_label_marker':
        item.setForeground(QColor('#f39c12'))
        return

    # Yes/No branch structure — a calm blue so the block reads at a glance
    if cmd in ('choice_yesno', 'when_yes', 'when_no', 'branch_end'):
        item.setForeground(QColor('#4aa3df'))
        return

    # Flow navigation (RMXP: Jump to Label, Label)
    if cmd in ('goto', 'call'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('flow', '#c0392b')))
        return
    if cmd.startswith(('goto_if_', 'call_if_')):
        item.setForeground(QColor('#e8a838'))
        return

    # Movement block — maroon (RMXP: Set Move Route)
    if cmd in ('applymovement', 'applymovementat'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('movement', '#8b2252')))
        return

    # Flag/switch control (RMXP: Control Switches / Control Variables)
    if cmd in ('setflag', 'clearflag', 'checkflag', 'setvar', 'addvar',
               'subvar', 'copyvar', 'setworldmapflag',
               'compare_var_to_value', 'compare_var_to_var'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('flag_var', '#8e44ad')))
        return

    # Item commands (RMXP: Change Items)
    if cmd in ('additem', 'removeitem', 'checkitem', 'checkitemspace',
               'finditem', 'giveitem', 'givepcitem',
               'addmoney', 'removemoney', 'checkmoney',
               'addcoins', 'removecoins', 'checkcoins', 'showcoins', 'hidecoins',
               'pokemart', 'pokemartdecor'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('item', '#2ecc71')))
        return

    # Sound — audio, music, fanfares
    if cmd in ('playse', 'waitse', 'playfanfare', 'waitfanfare', 'playbgm',
               'fadeoutbgm', 'fadeinbgm', 'fadedefaultbgm', 'savebgm',
               'playmoncry', 'waitmoncry', 'stopbgm'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('sound', '#d35400')))
        return

    # Screen effects — visual, weather, timing
    if cmd in ('fadescreen', 'fadescreenspeed', 'setflashlevel', 'animateflash',
               'setweather', 'doweather', 'resetweather', 'delay',
               'dofieldeffect', 'waitfieldeffect',
               'setanimation', 'createsprite', 'waitstate',
               'showmoneybox', 'hidemoneybox', 'updatemoneybox'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('screen', '#16a085')))
        return

    # Battles — trainer and wild
    if cmd in ('trainerbattle', 'trainerbattle_single', 'trainerbattle_no_intro',
               'trainerbattle_earlyrival', 'trainerbattle_double',
               'trainerbattle_rematch', 'trainerbattle_rematch_double',
               'wildbattle', 'setwildbattle', 'dowildbattle',
               'dotrainerbattle'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('battle', '#e74c3c')))
        return

    # Pokemon — party, species, moves
    if cmd in ('givemon', 'giveegg', 'setmonmove', 'checkpartymove',
               'getpartysize', 'checkplayergender', 'showmonpic', 'hidemonpic',
               'bufferspeciesname', 'healplayerteam', 'checkattack',
               'bufferpokemon', 'bufferpartymon'):
        item.setForeground(QColor(_CATEGORY_COLORS.get('pokemon', '#f39c12')))
        return

    # Color by primary constant type (FLAG_*, VAR_*, TRAINER_*, etc.)
    # Catches commands not in a category above but referencing a known constant
    primary = _primary_const_in_cmd(cmd_tuple)
    if primary:
        ctype = _const_type(primary)
        color = _TYPE_DISPLAY_COLORS.get(ctype, '')
        if color:
            item.setForeground(QColor(color))


def _category_for_cmd(cmd: str) -> str:
    """Return the category key for a command name."""
    if cmd in ('message', 'msgbox', 'yesnobox', 'multichoice', 'multichoicedefault',
               'multichoicegrid', 'waitmessage', 'closemessage', 'waitbuttonpress',
               'textcolor', 'signmsg', 'normalmsg'):
        return 'dialogue'
    if cmd in ('setflag', 'clearflag', 'checkflag', 'setvar', 'addvar', 'subvar',
               'copyvar', 'compare_var_to_value', 'compare_var_to_var',
               'setworldmapflag'):
        return 'flag_var'
    if cmd in ('goto', 'call', 'end', 'return', 'special', 'specialvar',
               'callstd', 'gotostd',
               'goto_if_eq', 'goto_if_ne', 'goto_if_lt', 'goto_if_ge',
               'goto_if_le', 'goto_if_gt', 'goto_if_set', 'goto_if_unset',
               'call_if_eq', 'call_if_ne', 'call_if_lt', 'call_if_ge',
               'call_if_set', 'call_if_unset'):
        return 'flow'
    if cmd in ('warp', 'warpsilent', 'warpdoor', 'warphole', 'warpteleport',
               'warpflymap', 'setdivewarp', 'setholewarp',
               'applymovement', 'applymovementat', 'waitmovement',
               'removeobject', 'addobject',
               'showobjectat', 'hideobjectat', 'faceplayer', 'turnobject',
               'setobjectxy', 'setobjectxyperm', 'setobjectmovementtype',
               'setobjectgraphics',
               'copyobjectxytoperm',
               'lock', 'lockall', 'release', 'releaseall',
               'opendoor', 'closedoor', 'waitdooranim'):
        return 'movement'
    if cmd in ('playse', 'waitse', 'playfanfare', 'waitfanfare', 'playbgm',
               'fadeoutbgm', 'fadeinbgm', 'fadedefaultbgm', 'savebgm',
               'playmoncry', 'waitmoncry', 'stopbgm'):
        return 'sound'
    if cmd in ('fadescreen', 'fadescreenspeed', 'setflashlevel', 'animateflash',
               'setweather', 'doweather', 'resetweather', 'delay',
               'dofieldeffect', 'waitfieldeffect',
               'setanimation', 'createsprite', 'waitstate',
               'showmoneybox', 'hidemoneybox', 'updatemoneybox'):
        return 'screen'
    if cmd in ('trainerbattle', 'trainerbattle_single', 'trainerbattle_no_intro',
               'trainerbattle_earlyrival', 'trainerbattle_double',
               'trainerbattle_rematch', 'trainerbattle_rematch_double',
               'wildbattle', 'setwildbattle', 'dowildbattle',
               'dotrainerbattle'):
        return 'battle'
    if cmd in ('givemon', 'giveegg', 'setmonmove', 'checkpartymove',
               'getpartysize', 'checkplayergender', 'showmonpic', 'hidemonpic',
               'bufferspeciesname', 'healplayerteam', 'checkattack',
               'bufferpokemon', 'bufferpartymon'):
        return 'pokemon'
    if cmd in ('additem', 'removeitem', 'checkitem', 'checkitemspace',
               'finditem', 'giveitem', 'givepcitem',
               'addmoney', 'removemoney', 'checkmoney',
               'addcoins', 'removecoins', 'checkcoins', 'showcoins', 'hidecoins',
               'bufferitemname', 'adddecoration', 'removedecoration',
               'pokemart', 'pokemartdecor'):
        return 'item'
    if cmd in ('setrespawn', 'buffermovename', 'buffernumberstring', 'bufferstring',
               'famechecker', 'map_script', 'map_script_2', '.equ', '.byte', '.2byte'):
        return 'system'
    return 'generic'


# ═════════════════════════════════════════════════════════════════════════════
# Stringizer — convert command tuples to RMXP-style display text
# ═════════════════════════════════════════════════════════════════════════════

# Friendly names for commands (used by stringizer and display)
_FRIENDLY_NAMES: dict[str, str] = {
    'message': 'Text', 'yesnobox': 'Show Choices: Yes/No',
    'multichoice': 'Multi-Choice', 'waitmessage': 'Wait for Message',
    'closemessage': 'Close Message', 'waitbuttonpress': 'Wait for Button',
    'setflag': 'Set Flag', 'clearflag': 'Clear Flag', 'checkflag': 'Check Flag',
    'setvar': 'Set Variable', 'addvar': 'Add to Variable',
    'subvar': 'Sub from Variable', 'copyvar': 'Copy Variable',
    'compare_var_to_value': 'Compare Var to Value',
    'compare_var_to_var': 'Compare Var to Var',
    'goto': 'Jump to Label', 'call': 'Call Script', 'end': 'End',
    'return': 'Return', 'special': 'Special', 'specialvar': 'Special Var',
    'callstd': 'Call Std', 'gotostd': 'Goto Std',
    'warp': 'Warp', 'warpsilent': 'Warp (Silent)',
    'warpdoor': 'Warp (Door)', 'warphole': 'Warp (Hole)',
    'warpteleport': 'Teleport',
    'applymovement': 'Set Move Route', 'waitmovement': "Wait for Move's Completion",
    'removeobject': 'Remove Object', 'addobject': 'Add Object',
    'showobjectat': 'Show Object', 'hideobjectat': 'Hide Object',
    'faceplayer': 'Face Player', 'turnobject': 'Turn Object',
    'setobjectxy': 'Move Object', 'setobjectmovementtype': 'Set Movement Type',
    'setobjectgraphics': 'Change Graphic',
    'lock': 'Lock', 'lockall': 'Lock All',
    'release': 'Release', 'releaseall': 'Release All',
    'fadescreen': 'Fade Screen', 'fadescreenspeed': 'Fade Screen (Speed)',
    'setflashlevel': 'Set Flash Level',
    'playse': 'Play SE', 'waitse': 'Wait for SE',
    'playfanfare': 'Play Fanfare', 'waitfanfare': 'Wait for Fanfare',
    'playbgm': 'Play BGM', 'fadeoutbgm': 'Fade Out BGM', 'fadeinbgm': 'Fade In BGM',
    'playmoncry': 'Play Cry',
    'setweather': 'Set Weather', 'doweather': 'Do Weather',
    'resetweather': 'Reset Weather',
    'delay': 'Wait', 'waitstate': 'Wait State',
    'opendoor': 'Open Door', 'closedoor': 'Close Door',
    'waitdooranim': 'Wait for Door',
    'trainerbattle': 'Trainer Battle',
    'trainerbattle_single': 'Trainer Battle (Single)',
    'trainerbattle_no_intro': 'Trainer Battle (No Intro)',
    'trainerbattle_earlyrival': 'Trainer Battle (Early Rival)',
    'trainerbattle_double': 'Trainer Battle (Double)',
    'trainerbattle_rematch': 'Trainer Battle (Rematch)',
    'trainerbattle_rematch_double': 'Trainer Battle (Rematch Double)',
    'healplayerteam': 'Heal Player Team',
    'getplayerxy': 'Get Player Position', 'random': 'Random Number',
    'setobjectxyperm': 'Set NPC Position (Permanent)',
    'savebgm': 'Override Map Music', 'fadedefaultbgm': 'Back to Map Music',
    'buffernumberstring': 'Buffer Number', 'bufferstring': 'Buffer String',
    'wildbattle': 'Wild Battle',
    'givemon': 'Give Pokémon', 'giveegg': 'Give Egg',
    'finditem': 'Find Item',
    'additem': 'Add Item (no message)', 'giveitem': 'Give Item',
    'removeitem': 'Remove Item', 'checkitem': 'Check Item',
    'checkitemspace': 'Check Item Space',
    'addmoney': 'Give Money', 'removemoney': 'Take Money', 'checkmoney': 'Check Money',
    'addcoins': 'Give Coins', 'removecoins': 'Take Coins',
    'setrespawn': 'Set Respawn', 'checkpartymove': 'Check Party Move',
    'bufferspeciesname': 'Buffer Species', 'bufferitemname': 'Buffer Item',
    'buffermovename': 'Buffer Move',
    'adddecoration': 'Add Decoration', 'removedecoration': 'Remove Decoration',
    'getpartysize': 'Get Party Size', 'checkplayergender': 'Check Gender',
    'setmonmove': 'Set Mon Move', 'showmonpic': 'Show Mon Pic',
    'hidemonpic': 'Hide Mon Pic', 'pokemart': 'PokéMart',
    'setmetatile': 'Set Metatile', 'textcolor': 'Text Color',
    'setworldmapflag': 'Set World Map Flag',
    'famechecker': 'Fame Checker',
    'map_script': 'Map Script', 'map_script_2': 'Map Script (Conditional)',
    '.byte': 'End Script Table', '.2byte': 'Data',
    'signmsg': 'Sign Message Mode', 'normalmsg': 'Normal Message Mode',
    'goto_if_questlog': 'If Quest Log → Goto',
    'switch': 'Switch', 'case': 'Case',
    'incrementgamestat': 'Increment Game Stat',
    'dotrainerbattle': 'Do Trainer Battle',
}

# ── What each command does, in plain English ────────────────────────
# Shown as a one-line description at the top of every command's edit dialog
# and under the command picker, so somebody who has never written a script
# can tell what they are about to add. Keyed by the raw command name. Keep
# these to one sentence, no code words, and never name a specific game's
# content.
_COMMAND_HELP: dict[str, str] = {
    # Dialogue
    'message': 'Shows a text box and waits for the player to read it.',
    'yesnobox': 'Advanced: puts a bare Yes/No box on screen at the given '
                'corner and remembers the answer. It shows no question of '
                'its own — for the normal “ask something, then Yes or No”, '
                'use Show Choices: Yes/No.',
    'multichoice': 'Shows a list of options and remembers which one the player picked.',
    'waitmessage': 'Pauses until the text on screen has finished printing.',
    'closemessage': 'Closes the text box that is open.',
    'waitbuttonpress': 'Waits for the player to press a button before carrying on.',
    'textcolor': 'Changes the colour the next text box is printed in.',
    'signmsg': 'Makes the next text boxes look like a sign instead of speech.',
    'normalmsg': 'Goes back to normal speech-style text boxes.',

    # Flags and variables
    'setflag': 'Turns a flag on. A flag remembers one yes-or-no fact forever, '
               'like "this item ball has been picked up".',
    'clearflag': 'Turns a flag back off.',
    'checkflag': 'Looks at whether a flag is on, so the next command can branch on it.',
    'setvar': 'Stores a number in a variable. Variables remember counts and choices.',
    'addvar': 'Adds a number to whatever a variable already holds.',
    'subvar': 'Subtracts a number from whatever a variable already holds.',
    'copyvar': 'Copies one variable into another.',
    'compare_var_to_value': 'Compares a variable with a value, so the next '
                            'command can branch on the result.',
    'compare_var_to_var': 'Compares two variables with each other, so the next '
                          'command can branch on the result.',
    'random': 'Picks a random number and stores it, for things that should not '
              'happen the same way every time.',
    'setworldmapflag': 'Marks a place as discovered on the world map.',
    'incrementgamestat': 'Adds one to one of the game’s running totals.',

    # Flow
    'goto': 'Jumps to another part of the script and does not come back.',
    'call': 'Runs another script, then carries on from here when it finishes.',
    'end': 'Stops the script here.',
    'return': 'Ends a called script and goes back to whatever called it.',
    'special': 'Runs a piece of built-in game code by name.',
    'specialvar': 'Runs a piece of built-in game code and stores its answer in a variable.',
    'callstd': 'Runs one of the game’s standard shared scripts.',
    'gotostd': 'Jumps to one of the game’s standard shared scripts and does not come back.',
    'switch': 'Picks which branch to run based on a variable’s value.',
    'case': 'One branch of a switch — runs when the variable equals this value.',
    'goto_if_questlog': 'Jumps somewhere else only while the game is replaying '
                        'a quest-log memory.',
    'map_script': 'Attaches a script to the map so it runs on its own at a chosen moment.',
    'map_script_2': 'Attaches a script to the map that only runs while a variable '
                    'has a certain value.',
    '.byte': 'Marks the end of a list of map scripts.',
    '.2byte': 'A raw number in a data list.',

    # Conditional jumps
    'goto_if_eq': 'Jumps somewhere else only when the variable matches the value.',
    'goto_if_ne': 'Jumps somewhere else only when the variable does not match the value.',
    'goto_if_lt': 'Jumps somewhere else only when the variable is below the value.',
    'goto_if_le': 'Jumps somewhere else only when the variable is at or below the value.',
    'goto_if_gt': 'Jumps somewhere else only when the variable is above the value.',
    'goto_if_ge': 'Jumps somewhere else only when the variable is at or above the value.',
    'call_if_eq': 'Runs another script only when the variable matches the value, '
                  'then carries on.',
    'call_if_ne': 'Runs another script only when the variable does not match the '
                  'value, then carries on.',
    'call_if_lt': 'Runs another script only when the variable is below the value, '
                  'then carries on.',
    'call_if_le': 'Runs another script only when the variable is at or below the '
                  'value, then carries on.',
    'call_if_gt': 'Runs another script only when the variable is above the value, '
                  'then carries on.',
    'call_if_ge': 'Runs another script only when the variable is at or above the '
                  'value, then carries on.',
    'goto_if_set': 'Jumps somewhere else only when a flag is on.',
    'goto_if_unset': 'Jumps somewhere else only when a flag is off.',
    'call_if_set': 'Runs another script only when a flag is on, then carries on.',
    'call_if_unset': 'Runs another script only when a flag is off, then carries on.',

    # Movement and warps
    'warp': 'Sends the player to another map, with the usual screen fade.',
    'warpsilent': 'Sends the player to another map with no fade or sound.',
    'warpdoor': 'Sends the player to another map using the door-opening animation.',
    'warphole': 'Sends the player to another map as if they fell through a hole.',
    'warpteleport': 'Sends the player to another map with the teleport animation.',
    'applymovement': 'Makes a character walk, turn or act out a set of steps.',
    'waitmovement': 'Pauses until a character has finished the steps you gave them.',
    'setobjectxy': 'Picks a character up and puts them down somewhere else on this map.',
    'setobjectxyperm': 'Changes where a character stands from now on, even after '
                       'leaving the map.',
    'setobjectmovementtype': 'Changes how a character wanders about when nobody '
                             'is talking to them.',
    'turnobject': 'Turns a character to face a direction.',
    'faceplayer': 'Turns this character to face the player.',
    'getplayerxy': 'Stores where the player is standing into two variables.',

    # Characters on the map
    'removeobject': 'Makes a character vanish from the map for the rest of this visit.',
    'addobject': 'Brings a character back onto the map.',
    'showobjectat': 'Makes a character on another map visible again.',
    'hideobjectat': 'Hides a character on another map.',
    'setobjectgraphics': 'Swaps a character’s sprite for a different one — '
                         'use it for poses and reactions.',
    'lock': 'Freezes the player and this character so the scene can play out.',
    'lockall': 'Freezes the player and every character on the map.',
    'release': 'Gives control back to the player and everyone frozen, and sends the character you talked to back to their normal movement.',
    'releaseall': 'Gives control back to the player and everyone frozen. A character turned by Face Player stays stuck facing the player: use Release for them.',

    # Screen and weather
    'fadescreen': 'Fades the screen to or from black or white.',
    'fadescreenspeed': 'Fades the screen to or from black or white at a speed you choose.',
    'setflashlevel': 'Changes how much of a dark room the player can see.',
    'setweather': 'Queues up a weather change — follow it with Do Weather to start it.',
    'doweather': 'Starts the weather change that was queued up.',
    'resetweather': 'Puts the weather back to whatever the map normally has.',

    # Sound
    'playse': 'Plays a short sound effect.',
    'waitse': 'Pauses until the sound effect has finished.',
    'playfanfare': 'Plays a short piece of music over the top of the background music.',
    'waitfanfare': 'Pauses until that short piece of music has finished.',
    'playbgm': 'Changes the background music.',
    'fadeoutbgm': 'Fades the background music out to silence.',
    'fadeinbgm': 'Fades the background music back in.',
    'savebgm': 'Overrides the map’s music: the song plays instead of the map’s own for the rest of the visit and comes back after battles, until it is cleared (MUS_DUMMY clears it; so does leaving the map). In stock pokefirered the song is not started at this line — install the Music Override patch (Tools > Engine Patches) to make it start here, or use Play Music. Needs a song.',
    'fadedefaultbgm': 'Fades back to the music the map normally plays.',
    'playmoncry': 'Plays a creature’s cry.',

    # Timing
    'delay': 'Pauses the script for a moment.',
    'waitstate': 'Pauses until whatever the game is doing in the background has finished.',

    # Doors and tiles
    'opendoor': 'Plays the opening animation on a door at a spot you pick.',
    'closedoor': 'Plays the closing animation on a door at a spot you pick.',
    'waitdooranim': 'Pauses until the door animation has finished.',
    'setmetatile': 'Changes one tile of the map while the player is here.',

    # Battles
    'trainerbattle': 'Starts a battle against an opponent you pick.',
    'trainerbattle_single': 'Starts a one-on-one battle against an opponent you pick.',
    'trainerbattle_no_intro': 'Starts a battle with no approach or challenge text.',
    'trainerbattle_earlyrival': 'Starts the special early-game rival battle.',
    'trainerbattle_double': 'Starts a two-on-two battle against an opponent you pick.',
    'trainerbattle_rematch': 'Starts a rematch against an opponent the player has '
                             'already beaten.',
    'trainerbattle_rematch_double': 'Starts a two-on-two rematch.',
    'dotrainerbattle': 'Starts the battle that the commands above have set up.',
    'wildbattle': 'Starts a battle against a single wild creature you pick.',
    'healplayerteam': 'Fully heals the player’s party.',

    # Party
    'givemon': 'Puts a creature into the player’s party, or the storage boxes '
               'when the party is full.',
    'giveegg': 'Gives the player an egg.',
    'setmonmove': 'Overwrites one of a party member’s moves.',
    'checkpartymove': 'Looks for a party member that knows a move, and stores which one.',
    'getpartysize': 'Stores how many creatures are in the player’s party.',
    'showmonpic': 'Shows a creature’s picture in a window on screen.',
    'hidemonpic': 'Closes the creature picture window.',

    # Items and money
    'finditem': 'Gives the player an item with the "found an item" message and jingle.',
    'additem': 'Puts an item straight into the player’s bag, with no '
               'sound and no message — use it when the script says '
               'something of its own.',
    'giveitem': 'Hands the player an item the normal way: the jingle plays, '
                '“You got the X!” appears, and it goes in the bag. '
                'This is what an item ball or a gift from an NPC wants.',
    'removeitem': 'Takes an item out of the player’s bag.',
    'checkitem': 'Checks whether the player already has an item, and stores the answer.',
    'checkitemspace': 'Checks whether the bag has room for an item before you give it.',
    'addmoney': 'Gives the player money.',
    'removemoney': 'Takes money off the player.',
    'checkmoney': 'Checks whether the player can afford an amount, and stores the answer.',
    'addcoins': 'Gives the player game-corner coins.',
    'removecoins': 'Takes game-corner coins off the player.',
    'pokemart': 'Opens a shop selling the items you list.',
    'adddecoration': 'Gives the player a decoration.',
    'removedecoration': 'Takes a decoration off the player.',

    # Text buffers
    'buffernumberstring': 'Puts a number into a text slot so a later message can print it.',
    'bufferstring': 'Puts some stored text into a text slot so a later message can print it.',
    'bufferspeciesname': 'Puts a species name into a text slot so a later message '
                         'can print it.',
    'bufferitemname': 'Puts an item name into a text slot so a later message can print it.',
    'buffermovename': 'Puts a move name into a text slot so a later message can print it.',

    # Editor-only helpers (not real script commands)
    'choice_yesno': 'Asks the player a yes-or-no question and gives you a '
                    'branch to fill in for each answer.',
    'movecamera': 'Slides the camera away from the player and back again.',

    # Misc
    'setrespawn': 'Changes where the player wakes up after a blackout.',
    'checkplayergender': 'Stores whether the player chose the boy or the girl.',
    'famechecker': 'Unlocks a Fame Checker entry.',
}


def _command_help(cmd: str) -> str:
    """The one-line plain-English description of a command, or '' if we have
    nothing better to say than the command's own name."""
    if cmd in _COMMAND_HELP:
        return _COMMAND_HELP[cmd]
    pc = _project_command(cmd)
    return pc.help if pc is not None else ''


# Comparison operator display names
_OP_DISPLAY = {
    'goto_if_eq': 'is exactly', 'goto_if_ne': 'is NOT',
    'goto_if_lt': 'is less than', 'goto_if_ge': 'is at least',
    'goto_if_le': 'is at most', 'goto_if_gt': 'is more than',
    'call_if_eq': 'is exactly', 'call_if_ne': 'is NOT',
    'call_if_lt': 'is less than', 'call_if_ge': 'is at least',
    'call_if_le': 'is at most', 'call_if_gt': 'is more than',
}

# Map script type constants → friendly names
_MAP_SCRIPT_TYPES = {
    'MAP_SCRIPT_ON_LOAD': 'On Load',
    'MAP_SCRIPT_ON_TRANSITION': 'On Transition',
    'MAP_SCRIPT_ON_FRAME_TABLE': 'On Frame',
    'MAP_SCRIPT_ON_WARP_INTO_MAP_TABLE': 'On Warp In',
    'MAP_SCRIPT_ON_RESUME': 'On Resume',
    'MAP_SCRIPT_ON_RETURN_TO_FIELD': 'On Return to Field',
    'MAP_SCRIPT_ON_DIVE_WARP': 'On Dive Warp',
}

# Fadescreen constants → friendly names
_FADESCREEN_NAMES = {
    'FADE_TO_BLACK': 'Fade to Black',
    'FADE_FROM_BLACK': 'Fade from Black',
    'FADE_TO_WHITE': 'Fade to White',
    'FADE_FROM_WHITE': 'Fade from White',
    '0': 'Fade to Black', '1': 'Fade from Black',
    '2': 'Fade to White', '3': 'Fade from White',
}

# Weather constants → friendly names
_WEATHER_NAMES = {
    'WEATHER_NONE': 'None', 'WEATHER_CLOUDS': 'Clouds',
    'WEATHER_SUNNY': 'Sunny', 'WEATHER_RAIN': 'Rain',
    'WEATHER_SNOW': 'Snow', 'WEATHER_RAIN_THUNDERSTORM': 'Thunderstorm',
    'WEATHER_FOG_HORIZONTAL': 'Fog (Horizontal)',
    'WEATHER_FOG_DIAGONAL': 'Fog (Diagonal)',
    'WEATHER_VOLCANIC_ASH': 'Volcanic Ash',
    'WEATHER_SANDSTORM': 'Sandstorm',
    'WEATHER_SHADE': 'Shade', 'WEATHER_DROUGHT': 'Drought',
    'WEATHER_DOWNPOUR': 'Downpour',
    'WEATHER_UNDERWATER': 'Underwater',
}


def _pg_cond_tuples(pg: dict) -> list:
    """A page's condition checks as target-less tuples, tolerant of both the
    new `_conditions` list and the legacy single `_condition_cmd`."""
    cs = pg.get('_conditions')
    if cs:
        return [tuple(c) for c in cs if c]
    cc = pg.get('_condition_cmd')
    if cc:
        return [tuple(cc[:-1])]
    return []


def _stringize(cmd_tuple: tuple) -> str:
    """Convert a command tuple to a single-line RMXP-style display string.

    Returns text like:
        @>Text: Hello world
        @>Set Flag: FLAG_GOT_STARTER
        @>Conditional Goto: If VAR == 2 → Label
        @>Lock
        @>End
    """
    if not cmd_tuple:
        return '@>'
    cmd = cmd_tuple[0]

    # Label markers — inline sub-label boundaries (RMXP-style)
    if cmd == '_label_marker':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else '???'
        # Shorten: strip common map prefix
        short = label
        if '_EventScript_' in label:
            short = label.split('_EventScript_', 1)[1]
        return f'@>Label: {short}'

    # Yes/No choice branch markers (RPG-Maker style). Indentation is applied
    # by the list builder based on nesting depth, so these are the bare labels.
    if cmd == 'choice_yesno':
        return '@>Show Choices: Yes, No'
    if cmd == 'when_yes':
        return ': When [Yes]'
    if cmd == 'when_no':
        return ': When [No]'
    if cmd == 'branch_end':
        return ': Branch End'

    friendly = _FRIENDLY_NAMES.get(cmd, cmd)

    # ── A command the project added and described itself ───────────────
    pc = None if cmd in _FRIENDLY_NAMES else _project_command(cmd)
    if pc is not None:
        args = _split_args(str(cmd_tuple[1])) if len(cmd_tuple) > 1 else []
        shown = [_project_value_name(a, pc.params[i][2] if i < len(pc.params)
                                     else ()) for i, a in enumerate(args)]
        return (f'@>{pc.label}: {", ".join(shown)}' if shown
                else f'@>{pc.label}')

    # ── No-arg commands ─────────────────────────────────────────────────
    if cmd in ('end', 'return', 'faceplayer', 'lock', 'lockall', 'release',
               'releaseall', 'waitse', 'waitfanfare', 'doweather',
               'resetweather', 'waitdooranim', 'getpartysize',
               'checkplayergender', 'waitmessage', 'closemessage',
               'hidemonpic', 'waitstate', 'waitbuttonpress',
               'signmsg', 'normalmsg'):
        return f'@>{friendly}'

    # ── Messages ────────────────────────────────────────────────────────
    if cmd == 'message':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        text = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        # 5th element selects render mode (Normal / Braille / Text Only).
        # The command list labels the non-normal ones so the user can spot
        # them at a glance — they compile through different engine paths
        # and behave differently in game.
        render = cmd_tuple[4] if len(cmd_tuple) > 4 else 'normal'
        prefix = {'braille': 'Braille', 'raw': 'Text Only'}.get(render, 'Text')
        if text:
            # Strip trailing $ (end-of-string marker in pokefirered)
            display = text.rstrip('$')
            # Show full text with RMXP-style continuation lines
            lines = display.split('\n')
            first = f'@>{prefix}: {lines[0]}'
            if len(lines) > 1:
                continuation = '\n'.join(f' :        : {ln}' for ln in lines[1:] if ln)
                return f'{first}\n{continuation}' if continuation else first
            return first
        if label:
            return f'@>{prefix}: {label}'
        return f'@>{prefix}: (empty)'

    # ── Flags ───────────────────────────────────────────────────────────
    if cmd in ('setflag', 'clearflag', 'checkflag'):
        flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        text = f'@>{friendly}: {_resolve_name(flag)}'
        # Check if this flag activates a condition page
        if cmd == 'setflag' and flag and _CURRENT_PAGES:
            for pi, pg in enumerate(_CURRENT_PAGES):
                if any(c[0] == 'goto_if_set' and len(c) > 1 and c[1] == flag
                       for c in _pg_cond_tuples(pg)):
                    text += f'  → activates Page {pi + 1}'
                    break
        elif cmd == 'clearflag' and flag and _CURRENT_PAGES:
            for pi, pg in enumerate(_CURRENT_PAGES):
                if any(c[0] == 'goto_if_unset' and len(c) > 1 and c[1] == flag
                       for c in _pg_cond_tuples(pg)):
                    text += f'  → activates Page {pi + 1}'
                    break
        return text

    # ── Variables ───────────────────────────────────────────────────────
    if cmd in ('setvar', 'addvar', 'subvar', 'compare_var_to_value'):
        var, val = _two_args(cmd_tuple)
        op = {'setvar': '=', 'addvar': '+=', 'subvar': '-=',
              'compare_var_to_value': '?='}
        # The value gets resolved too, so a constant shows its readable name
        # rather than its raw spelling.
        shown = _resolve_name(val) if val else ''
        text = f'@>{friendly}: [{_resolve_name(var)}] {op.get(cmd, "=")} {shown}'
        # Check if this var assignment activates a condition page
        if cmd == 'setvar' and var and val and _CURRENT_PAGES:
            for pi, pg in enumerate(_CURRENT_PAGES):
                if any(c[0] == 'goto_if_eq' and len(c) > 2
                       and c[1] == var and str(c[2]) == str(val)
                       for c in _pg_cond_tuples(pg)):
                    text += f'  → activates Page {pi + 1}'
                    break
        return text
    if cmd == 'copyvar':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Copy Variable: {args}'
    if cmd == 'compare_var_to_var':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Compare Var to Var: {args}'

    # ── Conditional branches (compare) ──────────────────────────────────
    if cmd in _OP_DISPLAY:
        is_call = cmd.startswith('call_if')
        action = 'Call' if is_call else 'Goto'
        if cmd in ('goto_if_set', 'goto_if_unset', 'call_if_set', 'call_if_unset'):
            flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
            label = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
            state = 'SET' if cmd.endswith('_set') else 'NOT SET'
            return f'@>Conditional {action}: If {_resolve_name(flag)} is {state} → {label}'
        var = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        val = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        label = cmd_tuple[3] if len(cmd_tuple) > 3 else ''
        op = _OP_DISPLAY[cmd]
        return f'@>Conditional {action}: If [{_resolve_name(var)}] {op} {val} → {label}'

    # ── Flag conditionals (not in _OP_DISPLAY) ──────────────────────────
    if cmd in ('goto_if_set', 'goto_if_unset', 'call_if_set', 'call_if_unset'):
        is_call = cmd.startswith('call_if')
        action = 'Call' if is_call else 'Goto'
        flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        label = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        state = 'SET' if cmd.endswith('_set') else 'NOT SET'
        return f'@>Conditional {action}: If {_resolve_name(flag)} is {state} → {label}'

    # ── Goto / Call ─────────────────────────────────────────────────────
    if cmd == 'goto':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Jump to Label: {label}'
    if cmd == 'call':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Call Script: {label}'
    if cmd == 'goto_if_questlog':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>If Quest Log → {label}'
    if cmd == 'callstd':
        std = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Call Standard: {std}'
    if cmd == 'gotostd':
        std = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Goto Standard: {std}'

    # ── Switch / Case ──────────────────────────────────────────────────
    if cmd == 'switch':
        var = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Switch: [{_resolve_name(var)}]'
    if cmd == 'case':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        val = parts[0] if parts else ''
        label = parts[1] if len(parts) > 1 else ''
        return f' :    Case {val} → {label}'

    # ── Warps ───────────────────────────────────────────────────────────
    if cmd in ('warp', 'warpsilent', 'warpdoor', 'warphole', 'warpteleport'):
        dest = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        # 5 elements carry an explicit warp ID before the coordinates.
        if len(cmd_tuple) >= 5:
            return (f'@>{friendly}: {dest} '
                    f'(warp {cmd_tuple[2]} — {cmd_tuple[3]}, {cmd_tuple[4]})')
        if len(cmd_tuple) == 4:
            return f'@>{friendly}: {dest} ({cmd_tuple[2]}, {cmd_tuple[3]})'
        if len(cmd_tuple) == 3:
            return f'@>{friendly}: {dest} (warp {cmd_tuple[2]})'
        return f'@>{friendly}: {dest}'

    # ── Movement ────────────────────────────────────────────────────────
    if cmd == 'applymovement':
        target = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        movement = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        header = f'@>Set Move Route: {target}'
        # Look up movement steps and show them inline with $> prefix (RMXP style)
        steps = _ALL_SCRIPTS.get(str(movement), [])
        if steps:
            # Friendly names for common movement commands
            step_names = {
                'walk_up': 'Move Up', 'walk_down': 'Move Down',
                'walk_left': 'Move Left', 'walk_right': 'Move Right',
                'walk_in_place_faster_up': 'Turn Up',
                'walk_in_place_faster_down': 'Turn Down',
                'walk_in_place_faster_left': 'Turn Left',
                'walk_in_place_faster_right': 'Turn Right',
                'face_up': 'Turn Up', 'face_down': 'Turn Down',
                'face_left': 'Turn Left', 'face_right': 'Turn Right',
                'step_end': None,  # Don't show step_end
                'set_invisible': 'Set Invisible',
                'set_visible': 'Set Visible',
            }
            step_lines = []
            for step in steps:
                step_cmd = step[0] if step else ''
                if step_cmd == 'step_end':
                    continue
                name = step_names.get(step_cmd, step_cmd.replace('_', ' ').title())
                step_lines.append(f' :          : $>{name}')
            if step_lines:
                return header + '\n' + '\n'.join(step_lines)
        elif movement:
            header += f', {movement}'
        return header
    if cmd == 'waitmovement':
        target = cmd_tuple[1] if len(cmd_tuple) > 1 else '0'
        return f"@>Wait for Move's Completion" if str(target) == '0' else f"@>Wait for Move's Completion: {target}"

    # ── Object control ──────────────────────────────────────────────────
    if cmd in ('removeobject', 'addobject'):
        obj_id = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {obj_id}'
    if cmd in ('showobjectat', 'hideobjectat'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        resolved = [_resolve_name(p) if p.startswith(('OBJ_EVENT_GFX_', 'MAP_')) else p for p in parts]
        return f'@>{friendly}: {", ".join(resolved)}'
    if cmd == 'turnobject':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 2:
            direction = parts[1].replace('DIR_', '').replace('_', ' ').title() if parts[1].startswith('DIR_') else parts[1]
            return f'@>Turn Object: {parts[0]}, {direction}'
        return f'@>Turn Object: {args}'
    if cmd == 'setobjectxy':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Move Object: {args}'

    # ── Delay ───────────────────────────────────────────────────────────
    if cmd == 'delay':
        frames = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>Wait: {frames} frames'

    # ── Doors ───────────────────────────────────────────────────────────
    if cmd in ('opendoor', 'closedoor'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {args}'

    # ── Trainer / Wild Battle ───────────────────────────────────────────
    if cmd in ('trainerbattle', 'trainerbattle_single', 'trainerbattle_earlyrival',
                'trainerbattle_no_intro', 'trainerbattle_double',
                'trainerbattle_rematch', 'trainerbattle_rematch_double'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        # Args layout: TRAINER is always parts[0] (type is in the command name)
        trainer_const = parts[0] if parts else str(args)
        trainer_name = _resolve_name(trainer_const)
        header = f'@>Trainer Battle: {trainer_name}'
        details = []
        texts = _ALL_SCRIPTS.get('__texts__', {})

        if cmd == 'trainerbattle_no_intro':
            # TRAINER, DEFEAT
            defeat = parts[1] if len(parts) > 1 else ''
            if defeat:
                dt = texts.get(defeat, '')
                line = f'"{dt.split(chr(10))[0][:60]}"' if dt else defeat
                details.append(f' :          : Defeat: {line}')
        elif cmd == 'trainerbattle_earlyrival':
            # TRAINER, FLAGS, DEFEAT, VICTORY
            defeat = parts[2] if len(parts) > 2 else ''
            victory = parts[3] if len(parts) > 3 else ''
            if defeat:
                dt = texts.get(defeat, '')
                line = f'"{dt.split(chr(10))[0][:60]}"' if dt else defeat
                details.append(f' :          : Defeat: {line}')
            if victory:
                details.append(f' :          : Victory: {victory}')
        else:
            # _single / _double: TRAINER, INTRO, DEFEAT [, ...]
            intro = parts[1] if len(parts) > 1 else ''
            defeat = parts[2] if len(parts) > 2 else ''
            if intro:
                it = texts.get(intro, '')
                line = f'"{it.split(chr(10))[0][:60]}"' if it else intro
                details.append(f' :          : Intro: {line}')
            if defeat:
                dt = texts.get(defeat, '')
                line = f'"{dt.split(chr(10))[0][:60]}"' if dt else defeat
                details.append(f' :          : Defeat: {line}')
            # Continue script for single/double
            cont_idx = 3 if cmd != 'trainerbattle_double' else 4
            cont_script = parts[cont_idx] if len(parts) > cont_idx else ''
            if cont_script:
                details.append(f' :          : Continue → {cont_script}')

        if details:
            return header + '\n' + '\n'.join(details)
        return header
    if cmd == 'wildbattle':
        species = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        level = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        return f'@>Wild Battle: {_resolve_name(species)} Lv.{level}'

    # ── Give Pokemon ────────────────────────────────────────────────────
    if cmd == 'givemon':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        species = parts[0] if parts else ''
        level = parts[1] if len(parts) > 1 else ''
        item = parts[2] if len(parts) > 2 else 'ITEM_NONE'
        header = f'@>Give Pokémon: {_resolve_name(species)} Lv.{level}'
        details = []
        if item and item != 'ITEM_NONE':
            details.append(f' :          : Held Item: {_resolve_name(item)}')
        # Show custom moves if any are set
        custom_moves = [parts[i] for i in range(3, min(7, len(parts)))
                        if parts[i] and parts[i] != 'MOVE_NONE']
        if custom_moves:
            move_names = [_resolve_name(m) for m in custom_moves]
            details.append(f' :          : Moves: {", ".join(move_names)}')
        else:
            details.append(f' :          : Moves: (default by level)')
        if details:
            return header + '\n' + '\n'.join(details)
        return header

    # ── Items ───────────────────────────────────────────────────────────
    if cmd in ('finditem', 'additem', 'giveitem', 'removeitem',
               'checkitem', 'checkitemspace'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        item_const = parts[0] if parts else args
        item_name = _resolve_name(item_const)
        if len(parts) > 1 and parts[1] and parts[1] != '1':
            return f'@>{friendly}: {item_name} ×{parts[1]}'
        return f'@>{friendly}: {item_name}'

    # ── Money / Coins ───────────────────────────────────────────────────
    if cmd in ('addmoney', 'removemoney', 'checkmoney', 'addcoins', 'removecoins'):
        amount = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {amount}'

    # ── Play Cry ────────────────────────────────────────────────────────
    if cmd == 'playmoncry':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        species = parts[0] if parts else args
        rest = ', '.join(parts[1:]) if len(parts) > 1 else ''
        name = _resolve_name(species)
        if rest:
            return f'@>{friendly}: {name}, {rest}'
        return f'@>{friendly}: {name}'

    # ── Special ─────────────────────────────────────────────────────────
    if cmd == 'specialvar':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 2:
            return f'@>{friendly}: {_resolve_name(parts[0])}, {parts[1]}'
        return f'@>{friendly}: {args}'
    if cmd == 'special':
        func = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {func}'

    # ── Buffers ─────────────────────────────────────────────────────────
    if cmd in ('bufferspeciesname', 'bufferitemname', 'buffermovename'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        # Args are usually "buffer_num, CONSTANT" — resolve the constant part
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 2:
            return f'@>{friendly}: {parts[0]}, {_resolve_name(parts[1])}'
        return f'@>{friendly}: {_resolve_name(args)}'

    # ── Screen effects ──────────────────────────────────────────────────
    if cmd in ('fadescreen', 'fadescreenspeed'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {_FADESCREEN_NAMES.get(str(args).strip(), args)}'
    if cmd == 'setflashlevel':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {args}'

    # ── Weather ────────────────────────────────────────────────────────
    if cmd in ('setweather', 'doweather', 'resetweather'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        if args:
            return f'@>{friendly}: {_WEATHER_NAMES.get(str(args).strip(), _resolve_name(str(args).strip()))}'
        return f'@>{friendly}'

    # ── World map flags ────────────────────────────────────────────────
    if cmd == 'setworldmapflag':
        flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        name = _resolve_name(flag.strip()) if flag else ''
        return f'@>{friendly}: {name}'

    # ── Map script table entries ───────────────────────────────────────
    if cmd == 'map_script':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 2:
            script_type = _MAP_SCRIPT_TYPES.get(parts[0], parts[0])
            return f'@>{friendly} ({script_type}): {parts[1]}'
        return f'@>{friendly}: {args}'
    if cmd == 'map_script_2':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 3:
            var_name = _resolve_name(parts[0])
            return f'@>{friendly}: If [{var_name}] == {parts[1]} → {parts[2]}'
        return f'@>{friendly}: {args}'

    # ── Script table terminator ────────────────────────────────────────
    if cmd == '.byte' and str(cmd_tuple[1]).strip() == '0':
        return '@>End of Script Table'
    if cmd in ('.byte', '.2byte'):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {args}'

    # ── Object control — resolve constant names ────────────────────────
    if cmd == 'setobjectgraphics':
        parts = [p.strip() for p in str(cmd_tuple[1] if len(cmd_tuple) > 1
                                        else '').split(',')]
        who = _resolve_name(parts[0]) if parts else '?'
        what = _resolve_name(parts[1]) if len(parts) > 1 else '?'
        return f'@>Change Graphic: {who} → {what}'
    if cmd in ('setobjectmovementtype',):
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        if len(parts) >= 2:
            return f'@>Set Movement Type: {parts[0]}, {_resolve_name(parts[1])}'
        return f'@>{friendly}: {args}'

    # ── Sound — resolve constant names ─────────────────────────────────
    if cmd in ('playse', 'playfanfare'):
        name = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        return f'@>{friendly}: {_resolve_name(str(name).strip())}'
    if cmd == 'playbgm':
        args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        parts = [p.strip() for p in str(args).split(',')]
        return f'@>{friendly}: {_resolve_name(parts[0])}'

    # ── Fallback: resolve any recognizable constants in args ───────────
    args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
    if args:
        # Try to resolve each comma-separated argument
        parts = [p.strip() for p in str(args).split(',')]
        resolved = []
        for p in parts:
            if p and any(p.startswith(pfx) for pfx in
                         ('FLAG_', 'VAR_', 'TRAINER_', 'ITEM_', 'SPECIES_',
                          'MOVE_', 'SE_', 'MUS_', 'WEATHER_', 'OBJ_EVENT_GFX_')):
                resolved.append(_resolve_name(p))
            else:
                resolved.append(p)
        return f'@>{friendly}: {", ".join(resolved)}'
    return f'@>{friendly}'


# ═════════════════════════════════════════════════════════════════════════════
# Command Edit Dialog — wraps a _CommandWidget in a popup for double-click editing
# ═════════════════════════════════════════════════════════════════════════════

class _CommandEditDialog(QDialog):
    """Popup dialog for editing a single command's parameters.

    Wraps the appropriate _CommandWidget (the same widget classes used before)
    inside a dialog with OK / Cancel buttons.  Returns the edited tuple on
    accept, or None on cancel.

    If the command references a script label (call, goto, call_if_*, goto_if_*,
    etc.) a "Go To" button appears that saves and navigates to the target.
    """

    # Custom result code for Go To action
    GoToResult = 2

    def __init__(self, cmd_tuple: tuple, parent=None):
        super().__init__(parent)
        cmd = cmd_tuple[0] if cmd_tuple else 'nop'
        pc = None if cmd in _FRIENDLY_NAMES else _project_command(cmd)
        friendly = pc.label if pc is not None else _FRIENDLY_NAMES.get(cmd, cmd)
        self.setWindowTitle(f'Edit: {friendly}')
        self.setMinimumWidth(480)
        self._goto_label: str = ''

        layout = QVBoxLayout(self)

        # Plain-English "what this does" line at the top. Someone who has
        # never written a script should be able to open any command and know
        # what it is for without reading the field names.
        blurb = _command_help(cmd)
        if blurb:
            desc = QLabel(blurb)
            desc.setWordWrap(True)
            desc.setStyleSheet(
                'color: #cfd8dc; background: #2b3034; border: 1px solid #3a4046;'
                ' border-radius: 4px; padding: 6px 8px;')
            layout.addWidget(desc)

        # Create the parameter widget
        self._widget = _widget_for_tuple(cmd_tuple)

        # If it's a header-only (no-arg) command, just show a label
        if getattr(self._widget, '_header_only', False):
            if not blurb:
                layout.addWidget(
                    QLabel(f'This command has no parameters: {friendly}'))
            else:
                layout.addWidget(QLabel('There is nothing to fill in — '
                                        'press OK to add it.'))
        else:
            # Apply scroll guard to prevent accidental scroll changes
            install_scroll_guard_recursive(self._widget)
            layout.addWidget(self._widget)

        # Live explanation for any box whose typed text matches nothing. The
        # box outlines itself red (ConstantPicker._refresh_validity); the reason
        # belongs here, where it can be read without hovering.
        self._typo_lbl = QLabel('')
        self._typo_lbl.setStyleSheet('color:#e74c3c;font-size:11px;')
        self._typo_lbl.setWordWrap(True)
        self._typo_lbl.hide()
        layout.addWidget(self._typo_lbl)
        for picker in self._widget.findChildren(ConstantPicker):
            picker.currentTextChanged.connect(
                lambda _t: self._refresh_typo_note())
        self._refresh_typo_note()

        # Button row
        btn_layout = QHBoxLayout()

        # Add "Go To →" button if the widget has a navigable label field
        self._goto_btn = None
        if hasattr(self._widget, 'label_combo'):
            self._goto_btn = QPushButton('Go To \u2192')
            self._goto_btn.setToolTip(
                'Save changes and navigate to the target script')
            self._goto_btn.clicked.connect(self._on_goto)
            btn_layout.addWidget(self._goto_btn)

        btn_layout.addStretch()

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        btn_layout.addWidget(buttons)

        layout.addLayout(btn_layout)

    def _refresh_typo_note(self):
        """Say what the red box means, for every box that has gone red.

        Deliberately a note and not a block: a project can name constants this
        editor has not parsed, so "I don't recognise this" is not the same as
        "this is wrong". Only a genuinely missing required value stops OK.
        """
        if not hasattr(self, '_typo_lbl'):
            return
        reasons = []
        for picker in self._widget.findChildren(ConstantPicker):
            reason = picker.invalid_reason()
            if reason and reason not in reasons:
                reasons.append(reason)
        self._typo_lbl.setText('⚠ ' + '\n⚠ '.join(reasons))
        self._typo_lbl.setVisible(bool(reasons))

    def accept(self):
        """Refuse to close while the command could not be assembled.

        The editor must not be able to write a script the build will reject;
        a required parameter left empty is caught here, at the dialog the user
        is looking at, rather than surfacing as an assembler error long after.
        """
        problem = None
        try:
            problem = self._widget.validation_error()
        except Exception:
            problem = None
        if not problem:
            # Nothing bespoke to say, so check the command against the macro the
            # project actually declares for it. This catches the whole class at
            # once: an audit found 84 of the 127 commands the editor offers
            # could be saved with a required parameter left empty.
            try:
                from eventide.backend.macro_params import (
                    missing_required, describe_missing)
                tup = self._widget.to_tuple()
                missing = missing_required(_PROJECT_ROOT, tup[0], tup[1:])
                if missing:
                    problem = describe_missing(tup[0], missing)
            except Exception:
                problem = None
        if problem:
            QMessageBox.warning(self, 'Not finished yet', problem)
            return
        super().accept()

    def _on_goto(self):
        """Handle Go To button — save the target label and close."""
        if hasattr(self._widget, 'label_combo'):
            self._goto_label = self._widget.label_combo.currentText().strip()
        if self._goto_label:
            self.done(self.GoToResult)

    def result_tuple(self) -> tuple:
        """Return the edited command tuple."""
        return self._widget.to_tuple()

    @staticmethod
    def edit_command(cmd_tuple: tuple, parent=None) -> tuple | None:
        """Show the dialog and return the edited tuple, or None if cancelled."""
        dlg = _CommandEditDialog(cmd_tuple, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.result_tuple()
        return None


class _CommandWidget(QWidget):
    """Base for all command-type widgets. Subclasses implement to_tuple()."""

    # Override to True in no-arg widgets (no parameters to edit)
    _header_only = False

    def to_tuple(self) -> tuple:
        return ('nop',)

    def friendly_name(self) -> str:
        return 'Command'

    def validation_error(self) -> str | None:
        """A plain-English reason this command cannot be written yet, or None.

        Some script macros declare a parameter as required (`song:req`,
        for instance), and a command missing one does not fail in the editor
        or in game — it fails the BUILD, hours later, as an assembler error
        naming a macro and a line number:

            scripts.inc:69: Missing value for required parameter `song`
                            of macro `savebgm'

        Nothing connects that back to the dialog it came from. A widget whose
        fields can be left empty should say so here instead, and the dialog
        refuses to close until it is filled in. Returning None means fine.
        """
        return None


# ═════════════════════════════════════════════════════════════════════════════
# Page 1 commands — Dialogue & Logic
# ═════════════════════════════════════════════════════════════════════════════

class _MessageWidget(_CommandWidget):
    """Show Message / msgbox — text editor with character limit enforcement.

    The optional ``render`` parameter selects between Normal (``.string``
    + ``msgbox``) and Braille (``.braille`` + ``braillemessage``)
    output. Defaults to Normal. The render-type dropdown is always
    visible; switching to Braille greys out the type combo (because
    ``braillemessage`` doesn't take a MSGBOX type) and disables
    formatting buttons.

    On construction, reads ``_DIALOG_CONTEXT`` (populated by the event
    editor when the user picks an event / changes its NPC graphic) to
    pick the *implicit* foreground color for the editor preview. Lets
    the user see the runtime color of NPC dialogue (red for FEMALE
    sprites, blue for MALE) without inserting any color tokens — the
    in-engine ``AddTextPrinterDiffStyle`` does that at runtime, so the
    editor preview mirrors it for an accurate WYSIWYG.
    """

    def __init__(self, label_name=None, text='', msg_type='', parent=None,
                 render='normal'):
        from ui.game_text_edit import GameTextEdit

        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        top = QHBoxLayout()
        top.addWidget(QLabel('Label:'))
        self.label_combo = _make_label_combo(label_name or '')
        self.label_combo.setPlaceholderText('(inline text if empty)')
        self.label_combo.setToolTip(_tt(
            'Text label name in text.inc\n'
            'Leave empty to use inline text instead of a named label'))
        top.addWidget(self.label_combo, 1)

        top.addWidget(QLabel('Type:'))
        self.type_combo = QComboBox()
        self.type_combo.setEditable(True)
        self.type_combo.setToolTip(_tt(
            'Message box style:\n'
            'MSGBOX_DEFAULT — standard dialogue box\n'
            'MSGBOX_YESNO — yes/no choice\n'
            'MSGBOX_AUTOCLOSE — closes after a delay\n'
            'MSGBOX_NPC — talk to NPC (face player)\n'
            'MSGBOX_SIGN — signpost style'))
        self.type_combo.addItems(ConstantsManager.MSG_TYPES)
        if msg_type:
            idx = self.type_combo.findText(msg_type)
            if idx >= 0:
                self.type_combo.setCurrentIndex(idx)
            else:
                self.type_combo.setEditText(msg_type)
        else:
            self.type_combo.setCurrentIndex(0)
        self.type_combo.setMaximumWidth(200)
        top.addWidget(self.type_combo)

        # Render-type dropdown — Normal vs Braille. Braille messages
        # compile through the .braille preprocessor directive and are
        # invoked with `braillemessage` instead of `msgbox`. Letters get
        # remapped to braille glyph indices at preprocess time, so they
        # render as actual dot patterns in the game window.
        top.addWidget(QLabel('Render:'))
        self.render_combo = QComboBox()
        self.render_combo.addItems(['Normal', 'Braille', 'Text Only'])
        _render = str(render).lower()
        if _render == 'braille':
            self.render_combo.setCurrentIndex(1)
        elif _render == 'raw':
            self.render_combo.setCurrentIndex(2)
        self.render_combo.setMaximumWidth(130)
        self.render_combo.setToolTip(_tt(
            'Normal — regular dialogue (.string + msgbox). Shows the box, '
            'waits for the player, then closes it.\n'
            'Braille — compiles via .braille + braillemessage. Plain '
            'letters only; colors and tokens are disabled because the '
            'braille font has its own glyph table that doesn\'t share '
            'character codes with normal text.\n'
            'Text Only — the bare `message` command. Puts the words on '
            'screen and nothing else: no waiting and no closing, so the '
            'script decides what happens next. Use it before a choice box '
            'or a multichoice, which need the window left open.'))
        top.addWidget(self.render_combo)

        layout.addLayout(top)

        # GameTextEdit handles escape codes, $ stripping, char limits,
        # the formatting toolbar, color preview, and right-click insert menu
        self.text_edit = GameTextEdit(max_chars_per_line=36, max_lines=20)
        self.text_edit.setMaximumHeight(120)
        self.text_edit.setPlaceholderText('Message text...')
        self.text_edit.set_eventide_text(text or '')
        # Apply the implicit color preview based on this NPC's graphic
        # ID (FEMALE → red, MALE → blue, else dark gray) to match what
        # the in-game runtime will render. _refresh_dialog_context()
        # is called by the event editor on event-load and gfx-change.
        try:
            self.text_edit.set_implicit_color(_implicit_color_from_context())
        except Exception:
            pass
        layout.addWidget(self.text_edit)

        # Wire braille mode toggle → editor visual treatment + toolbar
        # button enable/disable. Type combo is greyed out in braille
        # because braillemessage doesn't accept a MSGBOX_TYPE arg.
        def _on_render_changed(idx: int) -> None:
            is_braille = (idx == 1)
            self.text_edit.set_braille_mode(is_braille)
            # Neither braillemessage nor the bare `message` command takes a
            # MSGBOX_TYPE argument, so the type combo is dead in both modes.
            self.type_combo.setEnabled(idx == 0)
        self.render_combo.currentIndexChanged.connect(_on_render_changed)
        # Apply the initial state once.
        _on_render_changed(self.render_combo.currentIndex())

        # "Raw…" — the text box above is WYSIWYG and hides {COLOR}/{SHADOW}
        # tokens as formatting. This opens the literal .string content so the
        # user can see and delete those tokens directly.
        self._btn_raw = QPushButton('Raw…')
        self._btn_raw.setMaximumWidth(60)
        self._btn_raw.setToolTip(_tt(
            'View/edit the raw message text with its {COLOR}/{SHADOW} tokens\n'
            'shown as literal text — use it to strip colour formatting blocks.'))
        self._btn_raw.clicked.connect(self._edit_raw_text)
        top.addWidget(self._btn_raw)

    def _edit_raw_text(self):
        """Popup to edit the raw .string content (control codes visible)."""
        from PyQt6.QtWidgets import QVBoxLayout, QLabel
        raw = self.text_edit.get_eventide_text()
        dlg = QDialog(self)
        dlg.setWindowTitle('Raw Message Text')
        dlg.resize(520, 260)
        v = QVBoxLayout(dlg)
        lbl = QLabel('Edit the literal text. {COLOR X}/{SHADOW X} tokens are '
                     'shown as-is — delete them to remove colour formatting.')
        lbl.setWordWrap(True)
        lbl.setStyleSheet('color:#aaa;font-size:11px;')
        v.addWidget(lbl)
        box = QPlainTextEdit()
        box.setPlainText(raw)
        v.addWidget(box, 1)
        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.text_edit.set_eventide_text(box.toPlainText())

    def to_tuple(self):
        label = self.label_combo.currentText().strip() or None
        text = self.text_edit.get_eventide_text()
        msg_type = self.type_combo.currentText().strip()
        render = {1: 'braille', 2: 'raw'}.get(
            self.render_combo.currentIndex(), 'normal')
        # Tuple stays 4-element for normal messages so existing readers
        # don't change. Braille and Text Only add a 5th render token.
        if render != 'normal':
            # Neither mode carries a MSGBOX type — drop it rather than
            # round-tripping a value the writer would ignore.
            return ('message', label, text, '', render)
        return ('message', label, text, msg_type)

    def friendly_name(self):
        return 'Show Message'


class _YesNoWidget(_CommandWidget):
    """Yes/No choice box — yesnobox x, y."""
    def __init__(self, x=0, y=0, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Position — X:'))
        self.x_spin = QSpinBox()
        self.x_spin.setRange(0, 29)
        self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt('Horizontal position of the choice box on screen (0–29 tiles)'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox()
        self.y_spin.setRange(0, 19)
        self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt('Vertical position of the choice box on screen (0–19 tiles)'))
        layout.addWidget(self.y_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('yesnobox', f'{self.x_spin.value()}, {self.y_spin.value()}')

    def friendly_name(self):
        return 'Yes/No Choice'


class _MultiChoiceWidget(_CommandWidget):
    """Multi-choice box — multichoice x, y, list_id, allow_cancel."""
    def __init__(self, x=0, y=0, list_id='0', cancel='0', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 29); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt('Horizontal position of the choice box (0–29 tiles)'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 19); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt('Vertical position of the choice box (0–19 tiles)'))
        layout.addWidget(self.y_spin)
        layout.addWidget(QLabel('Choices:'))
        self.list_edit = _make_constant_combo(
            'MULTICHOICE_', list_id,
            tip='Which set of options to show. These are the option lists the '
                'project defines.')
        layout.addWidget(self.list_edit, 1)
        self.cancel_check = QCheckBox('Allow Cancel')
        self.cancel_check.setToolTip(_tt('If checked, pressing B closes the menu and returns a cancel value'))
        self.cancel_check.setChecked(str(cancel) != '0')
        layout.addWidget(self.cancel_check)
        layout.addStretch()

    def to_tuple(self):
        cancel = '1' if self.cancel_check.isChecked() else '0'
        return ('multichoice', f'{self.x_spin.value()}, {self.y_spin.value()}, '
                f'{self.list_edit.selected_value()}, {cancel}')

    def friendly_name(self):
        return 'Multi-Choice Box'


class _SetFlagWidget(_CommandWidget):
    """Set Flag — searchable flag picker, plus a shortcut to a spare flag.

    Picking a flag by hand means scrolling a list of thousands and hoping the
    one chosen is not already doing a job somewhere else in the project. The
    Find unused button does that search instead.
    """
    def __init__(self, flag='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Flag:'))
        self.picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.picker.setToolTip(_tt('Turn this flag ON — it stays on until cleared\nType to search flag names'))
        if flag:
            self.picker.set_constant(flag)
        layout.addWidget(self.picker, 1)

        self._btn_find = QPushButton('Find unused')
        self._btn_find.setMaximumWidth(92)
        self._btn_find.setToolTip(_tt(
            'Pick a flag nothing else in the project uses.\n'
            'Saves scrolling the list and hoping.'))
        self._btn_find.clicked.connect(self._on_find_unused)
        layout.addWidget(self._btn_find)
        # No tab to ask when the editor has not registered its hook (tests,
        # or a widget built before a project is open) — hide rather than
        # offer a button that cannot do anything.
        self._btn_find.setVisible(_FIND_UNUSED_FLAG_CB is not None)

    def _on_find_unused(self):
        if _FIND_UNUSED_FLAG_CB is None:
            return
        found = _FIND_UNUSED_FLAG_CB(1)
        if not found:
            QMessageBox.information(
                self, 'Find Unused Flag',
                'No unused flag constants are left in the project.\n\n'
                'Use Variables & Flags to add more, or free one up.')
            return
        self.picker.set_constant(found[0])

    def to_tuple(self):
        return ('setflag', self.picker.selected_constant())

    def friendly_name(self):
        return 'Set Flag'


class _ClearFlagWidget(_CommandWidget):
    """Clear Flag — searchable flag picker."""
    def __init__(self, flag='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Flag:'))
        self.picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.picker.setToolTip(_tt('Turn this flag OFF — resets it to its default state\nType to search flag names'))
        if flag:
            self.picker.set_constant(flag)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('clearflag', self.picker.selected_constant())

    def friendly_name(self):
        return 'Clear Flag'


class _CheckFlagWidget(_CommandWidget):
    """Check Flag — searchable flag picker."""
    def __init__(self, flag='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Flag:'))
        self.picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.picker.setToolTip(_tt('Check whether this flag is ON or OFF\nResult is used by the next conditional command'))
        if flag:
            self.picker.set_constant(flag)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('checkflag', self.picker.selected_constant())

    def friendly_name(self):
        return 'Check Flag'


class _SetVarWidget(_CommandWidget):
    """Set Variable — var picker + value, plus a shortcut to a spare variable.

    The same shortcut Set Flag has had: picking a variable by hand means
    scrolling a list of thousands and hoping the one chosen is not already
    doing a job somewhere else in the project.
    """
    def __init__(self, var='', value='0', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Variable:'))
        self.picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.picker.setToolTip(_tt('Set this variable to a specific value\nType to search variable names'))
        if var:
            self.picker.set_constant(var)
        layout.addWidget(self.picker, 1)

        self._btn_find = QPushButton('Find unused')
        self._btn_find.setMaximumWidth(92)
        self._btn_find.setToolTip(_tt(
            'Pick a lasting variable nothing else in the project uses.\n'
            'Saves scrolling the list and hoping.'))
        self._btn_find.clicked.connect(self._on_find_unused)
        layout.addWidget(self._btn_find)
        # No tab to ask when the editor has not registered its hook (tests,
        # or a widget built before a project is open) — hide rather than
        # offer a button that cannot do anything.
        self._btn_find.setVisible(_FIND_UNUSED_VAR_CB is not None)

        layout.addWidget(QLabel('Value:'))
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('The value to store in the variable (0–65535)'))
        layout.addWidget(self.value_combo)

    def _on_find_unused(self):
        if _FIND_UNUSED_VAR_CB is None:
            return
        found = _FIND_UNUSED_VAR_CB()
        if not found:
            QMessageBox.information(
                self, 'Find Unused Variable',
                'No free variable could be found in this project.\n\n'
                'Use Variables & Flags to review which ones could be '
                'reclaimed.')
            return
        self.picker.set_constant(found)

    def to_tuple(self):
        return ('setvar', f'{self.picker.selected_constant()}, {self.value_combo.selected_value()}')

    def friendly_name(self):
        return 'Set Variable'


class _AddVarWidget(_CommandWidget):
    """Add to Variable — var picker + amount."""
    def __init__(self, var='', value='1', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Variable:'))
        self.picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.picker.setToolTip(_tt('Add a value to this variable (variable += amount)'))
        if var:
            self.picker.set_constant(var)
        layout.addWidget(self.picker, 1)
        layout.addWidget(QLabel('Amount:'))
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('How much to add to the variable'))
        layout.addWidget(self.value_combo)

    def to_tuple(self):
        return ('addvar', f'{self.picker.selected_constant()}, {self.value_combo.selected_value()}')

    def friendly_name(self):
        return 'Add to Variable'


class _SubVarWidget(_CommandWidget):
    """Subtract from Variable."""
    def __init__(self, var='', value='1', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Variable:'))
        self.picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.picker.setToolTip(_tt('Subtract a value from this variable (variable -= amount)'))
        if var:
            self.picker.set_constant(var)
        layout.addWidget(self.picker, 1)
        layout.addWidget(QLabel('Amount:'))
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('How much to subtract from the variable'))
        layout.addWidget(self.value_combo)

    def to_tuple(self):
        return ('subvar', f'{self.picker.selected_constant()}, {self.value_combo.selected_value()}')

    def friendly_name(self):
        return 'Subtract from Variable'


class _CompareVarWidget(_CommandWidget):
    """Compare Variable to Value — for conditional checks."""
    def __init__(self, var='', value='0', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Variable:'))
        self.picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.picker.setToolTip(_tt(
            'Compare this variable against a value\n'
            'Use with goto_if/call_if to branch based on the result'))
        if var:
            self.picker.set_constant(var)
        layout.addWidget(self.picker, 1)
        layout.addWidget(QLabel('Value:'))
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('The value to compare the variable against'))
        layout.addWidget(self.value_combo)

    def to_tuple(self):
        return ('compare_var_to_value', f'{self.picker.selected_constant()}, {self.value_combo.selected_value()}')

    def friendly_name(self):
        return 'Compare Variable to Value'


def _make_label_combo(value=''):
    """Create a searchable combo populated with script labels from the current map."""
    combo = QComboBox()
    combo.setEditable(True)
    combo.setMinimumWidth(160)
    # First item is blank — means "none" / not set
    combo.addItem('')
    if _SCRIPT_LABELS:
        combo.addItems(_SCRIPT_LABELS)
    completer = QCompleter(
        _SCRIPT_LABELS or [], combo)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    combo.setCompleter(completer)
    if value:
        idx = combo.findText(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        else:
            combo.setEditText(value)
    else:
        combo.setCurrentIndex(0)  # Select the blank entry
    return combo


def _object_choice_label(raw: str, obj: dict) -> str:
    """A readable one-line label for an object-event dropdown entry.

    Says who the character is and what sprite they use, e.g.
    ``Joe — Man`` or ``Object 4 — Item Ball``, so the user is not asked
    to recognise a bare local id.
    """
    gfx = str(obj.get('graphics_id') or '')
    sprite = ''
    if gfx:
        sprite = gfx.replace('OBJ_EVENT_GFX_', '').replace('_', ' ').title()

    # Item balls read better as the item they hold.
    if gfx == 'OBJ_EVENT_GFX_ITEM_BALL':
        for page in obj.get('_pages', []) or []:
            for cmd in page.get('commands', []) or []:
                if cmd and cmd[0] == 'finditem' and len(cmd) > 1:
                    item = cmd[1].strip().split(',')[0].strip()
                    if item:
                        return f'Item ball — {_resolve_name(item)}'
    name = raw
    if name.startswith('LOCALID_'):
        name = name[len('LOCALID_'):].replace('_', ' ').title()
    elif name.isdigit():
        name = f'Object {name}'
    return f'{name} — {sprite}' if sprite else name


class _ObjectPicker(QComboBox):
    """Pick which character a command acts on.

    Shows a readable label for every object on the current map and hands
    back the raw local id the script needs. Stays editable so an id that
    is not on this map (another map's object, a constant from somewhere
    else) can still be typed in by hand.
    """

    def __init__(self, value='', parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setMinimumWidth(240)
        self.setToolTip(_tt(
            'Which character this acts on. Pick one from this map, or type an '
            'id by hand if it lives on another map.'))
        for raw, label in (_OBJECT_CHOICES or
                           [(r, r) for r in _OBJECT_LOCAL_IDS]):
            self.addItem(label, raw)
        completer = QCompleter([self.itemText(i) for i in range(self.count())],
                               self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompleter(completer)
        self.set_object(value)

    def set_object(self, raw: str):
        """Select the entry for a raw local id, or show the id as typed text."""
        raw = (raw or '').strip()
        if not raw:
            return
        idx = self.findData(raw)
        if idx < 0:
            idx = self.findText(raw)
        if idx >= 0:
            self.setCurrentIndex(idx)
        else:
            self.setEditText(raw)

    def selected_object(self) -> str:
        """The raw local id to write into the script.

        Reads the id off the entry that is selected rather than looking the
        text up again, so two entries sharing a label can't hand back the
        wrong constant. Text the user typed by hand is returned as typed —
        an id this editor doesn't recognise is still written back unchanged.
        """
        text = self.currentText().strip()
        idx = self.currentIndex()
        if idx >= 0 and self.itemText(idx).strip() == text:
            data = self.itemData(idx)
            if data:
                return str(data)
        return text


_METATILE_CHOICES_CACHE: list[str] | None = None


def _metatile_choices() -> list[str]:
    """Every metatile name the project defines.

    These live in their own header and are written in hex with mixed-case
    names, so the general constant scanner used by the value picker does not
    see them. Nothing here knows the name of a single tileset — whatever the
    project calls its tiles is what shows up.
    """
    global _METATILE_CHOICES_CACHE
    if _METATILE_CHOICES_CACHE is not None:
        return _METATILE_CHOICES_CACHE
    names: list[str] = []
    root = ConstantsManager.root()
    if root:
        header = Path(root) / 'include' / 'constants' / 'metatile_labels.h'
        try:
            text = header.read_text(encoding='utf-8', errors='replace')
        except OSError:
            text = ''
        names = sorted(set(re.findall(
            r'^[ \t]*#define[ \t]+(METATILE_\w+)[ \t]', text, re.M)))
    _METATILE_CHOICES_CACHE = names
    return names


def _make_constant_combo(prefix: str, value='', *, tip='', choices=None,
                         numbers=True):
    """An editable picker over every constant in the project whose name starts
    with ``prefix``.

    The point is that the user picks a name they can read instead of typing a
    number nobody can remember. It stays editable so a raw number still works
    for anything the project has not given a name to.
    """
    pool = choices if choices is not None else [
        c for c in _value_choices() if c.startswith(prefix)]
    combo = ValuePicker(pool, str(value), include_numbers=numbers)
    if tip:
        combo.setToolTip(_tt(tip))
    return combo


def _text_labels() -> list[str]:
    """The text labels in the current map's script file, for commands that
    point at a block of text rather than carrying it inline."""
    texts = _ALL_SCRIPTS.get('__texts__') or {}
    try:
        return sorted(texts.keys())
    except AttributeError:
        return []


def _make_object_combo(value=''):
    """Create a who-is-this picker for the current map's object events."""
    return _ObjectPicker(value)


_VALUE_CHOICES_CACHE: list[str] | None = None


def _value_choices() -> list[str]:
    """Constants a script variable might sensibly be SET to.

    Scanned from the project's own headers rather than listed here, so a
    project's invented constant families show up like any other and nothing
    in this file names a single game constant.

    Excluded on purpose:
      * ``FLAG_*`` and ``VAR_*`` — those are ADDRESSES of storage, not values.
        Offering them as values is how you get a script that sets a variable
        to the number 0x4000 and nobody can work out why.
      * Anything defined as a hex literal or an expression, which is almost
        always an address, a bitmask or a struct offset rather than a value
        somebody would pick from a list.
    """
    global _VALUE_CHOICES_CACHE
    if _VALUE_CHOICES_CACHE is not None:
        return _VALUE_CHOICES_CACHE

    found: set[str] = set()
    root = ConstantsManager.root()
    if root:
        # MULTILINE matters: without it ^ and $ anchor to the whole file and
        # only the very first line could ever match.
        pat = re.compile(
            r'^[ \t]*#define[ \t]+([A-Z][A-Z0-9_]{2,})[ \t]+(\d+)[ \t]*'
            r'(?://.*|/\*.*)?$', re.M)
        inc = Path(root) / 'include' / 'constants'
        if inc.is_dir():
            for header in inc.rglob('*.h'):
                try:
                    text = header.read_text(encoding='utf-8', errors='replace')
                except Exception:
                    continue
                for m in pat.finditer(text):
                    name = m.group(1)
                    if name.startswith(('FLAG_', 'VAR_')):
                        continue
                    if name.endswith(('_COUNT', '_MAX', '_NONE', '_START',
                                      '_END')):
                        continue
                    found.add(name)
    # The curated lists the editor already loads, in case a project keeps
    # these somewhere the scan above does not reach.
    for extra in (ConstantsManager.ITEMS, ConstantsManager.SPECIES,
                  ConstantsManager.MOVES):
        found.update(extra or [])

    _VALUE_CHOICES_CACHE = sorted(found)
    return _VALUE_CHOICES_CACHE


def _make_value_combo(value='0'):
    """A searchable picker of numbers AND the project's own constants.

    Replaced a hardcoded ``0 1 2 3 4 5 TRUE FALSE`` list in a 100px box. That
    box could not show its own contents, and for any value that was not a
    single digit the only way in was to type the constant from memory —
    which is exactly what somebody who does not write code cannot do.
    """
    return ValuePicker(_value_choices(), value)


class _GotoIfCompareWidget(_CommandWidget):
    """Conditional Goto (compare) — goto_if_eq/ne/lt/ge/le/gt VAR, VALUE, LABEL.

    Two-row layout:
      Row 1: Variable picker | comparison operator | value
      Row 2: → Target label picker
    """
    # Spelled out rather than ==/!=/<, which only read as anything
    # to someone who already writes code. The command written to
    # the script is unchanged — this is just the label.
    _COMPARE_OPS = [
        ('goto_if_eq', 'is exactly'),
        ('goto_if_ne', 'is NOT'),
        ('goto_if_lt', 'is less than'),
        ('goto_if_ge', 'is at least'),
        ('goto_if_le', 'is at most'),
        ('goto_if_gt', 'is more than'),
    ]

    def __init__(self, cmd='goto_if_eq', var='', value='', label='', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)

        # Row 1: Variable | operator | value
        row1 = QHBoxLayout()
        row1.addWidget(QLabel('Variable:'))
        self.var_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var_picker.setToolTip(_tt('The variable to check'))
        if var:
            self.var_picker.set_constant(var)
        row1.addWidget(self.var_picker, 1)
        self.op_combo = QComboBox()
        self.op_combo.setToolTip(_tt('Comparison: jump only when this condition is true'))
        for raw, pretty in self._COMPARE_OPS:
            self.op_combo.addItem(pretty, raw)
        idx = self.op_combo.findData(cmd)
        if idx >= 0:
            self.op_combo.setCurrentIndex(idx)
        row1.addWidget(self.op_combo)
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('The value to compare against'))
        row1.addWidget(self.value_combo)
        outer.addLayout(row1)

        # Row 2: → Target label
        row2 = QHBoxLayout()
        row2.addWidget(QLabel('→ Goto:'))
        self.label_combo = _make_label_combo(label)
        self.label_combo.setToolTip(_tt('Jump to this script label if the condition is true\nExecution continues from there (does not return)'))
        row2.addWidget(self.label_combo, 1)
        outer.addLayout(row2)

    def to_tuple(self):
        op = self.op_combo.currentData() or self._cmd
        return (op, self.var_picker.selected_constant(),
                self.value_combo.selected_value(),
                self.label_combo.currentText().strip())

    def friendly_name(self):
        op = self.op_combo.currentData() or self._cmd
        names = dict(self._COMPARE_OPS)
        return f'If Var {names.get(op, "==")} → Goto'


class _GotoIfFlagWidget(_CommandWidget):
    """Conditional Goto (flag) — goto_if_set/unset FLAG, LABEL.

    Two-row layout:
      Row 1: Flag picker | set/unset toggle
      Row 2: → Target label picker
    """

    def __init__(self, cmd='goto_if_set', flag='', label='', parent=None):
        super().__init__(parent)
        self._is_set = cmd.endswith('_set')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)

        # Row 1: Flag | set/unset
        row1 = QHBoxLayout()
        row1.addWidget(QLabel('Flag:'))
        self.flag_picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.flag_picker.setToolTip(_tt('The flag to check'))
        if flag:
            self.flag_picker.set_constant(flag)
        row1.addWidget(self.flag_picker, 1)
        self.state_combo = QComboBox()
        self.state_combo.setToolTip(_tt('Jump when the flag is SET (ON) or NOT set (OFF)'))
        self.state_combo.addItem('is SET', 'goto_if_set')
        self.state_combo.addItem('is NOT set', 'goto_if_unset')
        self.state_combo.setCurrentIndex(0 if self._is_set else 1)
        row1.addWidget(self.state_combo)
        outer.addLayout(row1)

        # Row 2: → Target label
        row2 = QHBoxLayout()
        row2.addWidget(QLabel('→ Goto:'))
        self.label_combo = _make_label_combo(label)
        self.label_combo.setToolTip(_tt('Jump to this script label if the flag matches\nExecution continues from there (does not return)'))
        row2.addWidget(self.label_combo, 1)
        outer.addLayout(row2)

    def to_tuple(self):
        cmd = self.state_combo.currentData()
        return (cmd, self.flag_picker.selected_constant(),
                self.label_combo.currentText().strip())

    def friendly_name(self):
        state = 'Set' if self.state_combo.currentData() == 'goto_if_set' else 'Not Set'
        return f'If Flag {state} → Goto'


class _CallIfCompareWidget(_CommandWidget):
    """Conditional Call (compare) — call_if_eq/ne/lt/ge VAR, VALUE, LABEL.

    Two-row layout:
      Row 1: Variable picker | comparison operator | value
      Row 2: → Target label picker
    """
    # Spelled out rather than ==/!=/<, which only read as anything
    # to someone who already writes code. The command written to
    # the script is unchanged — this is just the label.
    _COMPARE_OPS = [
        ('call_if_eq', 'is exactly'),
        ('call_if_ne', 'is NOT'),
        ('call_if_lt', 'is less than'),
        ('call_if_gt', 'is more than'),
        ('call_if_le', 'is at most'),
        ('call_if_ge', 'is at least'),
    ]

    def __init__(self, cmd='call_if_eq', var='', value='', label='', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)

        # Row 1: Variable | operator | value
        row1 = QHBoxLayout()
        row1.addWidget(QLabel('Variable:'))
        self.var_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var_picker.setToolTip(_tt('The variable to check'))
        if var:
            self.var_picker.set_constant(var)
        row1.addWidget(self.var_picker, 1)
        self.op_combo = QComboBox()
        self.op_combo.setToolTip(_tt('Comparison: call only when this condition is true'))
        for raw, pretty in self._COMPARE_OPS:
            self.op_combo.addItem(pretty, raw)
        idx = self.op_combo.findData(cmd)
        if idx >= 0:
            self.op_combo.setCurrentIndex(idx)
        row1.addWidget(self.op_combo)
        self.value_combo = _make_value_combo(value)
        self.value_combo.setToolTip(_tt('The value to compare against'))
        row1.addWidget(self.value_combo)
        outer.addLayout(row1)

        # Row 2: → Target label
        row2 = QHBoxLayout()
        row2.addWidget(QLabel('→ Call:'))
        self.label_combo = _make_label_combo(label)
        self.label_combo.setToolTip(_tt('Call this script label if the condition is true\nExecution returns here after the called script ends'))
        row2.addWidget(self.label_combo, 1)
        outer.addLayout(row2)

    def to_tuple(self):
        op = self.op_combo.currentData() or self._cmd
        return (op, self.var_picker.selected_constant(),
                self.value_combo.selected_value(),
                self.label_combo.currentText().strip())

    def friendly_name(self):
        op = self.op_combo.currentData() or self._cmd
        names = dict(self._COMPARE_OPS)
        return f'If Var {names.get(op, "==")} → Call'


class _CallIfFlagWidget(_CommandWidget):
    """Conditional Call (flag) — call_if_set/unset FLAG, LABEL.

    Two-row layout:
      Row 1: Flag picker | set/unset toggle
      Row 2: → Target label picker
    """

    def __init__(self, cmd='call_if_set', flag='', label='', parent=None):
        super().__init__(parent)
        self._is_set = cmd.endswith('_set')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(2)

        # Row 1: Flag | set/unset
        row1 = QHBoxLayout()
        row1.addWidget(QLabel('Flag:'))
        self.flag_picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.flag_picker.setToolTip(_tt('The flag to check'))
        if flag:
            self.flag_picker.set_constant(flag)
        row1.addWidget(self.flag_picker, 1)
        self.state_combo = QComboBox()
        self.state_combo.setToolTip(_tt('Call when the flag is SET (ON) or NOT set (OFF)'))
        self.state_combo.addItem('is SET', 'call_if_set')
        self.state_combo.addItem('is NOT set', 'call_if_unset')
        self.state_combo.setCurrentIndex(0 if self._is_set else 1)
        row1.addWidget(self.state_combo)
        outer.addLayout(row1)

        # Row 2: → Target label
        row2 = QHBoxLayout()
        row2.addWidget(QLabel('→ Call:'))
        self.label_combo = _make_label_combo(label)
        self.label_combo.setToolTip(_tt('Call this script label if the flag matches\nExecution returns here after the called script ends'))
        row2.addWidget(self.label_combo, 1)
        outer.addLayout(row2)

    def to_tuple(self):
        cmd = self.state_combo.currentData()
        return (cmd, self.flag_picker.selected_constant(),
                self.label_combo.currentText().strip())

    def friendly_name(self):
        state = 'Set' if self.state_combo.currentData() == 'call_if_set' else 'Not Set'
        return f'If Flag {state} → Call'


class _CallWidget(_CommandWidget):
    """Call Script — searchable label dropdown."""
    def __init__(self, script='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Call:'))
        self.label_combo = _make_label_combo(script)
        self.label_combo.setToolTip(_tt('Call a sub-script — execution returns here when it hits "return"'))
        layout.addWidget(self.label_combo, 1)

    def to_tuple(self):
        return ('call', self.label_combo.currentText().strip())

    def friendly_name(self):
        return 'Call Script'


class _GotoWidget(_CommandWidget):
    """Goto — searchable label dropdown."""
    def __init__(self, label='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Goto:'))
        self.label_combo = _make_label_combo(label)
        self.label_combo.setToolTip(_tt('Jump to another script label — execution does NOT return'))
        layout.addWidget(self.label_combo, 1)

    def to_tuple(self):
        return ('goto', self.label_combo.currentText().strip())

    def friendly_name(self):
        return 'Goto'


class _EndWidget(_CommandWidget):
    """End Script — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('End Script'))
        layout.addStretch()

    def to_tuple(self):
        return ('end',)

    def friendly_name(self):
        return 'End Script'


class _ReturnWidget(_CommandWidget):
    """Return from Script — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Return from Script'))
        layout.addStretch()

    def to_tuple(self):
        return ('return',)

    def friendly_name(self):
        return 'Return'


class _SpecialWidget(_CommandWidget):
    """Special function call — searchable dropdown of special function names."""
    def __init__(self, special_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Special:'))
        self.id_combo = QComboBox()
        self.id_combo.setEditable(True)
        self.id_combo.setMinimumWidth(200)
        self.id_combo.setToolTip(_tt(
            'Call a built-in special function by name\n'
            'These are C functions registered in data/specials.inc\n'
            'Type to search — e.g. HealPlayerParty, ShakeScreen'))
        if ConstantsManager.SPECIALS:
            self.id_combo.addItems(ConstantsManager.SPECIALS)
        completer = QCompleter(ConstantsManager.SPECIALS or [], self.id_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.id_combo.setCompleter(completer)
        if special_id:
            idx = self.id_combo.findText(str(special_id))
            if idx >= 0:
                self.id_combo.setCurrentIndex(idx)
            else:
                self.id_combo.setEditText(str(special_id))
        layout.addWidget(self.id_combo, 1)

    def to_tuple(self):
        return ('special', self.id_combo.currentText().strip())

    def friendly_name(self):
        return 'Special Function'


class _SpecialVarWidget(_CommandWidget):
    """Special Var — store result of a special function into a variable."""
    def __init__(self, dest_var='VAR_RESULT', special_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Dest Var:'))
        self.var_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var_picker.setToolTip(_tt('Variable to store the special function result in\nUsually VAR_RESULT'))
        if dest_var:
            self.var_picker.set_constant(dest_var)
        layout.addWidget(self.var_picker, 1)
        layout.addWidget(QLabel('Special:'))
        self.id_combo = QComboBox()
        self.id_combo.setEditable(True)
        self.id_combo.setMinimumWidth(200)
        self.id_combo.setToolTip(_tt('Special function to call — its return value is stored in the variable'))
        if ConstantsManager.SPECIALS:
            self.id_combo.addItems(ConstantsManager.SPECIALS)
        completer = QCompleter(ConstantsManager.SPECIALS or [], self.id_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.id_combo.setCompleter(completer)
        if special_id:
            idx = self.id_combo.findText(str(special_id))
            if idx >= 0:
                self.id_combo.setCurrentIndex(idx)
            else:
                self.id_combo.setEditText(str(special_id))
        layout.addWidget(self.id_combo, 1)

    def to_tuple(self):
        return ('specialvar', f'{self.var_picker.selected_constant()}, '
                f'{self.id_combo.currentText().strip()}')

    def friendly_name(self):
        return 'Special Var (Store Result)'


class _WaitbuttonWidget(_CommandWidget):
    """Wait for Button Press — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for Button Press'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitbuttonpress',)

    def friendly_name(self):
        return 'Wait for Button Press'


# ═════════════════════════════════════════════════════════════════════════════
# Page 2 commands — World & Characters
# ═════════════════════════════════════════════════════════════════════════════

class _WarpWidget(_CommandWidget):
    """Warp Player — map picker + optional warp ID + coordinates.

    The engine's warp macro takes the destination map plus up to three more
    arguments: an optional warp ID and an optional x/y pair. Warp ID -1 in
    the spinner means "not given", which reproduces the shorter
    ``warp MAP, x, y`` form exactly.
    """
    def __init__(self, warp_cmd='warp', dest_map='', x=0, y=0, parent=None,
                 warp_id=None):
        super().__init__(parent)
        self._cmd = warp_cmd
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        self.map_picker = MapPicker(
            [p.name if hasattr(p, 'name') else str(p)
             for p in ConstantsManager.MAP_NAMES])
        self.map_picker.setToolTip(_tt(
            'Choose the destination map and landing coordinates\n'
            'warp = standard, warpsilent = no transition,\n'
            'warpdoor = door animation, warphole = fall animation'))
        self.map_picker.set_values(dest_map, x, y)
        layout.addWidget(self.map_picker)

        id_row = QHBoxLayout()
        id_row.setContentsMargins(0, 0, 0, 0)
        id_row.addWidget(QLabel('Warp ID:'))
        self.warp_id_spin = QSpinBox()
        self.warp_id_spin.setRange(-1, 255)
        self.warp_id_spin.setSpecialValueText('(none)')
        self.warp_id_spin.setValue(
            int(warp_id) if warp_id is not None and str(warp_id).lstrip('-').isdigit()
            else -1)
        self.warp_id_spin.setToolTip(_tt(
            'Which numbered warp on the destination map to arrive at.\n'
            'Leave it on "(none)" to land on the X/Y tile above instead —\n'
            'that writes the shorter warp form with no ID.'))
        id_row.addWidget(self.warp_id_spin)
        id_row.addStretch()
        layout.addLayout(id_row)

    def to_tuple(self):
        wid = self.warp_id_spin.value()
        if wid >= 0:
            return (self._cmd, self.map_picker.map_name(), wid,
                    self.map_picker.x(), self.map_picker.y())
        return (self._cmd, self.map_picker.map_name(),
                self.map_picker.x(), self.map_picker.y())

    def friendly_name(self):
        names = {
            'warp': 'Warp Player',
            'warpsilent': 'Warp (Silent)',
            'warpdoor': 'Warp Through Door',
            'warphole': 'Fall Through Hole',
            'warpteleport': 'Teleport Player',
        }
        return names.get(self._cmd, 'Warp')


# ── Movement step categories for the Move Route Editor ──────────────────────
# Organized like RMXP's Move Route dialog: columns of buttons by category

_MOVE_STEPS = {
    'Move': [
        ('walk_down', 'Move Down'),
        ('walk_left', 'Move Left'),
        ('walk_right', 'Move Right'),
        ('walk_up', 'Move Up'),
        ('walk_slow_down', 'Move Down (Slow)'),
        ('walk_slow_left', 'Move Left (Slow)'),
        ('walk_slow_right', 'Move Right (Slow)'),
        ('walk_slow_up', 'Move Up (Slow)'),
        ('walk_fast_down', 'Move Down (Fast)'),
        ('walk_fast_left', 'Move Left (Fast)'),
        ('walk_fast_right', 'Move Right (Fast)'),
        ('walk_fast_up', 'Move Up (Fast)'),
        ('walk_faster_down', 'Move Down (Faster)'),
        ('walk_faster_left', 'Move Left (Faster)'),
        ('walk_faster_right', 'Move Right (Faster)'),
        ('walk_faster_up', 'Move Up (Faster)'),
        ('walk_slower_down', 'Move Down (Slower)'),
        ('walk_slower_left', 'Move Left (Slower)'),
        ('walk_slower_right', 'Move Right (Slower)'),
        ('walk_slower_up', 'Move Up (Slower)'),
        ('walk_slowest_down', 'Move Down (Slowest)'),
        ('walk_slowest_left', 'Move Left (Slowest)'),
        ('walk_slowest_right', 'Move Right (Slowest)'),
        ('walk_slowest_up', 'Move Up (Slowest)'),
    ],
    'Jump': [
        ('jump_down', 'Jump Down'),
        ('jump_left', 'Jump Left'),
        ('jump_right', 'Jump Right'),
        ('jump_up', 'Jump Up'),
        ('jump_2_down', 'Jump 2 Down'),
        ('jump_2_left', 'Jump 2 Left'),
        ('jump_2_right', 'Jump 2 Right'),
        ('jump_2_up', 'Jump 2 Up'),
        ('jump_in_place_down', 'Jump in Place (Down)'),
        ('jump_in_place_up', 'Jump in Place (Up)'),
        ('jump_in_place_left', 'Jump in Place (Left)'),
        ('jump_in_place_right', 'Jump in Place (Right)'),
        ('jump_special_down', 'Jump Special Down'),
        ('jump_special_up', 'Jump Special Up'),
        ('jump_special_left', 'Jump Special Left'),
        ('jump_special_right', 'Jump Special Right'),
    ],
    'Turn / Face': [
        ('face_down', 'Face Down'),
        ('face_up', 'Face Up'),
        ('face_left', 'Face Left'),
        ('face_right', 'Face Right'),
        ('face_player', 'Face Player'),
        ('face_away_player', 'Face Away from Player'),
        ('face_original_direction', 'Face Original Direction'),
        ('walk_in_place_down', 'Walk in Place (Down)'),
        ('walk_in_place_up', 'Walk in Place (Up)'),
        ('walk_in_place_left', 'Walk in Place (Left)'),
        ('walk_in_place_right', 'Walk in Place (Right)'),
        ('walk_in_place_fast_down', 'Walk in Place Fast (Down)'),
        ('walk_in_place_fast_up', 'Walk in Place Fast (Up)'),
        ('walk_in_place_fast_left', 'Walk in Place Fast (Left)'),
        ('walk_in_place_fast_right', 'Walk in Place Fast (Right)'),
        ('walk_in_place_faster_down', 'Walk in Place Faster (Down)'),
        ('walk_in_place_faster_up', 'Walk in Place Faster (Up)'),
        ('walk_in_place_faster_left', 'Walk in Place Faster (Left)'),
        ('walk_in_place_faster_right', 'Walk in Place Faster (Right)'),
    ],
    'Slide / Glide': [
        ('slide_down', 'Slide Down'),
        ('slide_up', 'Slide Up'),
        ('slide_left', 'Slide Left'),
        ('slide_right', 'Slide Right'),
        ('glide_down', 'Glide Down'),
        ('glide_up', 'Glide Up'),
        ('glide_left', 'Glide Left'),
        ('glide_right', 'Glide Right'),
    ],
    'Special': [
        ('delay_1', 'Wait (1 frame)'),
        ('delay_2', 'Wait (2 frames)'),
        ('delay_4', 'Wait (4 frames)'),
        ('delay_8', 'Wait (8 frames)'),
        ('delay_16', 'Wait (16 frames)'),
        ('set_invisible', 'Set Invisible'),
        ('set_visible', 'Set Visible'),
        ('disable_anim', 'Disable Animation'),
        ('restore_anim', 'Restore Animation'),
        ('lock_facing_direction', 'Lock Facing Direction'),
        ('unlock_facing_direction', 'Unlock Facing Direction'),
        ('set_fixed_priority', 'Set Fixed Priority'),
        ('clear_fixed_priority', 'Clear Fixed Priority'),
        ('nurse_joy_bow', 'Nurse Joy Bow'),
        ('reveal_trainer', 'Reveal Trainer'),
        ('rock_smash_break', 'Rock Smash Break'),
        ('cut_tree', 'Cut Tree'),
        ('emote_exclamation_mark', 'Emote: !'),
        ('emote_question_mark', 'Emote: ?'),
        ('emote_x', 'Emote: X'),
        ('emote_double_exclamation_mark', 'Emote: !!'),
        ('emote_smile', 'Emote: Smile'),
    ],
    'Run / Spin': [
        ('player_run_down', 'Player Run Down'),
        ('player_run_up', 'Player Run Up'),
        ('player_run_left', 'Player Run Left'),
        ('player_run_right', 'Player Run Right'),
        ('player_run_down_slow', 'Player Run Down (Slow)'),
        ('player_run_up_slow', 'Player Run Up (Slow)'),
        ('player_run_left_slow', 'Player Run Left (Slow)'),
        ('player_run_right_slow', 'Player Run Right (Slow)'),
        ('spin_down', 'Spin Down'),
        ('spin_up', 'Spin Up'),
        ('spin_left', 'Spin Left'),
        ('spin_right', 'Spin Right'),
        ('fly_up', 'Fly Up'),
        ('fly_down', 'Fly Down'),
    ],
}

# Friendly name lookup for display in the step list
_STEP_FRIENDLY: dict[str, str] = {}
for _cat_steps in _MOVE_STEPS.values():
    for _macro, _friendly in _cat_steps:
        _STEP_FRIENDLY[_macro] = _friendly

# ═════════════════════════════════════════════════════════════════════════════
# Camera Move Route — movement macros appropriate for cutscene camera control
# ═════════════════════════════════════════════════════════════════════════════

# Movement macros that get applied to LOCALID_CAMERA via applymovement.
# These go INTO a movement label, not as standalone script commands.
_CAMERA_MOV_STEPS = {
    'Pan': [
        ('walk_down', 'Pan Down'),
        ('walk_up', 'Pan Up'),
        ('walk_left', 'Pan Left'),
        ('walk_right', 'Pan Right'),
        ('walk_slow_down', 'Pan Down (Slow)'),
        ('walk_slow_up', 'Pan Up (Slow)'),
        ('walk_slow_left', 'Pan Left (Slow)'),
        ('walk_slow_right', 'Pan Right (Slow)'),
        ('walk_fast_down', 'Pan Down (Fast)'),
        ('walk_fast_up', 'Pan Up (Fast)'),
        ('walk_fast_left', 'Pan Left (Fast)'),
        ('walk_fast_right', 'Pan Right (Fast)'),
        ('walk_faster_down', 'Pan Down (Faster)'),
        ('walk_faster_up', 'Pan Up (Faster)'),
        ('walk_faster_left', 'Pan Left (Faster)'),
        ('walk_faster_right', 'Pan Right (Faster)'),
        ('walk_slowest_down', 'Pan Down (Slowest)'),
        ('walk_slowest_up', 'Pan Up (Slowest)'),
        ('walk_slowest_left', 'Pan Left (Slowest)'),
        ('walk_slowest_right', 'Pan Right (Slowest)'),
    ],
    'Slide': [
        ('slide_down', 'Slide Down'),
        ('slide_up', 'Slide Up'),
        ('slide_left', 'Slide Left'),
        ('slide_right', 'Slide Right'),
        ('glide_down', 'Glide Down'),
        ('glide_up', 'Glide Up'),
        ('glide_left', 'Glide Left'),
        ('glide_right', 'Glide Right'),
    ],
}

# All camera movement macros (for quick lookup)
_CAMERA_MOV_MACROS: set[str] = set()
for _cat in _CAMERA_MOV_STEPS.values():
    for _macro, _ in _cat:
        _CAMERA_MOV_MACROS.add(_macro)
# Movement-macro delays also go inside the movement label
_CAMERA_MOV_MACROS.update({'delay_1', 'delay_2', 'delay_4', 'delay_8', 'delay_16'})


class _CameraMoveRouteDialog(QDialog):
    """Camera cutscene editor — build a full camera sequence with panning,
    screen effects, shaking, sound, and timing in one dialog.

    Left side: ordered step list (movement macros + script commands mixed).
    Right side: categorized button tabs to add steps.

    On output, movement macros are grouped into applymovement blocks and
    script commands become standalone lines between them.  The full
    SpawnCameraObject / RemoveCameraObject wrapper is generated automatically.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Move Camera — Cutscene Editor')
        self.setMinimumSize(800, 550)
        self.resize(900, 600)

        root = QVBoxLayout(self)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # ── Left: step list ──────────────────────────────────────────────
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 4, 0)
        ll.addWidget(QLabel('Camera Sequence:'))

        self._step_list = QListWidget()
        self._step_list.setAlternatingRowColors(True)
        ll.addWidget(self._step_list, 1)

        ctrl = QHBoxLayout()
        for label, slot in [('Delete', self._on_delete),
                            ('▲ Up', self._on_up),
                            ('▼ Down', self._on_down),
                            ('Clear All', self._on_clear)]:
            b = QPushButton(label)
            b.clicked.connect(slot)
            ctrl.addWidget(b)
        ctrl.addStretch()
        ll.addLayout(ctrl)
        splitter.addWidget(left)

        # ── Right: categorized buttons ───────────────────────────────────
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.addWidget(QLabel('Add Step:'))

        tabs = QTabWidget()
        tabs.setTabPosition(QTabWidget.TabPosition.North)

        # Pan tab
        self._add_mov_tab(tabs, 'Pan', _CAMERA_MOV_STEPS['Pan'])
        # Slide tab
        self._add_mov_tab(tabs, 'Slide', _CAMERA_MOV_STEPS['Slide'])
        # Screen tab
        self._add_screen_tab(tabs)
        # Effects tab
        self._add_effects_tab(tabs)
        # Timing tab
        self._add_timing_tab(tabs)
        # Sound tab
        self._add_sound_tab(tabs)

        rl.addWidget(tabs, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)

    # ── Tab builders ─────────────────────────────────────────────────

    # Tooltips for movement macro buttons
    _MOV_TOOLTIPS = {
        'walk_down': 'Pan camera 1 tile down at normal walk speed',
        'walk_up': 'Pan camera 1 tile up at normal walk speed',
        'walk_left': 'Pan camera 1 tile left at normal walk speed',
        'walk_right': 'Pan camera 1 tile right at normal walk speed',
        'walk_slow_down': 'Pan camera 1 tile down at slow speed (half normal)',
        'walk_slow_up': 'Pan camera 1 tile up at slow speed (half normal)',
        'walk_slow_left': 'Pan camera 1 tile left at slow speed (half normal)',
        'walk_slow_right': 'Pan camera 1 tile right at slow speed (half normal)',
        'walk_fast_down': 'Pan camera 1 tile down at fast speed (2× normal)',
        'walk_fast_up': 'Pan camera 1 tile up at fast speed (2× normal)',
        'walk_fast_left': 'Pan camera 1 tile left at fast speed (2× normal)',
        'walk_fast_right': 'Pan camera 1 tile right at fast speed (2× normal)',
        'walk_faster_down': 'Pan camera 1 tile down at very fast speed (4× normal)',
        'walk_faster_up': 'Pan camera 1 tile up at very fast speed (4× normal)',
        'walk_faster_left': 'Pan camera 1 tile left at very fast speed (4× normal)',
        'walk_faster_right': 'Pan camera 1 tile right at very fast speed (4× normal)',
        'walk_slowest_down': 'Pan camera 1 tile down at slowest speed (quarter normal)',
        'walk_slowest_up': 'Pan camera 1 tile up at slowest speed (quarter normal)',
        'walk_slowest_left': 'Pan camera 1 tile left at slowest speed (quarter normal)',
        'walk_slowest_right': 'Pan camera 1 tile right at slowest speed (quarter normal)',
        'slide_down': 'Slide camera 1 tile down — smooth motion, no walk animation',
        'slide_up': 'Slide camera 1 tile up — smooth motion, no walk animation',
        'slide_left': 'Slide camera 1 tile left — smooth motion, no walk animation',
        'slide_right': 'Slide camera 1 tile right — smooth motion, no walk animation',
        'glide_down': 'Glide camera 1 tile down — slower smooth slide',
        'glide_up': 'Glide camera 1 tile up — slower smooth slide',
        'glide_left': 'Glide camera 1 tile left — slower smooth slide',
        'glide_right': 'Glide camera 1 tile right — slower smooth slide',
    }

    _TAB_SUMMARIES = {
        'Pan': 'Move the camera tile-by-tile with walk animation.\nEach button pans 1 tile. Add multiple to pan further.',
        'Slide': 'Move the camera smoothly without walk animation.\nSlide = normal speed, Glide = slower.',
    }

    def _add_mov_tab(self, tabs: QTabWidget, name: str,
                     steps: list[tuple[str, str]]):
        """Add a tab with movement macro buttons."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(4)
        summary = self._TAB_SUMMARIES.get(name, '')
        if summary:
            lbl = QLabel(summary)
            lbl.setWordWrap(True)
            lbl.setStyleSheet('color: #888; font-size: 11px; padding-bottom: 4px;')
            vbox.addWidget(lbl)
        from PyQt6.QtWidgets import QGridLayout
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        for i, (macro, friendly) in enumerate(steps):
            btn = QPushButton(friendly)
            btn.setStyleSheet('text-align: left; padding: 3px 8px;')
            tip = self._MOV_TOOLTIPS.get(macro, '')
            if tip:
                btn.setToolTip(_tt(tip))
            btn.clicked.connect(
                lambda checked, m=macro, f=friendly: self._add_mov(m, f))
            grid.addWidget(btn, i // 2, i % 2)
        grid.setRowStretch(len(steps) // 2 + 1, 1)
        vbox.addWidget(grid_w, 1)
        scroll.setWidget(container)
        tabs.addTab(scroll, name)

    def _add_screen_tab(self, tabs: QTabWidget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(4)
        lbl = QLabel('Fade the screen to/from black or white, or control\ncave flash darkness. Use custom speed for cinematic fades.')
        lbl.setWordWrap(True)
        lbl.setStyleSheet('color: #888; font-size: 11px; padding-bottom: 4px;')
        vbox.addWidget(lbl)
        from PyQt6.QtWidgets import QGridLayout
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        screen_buttons = [
            ('Fade to Black', ('fadescreen', 'FADE_TO_BLACK'),
             'Instantly fade the screen to black (default speed)'),
            ('Fade from Black', ('fadescreen', 'FADE_FROM_BLACK'),
             'Instantly fade the screen back in from black (default speed)'),
            ('Fade to White', ('fadescreen', 'FADE_TO_WHITE'),
             'Instantly fade the screen to white (default speed)'),
            ('Fade from White', ('fadescreen', 'FADE_FROM_WHITE'),
             'Instantly fade the screen back in from white (default speed)'),
        ]
        for i, (friendly, cmd, tip) in enumerate(screen_buttons):
            btn = QPushButton(friendly)
            btn.setStyleSheet('text-align: left; padding: 3px 8px;')
            btn.setToolTip(_tt(tip))
            btn.clicked.connect(
                lambda checked, c=cmd, f=friendly: self._add_cmd(c, f))
            grid.addWidget(btn, i // 2, i % 2)

        row = len(screen_buttons) // 2 + 1
        # Fade with speed — prompts for speed
        btn = QPushButton('Fade to Black (Custom Speed)...')
        btn.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn.setToolTip(_tt('Fade to black with a custom speed — lower is slower, higher is faster'))
        btn.clicked.connect(lambda: self._add_fade_speed('FADE_TO_BLACK'))
        grid.addWidget(btn, row, 0)
        btn2 = QPushButton('Fade from Black (Custom Speed)...')
        btn2.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn2.setToolTip(_tt('Fade in from black with a custom speed — lower is slower, higher is faster'))
        btn2.clicked.connect(lambda: self._add_fade_speed('FADE_FROM_BLACK'))
        grid.addWidget(btn2, row, 1)
        row += 1
        btn3 = QPushButton('Fade to White (Custom Speed)...')
        btn3.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn3.setToolTip(_tt('Fade to white with a custom speed — lower is slower, higher is faster'))
        btn3.clicked.connect(lambda: self._add_fade_speed('FADE_TO_WHITE'))
        grid.addWidget(btn3, row, 0)
        btn4 = QPushButton('Fade from White (Custom Speed)...')
        btn4.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn4.setToolTip(_tt('Fade in from white with a custom speed — lower is slower, higher is faster'))
        btn4.clicked.connect(lambda: self._add_fade_speed('FADE_FROM_WHITE'))
        grid.addWidget(btn4, row, 1)
        row += 1
        # Flash level
        btn5 = QPushButton('Set Flash Level...')
        btn5.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn5.setToolTip(_tt('Instantly set the cave flash darkness level\n0 = fully lit, 8 = completely dark\nUsed for Flash/dark cave effects'))
        btn5.clicked.connect(self._add_flash_level)
        grid.addWidget(btn5, row, 0)
        btn6 = QPushButton('Animate Flash...')
        btn6.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn6.setToolTip(_tt('Smoothly animate the flash level to a target over time\n0 = fully lit, 8 = completely dark\nUnlike Set Flash Level, this transitions gradually'))
        btn6.clicked.connect(self._add_animate_flash)
        grid.addWidget(btn6, row, 1)

        grid.setRowStretch(row + 1, 1)
        vbox.addWidget(grid_w, 1)
        scroll.setWidget(container)
        tabs.addTab(scroll, 'Screen')

    def _add_effects_tab(self, tabs: QTabWidget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(4)
        lbl = QLabel('Screen shake, weather changes, and visual effects.\nWeather takes effect immediately on the current map.')
        lbl.setWordWrap(True)
        lbl.setStyleSheet('color: #888; font-size: 11px; padding-bottom: 4px;')
        vbox.addWidget(lbl)
        from PyQt6.QtWidgets import QGridLayout
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        effects = [
            ('Shake Screen',
             lambda: self._add_cmd(('special', 'ShakeScreen'), 'Shake Screen'),
             'Earthquake-style screen shake — plays a brief rumble effect'),
            ('Set Weather...',
             self._add_weather,
             'Change the map weather (rain, snow, fog, sandstorm, etc.)\nTakes effect immediately'),
            ('Reset Weather',
             lambda: self._add_multi_cmd(
                 [('resetweather',), ('doweather',)], 'Reset Weather'),
             'Clear any custom weather and return to the map default'),
        ]
        for i, (friendly, slot, tip) in enumerate(effects):
            btn = QPushButton(friendly)
            btn.setStyleSheet('text-align: left; padding: 3px 8px;')
            btn.setToolTip(_tt(tip))
            btn.clicked.connect(slot)
            grid.addWidget(btn, i // 2, i % 2)
        grid.setRowStretch(len(effects) // 2 + 1, 1)
        vbox.addWidget(grid_w, 1)
        scroll.setWidget(container)
        tabs.addTab(scroll, 'Effects')

    def _add_timing_tab(self, tabs: QTabWidget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(4)
        lbl = QLabel('⏱ Pauses stay inside the pan (camera holds position).\n⏸ Delays break the pan and pause everything.')
        lbl.setWordWrap(True)
        lbl.setStyleSheet('color: #888; font-size: 11px; padding-bottom: 4px;')
        vbox.addWidget(lbl)
        from PyQt6.QtWidgets import QGridLayout
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        # Movement-macro pauses (go into the movement label)
        mov_pauses = [
            ('delay_1', 'Pause (1 frame)', 'Brief pause (~1/60th second)\nStays inside the pan — camera holds position'),
            ('delay_2', 'Pause (2 frames)', 'Short pause (~1/30th second)\nStays inside the pan — camera holds position'),
            ('delay_4', 'Pause (4 frames)', 'Medium pause (~1/15th second)\nStays inside the pan — camera holds position'),
            ('delay_8', 'Pause (8 frames)', 'Longer pause (~1/8th second)\nStays inside the pan — camera holds position'),
            ('delay_16', 'Pause (16 frames)', 'Long pause (~1/4 second)\nStays inside the pan — camera holds position'),
        ]
        for i, (macro, friendly, tip) in enumerate(mov_pauses):
            btn = QPushButton(f'⏱ {friendly}')
            btn.setToolTip(_tt(tip))
            btn.setStyleSheet('text-align: left; padding: 3px 8px;')
            btn.clicked.connect(
                lambda checked, m=macro, f=friendly: self._add_mov(m, f))
            grid.addWidget(btn, i // 2, i % 2)

        row = len(mov_pauses) // 2 + 1
        # Script-command delays (break the movement block)
        btn = QPushButton('⏸ Delay (Custom Frames)...')
        btn.setToolTip(_tt('Pause the entire script for a number of frames\n60 frames ≈ 1 second\nNote: this ends the current pan — use movement pauses above to pause mid-pan'))
        btn.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn.clicked.connect(self._add_delay)
        grid.addWidget(btn, row, 0)
        btn2 = QPushButton('⏸ Wait for Button Press')
        btn2.setToolTip(_tt('Freeze the cutscene until the player presses A or B\nUseful for dramatic pauses or "press to continue" moments'))
        btn2.setStyleSheet('text-align: left; padding: 3px 8px;')
        btn2.clicked.connect(
            lambda: self._add_cmd(('waitbuttonpress',), 'Wait for Button Press'))
        grid.addWidget(btn2, row, 1)
        grid.setRowStretch(row + 1, 1)
        vbox.addWidget(grid_w, 1)
        scroll.setWidget(container)
        tabs.addTab(scroll, 'Timing')

    def _add_sound_tab(self, tabs: QTabWidget):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        vbox = QVBoxLayout(container)
        vbox.setContentsMargins(4, 4, 4, 4)
        vbox.setSpacing(4)
        lbl = QLabel('Sound effects, background music, fanfares, and species cries.\nUse "Wait for..." to pause until the sound finishes.')
        lbl.setWordWrap(True)
        lbl.setStyleSheet('color: #888; font-size: 11px; padding-bottom: 4px;')
        vbox.addWidget(lbl)
        from PyQt6.QtWidgets import QGridLayout
        grid_w = QWidget()
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        sound_buttons = [
            ('Play Sound Effect...', self._add_sfx,
             'Play a one-shot sound effect (SE_PIN, SE_DOOR, etc.)'),
            ('Wait for Sound', lambda: self._add_cmd(
                ('waitse',), 'Wait for Sound'),
             'Pause the script until the current sound effect finishes playing'),
            ('Play Music...', self._add_music,
             'Change the background music — replaces the current BGM'),
            ('Fade Out Music...', self._add_fade_out_music,
             'Gradually fade the current background music to silence'),
            ('Fade In Music...', self._add_fade_in_music,
             'Gradually fade the background music back in from silence'),
            ('Play Fanfare...', self._add_fanfare,
             'Play a short jingle over the BGM (item get, level up, etc.)'),
            ('Wait for Fanfare', lambda: self._add_cmd(
                ('waitfanfare',), 'Wait for Fanfare'),
             'Pause the script until the fanfare jingle finishes'),
            ('Play Cry...', self._add_cry,
             'Play a species cry sound'),
            ('Wait for Cry', lambda: self._add_cmd(
                ('waitmoncry',), 'Wait for Cry'),
             'Pause the script until the species cry finishes playing'),
        ]
        for i, (friendly, slot, tip) in enumerate(sound_buttons):
            btn = QPushButton(friendly)
            btn.setStyleSheet('text-align: left; padding: 3px 8px;')
            btn.setToolTip(_tt(tip))
            btn.clicked.connect(slot)
            grid.addWidget(btn, i // 2, i % 2)
        grid.setRowStretch(len(sound_buttons) // 2 + 1, 1)
        vbox.addWidget(grid_w, 1)
        scroll.setWidget(container)
        tabs.addTab(scroll, 'Sound')

    # ── Step list operations ─────────────────────────────────────────

    def _add_mov(self, macro: str, friendly: str):
        """Add a movement macro step (goes into the movement label)."""
        item = QListWidgetItem(f'  ▸ {friendly}')
        item.setData(Qt.ItemDataRole.UserRole, ('mov', macro))
        item.setForeground(QColor(_CATEGORY_COLORS.get('movement', '#8b2252')))
        self._step_list.addItem(item)
        self._step_list.setCurrentItem(item)

    def _add_cmd(self, cmd_tuple: tuple, friendly: str):
        """Add a script command step (breaks the movement block)."""
        item = QListWidgetItem(f'⬥ {friendly}')
        item.setData(Qt.ItemDataRole.UserRole, ('cmd',) + cmd_tuple)
        item.setForeground(QColor(_CATEGORY_COLORS.get('screen', '#16a085')))
        self._step_list.addItem(item)
        self._step_list.setCurrentItem(item)

    def _add_multi_cmd(self, cmds: list[tuple], friendly: str):
        """Add multiple script commands as one logical step."""
        item = QListWidgetItem(f'⬥ {friendly}')
        item.setData(Qt.ItemDataRole.UserRole, ('multi',) + tuple(cmds))
        item.setForeground(QColor(_CATEGORY_COLORS.get('screen', '#16a085')))
        self._step_list.addItem(item)
        self._step_list.setCurrentItem(item)

    # ── Parameter prompts ────────────────────────────────────────────

    def _add_fade_speed(self, mode: str):
        speed, ok = QInputDialog.getInt(
            self, 'Fade Speed', 'Speed (1=slow, 10=fast):', 4, 1, 10)
        if ok:
            friendly = mode.replace('FADE_', '').replace('_', ' ').title()
            self._add_cmd(
                ('fadescreenspeed', mode, str(speed)),
                f'Fade {friendly} (speed {speed})')

    def _add_flash_level(self):
        level, ok = QInputDialog.getInt(
            self, 'Flash Level',
            'Level (0=bright, 8=full dark):', 0, 0, 8)
        if ok:
            self._add_cmd(('setflashlevel', str(level)),
                          f'Set Flash Level: {level}')

    def _add_animate_flash(self):
        level, ok = QInputDialog.getInt(
            self, 'Animate Flash',
            'Animate to level (0=bright, 8=dark):', 0, 0, 8)
        if ok:
            self._add_cmd(('animateflash', str(level)),
                          f'Animate Flash → {level}')

    def _add_delay(self):
        frames, ok = QInputDialog.getInt(
            self, 'Delay', 'Frames (~60 per second):', 30, 1, 600)
        if ok:
            secs = frames / 60
            self._add_cmd(('delay', str(frames)),
                          f'Delay: {frames} frames (~{secs:.1f}s)')

    def _add_weather(self):
        weathers = sorted(ConstantsManager.WEATHER) if ConstantsManager.WEATHER else [
            'WEATHER_NONE', 'WEATHER_SUNNY_CLOUDS', 'WEATHER_SUNNY',
            'WEATHER_RAIN', 'WEATHER_SNOW', 'WEATHER_RAIN_THUNDERSTORM',
            'WEATHER_FOG_HORIZONTAL', 'WEATHER_VOLCANIC_ASH',
            'WEATHER_SANDSTORM', 'WEATHER_FOG_DIAGONAL',
            'WEATHER_UNDERWATER', 'WEATHER_SHADE',
        ]
        choice, ok = QInputDialog.getItem(
            self, 'Set Weather', 'Weather type:', weathers, editable=False)
        if ok:
            short = choice.replace('WEATHER_', '').replace('_', ' ').title()
            self._add_multi_cmd(
                [('setweather', choice), ('doweather',)],
                f'Set Weather: {short}')

    def _add_sfx(self):
        sfx = sorted(ConstantsManager.SFX) if hasattr(ConstantsManager, 'SFX') and ConstantsManager.SFX else []
        if sfx:
            choice, ok = QInputDialog.getItem(
                self, 'Play Sound Effect', 'Sound:', sfx, editable=True)
        else:
            choice, ok = QInputDialog.getText(
                self, 'Play Sound Effect', 'Sound constant (e.g. SE_PIN):')
        if ok and choice:
            short = choice.replace('SE_', '').replace('_', ' ').title()
            self._add_cmd(('playse', choice), f'Play SE: {short}')

    def _add_music(self):
        songs = sorted(ConstantsManager.SONGS) if hasattr(ConstantsManager, 'SONGS') and ConstantsManager.SONGS else []
        if songs:
            choice, ok = QInputDialog.getItem(
                self, 'Play Music', 'Song:', songs, editable=True)
        else:
            choice, ok = QInputDialog.getText(
                self, 'Play Music', 'Music constant (e.g. MUS_FOLLOW_ME):')
        if ok and choice:
            short = choice.replace('MUS_', '').replace('_', ' ').title()
            self._add_cmd(('playbgm', choice, '0'), f'Play BGM: {short}')

    def _add_fade_out_music(self):
        speed, ok = QInputDialog.getInt(
            self, 'Fade Out Music', 'Speed (1=slow, 10=fast):', 4, 1, 10)
        if ok:
            self._add_cmd(('fadeoutbgm', str(speed)),
                          f'Fade Out Music (speed {speed})')

    def _add_fade_in_music(self):
        speed, ok = QInputDialog.getInt(
            self, 'Fade In Music', 'Speed (1=slow, 10=fast):', 4, 1, 10)
        if ok:
            self._add_cmd(('fadeinbgm', str(speed)),
                          f'Fade In Music (speed {speed})')

    def _add_fanfare(self):
        songs = sorted(ConstantsManager.SONGS) if hasattr(ConstantsManager, 'SONGS') and ConstantsManager.SONGS else []
        if songs:
            choice, ok = QInputDialog.getItem(
                self, 'Play Fanfare', 'Fanfare:', songs, editable=True)
        else:
            choice, ok = QInputDialog.getText(
                self, 'Play Fanfare', 'Fanfare constant:')
        if ok and choice:
            short = choice.replace('MUS_', '').replace('_', ' ').title()
            self._add_cmd(('playfanfare', choice), f'Fanfare: {short}')

    def _add_cry(self):
        species = sorted(ConstantsManager.SPECIES) if ConstantsManager.SPECIES else []
        if species:
            choice, ok = QInputDialog.getItem(
                self, 'Play Cry', 'Species:', species, editable=True)
        else:
            choice, ok = QInputDialog.getText(
                self, 'Play Cry', 'Species constant:')
        if ok and choice:
            short = choice.replace('SPECIES_', '').replace('_', ' ').title()
            self._add_cmd(('playmoncry', choice, 'CRY_MODE_NORMAL'),
                          f'Cry: {short}')

    # ── List controls ────────────────────────────────────────────────

    def _on_delete(self):
        r = self._step_list.currentRow()
        if r >= 0:
            self._step_list.takeItem(r)

    def _on_up(self):
        r = self._step_list.currentRow()
        if r > 0:
            item = self._step_list.takeItem(r)
            self._step_list.insertItem(r - 1, item)
            self._step_list.setCurrentRow(r - 1)

    def _on_down(self):
        r = self._step_list.currentRow()
        if r < self._step_list.count() - 1:
            item = self._step_list.takeItem(r)
            self._step_list.insertItem(r + 1, item)
            self._step_list.setCurrentRow(r + 1)

    def _on_clear(self):
        self._step_list.clear()

    # ── Output ───────────────────────────────────────────────────────

    def get_output(self, map_name: str,
                   all_scripts: dict) -> tuple[list[tuple], dict[str, list]]:
        """Build the command sequence and movement labels.

        Returns (commands, movements) where:
          commands = list of command tuples to insert into the script
          movements = dict of movement_label → [step_tuples] to register
        """
        commands: list[tuple] = []
        movements: dict[str, list] = {}
        current_mov: list[tuple] = []
        mov_n = 1

        def _next_label() -> str:
            nonlocal mov_n
            base = f'{map_name}_CameraMovement_'
            while f'{base}{mov_n}' in all_scripts or f'{base}{mov_n}' in movements:
                mov_n += 1
            label = f'{base}{mov_n}'
            mov_n += 1
            return label

        def _flush_mov():
            if current_mov:
                label = _next_label()
                steps = list(current_mov) + [('step_end',)]
                movements[label] = steps
                commands.append(('applymovement', 'LOCALID_CAMERA', label))
                commands.append(('waitmovement', '0'))
                current_mov.clear()

        commands.append(('special', 'SpawnCameraObject'))

        for i in range(self._step_list.count()):
            item = self._step_list.item(i)
            data = item.data(Qt.ItemDataRole.UserRole)
            if not data:
                continue

            step_type = data[0]
            if step_type == 'mov':
                current_mov.append((data[1],))
            elif step_type == 'cmd':
                _flush_mov()
                commands.append(data[1:])
            elif step_type == 'multi':
                _flush_mov()
                for cmd in data[1:]:
                    commands.append(cmd)

        _flush_mov()
        commands.append(('special', 'RemoveCameraObject'))
        return commands, movements

    @staticmethod
    def create_sequence(map_name: str, all_scripts: dict,
                        parent=None) -> tuple[list[tuple], dict[str, list]] | None:
        """Show the dialog and return (commands, movements) or None."""
        dlg = _CameraMoveRouteDialog(parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.get_output(map_name, all_scripts)
        return None


class _MoveRouteDialog(QDialog):
    """RMXP-style Move Route Editor popup.

    Left side: ordered list of movement steps with Up/Down/Delete buttons.
    Right side: categorized button grid to add steps.
    """

    def __init__(self, steps: list[tuple], parent=None, shared_with=None):
        super().__init__(parent)
        self.setWindowTitle('Edit Move Route')
        self.setMinimumSize(750, 500)
        self.resize(850, 550)

        root = QVBoxLayout(self)

        # Say it HERE, where the steps are actually edited. A note on the
        # command behind this dialog, and a question asked before it opened,
        # are both out of sight by the time somebody is changing steps — and
        # this is the window where the damage happens.
        if shared_with and len(shared_with) > 1:
            banner = QLabel(
                f'⚠  These steps are shared with '
                f'{len(shared_with) - 1} other scene'
                f'{"s" if len(shared_with) > 2 else ""} '
                f'({", ".join(shared_with[:3])}'
                f'{"…" if len(shared_with) > 3 else ""}). '
                f'Anything you change here changes them too.')
            banner.setWordWrap(True)
            banner.setStyleSheet(
                'color:#1b1b1b; background:#ffb74d; border-radius:4px;'
                ' padding:6px 8px; font-weight:bold;')
            root.addWidget(banner)

        # Main area: step list (left) + button grid (right)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # ── Left: step list ──────────────────────────────────────────────
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 4, 0)
        left_layout.addWidget(QLabel('Movement Steps:'))

        # The route is read straight off this list, so the list must not
        # let a drop reorder it -- see ReorderableListWidget.
        self._step_list = ReorderableListWidget()
        self._step_list.setAlternatingRowColors(True)
        # Pick several steps the way every other list works — click, shift to
        # extend, ctrl to add one. A move route is mostly repeated steps, so
        # selecting one at a time is the slowest possible way to edit one.
        self._step_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self._step_list.rows_move_requested.connect(
            self._on_steps_move_requested)
        self._step_list.setToolTip(_tt(
            'Click to select, Shift+click for a run, Ctrl+click to add one.\n'
            'Ctrl+C / Ctrl+X / Ctrl+V to copy, cut and paste steps, '
            'Ctrl+Z / Ctrl+Y to undo and redo, Delete to remove.\n'
            'Steps can also be dragged into a new order.'))
        left_layout.addWidget(self._step_list, 1)

        self._clipboard: list[tuple[str, str]] = []
        self._undo: list[list[tuple[str, str]]] = []
        self._redo: list[list[tuple[str, str]]] = []
        for seq, slot in (
            (QKeySequence.StandardKey.Copy, self._on_copy),
            (QKeySequence.StandardKey.Cut, self._on_cut),
            (QKeySequence.StandardKey.Paste, self._on_paste_steps),
            (QKeySequence.StandardKey.Undo, self._on_undo),
            (QKeySequence.StandardKey.Redo, self._on_redo),
            (QKeySequence.StandardKey.Delete, self._on_delete),
            (QKeySequence.StandardKey.SelectAll, self._step_list.selectAll),
        ):
            act = QAction(self)
            act.setShortcut(seq)
            act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            act.triggered.connect(slot)
            self.addAction(act)

        # Control buttons
        ctrl_row = QHBoxLayout()
        btn_del = QPushButton('Delete')
        btn_del.clicked.connect(self._on_delete)
        ctrl_row.addWidget(btn_del)
        btn_up = QPushButton('▲ Up')
        btn_up.clicked.connect(self._on_move_up)
        ctrl_row.addWidget(btn_up)
        btn_down = QPushButton('▼ Down')
        btn_down.clicked.connect(self._on_move_down)
        ctrl_row.addWidget(btn_down)
        btn_clear = QPushButton('Clear All')
        btn_clear.clicked.connect(self._on_clear)
        ctrl_row.addWidget(btn_clear)
        ctrl_row.addStretch()
        left_layout.addLayout(ctrl_row)

        splitter.addWidget(left)

        # ── Right: categorized buttons in a tabbed view ──────────────────
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(4, 0, 0, 0)
        right_layout.addWidget(QLabel('Add Step:'))

        cat_tabs = QTabWidget()
        cat_tabs.setTabPosition(QTabWidget.TabPosition.North)

        for cat_name, cat_steps in _MOVE_STEPS.items():
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            container = QWidget()
            from PyQt6.QtWidgets import QGridLayout
            grid = QGridLayout(container)
            grid.setContentsMargins(4, 4, 4, 4)
            grid.setSpacing(2)
            cols = 2
            for i, (macro, friendly) in enumerate(cat_steps):
                btn = QPushButton(friendly)
                btn.setStyleSheet('text-align: left; padding: 3px 8px;')
                btn.clicked.connect(lambda checked, m=macro: self._add_step(m))
                grid.addWidget(btn, i // cols, i % cols)
            # Fill remaining space
            grid.setRowStretch(len(cat_steps) // cols + 1, 1)
            scroll.setWidget(container)
            cat_tabs.addTab(scroll, cat_name)

        right_layout.addWidget(cat_tabs, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        # Dialog buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        # Populate with existing steps
        for step in steps:
            macro = step[0] if step else ''
            if macro == 'step_end':
                continue
            self._add_step_item(macro)

    def _add_step(self, macro: str):
        """Add a step button was clicked — append to the list."""
        self._add_step_item(macro)

    def _add_step_item(self, macro: str):
        """Add a step to the list widget."""
        friendly = _STEP_FRIENDLY.get(macro, macro.replace('_', ' ').title())
        item = QListWidgetItem(f'$> {friendly}')
        item.setData(Qt.ItemDataRole.UserRole, macro)
        self._step_list.addItem(item)
        self._step_list.setCurrentItem(item)

    # ── Selection, clipboard and undo ────────────────────────────────────
    #
    # The list is the only place a move route is actually written, and it had
    # none of the things every other list has: one selection at a time, no
    # copy, no paste, no undo. A route is mostly runs of repeated steps, so
    # that made the common edit — "six more of those" — the slowest one.

    def _rows(self) -> list[int]:
        """Selected rows, top to bottom; the current row if none selected."""
        rows = sorted(self._step_list.row(i)
                      for i in self._step_list.selectedItems())
        if rows:
            return rows
        row = self._step_list.currentRow()
        return [row] if row >= 0 else []

    def _state(self) -> list[tuple[str, str]]:
        return [(self._step_list.item(i).text(),
                 self._step_list.item(i).data(Qt.ItemDataRole.UserRole))
                for i in range(self._step_list.count())]

    def _set_state(self, state) -> None:
        self._step_list.clear()
        for text, macro in state:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, macro)
            self._step_list.addItem(item)

    def _push_undo(self) -> None:
        self._undo.append(self._state())
        del self._undo[:-100]
        self._redo.clear()

    def _on_steps_move_requested(self, rows, dest: int) -> None:
        """Move the dragged steps, and let the move be undone.

        `get_steps` reads the route straight off this list, so the list is
        the only copy of it -- a drop allowed to reorder the rows itself
        would write one step over another and the wrong route would be
        saved. The move is made here instead, with the same item objects.

        Dragging also pushes an undo step now. Every other edit in this
        dialog could be taken back with Ctrl+Z and a drag could not, which
        was the one edit where it mattered most.
        """
        before = self._state()
        landed = move_list_rows(self._step_list, rows, dest)
        if not landed:
            return                      # dropped where it already was
        self._undo.append(before)
        del self._undo[:-100]
        self._redo.clear()
        # setCurrentRow clears an extended selection, so it goes first.
        self._step_list.setCurrentRow(landed[0])
        for r in landed:
            item = self._step_list.item(r)
            if item is not None:
                item.setSelected(True)

    def _on_undo(self):
        if not self._undo:
            return
        self._redo.append(self._state())
        self._set_state(self._undo.pop())

    def _on_redo(self):
        if not self._redo:
            return
        self._undo.append(self._state())
        self._set_state(self._redo.pop())

    def _on_copy(self):
        rows = self._rows()
        if rows:
            self._clipboard = [
                (self._step_list.item(r).text(),
                 self._step_list.item(r).data(Qt.ItemDataRole.UserRole))
                for r in rows]

    def _on_cut(self):
        self._on_copy()
        self._on_delete()

    def _on_paste_steps(self):
        if not self._clipboard:
            return
        self._push_undo()
        rows = self._rows()
        at = (rows[-1] + 1) if rows else self._step_list.count()
        for offset, (text, macro) in enumerate(self._clipboard):
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, macro)
            self._step_list.insertItem(at + offset, item)
        # setCurrentRow clears the selection in extended mode, so it goes
        # first and the rows are re-selected after it.
        self._step_list.setCurrentRow(at + len(self._clipboard) - 1)
        self._step_list.clearSelection()
        for offset in range(len(self._clipboard)):
            self._step_list.item(at + offset).setSelected(True)

    def _on_delete(self):
        rows = self._rows()
        if not rows:
            return
        self._push_undo()
        for row in reversed(rows):           # bottom-up, so indices hold
            self._step_list.takeItem(row)
        if self._step_list.count():
            self._step_list.setCurrentRow(min(rows[0],
                                              self._step_list.count() - 1))

    def _on_move_up(self):
        rows = self._rows()
        if not rows or rows[0] == 0:
            return
        self._push_undo()
        for row in rows:                      # top-down keeps the order
            item = self._step_list.takeItem(row)
            self._step_list.insertItem(row - 1, item)
        self._step_list.setCurrentRow(rows[0] - 1)
        self._step_list.clearSelection()
        for row in rows:
            self._step_list.item(row - 1).setSelected(True)

    def _on_move_down(self):
        rows = self._rows()
        if not rows or rows[-1] >= self._step_list.count() - 1:
            return
        self._push_undo()
        for row in reversed(rows):            # bottom-up keeps the order
            item = self._step_list.takeItem(row)
            self._step_list.insertItem(row + 1, item)
        self._step_list.setCurrentRow(rows[-1] + 1)
        self._step_list.clearSelection()
        for row in rows:
            self._step_list.item(row + 1).setSelected(True)

    def _on_clear(self):
        if self._step_list.count():
            self._push_undo()
        self._step_list.clear()

    def get_steps(self) -> list[tuple]:
        """Return the current step list as tuples (macro_name,)."""
        result = []
        for i in range(self._step_list.count()):
            item = self._step_list.item(i)
            macro = item.data(Qt.ItemDataRole.UserRole)
            if macro:
                result.append((macro,))
        result.append(('step_end',))
        return result

    @staticmethod
    def edit_steps(steps: list[tuple], parent=None,
                   shared_with=None) -> list[tuple] | None:
        """Show the dialog and return the new steps, or None if cancelled."""
        dlg = _MoveRouteDialog(steps, parent, shared_with=shared_with)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.get_steps()
        return None


def _setvar_value_in(commands, var: str):
    """What these commands set `var` to, or None. First one wins."""
    if not var:
        return None
    want = var.strip().upper()
    for cmd in commands or []:
        if not cmd or str(cmd[0]) != 'setvar' or len(cmd) < 2:
            continue
        parts = [p.strip() for p in str(cmd[1]).split(',')]
        if parts and parts[0].upper() == want:
            return parts[1] if len(parts) > 1 else ''
    return None


RELEASE_ALL_WARNING = (
    "⚠ Face Player + Release All: this character stays frozen after the "
    "talk. Use Release instead.")


def release_all_leaves_npc_frozen(commands) -> bool:
    """True when a page turns its NPC with Face Player and lets go with
    Release All.

    Face Player gives the NPC a one-off turn that the engine keeps attached
    until something clears it, and while it is attached the NPC's own
    movement never runs. Release clears it on the NPC you talked to;
    Release All clears it only on the player (scrcmd.c ScrCmd_release vs
    ScrCmd_releaseall), so the NPC stands frozen facing where the player
    was. Any Release All counts, even alongside a Release, because the
    branch that ends with it still leaves the NPC stuck.
    """
    heads = {str(c[0]) for c in commands or [] if c}
    return 'faceplayer' in heads and 'releaseall' in heads


def trigger_condition_problem(var: str, value: str, commands):
    """What is wrong with a trigger's firing condition, as (severity, text).

    Returns None when it is arranged correctly. The ONE place this is decided,
    so the warning under a trigger's condition and the map-wide Problems list
    can never tell the user different things about the same trigger.

    Severity is 'error' when the trigger cannot fire at all, and 'warning'
    when it fires but never stops.
    """
    var = (var or '').strip()
    value = str(value or '').strip()
    if not var:
        return None
    sets_to = _setvar_value_in(commands, var)

    if var.upper().startswith('VAR_TEMP'):
        return ('warning',
                f'Fires on every visit: {var} is a temp variable, and those '
                f'reset every time the map loads. Pick a lasting variable and '
                f'set it at the end of the scene.')
    if sets_to is not None and sets_to == value:
        extra = ('' if value in ('0', '') else
                 ' Variables start at 0, so as written this can never fire at '
                 'all.')
        severity = 'warning' if value in ('0', '') else 'error'
        return (severity,
                f'This script sets {var} to {value}, which is the value the '
                f'trigger fires on — so it never switches itself off.'
                f'{extra} Fire on the STARTING value (0) and let the script '
                f'set it to something else.')
    if sets_to is None and value not in ('0', ''):
        return ('error',
                f'Never fires: nothing here sets {var}, and variables start '
                f'at 0, so it will not fire until something else sets it to '
                f'{value}.')
    if sets_to is None:
        return ('warning',
                f'Fires every time: nothing here sets {var}, so the scene '
                f'replays whenever the player steps on the tile. Set it at '
                f'the end of the scene to stop that.')
    return None


def _movement_users(label: str) -> list[str]:
    """Which scripts contain an Apply Movement naming this movement.

    A movement is a NAMED, SHARED list of steps in the script file, but the
    editor presents it as "the steps this command does", which is how two
    commands end up quietly editing one list.
    """
    if not label:
        return []
    want = label.strip()
    users: list[str] = []
    for script_label, cmds in (_ALL_SCRIPTS or {}).items():
        for cmd in cmds or []:
            if (cmd and str(cmd[0]) == 'applymovement'
                    and any(str(a).strip() == want for a in cmd[1:])):
                users.append(script_label)
                break
    return users


def _fresh_movement_label(like: str) -> str:
    """A movement name not yet taken, numbered alongside `like`.

    `Route1_Movement_4` -> `Route1_Movement_6` (the next free number), so a copy
    sits with its siblings instead of being called something unrelated.
    """
    m = re.match(r'^(?P<base>.*_Movement_)(?P<n>\d+)$', (like or '').strip())
    base = m.group('base') if m else ((like or 'Movement') + '_Copy')
    taken = set(_ALL_SCRIPTS or {}) | set(_MOVEMENT_LABELS or [])
    n = 1
    while f'{base}{n}' in taken:
        n += 1
    return f'{base}{n}'


class _ApplyMovementWidget(_CommandWidget):
    """Apply Movement — object dropdown + movement label dropdown + Edit Steps button."""
    def __init__(self, target='', movement='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Target:'))
        self.target_combo = _make_object_combo(target)
        self.target_combo.setToolTip(_tt('Which object to move — local ID or OBJ_EVENT_ID_PLAYER'))
        layout.addWidget(self.target_combo)
        layout.addWidget(QLabel('Movement:'))
        self.move_combo = QComboBox()
        self.move_combo.setEditable(True)
        self.move_combo.setToolTip(_tt('Movement label — a list of steps defined in scripts.inc'))
        self.move_combo.setMinimumWidth(180)
        # Populate with movement labels from current script + common movements
        from eventide.backend.eventide_utils import COMMON_MOVEMENT_LABELS
        all_moves = list(_MOVEMENT_LABELS)
        for lbl in COMMON_MOVEMENT_LABELS:
            if lbl not in all_moves:
                all_moves.append(lbl)
        self.move_combo.addItems(sorted(all_moves))
        completer = QCompleter(
            sorted(all_moves), self.move_combo)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.move_combo.setCompleter(completer)
        if movement:
            idx = self.move_combo.findText(movement)
            if idx >= 0:
                self.move_combo.setCurrentIndex(idx)
            else:
                self.move_combo.setEditText(movement)
        layout.addWidget(self.move_combo, 1)

        # Visible warning that these steps are not this command's alone.
        self._shared_lbl = QLabel('')
        self._shared_lbl.setStyleSheet('color:#ffb74d;font-size:10px;')
        # The tooltip is set in _update_shared_note, ONLY when the label has
        # something to say. Setting it here looked harmless and was not: an
        # empty label still has a hover area, so hovering a command whose
        # movement is NOT shared produced a tooltip claiming it was.
        layout.addWidget(self._shared_lbl)

        # Edit Steps button — opens the Move Route dialog
        self._edit_btn = QPushButton('Edit Steps...')
        self._edit_btn.setToolTip(_tt('Open the Move Route editor'))
        self._edit_btn.clicked.connect(self._on_edit_steps)
        layout.addWidget(self._edit_btn)

        # Track modified steps (None = not modified, use original)
        self._modified_steps: list[tuple] | None = None
        self._movement_label = movement
        self.move_combo.currentTextChanged.connect(
            lambda _t: self._update_shared_note())
        self._update_shared_note()

    def _on_edit_steps(self):
        """Open the Move Route dialog, after settling who owns these steps.

        A movement is a named list shared by every command that points at it.
        Copying an event copies the NAME, so the copy and the original walk the
        same steps, and editing either rewrites both — with nothing on screen to
        say so. That is what happened duplicating a map's intro trigger: the new
        one looked independent and silently shared its Movement_3/4/5.

        So when more than one command uses this movement, ask first, and offer
        to split off a private copy rather than leaving "edit them all" as the
        only possibility.
        """
        label = self.move_combo.currentText().strip()
        users = _movement_users(label)
        if len(users) > 1:
            others = ', '.join(users[:4]) + ('…' if len(users) > 4 else '')
            box = QMessageBox(self)
            box.setWindowTitle('Shared movement')
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f'"{label}" is used by {len(users)} commands.')
            box.setInformativeText(
                f'Changing the steps changes it everywhere it is used:\n\n'
                f'{others}\n\n'
                f'Give this one its own copy instead?')
            own = box.addButton('Make a copy for this one',
                                QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Change all of them',
                          QMessageBox.ButtonRole.DestructiveRole)
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(own)
            box.exec()
            if box.clickedButton() is cancel:
                return
            if box.clickedButton() is own:
                new_label = _fresh_movement_label(label)
                # The steps start as a copy of what was being shared, so the
                # scene looks unchanged until the user edits it.
                _ALL_SCRIPTS[new_label] = list(_ALL_SCRIPTS.get(label, []))
                if new_label not in _MOVEMENT_LABELS:
                    _MOVEMENT_LABELS.append(new_label)
                self.move_combo.addItem(new_label)
                self.move_combo.setCurrentText(new_label)
                label = new_label

        steps = list(_ALL_SCRIPTS.get(label, []))
        # Carry the sharing INTO the dialog as well. The question above is
        # asked before it opens and the note is on the command behind it, so
        # by the time someone is actually changing steps neither is in view.
        result = _MoveRouteDialog.edit_steps(
            steps, self, shared_with=_movement_users(label))
        if result is not None:
            self._modified_steps = result
            self._movement_label = label
        self._update_shared_note()

    def _update_shared_note(self):
        """Say on the face of the command when its steps are shared."""
        if not hasattr(self, '_shared_lbl'):
            return
        users = _movement_users(self.move_combo.currentText().strip())
        shared = len(users) > 1
        self._shared_lbl.setText(f'shared by {len(users)}' if shared else '')
        self._shared_lbl.setToolTip(_tt(
            'Other commands use this same movement. Editing the steps changes '
            'it for all of them — "Edit Steps..." offers to make a copy '
            'just for this one.') if shared else '')

    def get_modified_steps(self) -> tuple[str, list[tuple]] | None:
        """Return (movement_label, new_steps) if steps were modified."""
        if self._modified_steps is not None:
            label = self.move_combo.currentText().strip()
            return (label, self._modified_steps)
        return None

    def to_tuple(self):
        return ('applymovement', self.target_combo.selected_object(),
                self.move_combo.currentText().strip())

    def friendly_name(self):
        return 'Apply Movement'


class _WaitMovementWidget(_CommandWidget):
    """Wait for Movement — optional target object dropdown."""
    def __init__(self, target='0', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for:'))
        self.target_combo = _make_object_combo(target)
        self.target_combo.setToolTip(_tt(
            'Which character to wait for. "Everyone who is moving" waits '
            'until every character has finished their steps.'))
        zero = self.target_combo.findData('0')
        if zero >= 0:
            self.target_combo.setItemText(zero, 'Everyone who is moving')
        else:
            self.target_combo.insertItem(0, 'Everyone who is moving', '0')
        if not target or target == '0':
            self.target_combo.set_object('0')
        layout.addWidget(self.target_combo, 1)

    def to_tuple(self):
        t = self.target_combo.selected_object()
        return ('waitmovement', t) if t and t != '0' else ('waitmovement',)

    def friendly_name(self):
        return 'Wait for Movement'


class _RemoveObjectWidget(_CommandWidget):
    """Remove NPC/Object — object dropdown."""
    def __init__(self, obj_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Remove:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addStretch()

    def to_tuple(self):
        return ('removeobject', self.id_combo.selected_object())

    def friendly_name(self):
        return 'Remove NPC/Object'


class _AddObjectWidget(_CommandWidget):
    """Add NPC/Object — object dropdown."""
    def __init__(self, obj_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Add:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addStretch()

    def to_tuple(self):
        return ('addobject', self.id_combo.selected_object())

    def friendly_name(self):
        return 'Add NPC/Object'


class _ShowObjectWidget(_CommandWidget):
    """Show NPC at map — object dropdown + map dropdown."""
    def __init__(self, obj_id='', map_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Show:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addWidget(QLabel('on Map:'))
        self.map_combo = ConstantPicker(ConstantsManager.MAP_CONSTANTS, prefix='MAP_')
        self.map_combo.setToolTip(_tt(
            'Which map that character lives on — usually this one'))
        if map_id:
            self.map_combo.set_constant(map_id)
        layout.addWidget(self.map_combo, 1)

    def to_tuple(self):
        return ('showobjectat', f'{self.id_combo.selected_object()}, {self.map_combo.selected_constant()}')

    def friendly_name(self):
        return 'Show NPC/Object'


class _HideObjectWidget(_CommandWidget):
    """Hide NPC at map — object dropdown + map dropdown."""
    def __init__(self, obj_id='', map_id='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Hide:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addWidget(QLabel('on Map:'))
        self.map_combo = ConstantPicker(ConstantsManager.MAP_CONSTANTS, prefix='MAP_')
        self.map_combo.setToolTip(_tt(
            'Which map that character lives on — usually this one'))
        if map_id:
            self.map_combo.set_constant(map_id)
        layout.addWidget(self.map_combo, 1)

    def to_tuple(self):
        return ('hideobjectat', f'{self.id_combo.selected_object()}, {self.map_combo.selected_constant()}')

    def friendly_name(self):
        return 'Hide NPC/Object'


class _FacePlayerWidget(_CommandWidget):
    """Make NPC face player — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Make NPC Face Player'))
        layout.addStretch()

    def to_tuple(self):
        return ('faceplayer',)

    def friendly_name(self):
        return 'Face Player'


# pokeemerald-style direction names → pokefirered's, so a script that already
# has DIR_RIGHT/etc. (or an older EVENTide save) loads onto the right compass
# direction instead of silently resetting to South.
_EMERALD_DIR_TO_FIRERED = {
    'DIR_DOWN': 'DIR_SOUTH', 'DIR_UP': 'DIR_NORTH',
    'DIR_LEFT': 'DIR_WEST', 'DIR_RIGHT': 'DIR_EAST',
}


class _TurnObjectWidget(_CommandWidget):
    """Turn NPC — object dropdown + direction dropdown."""
    def __init__(self, obj_id='', direction='DIR_SOUTH', parent=None):
        super().__init__(parent)
        direction = _EMERALD_DIR_TO_FIRERED.get(direction, direction)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Object:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addWidget(QLabel('Direction:'))
        self.dir_combo = QComboBox()
        self.dir_combo.setToolTip(_tt('Which way they end up facing'))
        for raw, pretty in ConstantsManager.DIRECTIONS:
            self.dir_combo.addItem(f'{pretty}  ({raw})', raw)
        idx = self.dir_combo.findData(direction)
        if idx >= 0:
            self.dir_combo.setCurrentIndex(idx)
        layout.addWidget(self.dir_combo)
        layout.addStretch()

    def to_tuple(self):
        return ('turnobject', f'{self.id_combo.selected_object()}, {self.dir_combo.currentData()}')

    def friendly_name(self):
        return 'Turn NPC'


class _SetObjectXYWidget(_CommandWidget):
    """Move NPC to coordinates — object dropdown + x/y spinners."""
    def __init__(self, obj_id='', x=0, y=0, cmd='setobjectxy', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Object:'))
        self.id_combo = _make_object_combo(obj_id)
        layout.addWidget(self.id_combo)
        layout.addWidget(QLabel('X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 999); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt(
            'How far across the map to put them — the same X Porymap shows'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 999); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt(
            'How far down the map to put them — the same Y Porymap shows'))
        layout.addWidget(self.y_spin)
        layout.addStretch()

    def to_tuple(self):
        return (self._cmd, f'{self.id_combo.selected_object()}, {self.x_spin.value()}, {self.y_spin.value()}')

    def friendly_name(self):
        return 'Set NPC Position (Permanent)' if self._cmd == 'setobjectxyperm' else 'Move NPC'


class _LockWidget(_CommandWidget):
    """Lock movement — lock or lockall."""
    _header_only = True
    def __init__(self, cmd='lock', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Lock All Movement' if cmd == 'lockall' else 'Lock Player Movement'))
        layout.addStretch()

    def to_tuple(self):
        return (self._cmd,)

    def friendly_name(self):
        return 'Lock All Movement' if self._cmd == 'lockall' else 'Lock Player Movement'


class _ReleaseWidget(_CommandWidget):
    """Release movement — release or releaseall."""
    _header_only = True
    def __init__(self, cmd='release', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Release All' if cmd == 'releaseall' else 'Release'))
        layout.addStretch()

    def to_tuple(self):
        return (self._cmd,)

    def friendly_name(self):
        return 'Release All' if self._cmd == 'releaseall' else 'Release'


class _FadeScreenWidget(_CommandWidget):
    """Fade Screen — fade type dropdown."""
    def __init__(self, fade_type='FADE_TO_BLACK', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Fade:'))
        self.combo = QComboBox()
        self.combo.setToolTip(_tt('Screen fade direction — TO fades out, FROM fades back in'))
        self.combo.addItems(ConstantsManager.FADE_TYPES)
        idx = self.combo.findText(fade_type)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        layout.addWidget(self.combo)
        layout.addStretch()

    def to_tuple(self):
        return ('fadescreen', self.combo.currentText())

    def friendly_name(self):
        return 'Fade Screen'


class _FadeScreenSpeedWidget(_CommandWidget):
    """Fade Screen with Speed — fade type + speed spinner."""
    def __init__(self, fade_type='FADE_TO_BLACK', speed=0, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Fade:'))
        self.combo = QComboBox()
        self.combo.setToolTip(_tt('Screen fade direction — TO fades out, FROM fades back in'))
        self.combo.addItems(ConstantsManager.FADE_TYPES)
        idx = self.combo.findText(fade_type)
        if idx >= 0:
            self.combo.setCurrentIndex(idx)
        layout.addWidget(self.combo)
        layout.addWidget(QLabel('Speed:'))
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 16)
        self.speed_spin.setValue(speed)
        self.speed_spin.setToolTip(_tt('Fade speed — lower is slower, higher is faster (0 = default)'))
        layout.addWidget(self.speed_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('fadescreenspeed', f'{self.combo.currentText()}, {self.speed_spin.value()}')

    def friendly_name(self):
        return 'Fade Screen (Speed)'


class _PlaySEWidget(_CommandWidget):
    """Play Sound Effect — SFX picker."""
    def __init__(self, sfx='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Sound:'))
        self.picker = ConstantPicker(ConstantsManager.SFX, prefix='SE_')
        self.picker.setToolTip(_tt('Sound effect constant — type to search (e.g. SE_PIN, SE_DOOR)'))
        if sfx:
            self.picker.set_constant(sfx)
        layout.addWidget(self.picker, 1)

        btn_preview = QPushButton("▶")
        btn_preview.setFixedSize(28, 24)
        btn_preview.setToolTip("Preview this sound effect")
        btn_preview.clicked.connect(lambda: _preview_song_cb and _preview_song_cb(self.picker.selected_constant()))
        layout.addWidget(btn_preview)

        btn_stop = QPushButton("■")
        btn_stop.setFixedSize(28, 24)
        btn_stop.setToolTip("Stop preview")
        btn_stop.clicked.connect(lambda: _stop_preview_cb and _stop_preview_cb())
        layout.addWidget(btn_stop)

        btn_open = QPushButton("🔊")
        btn_open.setFixedSize(28, 24)
        btn_open.setToolTip("Open in Sound Editor")
        btn_open.clicked.connect(lambda: _open_in_sound_editor_cb and _open_in_sound_editor_cb(self.picker.selected_constant()))
        layout.addWidget(btn_open)

    def to_tuple(self):
        return ('playse', self.picker.selected_constant())

    def friendly_name(self):
        return 'Play Sound Effect'


class _WaitSEWidget(_CommandWidget):
    """Wait for Sound Effect — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for Sound Effect'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitse',)

    def friendly_name(self):
        return 'Wait for Sound'


class _PlayFanfareWidget(_CommandWidget):
    """Play Fanfare — music picker (fanfares use MUS_ constants)."""
    def __init__(self, fanfare='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Fanfare:'))
        self.picker = ConstantPicker(ConstantsManager.MUSIC, prefix='MUS_')
        self.picker.setToolTip(_tt('Short jingle that plays over the BGM (item get, level up, etc.)'))
        if fanfare:
            self.picker.set_constant(fanfare)
        layout.addWidget(self.picker, 1)

        btn_preview = QPushButton("▶")
        btn_preview.setFixedSize(28, 24)
        btn_preview.setToolTip("Preview this fanfare")
        btn_preview.clicked.connect(lambda: _preview_song_cb and _preview_song_cb(self.picker.selected_constant()))
        layout.addWidget(btn_preview)

        btn_stop = QPushButton("■")
        btn_stop.setFixedSize(28, 24)
        btn_stop.setToolTip("Stop preview")
        btn_stop.clicked.connect(lambda: _stop_preview_cb and _stop_preview_cb())
        layout.addWidget(btn_stop)

        btn_open = QPushButton("🔊")
        btn_open.setFixedSize(28, 24)
        btn_open.setToolTip("Open in Sound Editor")
        btn_open.clicked.connect(lambda: _open_in_sound_editor_cb and _open_in_sound_editor_cb(self.picker.selected_constant()))
        layout.addWidget(btn_open)

    def to_tuple(self):
        return ('playfanfare', self.picker.selected_constant())

    def friendly_name(self):
        return 'Play Fanfare'


class _WaitFanfareWidget(_CommandWidget):
    """Wait for Fanfare — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for Fanfare'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitfanfare',)

    def friendly_name(self):
        return 'Wait for Fanfare'


class _PlayBGMWidget(_CommandWidget):
    """Play Background Music — music picker + the macro's save_song flag.

    That second parameter was presented as a "Loop" tick box, which it is not.
    `ScrCmd_playbgm` reads it as `save`:

        if (save == TRUE)
            Overworld_SetSavedMusic(songId);
        PlayNewMapMusic(songId);

    The saved song replaces this map's own music whenever the game restarts
    the map's music during this visit (`Overworld_PlaySpecialMapMusic`, e.g.
    returning from a script battle), so it comes back instead of the map's
    song (in a stock engine even after "Back to Map Music"; a project may
    refactor ScrCmd_fadedefaultbgm to clear it). It does NOT follow the player to
    other maps: every map load clears it (`LoadMapFromWarp` and
    `LoadMapFromCameraTransition` both call `Overworld_ClearSavedMusic`).
    An earlier label, "Keep playing on other maps", claimed the opposite.

    It also defaulted to ticked. The game's own scripts pass 0 forty-nine times
    and 1 three times, so the default was backwards as well as mislabelled.
    """
    def __init__(self, music='', persist=False, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Music:'))
        self.picker = ConstantPicker(ConstantsManager.MUSIC, prefix='MUS_')
        self.picker.setToolTip(_tt('Background music track to play — replaces the current BGM'))
        if music:
            self.picker.set_constant(music)
        layout.addWidget(self.picker, 1)
        self.persist_check = QCheckBox('Keep after battles on this map')
        self.persist_check.setToolTip(_tt(
            'Normally OFF. Music loops by itself — this does not control that.\n'
            'Ticked, this song also becomes this map’s music for the rest of '
            'the visit: when the game puts the map’s music back (after a '
            'battle the script starts, for example) this song plays instead '
            'of the map’s own.\n'
            'Leaving the map forgets it.\nFor a cutscene, leave this off and '
            'finish with "Back to Map Music".'))
        self.persist_check.setChecked(persist)
        layout.addWidget(self.persist_check)

        btn_preview = QPushButton("▶")
        btn_preview.setFixedSize(28, 24)
        btn_preview.setToolTip("Preview this song")
        btn_preview.clicked.connect(lambda: _preview_song_cb and _preview_song_cb(self.picker.selected_constant()))
        layout.addWidget(btn_preview)

        btn_stop = QPushButton("■")
        btn_stop.setFixedSize(28, 24)
        btn_stop.setToolTip("Stop preview")
        btn_stop.clicked.connect(lambda: _stop_preview_cb and _stop_preview_cb())
        layout.addWidget(btn_stop)

        btn_open = QPushButton("🔊")
        btn_open.setFixedSize(28, 24)
        btn_open.setToolTip("Open in Sound Editor")
        btn_open.clicked.connect(lambda: _open_in_sound_editor_cb and _open_in_sound_editor_cb(self.picker.selected_constant()))
        layout.addWidget(btn_open)

    def to_tuple(self):
        save_song = 1 if self.persist_check.isChecked() else 0
        return ('playbgm', self.picker.selected_constant(), save_song)

    def friendly_name(self):
        return 'Play Music'


class _FadeOutBGMWidget(_CommandWidget):
    """Fade Out Background Music — speed spinner."""
    def __init__(self, speed=4, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Fade Out Music — Speed:'))
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 16)
        self.speed_spin.setValue(speed)
        self.speed_spin.setToolTip(_tt(
            'How quickly the music fades out. Higher is faster; 4 is '
            'the usual choice.'))
        layout.addWidget(self.speed_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('fadeoutbgm', str(self.speed_spin.value()))

    def friendly_name(self):
        return 'Fade Out Music'


class _FadeInBGMWidget(_CommandWidget):
    """Fade In Background Music — speed spinner."""
    def __init__(self, speed=4, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Fade In Music — Speed:'))
        self.speed_spin = QSpinBox()
        self.speed_spin.setRange(0, 16)
        self.speed_spin.setValue(speed)
        self.speed_spin.setToolTip(_tt(
            'How quickly the music fades in. Higher is faster; 4 is '
            'the usual choice.'))
        layout.addWidget(self.speed_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('fadeinbgm', str(self.speed_spin.value()))

    def friendly_name(self):
        return 'Fade In Music'


class _SetWeatherWidget(_CommandWidget):
    """Set Weather — weather type picker."""
    def __init__(self, weather='WEATHER_NONE', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Weather:'))
        self.picker = ConstantPicker(ConstantsManager.WEATHER, prefix='WEATHER_')
        self.picker.setToolTip(_tt(
            'The weather to switch to. Nothing changes on screen until a '
            'Do Weather command runs.'))
        if weather:
            self.picker.set_constant(weather)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('setweather', self.picker.selected_constant())

    def friendly_name(self):
        return 'Set Weather'


class _DoWeatherWidget(_CommandWidget):
    """Trigger Weather Effect — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Trigger Weather Effect'))
        layout.addStretch()

    def to_tuple(self):
        return ('doweather',)

    def friendly_name(self):
        return 'Trigger Weather'


class _ResetWeatherWidget(_CommandWidget):
    """Reset Weather — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Reset Weather'))
        layout.addStretch()

    def to_tuple(self):
        return ('resetweather',)

    def friendly_name(self):
        return 'Reset Weather'


class _DelayWidget(_CommandWidget):
    """Wait (Timed Delay) — frame count spinner with seconds label."""
    def __init__(self, frames=60, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Delay:'))
        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 9999)
        self.frames_spin.setValue(frames)
        self.frames_spin.setToolTip(_tt('Number of frames to pause (60 frames ≈ 1 second)'))
        layout.addWidget(self.frames_spin)
        layout.addWidget(QLabel('frames'))
        self.sec_label = QLabel()
        layout.addWidget(self.sec_label)
        self.frames_spin.valueChanged.connect(self._update_sec)
        self._update_sec()
        layout.addStretch()

    def _update_sec(self):
        secs = self.frames_spin.value() / 60.0
        self.sec_label.setText(f'(≈ {secs:.1f}s)')

    def to_tuple(self):
        return ('delay', str(self.frames_spin.value()))

    def friendly_name(self):
        return 'Delay (Frames)'


class _SetFlashLevelWidget(_CommandWidget):
    """Set Flash Level — level spinner."""
    def __init__(self, level=0, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Flash Level:'))
        self.level_spin = QSpinBox()
        self.level_spin.setRange(0, 10)
        self.level_spin.setValue(level)
        self.level_spin.setToolTip(_tt('Cave flash darkness level\n0 = fully lit, 8+ = completely dark\nUsed for Flash/dark cave effects'))
        layout.addWidget(self.level_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('setflashlevel', str(self.level_spin.value()))

    def friendly_name(self):
        return 'Set Flash Level'


class _PlayMonCryWidget(_CommandWidget):
    """Play Pokemon Cry — species picker + mode."""
    def __init__(self, species='', mode='0', parent=None):
        super().__init__(parent)
        self._mode = str(mode).strip() if mode else '0'
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Species:'))
        self.picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.picker.setToolTip(_tt('Play the cry sound for this species'))
        if species:
            self.picker.set_constant(species)
        layout.addWidget(self.picker, 1)
        self.preview_btn = QPushButton('\u25B6 Preview')
        self.preview_btn.setToolTip(_tt('Play this cry from the project .wav sample'))
        self.preview_btn.setMaximumWidth(90)
        self.preview_btn.clicked.connect(self._on_preview)
        layout.addWidget(self.preview_btn)

    def _on_preview(self):
        try:
            from ui.audio_player import get_audio_player
            player = get_audio_player()
            root = ConstantsManager._root
            if root is not None:
                player.set_project_root(str(root))
            species = self.picker.selected_constant() or ''
            if not species:
                return
            player.play_cry(species)
        except Exception:
            pass

    def to_tuple(self):
        return ('playmoncry', f'{self.picker.selected_constant()}, {self._mode}')

    def friendly_name(self):
        return 'Play Pokémon Cry'


# ═════════════════════════════════════════════════════════════════════════════
# Page 3 commands — Battles, Items & System
# ═════════════════════════════════════════════════════════════════════════════

def _make_text_field(label_combo, texts: dict, label_text: str = 'Text:'):
    """Create a label combo + editable text area pair.

    Returns (group_widget, combo, text_edit) where:
      - combo is the label dropdown (selects which text label to reference)
      - text_edit is a GameTextEdit showing/editing the actual text content
    When the user picks a different label, the text area updates to show
    that label's content.  When the user edits the text, it updates
    the in-memory text data so it gets saved with the next save.
    """
    from ui.game_text_edit import GameTextEdit

    group = QWidget()
    vbox = QVBoxLayout(group)
    vbox.setContentsMargins(0, 0, 0, 0)
    vbox.setSpacing(2)

    # Label dropdown row
    row = QHBoxLayout()
    row.addWidget(QLabel(f'{label_text}'))
    row.addWidget(label_combo, 1)
    vbox.addLayout(row)

    # Editable text content — uses GameTextEdit for character limits,
    # {COMMAND} highlighting, and proper escape code display
    text_edit = GameTextEdit(max_chars_per_line=36, max_lines=20)
    text_edit.setMaximumHeight(80)
    text_edit.setPlaceholderText('(select a label above to edit text)')

    # Load initial text from label
    current_label = label_combo.currentText().strip()
    if current_label and current_label in texts:
        text_edit.set_eventide_text(texts[current_label])

    def _on_label_changed(new_text):
        lbl = new_text.strip()
        if lbl in texts:
            text_edit.set_eventide_text(texts[lbl])
        else:
            text_edit.set_eventide_text('')

    def _on_text_edited():
        lbl = label_combo.currentText().strip()
        if not lbl:
            return
        texts[lbl] = text_edit.get_eventide_text()

    label_combo.currentTextChanged.connect(_on_label_changed)
    text_edit.connectChanged(_on_text_edited)
    vbox.addWidget(text_edit)

    return group, label_combo, text_edit


class _TrainerBattleWidget(_CommandWidget):
    """Trainer Battle — variant-aware widget for pokefirered battle macros.

    pokefirered uses named macro variants instead of a numeric type field:
        trainerbattle_single   TRAINER, INTRO, DEFEAT [, CONTINUE [, NO_MUSIC]]
        trainerbattle_double   TRAINER, INTRO, DEFEAT, NOT_ENOUGH [, CONTINUE [, NO_MUSIC]]
        trainerbattle_no_intro TRAINER, DEFEAT
        trainerbattle_earlyrival TRAINER, FLAGS, DEFEAT, VICTORY
    The type is encoded in the command name, NOT as an argument.

    Each text label field has an inline text editor below it showing the
    actual dialogue content.  Edits update the in-memory text data and
    get written to text.inc on save.
    """

    _VARIANT_LABELS = {
        'trainerbattle_single': 'Single',
        'trainerbattle_double': 'Double',
        'trainerbattle_no_intro': 'No Intro',
        'trainerbattle_earlyrival': 'Early Rival',
        'trainerbattle_rematch': 'Rematch',
        'trainerbattle_rematch_double': 'Rematch Double',
        'trainerbattle': 'Generic',
    }

    def __init__(self, variant='trainerbattle_single', trainer='',
                 intro_text='', defeat_text='', extra1='', extra2='',
                 parent=None):
        super().__init__(parent)
        self._variant = variant
        self._texts = _ALL_SCRIPTS.get('__texts__', {})
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        # Row 1: variant label + trainer
        row1 = QHBoxLayout()
        type_label = self._VARIANT_LABELS.get(variant, variant)
        row1.addWidget(QLabel(f'<b>{type_label}</b>'))
        row1.addWidget(QLabel('Trainer:'))
        self.trainer_picker = ConstantPicker(ConstantsManager.TRAINERS, prefix='TRAINER_')
        self.trainer_picker.setToolTip(_tt('Trainer constant from trainers.h — defines their party and AI'))
        if trainer:
            self.trainer_picker.set_constant(trainer)
        row1.addWidget(self.trainer_picker, 1)
        layout.addLayout(row1)

        # Text label fields with inline editors
        self.intro_combo = None
        self.defeat_combo = None
        self.extra1_combo = None
        self.extra2_combo = None
        self._intro_edit = None
        self._defeat_edit = None

        if variant == 'trainerbattle_no_intro':
            # Only defeat text
            combo = _make_label_combo(defeat_text)
            combo.setPlaceholderText('defeat text label')
            combo.setToolTip(_tt(
                'The text this opponent says after losing. Type the words in the box underneath.'))
            grp, self.defeat_combo, self._defeat_edit = _make_text_field(
                combo, self._texts, 'Defeat:')
            layout.addWidget(grp)

        elif variant == 'trainerbattle_earlyrival':
            # FLAGS field (not a text label — just a constant)
            flags_row = QHBoxLayout()
            flags_row.addWidget(QLabel('Flags:'))
            self.extra1_combo = _make_label_combo(intro_text)
            self.extra1_combo.setPlaceholderText('battle flags constant')
            self.extra1_combo.setToolTip(_tt(
                'The battle-type flags this fight uses. Leave this as it came unless you know what you are changing.'))
            flags_row.addWidget(self.extra1_combo, 1)
            layout.addLayout(flags_row)
            # Defeat text
            combo = _make_label_combo(defeat_text)
            combo.setPlaceholderText('defeat text label')
            combo.setToolTip(_tt(
                'The text this opponent says after losing. Type the words in the box underneath.'))
            grp, self.defeat_combo, self._defeat_edit = _make_text_field(
                combo, self._texts, 'Defeat:')
            layout.addWidget(grp)
            # Victory text
            combo2 = _make_label_combo(extra1)
            combo2.setPlaceholderText('victory text label')
            combo2.setToolTip(_tt(
                'The text this opponent says after winning. Type the words in the box underneath.'))
            grp2, self.extra2_combo, _ = _make_text_field(
                combo2, self._texts, 'Victory:')
            layout.addWidget(grp2)

        else:
            # Single & Double: INTRO + DEFEAT with text editors
            combo_i = _make_label_combo(intro_text)
            combo_i.setPlaceholderText('intro text label')
            combo_i.setToolTip(_tt(
                'The text this opponent says when they spot the player. Type the words in the box underneath.'))
            grp_i, self.intro_combo, self._intro_edit = _make_text_field(
                combo_i, self._texts, 'Intro:')
            layout.addWidget(grp_i)

            combo_d = _make_label_combo(defeat_text)
            combo_d.setPlaceholderText('defeat text label')
            combo_d.setToolTip(_tt(
                'The text this opponent says after losing. Type the words in the box underneath.'))
            grp_d, self.defeat_combo, self._defeat_edit = _make_text_field(
                combo_d, self._texts, 'Defeat:')
            layout.addWidget(grp_d)

            if variant in ('trainerbattle_double', 'trainerbattle_rematch_double'):
                # Not enough pokemon text
                combo_ne = _make_label_combo(extra1)
                combo_ne.setPlaceholderText('not enough pokemon text')
                combo_ne.setToolTip(_tt(
                    'The text shown when the player does not have enough party members for this battle.'))
                grp_ne, self.extra1_combo, _ = _make_text_field(
                    combo_ne, self._texts, 'Not Enough Pokémon:')
                layout.addWidget(grp_ne)

        # Continue script row (single/double only, not a text label)
        if variant in ('trainerbattle_single', 'trainerbattle_double'):
            cont_row = QHBoxLayout()
            cont_row.addWidget(QLabel('Continue Script:'))
            cont_val = extra1 if variant == 'trainerbattle_single' else extra2
            self.extra2_combo = _make_label_combo(cont_val)
            self.extra2_combo.setPlaceholderText('(optional continue script)')
            self.extra2_combo.setToolTip(_tt(
                'A script to run straight after the battle. Leave it blank to carry on with the commands below.'))
            cont_row.addWidget(self.extra2_combo, 1)
            layout.addLayout(cont_row)

    def to_tuple(self):
        trainer = self.trainer_picker.selected_constant()

        if self._variant == 'trainerbattle_no_intro':
            defeat = self.defeat_combo.currentText().strip()
            return (self._variant, f'{trainer}, {defeat}')

        elif self._variant == 'trainerbattle_earlyrival':
            flags = self.extra1_combo.currentText().strip()
            defeat = self.defeat_combo.currentText().strip()
            victory = self.extra2_combo.currentText().strip()
            return (self._variant, f'{trainer}, {flags}, {defeat}, {victory}')

        elif self._variant in ('trainerbattle_double', 'trainerbattle_rematch_double'):
            intro = self.intro_combo.currentText().strip()
            defeat = self.defeat_combo.currentText().strip()
            not_enough = self.extra1_combo.currentText().strip()
            parts = [trainer, intro, defeat, not_enough]
            cont = self.extra2_combo.currentText().strip() if self.extra2_combo else ''
            if cont:
                parts.append(cont)
            return (self._variant, ', '.join(parts))

        else:  # trainerbattle_single, trainerbattle_rematch, or generic
            intro = self.intro_combo.currentText().strip()
            defeat = self.defeat_combo.currentText().strip()
            parts = [trainer, intro, defeat]
            cont = self.extra2_combo.currentText().strip() if self.extra2_combo else ''
            if cont:
                parts.append(cont)
            return (self._variant, ', '.join(parts))

    def friendly_name(self):
        type_label = self._VARIANT_LABELS.get(self._variant, 'Trainer Battle')
        return f'Trainer Battle ({type_label})'


class _WildBattleWidget(_CommandWidget):
    """Wild Battle — species picker + level + shiny."""
    def __init__(self, species='', level=1, shiny=False, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Species:'))
        self.species_picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.species_picker.setToolTip(_tt('What the player will fight'))
        if species:
            self.species_picker.set_constant(species)
        layout.addWidget(self.species_picker, 1)
        layout.addWidget(QLabel('Level:'))
        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, 100)
        self.level_spin.setValue(level)
        self.level_spin.setToolTip(_tt('What level it will be'))
        layout.addWidget(self.level_spin)
        self.shiny_check = QCheckBox('Shiny')
        self.shiny_check.setChecked(shiny)
        layout.addWidget(self.shiny_check)

    def to_tuple(self):
        return ('wildbattle', self.species_picker.selected_constant(),
                self.level_spin.value(), self.shiny_check.isChecked())

    def friendly_name(self):
        return 'Wild Battle'


class _GiveMonWidget(_CommandWidget):
    """Give Pokemon — species, level, held item, 4 moves."""
    def __init__(self, species='', level=5, item='ITEM_NONE',
                 moves=None, parent=None):
        super().__init__(parent)
        moves = moves or ['MOVE_NONE'] * 4
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel('Species:'))
        self.species_picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.species_picker.setToolTip(_tt('Species to give the player'))
        if species:
            self.species_picker.set_constant(species)
        row1.addWidget(self.species_picker, 1)
        row1.addWidget(QLabel('Level:'))
        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, 100)
        self.level_spin.setValue(level)
        self.level_spin.setToolTip(_tt('Level of the gifted creature (1–100)'))
        row1.addWidget(self.level_spin)
        row1.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt('Held item — ITEM_NONE for no item'))
        self.item_picker.set_constant(item)
        row1.addWidget(self.item_picker, 1)
        layout.addLayout(row1)

        # Moves row — MOVE_NONE means "auto-fill from learnset by level"
        row2 = QHBoxLayout()
        row2.addWidget(QLabel('Moves:'))
        self.move_pickers = []
        for i in range(4):
            mp = ConstantPicker(ConstantsManager.MOVES, prefix='MOVE_')
            move_val = moves[i] if i < len(moves) else 'MOVE_NONE'
            mp.set_constant(move_val)
            mp.setToolTip(_tt('MOVE_NONE = auto-fill from learnset by level'))
            mp.setMaximumWidth(200)
            row2.addWidget(mp)
            self.move_pickers.append(mp)
        layout.addLayout(row2)
        note = QLabel('💡 None = game auto-fills moves from learnset at the given level')
        note.setStyleSheet('color: #7f8c8d; font-size: 11px; font-style: italic;')
        layout.addWidget(note)

    def to_tuple(self):
        species = self.species_picker.selected_constant()
        level = self.level_spin.value()
        item = self.item_picker.selected_constant()
        moves = [mp.selected_constant() for mp in self.move_pickers]
        args = f'{species}, {level}, {item}'
        # If ANY move is explicitly set, output all 4 slots
        # (pokefirered expects all 4 positional args when moves are specified)
        has_custom = any(m and m != 'MOVE_NONE' for m in moves)
        if has_custom:
            for m in moves:
                args += f', {m or "MOVE_NONE"}'
        return ('givemon', args)

    def friendly_name(self):
        return 'Give Pokémon'


class _GiveEggWidget(_CommandWidget):
    """Give Egg — species picker."""
    def __init__(self, species='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Species:'))
        self.picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.picker.setToolTip(_tt('Species of the egg to give the player'))
        if species:
            self.picker.set_constant(species)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('giveegg', self.picker.selected_constant())

    def friendly_name(self):
        return 'Give Egg'


class _FindItemWidget(_CommandWidget):
    """Find Item (item ball pickup) — item picker only, no quantity."""
    def __init__(self, item='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt('Item the player picks up from a ground item ball'))
        if item:
            self.item_picker.set_constant(item)
        layout.addWidget(self.item_picker, 1)

    def to_tuple(self):
        return ('finditem', self.item_picker.selected_constant())

    def friendly_name(self):
        return 'Find Item'


class _CheckItemSpaceWidget(_CommandWidget):
    """Check Item Space — item picker + quantity."""
    def __init__(self, item='', quantity=1, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt('Check if the player has room for this item'))
        if item:
            self.item_picker.set_constant(item)
        layout.addWidget(self.item_picker, 1)
        layout.addWidget(QLabel('Qty:'))
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 999)
        self.qty_spin.setValue(quantity)
        self.qty_spin.setToolTip(_tt('How many of the item to check space for'))
        layout.addWidget(self.qty_spin)

    def to_tuple(self):
        item = self.item_picker.selected_constant()
        qty = self.qty_spin.value()
        if qty > 1:
            return ('checkitemspace', f'{item}, {qty}')
        return ('checkitemspace', item)

    def friendly_name(self):
        return 'Check Item Space'


class _GiveItemWidget(_CommandWidget):
    """Give Item — item picker + quantity, for both ways of handing one over.

    `giveitem` plays the fanfare and prints "You got the X!"; `additem` puts
    it in the bag in silence. Same two fields either way, so one widget does
    both and remembers which command it came from.
    """
    def __init__(self, item='', quantity=1, parent=None, *, cmd='additem'):
        super().__init__(parent)
        self._cmd = cmd if cmd in ('additem', 'giveitem') else 'additem'
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt(
            'Which item the player ends up with.'
            if self._cmd == 'giveitem' else
            'Item to put in the bag — nothing is shown or played.'))
        if item:
            self.item_picker.set_constant(item)
        layout.addWidget(self.item_picker, 1)
        layout.addWidget(QLabel('Qty:'))
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 999)
        self.qty_spin.setValue(quantity)
        self.qty_spin.setToolTip(_tt('How many to give'))
        layout.addWidget(self.qty_spin)

    def to_tuple(self):
        item = self.item_picker.selected_constant()
        qty = self.qty_spin.value()
        if qty > 1:
            return (self._cmd, f'{item}, {qty}')
        return (self._cmd, item)

    def friendly_name(self):
        return ('Give Item' if self._cmd == 'giveitem'
                else 'Add Item (no message)')


class _RemoveItemWidget(_CommandWidget):
    """Remove Item — item picker + quantity."""
    def __init__(self, item='', quantity=1, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt('Item to remove from the player\'s bag'))
        if item:
            self.item_picker.set_constant(item)
        layout.addWidget(self.item_picker, 1)
        layout.addWidget(QLabel('Qty:'))
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 999)
        self.qty_spin.setValue(quantity)
        self.qty_spin.setToolTip(_tt('How many to remove'))
        layout.addWidget(self.qty_spin)

    def to_tuple(self):
        item = self.item_picker.selected_constant()
        qty = self.qty_spin.value()
        if qty > 1:
            return ('removeitem', f'{item}, {qty}')
        return ('removeitem', item)

    def friendly_name(self):
        return 'Remove Item'


class _CheckItemWidget(_CommandWidget):
    """Check for Item — item picker + quantity."""
    def __init__(self, item='', quantity=1, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Item:'))
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt('Check if the player has this item in their bag'))
        if item:
            self.item_picker.set_constant(item)
        layout.addWidget(self.item_picker, 1)
        layout.addWidget(QLabel('Qty:'))
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, 999)
        self.qty_spin.setValue(quantity)
        self.qty_spin.setToolTip(_tt('Minimum quantity to check for'))
        layout.addWidget(self.qty_spin)

    def to_tuple(self):
        item = self.item_picker.selected_constant()
        qty = self.qty_spin.value()
        if qty > 1:
            return ('checkitem', f'{item}, {qty}')
        return ('checkitem', item)

    def friendly_name(self):
        return 'Check for Item'


class _AddMoneyWidget(_CommandWidget):
    """Give Money — amount spinner."""
    def __init__(self, amount=100, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Give Money — Amount:'))
        self.amount_spin = QSpinBox()
        self.amount_spin.setRange(1, 999999)
        self.amount_spin.setValue(amount)
        self.amount_spin.setToolTip(_tt('Amount of money to add to the player\'s wallet'))
        layout.addWidget(self.amount_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('addmoney', f'{self.amount_spin.value()}, 0')

    def friendly_name(self):
        return 'Give Money'


class _RemoveMoneyWidget(_CommandWidget):
    """Take Money — amount spinner."""
    def __init__(self, amount=100, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Take Money — Amount:'))
        self.amount_spin = QSpinBox()
        self.amount_spin.setRange(1, 999999)
        self.amount_spin.setValue(amount)
        self.amount_spin.setToolTip(_tt('Amount of money to take from the player'))
        layout.addWidget(self.amount_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('removemoney', f'{self.amount_spin.value()}, 0')

    def friendly_name(self):
        return 'Take Money'


class _CheckMoneyWidget(_CommandWidget):
    """Check Money — amount spinner."""
    def __init__(self, amount=100, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Check Money — Amount:'))
        self.amount_spin = QSpinBox()
        self.amount_spin.setRange(1, 999999)
        self.amount_spin.setValue(amount)
        self.amount_spin.setToolTip(_tt('Check if the player has at least this much money'))
        layout.addWidget(self.amount_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('checkmoney', f'{self.amount_spin.value()}, 0')

    def friendly_name(self):
        return 'Check Money'


class _AddCoinsWidget(_CommandWidget):
    """Give Coins — amount spinner."""
    def __init__(self, amount=1, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Give Coins — Amount:'))
        self.amount_spin = QSpinBox()
        self.amount_spin.setRange(1, 9999)
        self.amount_spin.setValue(amount)
        self.amount_spin.setToolTip(_tt('Game Corner coins to add'))
        layout.addWidget(self.amount_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('addcoins', str(self.amount_spin.value()))

    def friendly_name(self):
        return 'Give Coins'


class _RemoveCoinsWidget(_CommandWidget):
    """Take Coins."""
    def __init__(self, amount=1, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Take Coins — Amount:'))
        self.amount_spin = QSpinBox()
        self.amount_spin.setRange(1, 9999)
        self.amount_spin.setValue(amount)
        self.amount_spin.setToolTip(_tt('Game Corner coins to remove'))
        layout.addWidget(self.amount_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('removecoins', str(self.amount_spin.value()))

    def friendly_name(self):
        return 'Take Coins'


class _SetRespawnWidget(_CommandWidget):
    """Set Respawn Point — heal location picker."""
    def __init__(self, location='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Respawn:'))
        self.picker = ConstantPicker(
            ConstantsManager.HEAL_LOCATIONS, prefix='HEAL_LOCATION_')
        self.picker.setToolTip(_tt(
            'Where the player wakes up if the whole party faints'))
        if location:
            self.picker.set_constant(location)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('setrespawn', self.picker.selected_constant())

    def friendly_name(self):
        return 'Set Respawn Point'


class _CheckPartyMoveWidget(_CommandWidget):
    """Check Party for Move — move picker."""
    def __init__(self, move='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Move:'))
        self.picker = ConstantPicker(ConstantsManager.MOVES, prefix='MOVE_')
        self.picker.setToolTip(_tt('Check if any party member knows this move (used for field moves like Cut, Surf)'))
        if move:
            self.picker.set_constant(move)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('checkpartymove', self.picker.selected_constant())

    def friendly_name(self):
        return 'Check Party for Move'


class _BufferSpeciesWidget(_CommandWidget):
    """Buffer Species Name — buffer slot (0-2) + species picker."""
    def __init__(self, slot='0', species='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Buffer:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 2)
        self.slot_spin.setValue(int(slot) if str(slot).isdigit() else 0)
        self.slot_spin.setMaximumWidth(50)
        self.slot_spin.setToolTip(_tt('Buffer slot (0–2) — use {STR_VAR_1/2/3} in text to display it'))
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Species:'))
        self.picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.picker.setToolTip(_tt('Species name to store in the text buffer'))
        if species:
            self.picker.set_constant(species)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('bufferspeciesname', f'{self.slot_spin.value()}, {self.picker.selected_constant()}')

    def friendly_name(self):
        return 'Buffer Species Name'


class _BufferItemWidget(_CommandWidget):
    """Buffer Item Name — buffer slot (0-2) + item picker."""
    def __init__(self, slot='0', item='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Buffer:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 2)
        self.slot_spin.setValue(int(slot) if str(slot).isdigit() else 0)
        self.slot_spin.setMaximumWidth(50)
        self.slot_spin.setToolTip(_tt('Buffer slot (0–2) — use {STR_VAR_1/2/3} in text to display it'))
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Item:'))
        self.picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.picker.setToolTip(_tt('Item name to store in the text buffer'))
        if item:
            self.picker.set_constant(item)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('bufferitemname', f'{self.slot_spin.value()}, {self.picker.selected_constant()}')

    def friendly_name(self):
        return 'Buffer Item Name'


class _BufferMoveWidget(_CommandWidget):
    """Buffer Move Name — buffer slot (0-2) + move picker."""
    def __init__(self, slot='0', move='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Buffer:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 2)
        self.slot_spin.setValue(int(slot) if str(slot).isdigit() else 0)
        self.slot_spin.setToolTip(_tt('Buffer slot (0–2) — use {STR_VAR_1/2/3} in text to display it'))
        self.slot_spin.setMaximumWidth(50)
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Move:'))
        self.picker = ConstantPicker(ConstantsManager.MOVES, prefix='MOVE_')
        self.picker.setToolTip(_tt('Which move’s name to put in the slot'))
        if move:
            self.picker.set_constant(move)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('buffermovename', f'{self.slot_spin.value()}, {self.picker.selected_constant()}')

    def friendly_name(self):
        return 'Buffer Move Name'


# ═════════════════════════════════════════════════════════════════════════════
# Additional command widgets — Doors, Decorations, Misc
# ═════════════════════════════════════════════════════════════════════════════

class _OpenDoorWidget(_CommandWidget):
    """Open Door — x, y coordinates."""
    def __init__(self, x=0, y=0, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Open Door — X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 999); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt(
            'How far across the map the door is — the same X Porymap shows'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 999); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt(
            'How far down the map the door is — the same Y Porymap shows'))
        layout.addWidget(self.y_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('opendoor', f'{self.x_spin.value()}, {self.y_spin.value()}')

    def friendly_name(self):
        return 'Open Door'


class _CloseDoorWidget(_CommandWidget):
    """Close Door — x, y coordinates."""
    def __init__(self, x=0, y=0, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Close Door — X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 999); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt(
            'How far across the map the door is — the same X Porymap shows'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 999); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt(
            'How far down the map the door is — the same Y Porymap shows'))
        layout.addWidget(self.y_spin)
        layout.addStretch()

    def to_tuple(self):
        return ('closedoor', f'{self.x_spin.value()}, {self.y_spin.value()}')

    def friendly_name(self):
        return 'Close Door'


class _WaitDoorAnimWidget(_CommandWidget):
    """Wait for Door Animation — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for Door Animation'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitdooranim',)

    def friendly_name(self):
        return 'Wait for Door Animation'


class _AddDecorationWidget(_CommandWidget):
    """Add Decoration — decoration picker."""
    def __init__(self, decor='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Decoration:'))
        self.picker = ConstantPicker(ConstantsManager.DECORATIONS, prefix='DECOR_')
        self.picker.setToolTip(_tt('Which decoration to give the player'))
        if decor:
            self.picker.set_constant(decor)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('adddecoration', self.picker.selected_constant())

    def friendly_name(self):
        return 'Add Decoration'


class _RemoveDecorationWidget(_CommandWidget):
    """Remove Decoration — decoration picker."""
    def __init__(self, decor='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Decoration:'))
        self.picker = ConstantPicker(ConstantsManager.DECORATIONS, prefix='DECOR_')
        self.picker.setToolTip(_tt('Which decoration to take off the player'))
        if decor:
            self.picker.set_constant(decor)
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('removedecoration', self.picker.selected_constant())

    def friendly_name(self):
        return 'Remove Decoration'


class _GetPartySizeWidget(_CommandWidget):
    """Get Party Size — no parameters (result in RESULT var)."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Get Party Size'))
        layout.addStretch()

    def to_tuple(self):
        return ('getpartysize',)

    def friendly_name(self):
        return 'Get Party Size'


class _CheckPlayerGenderWidget(_CommandWidget):
    """Check Player Gender — no parameters (result in RESULT var)."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Check Player Gender'))
        layout.addStretch()

    def to_tuple(self):
        return ('checkplayergender',)

    def friendly_name(self):
        return 'Check Player Gender'


class _WaitMessageWidget(_CommandWidget):
    """Wait for Message — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait for Message'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitmessage',)

    def friendly_name(self):
        return 'Wait for Message'


class _CloseMessageWidget(_CommandWidget):
    """Close Message — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Close Message'))
        layout.addStretch()

    def to_tuple(self):
        return ('closemessage',)

    def friendly_name(self):
        return 'Close Message'


class _SetMonMoveWidget(_CommandWidget):
    """Set Pokemon Move — species, move slot, move picker."""
    def __init__(self, args='', parent=None):
        super().__init__(parent)
        parts = [a.strip() for a in args.split(',')] if args else []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Party Slot:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setToolTip(_tt(
            'Which party member to change — 0 is the one at the front'))
        self.slot_spin.setRange(0, 5)
        self.slot_spin.setValue(int(parts[0]) if parts and parts[0].isdigit() else 0)
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Move Slot:'))
        self.move_slot_spin = QSpinBox()
        self.move_slot_spin.setToolTip(_tt(
            'Which of their four moves gets replaced — 0 is the first'))
        self.move_slot_spin.setRange(0, 3)
        self.move_slot_spin.setValue(int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0)
        layout.addWidget(self.move_slot_spin)
        layout.addWidget(QLabel('Move:'))
        self.picker = ConstantPicker(ConstantsManager.MOVES, prefix='MOVE_')
        self.picker.setToolTip(_tt('The move to put in that slot'))
        if len(parts) > 2:
            self.picker.set_constant(parts[2])
        layout.addWidget(self.picker, 1)

    def to_tuple(self):
        return ('setmonmove', f'{self.slot_spin.value()}, {self.move_slot_spin.value()}, '
                f'{self.picker.selected_constant()}')

    def friendly_name(self):
        return 'Set Pokémon Move'


class _ShowMonPicWidget(_CommandWidget):
    """Show Pokemon Picture — species picker + x, y."""
    def __init__(self, species='', x=10, y=3, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Species:'))
        self.picker = ConstantPicker(ConstantsManager.SPECIES, prefix='SPECIES_')
        self.picker.setToolTip(_tt('Whose picture to show'))
        if species:
            self.picker.set_constant(species)
        layout.addWidget(self.picker, 1)
        layout.addWidget(QLabel('X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 29); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt(
            'Where the window sits across the screen, in tiles (0–29)'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 19); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt(
            'Where the window sits down the screen, in tiles (0–19)'))
        layout.addWidget(self.y_spin)

    def to_tuple(self):
        return ('showmonpic', f'{self.picker.selected_constant()}, '
                f'{self.x_spin.value()}, {self.y_spin.value()}')

    def friendly_name(self):
        return 'Show Pokémon Picture'


class _HideMonPicWidget(_CommandWidget):
    """Hide Pokemon Picture — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Hide Pokémon Picture'))
        layout.addStretch()

    def to_tuple(self):
        return ('hidemonpic',)

    def friendly_name(self):
        return 'Hide Pokémon Picture'


class _PokeMartWidget(_CommandWidget):
    """PokeMart — editable list of items for sale.

    In scripts this looks like:
        pokemart PalletTown_Mart_Items
    with a data table elsewhere.  For new scripts we build the item list
    inline using the .4byte format.
    """
    def __init__(self, items_label='', items=None, parent=None):
        super().__init__(parent)
        self._items_label = items_label
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)

        top = QHBoxLayout()
        top.addWidget(QLabel('Items Label:'))
        self.label_combo = _make_label_combo(items_label)
        self.label_combo.setToolTip(_tt(
            'The name of an existing list of items for sale. Leave it blank '
            'and fill in the rows below to build a new list here.'))
        self.label_combo.setPlaceholderText('leave blank to list items below')
        top.addWidget(self.label_combo, 1)
        layout.addLayout(top)

        layout.addWidget(QLabel('Items for sale:'))
        self._item_pickers: list[ConstantPicker] = []
        self._items_layout = QVBoxLayout()
        layout.addLayout(self._items_layout)

        # Pre-populate with existing items or 3 empty slots
        initial = items or ['ITEM_NONE'] * 3
        for item in initial:
            self._add_item_row(item)

        btn_row = QHBoxLayout()
        btn_add = QPushButton('+ Add Item')
        btn_add.clicked.connect(lambda: self._add_item_row('ITEM_NONE'))
        btn_row.addWidget(btn_add)
        btn_remove = QPushButton('- Remove Last')
        btn_remove.clicked.connect(self._remove_last_item)
        btn_row.addWidget(btn_remove)
        btn_row.addStretch()
        layout.addLayout(btn_row)

    def _add_item_row(self, item: str):
        picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        picker.set_constant(item)
        self._item_pickers.append(picker)
        self._items_layout.addWidget(picker)

    def _remove_last_item(self):
        if len(self._item_pickers) <= 1:
            return
        picker = self._item_pickers.pop()
        self._items_layout.removeWidget(picker)
        picker.deleteLater()

    def to_tuple(self):
        items = [p.selected_constant() for p in self._item_pickers
                 if p.selected_constant() and p.selected_constant() != 'ITEM_NONE']
        label = self.label_combo.currentText().strip()
        # Store as pokemart with the label; the items list is metadata
        return ('pokemart', label, items)

    def friendly_name(self):
        return 'PokéMart'


class _CopyVarWidget(_CommandWidget):
    """Copy Variable — dest var + source var."""
    def __init__(self, dest='', src='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Copy into:'))
        self.dest_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.dest_picker.setToolTip(_tt('The variable that gets overwritten'))
        if dest:
            self.dest_picker.set_constant(dest)
        layout.addWidget(self.dest_picker, 1)
        layout.addWidget(QLabel('Copy from:'))
        self.src_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.src_picker.setToolTip(_tt('The variable to read. It is left alone.'))
        if src:
            self.src_picker.set_constant(src)
        layout.addWidget(self.src_picker, 1)

    def to_tuple(self):
        return ('copyvar', f'{self.dest_picker.selected_constant()}, {self.src_picker.selected_constant()}')

    def friendly_name(self):
        return 'Copy Variable'


class _CompareVarToVarWidget(_CommandWidget):
    """Compare Variable to Variable."""
    def __init__(self, var1='', var2='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Var 1:'))
        self.var1_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var1_picker.setToolTip(_tt('The first variable to compare'))
        if var1:
            self.var1_picker.set_constant(var1)
        layout.addWidget(self.var1_picker, 1)
        layout.addWidget(QLabel('Var 2:'))
        self.var2_picker = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var2_picker.setToolTip(_tt(
            'The second variable. The next command can branch on whether the '
            'two match.'))
        if var2:
            self.var2_picker.set_constant(var2)
        layout.addWidget(self.var2_picker, 1)

    def to_tuple(self):
        return ('compare_var_to_var', f'{self.var1_picker.selected_constant()}, {self.var2_picker.selected_constant()}')

    def friendly_name(self):
        return 'Compare Variable to Variable'


class _WaitstateWidget(_CommandWidget):
    """Waitstate — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Wait State (wait for async operation)'))
        layout.addStretch()

    def to_tuple(self):
        return ('waitstate',)

    def friendly_name(self):
        return 'Wait State'


class _GetPlayerXYWidget(_CommandWidget):
    """Get Player Position — store X and Y into two variables."""
    def __init__(self, var_x='VAR_0x8004', var_y='VAR_0x8005', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Store X in:'))
        self.var_x_edit = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var_x_edit.setToolTip(_tt(
            'The variable that will hold how far across the map the player '
            'is standing'))
        self.var_x_edit.set_constant(var_x)
        layout.addWidget(self.var_x_edit, 1)
        layout.addWidget(QLabel('Store Y in:'))
        self.var_y_edit = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self.var_y_edit.setToolTip(_tt(
            'The variable that will hold how far down the map the player '
            'is standing'))
        self.var_y_edit.set_constant(var_y)
        layout.addWidget(self.var_y_edit, 1)

    def to_tuple(self):
        return ('getplayerxy', f'{self.var_x_edit.selected_constant()}, '
                               f'{self.var_y_edit.selected_constant()}')

    def friendly_name(self):
        return 'Get Player Position'


class _RandomWidget(_CommandWidget):
    """Random Number — generate a random value from 0 to max-1."""
    def __init__(self, limit=10, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Random 0 to:'))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 65535)
        self.limit_spin.setValue(int(limit) if str(limit).isdigit() else 10)
        self.limit_spin.setToolTip(_tt('Upper bound (exclusive) — result is 0 to this-minus-1\nStored in VAR_RESULT'))
        layout.addWidget(self.limit_spin)
        layout.addWidget(QLabel('(result in VAR_RESULT)'))
        layout.addStretch()

    def to_tuple(self):
        return ('random', str(self.limit_spin.value()))

    def friendly_name(self):
        return 'Random Number'


class _HealPlayerTeamWidget(_CommandWidget):
    """Heal Player Team — emits 'special HealPlayerParty'."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Heal Player Team (full HP/PP/status restore)'))
        layout.addStretch()

    def to_tuple(self):
        return ('special', 'HealPlayerParty')

    def friendly_name(self):
        return 'Heal Player Team'


class _SaveBgmWidget(_CommandWidget):
    """savebgm — Override Map Music. Requires a song.

    In stock pokefirered, `ScrCmd_savebgm` only stores the song
    (`Overworld_SetSavedMusic`); the one reader,
    `Overworld_PlaySpecialMapMusic`, runs when the game (re)starts the map's
    music (arrival, returning from a script battle), and every map load
    clears it first — so the line itself is silent, and the override lasts
    one visit at most. The Music Override engine patch (Tools → Engine
    Patches, `core/music_override_patch.py`) refactors `ScrCmd_savebgm` /
    `ScrCmd_fadedefaultbgm` so the song also starts at this line and "Back
    to Map Music" ends the override. The wording below stays true either
    way by stating plainly what a stock engine does and naming the patch.
    """
    def __init__(self, song='', parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel('Song to override the map’s music:'))
        self.picker = ConstantPicker(ConstantsManager.MUSIC, prefix='MUS_')
        self.picker.setToolTip(_tt(
            'This song plays INSTEAD of the map’s own music for the rest of '
            'the visit and comes back after battles, until something clears '
            'it (MUS_DUMMY clears it; so does leaving the map).\n'
            'Stock pokefirered does not start the song at this line — '
            'install the Music Override patch (Tools > Engine Patches), or '
            'use Play Music.\n'
            'A song is required.'))
        if song:
            self.picker.set_constant(song)
        row.addWidget(self.picker, 1)
        layout.addLayout(row)
        note = QLabel('In stock pokefirered this line does not start the '
                      'song — install the Music Override patch (Tools > '
                      'Engine Patches), or add Play Music.')
        note.setStyleSheet('color:#ffb74d;font-size:10px;')
        note.setWordWrap(True)
        layout.addWidget(note)

    def to_tuple(self):
        return ('savebgm', self.picker.selected_constant())

    def validation_error(self):
        # `savebgm song:req` — the assembler rejects the command outright with
        # no song, so an empty picker has to be caught here.
        if not self.picker.selected_constant().strip():
            return ('Override Map Music needs a song.\n\n'
                    'It names the song that overrides the map’s music for '
                    'the rest of the visit (MUS_DUMMY clears it). In stock '
                    'pokefirered it does not start the song by itself — '
                    'install the Music Override patch (Tools > Engine '
                    'Patches) or use "Play Music" — and "Back to Map Music" '
                    'fades back to the map’s own song.')
        return None

    def friendly_name(self):
        return 'Override Map Music'


class _FadeDefaultBgmWidget(_CommandWidget):
    """Back to the map's own music — no parameters."""
    _header_only = True
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel(
            'Back to Map Music (fades to the music this map normally plays)'))
        layout.addStretch()

    def to_tuple(self):
        return ('fadedefaultbgm',)

    def friendly_name(self):
        return 'Back to Map Music'


class _BufferNumberWidget(_CommandWidget):
    """Buffer Number — buffer slot (0-2) + number value."""
    def __init__(self, slot='0', value='0', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Buffer:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 2)
        self.slot_spin.setValue(int(slot) if str(slot).isdigit() else 0)
        self.slot_spin.setMaximumWidth(50)
        self.slot_spin.setToolTip(_tt('Buffer slot (0–2) — use {STR_VAR_1/2/3} in text to display it'))
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Number:'))
        # Usually a variable, so variables are offered alongside plain
        # numbers and the project's own constants.
        self.value_edit = ValuePicker(
            list(ConstantsManager.VARS or []) + _value_choices(), str(value))
        self.value_edit.setToolTip(_tt(
            'The number to print. Pick a variable to print whatever it is '
            'holding at the time, or a plain number for a fixed one.'))
        layout.addWidget(self.value_edit, 1)

    def to_tuple(self):
        return ('buffernumberstring',
                f'{self.slot_spin.value()}, {self.value_edit.selected_value()}')

    def friendly_name(self):
        return 'Buffer Number'


class _BufferStringWidget(_CommandWidget):
    """Buffer String — buffer slot (0-2) + text label."""
    def __init__(self, slot='0', label='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Buffer:'))
        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(0, 2)
        self.slot_spin.setValue(int(slot) if str(slot).isdigit() else 0)
        self.slot_spin.setMaximumWidth(50)
        self.slot_spin.setToolTip(_tt('Buffer slot (0–2) — use {STR_VAR_1/2/3} in text to display it'))
        layout.addWidget(self.slot_spin)
        layout.addWidget(QLabel('Text:'))
        self.label_edit = _make_constant_combo(
            '', label, choices=_text_labels(), numbers=False,
            tip='Which block of text to put in the slot. The list is the text '
                'this map already has.')
        layout.addWidget(self.label_edit, 1)

    def to_tuple(self):
        return ('bufferstring',
                f'{self.slot_spin.value()}, {self.label_edit.selected_value()}')

    def friendly_name(self):
        return 'Buffer String'


class _SetMetatileWidget(_CommandWidget):
    """Set Metatile — x, y, metatile_id, impassable."""
    def __init__(self, x=0, y=0, tile_id='', impassable=False, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('X:'))
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 999); self.x_spin.setValue(x)
        self.x_spin.setToolTip(_tt(
            'How far across the map the tile is — the same X Porymap shows'))
        layout.addWidget(self.x_spin)
        layout.addWidget(QLabel('Y:'))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 999); self.y_spin.setValue(y)
        self.y_spin.setToolTip(_tt(
            'How far down the map the tile is — the same Y Porymap shows'))
        layout.addWidget(self.y_spin)
        layout.addWidget(QLabel('Tile:'))
        self.tile_edit = _make_constant_combo(
            'METATILE_', tile_id, choices=_metatile_choices(),
            tip='Which tile to put down. The list is every tile the project '
                'has given a name to.')
        layout.addWidget(self.tile_edit, 1)
        self.impass_check = QCheckBox('Impassable')
        self.impass_check.setChecked(impassable)
        layout.addWidget(self.impass_check)

    def to_tuple(self):
        impass = '1' if self.impass_check.isChecked() else '0'
        return ('setmetatile', f'{self.x_spin.value()}, {self.y_spin.value()}, '
                f'{self.tile_edit.selected_value()}, {impass}')

    def friendly_name(self):
        return 'Set Metatile'


# ═════════════════════════════════════════════════════════════════════════════
class _SetObjectGraphicsWidget(_CommandWidget):
    """Change Graphic — swap any event's overworld sprite mid-script.

    Needs the `setobjectgraphics` command, which vanilla pokefirered does not
    have. The Sprite Swap patch (Tools → Engine Patches) adds it. The widget does not
    check for that: a project may legitimately have added the command another
    way, and refusing to show the editor for a command the user can see in
    their own script would be worse than letting them edit it.
    """
    def __init__(self, target='', graphic='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Event:'))
        self.target_combo = _make_object_combo(target or 'LOCALID_PLAYER')
        self.target_combo.setToolTip(_tt(
            'Whose sprite changes.\n'
            'OBJ_EVENT_ID_PLAYER for the player — use it for carry poses,\n'
            'emotions, or any temporary look. Remember to change it back\n'
            'before the script ends, or the player stays in that pose.'))
        layout.addWidget(self.target_combo, 1)
        layout.addWidget(QLabel('becomes:'))
        self.gfx_picker = ConstantPicker(ConstantsManager.OBJECT_GFX,
                                         prefix='OBJ_EVENT_GFX_')
        self.gfx_picker.setToolTip(_tt(
            'The sprite to switch to — any OBJ_EVENT_GFX_* in the project.\n'
            'Browse shows them as pictures if you would rather look than type.'))
        if graphic:
            self.gfx_picker.set_constant(graphic)
        layout.addWidget(self.gfx_picker, 1)
        layout.addWidget(_make_browse_button(
            self.gfx_picker.selected_constant,
            self.gfx_picker.set_constant))

    def to_tuple(self):
        return ('setobjectgraphics',
                f'{self.target_combo.selected_object()}, '
                f'{self.gfx_picker.selected_constant()}')


class _SetObjectMovementTypeWidget(_CommandWidget):
    """Set Object Movement Type — object local ID + MOVEMENT_TYPE picker."""
    def __init__(self, obj_id='', movement_type='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.addWidget(QLabel('Object:'))
        self.obj_combo = _make_object_combo(obj_id)
        layout.addWidget(self.obj_combo)
        layout.addWidget(QLabel('Movement Type:'))
        self.movement_picker = ConstantPicker(
            ConstantsManager.MOVEMENT_TYPES, prefix='MOVEMENT_TYPE_',
            keep_order=True)  # header/Porymap order, matching Event Properties
        self.movement_picker.setToolTip(_tt(
            'How they move about from now on — standing still, pacing, '
            'wandering, and so on'))
        if movement_type:
            self.movement_picker.set_constant(movement_type)
        layout.addWidget(self.movement_picker, 1)

    def to_tuple(self):
        return ('setobjectmovementtype',
                f'{self.obj_combo.selected_object()}, '
                f'{self.movement_picker.selected_constant()}')

    def friendly_name(self):
        return 'Set Object Movement Type'


# ═════════════════════════════════════════════════════════════════════════════
# Generic fallback widget
# ═════════════════════════════════════════════════════════════════════════════

class _GenericWidget(_CommandWidget):
    """Fallback for any command without a specialized widget."""
    def __init__(self, cmd='', args='', parent=None):
        super().__init__(parent)
        self._cmd = cmd
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        label = cmd.replace('_', ' ').title()
        layout.addWidget(QLabel(f'{label}:'))
        self.args_edit = QLineEdit(args)
        self.args_edit.setPlaceholderText('arguments, separated by commas')
        self.args_edit.setToolTip(_tt(
            'This command has no editor of its own yet, so its settings are '
            'typed here exactly as the script file spells them, separated by '
            'commas. Leave it alone unless you know what this command '
            'expects.'))
        layout.addWidget(self.args_edit, 1)

    def to_tuple(self):
        args = self.args_edit.text().strip()
        return (self._cmd, args) if args else (self._cmd,)

    def friendly_name(self):
        from eventide.backend.eventide_utils import FRIENDLY_COMMANDS
        return FRIENDLY_COMMANDS.get(self._cmd, self._cmd.replace('_', ' ').title())


class _ProjectCommandWidget(_CommandWidget):
    """A command the PROJECT added, laid out from the project's own description.

    A project that adds a script command can describe it in comment lines
    above its macro (see macro_params.py): a name, a line of help, and which
    kinds of constant each parameter takes. Each parameter then gets its own
    labelled box — a searchable dropdown of exactly those constants — instead
    of the one comma-separated text box every other unknown command gets.
    Nothing here names a single game's command.
    """

    def __init__(self, pc, args='', parent=None):
        super().__init__(parent)
        self._pc = pc
        self._fields: list = []          # (parameter, value getter)
        values = _split_args(str(args)) if args else []
        if not pc.params:
            self._header_only = True
            layout = QHBoxLayout(self)
            layout.setContentsMargins(4, 2, 4, 2)
            layout.addWidget(QLabel(pc.label))
            layout.addStretch()
            return
        form = QFormLayout(self)
        form.setContentsMargins(4, 2, 4, 2)
        for i, (param, label, prefixes) in enumerate(pc.params):
            value = values[i] if i < len(values) else ''
            if prefixes:
                pool: list[str] = []
                for pfx in prefixes:
                    pool += [c for c in ConstantsManager.with_prefix(pfx)
                             if c not in pool]
                box = ConstantPicker(pool, prefix=prefixes)
                if value:
                    box.set_constant(value)
                else:
                    box.setCurrentIndex(-1)
                getter = box.selected_constant
            else:
                box = _make_value_combo(value)
                if not value:
                    # Left empty, not 0: an unfilled optional parameter must
                    # fall back to the macro's own default when assembled.
                    box.setCurrentIndex(-1)
                    box.setEditText('')
                getter = box.selected_value
            kinds = (' or '.join(prefixes) + ' names' if prefixes
                     else 'a number or one of the project’s constants')
            need = 'Required.' if param.required else (
                'Optional — leave it empty to use the command’s own default.')
            box.setToolTip(_tt(f'{label}: pick from {kinds}. Type to search.'
                               f'\n{need}' + (f'\n\n{pc.help}' if pc.help
                                              else '')))
            form.addRow(f'{label}:', box)
            # An attribute as well as a list entry, so the box is a field of
            # this widget like every other command's (the dialog checks are
            # written against attributes).
            setattr(self, f'field_{i}_{param.name}', box)
            self._fields.append((param, getter))

    def to_tuple(self):
        vals = [str(get()).strip() for _, get in self._fields]
        while vals and not vals[-1]:
            vals.pop()                   # trailing blanks take the macro default
        return (self._pc.name, ', '.join(vals)) if vals else (self._pc.name,)

    def validation_error(self):
        missing = [label for (p, get), (_, label, _) in
                   zip(self._fields, self._pc.params)
                   if p.required and not str(get()).strip()]
        if not missing:
            return None
        return (f'Pick a value for "{missing[0]}" first.' if len(missing) == 1
                else 'Fill in ' + ', '.join(f'"{m}"' for m in missing) + ' first.')

    def friendly_name(self):
        return self._pc.label


def _project_command(cmd: str):
    """How the project describes its own command *cmd*, or None.

    Only ever consulted for commands the editor has no widget of its own for,
    so a project describing a built-in command cannot replace its editor.
    """
    if not cmd or not _PROJECT_ROOT:
        return None
    try:
        from eventide.backend.macro_params import project_command
        return project_command(_PROJECT_ROOT, cmd)
    except Exception:
        logging.getLogger('EVENTide.ProjectCommands').debug(
            'project command lookup failed for %s', cmd, exc_info=True)
        return None


def _project_value_name(value: str, prefixes) -> str:
    """Readable name for one argument of a project command."""
    shown = _resolve_name(value)
    if shown != value:
        return shown
    hit = next((p for p in prefixes if value.startswith(p)), '')
    return _smart_title(value[len(hit):].replace('_', ' ')) if hit else value


# ═════════════════════════════════════════════════════════════════════════════
# Widget factory — maps command tuples to the right widget
# ═════════════════════════════════════════════════════════════════════════════

def _safe_int(val, default=0):
    """Convert a value to int, returning default on failure."""
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def _split_args(args_str: str) -> list[str]:
    """Split a comma-separated args string into stripped parts."""
    return [a.strip() for a in str(args_str).split(',')]


def _template_param_fields(cmds) -> list[dict]:
    """The settings in *cmds* a template user should be ASKED about.

    A template is a canned sequence, but some of its commands carry a real
    choice — a project-described command whose parameter takes a family of
    constants (see macro_params). Dropping the template in with those values
    hardcoded, as Insert used to, left no visible way to pick one: the stored
    value just sat in the list, and nothing said the row was editable. So the
    insert/apply paths collect these fields and put them to the user first.

    Only parameters the PROJECT declared as constant-family dropdowns count.
    Built-in commands keep their own editors and are never second-guessed
    here, exactly as in _widget_for_tuple.
    """
    fields: list[dict] = []
    for ci, c in enumerate(cmds):
        if not c:
            continue
        cmd = str(c[0])
        if cmd in _FRIENDLY_NAMES:
            continue
        pc = _project_command(cmd)
        if pc is None:
            continue
        parts = (_split_args(c[1]) if len(c) > 1 and c[1] is not None
                 else [])
        for param, label, prefixes in pc.params:
            if not prefixes:
                continue
            value = (parts[param.index]
                     if param.index < len(parts) else '')
            fields.append({'cmd_idx': ci, 'arg_idx': param.index,
                           'label': label, 'cmd_label': pc.label,
                           'prefixes': prefixes, 'value': value,
                           'help': pc.help, 'required': param.required})
    return fields


# ── Implicit-color context for message dialogs ───────────────────────────
#
# Populated by the event editor whenever an event is loaded or its
# graphic changes. The message widget reads it on construction so the
# editor preview matches what the runtime would render for this NPC's
# dialogue (vanilla pokefirered tints text by NPC sprite gender via
# ``sTextColorTable``; PorySuite's text editor mirrors that to give a
# truthful preview without authors having to insert manual {COLOR} tokens).
#
# The context is a single shared dict because message dialogs are
# spawned from many code paths and threading a parameter through all
# of them would be invasive for a value that only changes when the
# user picks a different event (rare relative to dialog opens).
_DIALOG_CONTEXT: dict = {
    'npc_graphic_id': None,        # OBJ_EVENT_GFX_* the event is using
    'project_root': None,          # absolute path to pokefirered root
    'npc_color_table': {},         # gfx_id -> 'MALE'/'FEMALE'/'NEUTRAL'/'MON'
    'gender_dialogue_enabled': True,  # the Config tab toggle
}


def _refresh_dialog_context(npc_graphic_id: str | None,
                            project_root: str | None) -> None:
    """Update ``_DIALOG_CONTEXT`` when the active event / gfx changes.

    Re-parses the ``sTextColorTable`` and re-reads the gender-dialogue
    Config flag every time, so a Config tab toggle change between
    saves takes effect on the next dialog open without reloading the
    whole project.
    """
    _DIALOG_CONTEXT['npc_graphic_id'] = npc_graphic_id
    _DIALOG_CONTEXT['project_root'] = project_root
    if not project_root:
        _DIALOG_CONTEXT['npc_color_table'] = {}
        _DIALOG_CONTEXT['gender_dialogue_enabled'] = True
        return
    try:
        from core.text_coloring_patch import (
            parse_npc_text_color_table, read_gender_dialogue_enabled)
        _DIALOG_CONTEXT['npc_color_table'] = (
            parse_npc_text_color_table(project_root))
        _DIALOG_CONTEXT['gender_dialogue_enabled'] = (
            read_gender_dialogue_enabled(project_root))
    except Exception:
        _DIALOG_CONTEXT['npc_color_table'] = {}
        _DIALOG_CONTEXT['gender_dialogue_enabled'] = True


def _implicit_color_from_context() -> str:
    """Return the editor's implicit-color name based on ``_DIALOG_CONTEXT``.

    Maps the NPC gfx → 'MALE'/'FEMALE'/'NEUTRAL'/'MON' table entry
    to a color name compatible with ``GameTextEdit.set_implicit_color``:

      * MALE   → ``"BLUE"``  (vanilla AddTextPrinterDiffStyle path)
      * FEMALE → ``"RED"``
      * any other / missing → ``"DARK_GRAY"``

    When the gender-dialogue toggle is off (Config tab patch applied),
    always returns ``"DARK_GRAY"`` regardless of the NPC graphic — the
    editor preview matches the runtime, which now always renders dark.
    """
    if not _DIALOG_CONTEXT.get('gender_dialogue_enabled', True):
        return "DARK_GRAY"
    gfx = _DIALOG_CONTEXT.get('npc_graphic_id') or ""
    if not gfx:
        return "DARK_GRAY"
    table = _DIALOG_CONTEXT.get('npc_color_table', {})
    kind = table.get(gfx, "NEUTRAL")
    if kind == "MALE":
        return "BLUE"
    if kind == "FEMALE":
        return "RED"
    return "DARK_GRAY"


def _widget_for_tuple(cmd_tuple: tuple) -> _CommandWidget:
    """Create the appropriate widget for a command tuple."""
    if not cmd_tuple:
        return _GenericWidget('nop')
    cmd = cmd_tuple[0]
    args = cmd_tuple[1] if len(cmd_tuple) > 1 else ''

    # ── Dialogue & Logic (Page 1) ────────────────────────────────────────
    if cmd == 'message':
        label = cmd_tuple[1] if len(cmd_tuple) > 1 else None
        text = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        msg_type = cmd_tuple[3] if len(cmd_tuple) > 3 else ''
        # 5th element is the optional render type ('normal' | 'braille' |
        # 'raw' — the bare `message` command).
        # Defaults to 'normal' so old 4-tuples continue to work unchanged.
        render = cmd_tuple[4] if len(cmd_tuple) > 4 else 'normal'
        return _MessageWidget(label, text, msg_type, render=render)

    if cmd == 'yesnobox':
        parts = _split_args(args)
        return _YesNoWidget(_safe_int(parts[0]), _safe_int(parts[1]) if len(parts) > 1 else 0)

    if cmd == 'multichoice':
        parts = _split_args(args)
        return _MultiChoiceWidget(
            _safe_int(parts[0]), _safe_int(parts[1]) if len(parts) > 1 else 0,
            parts[2] if len(parts) > 2 else '0', parts[3] if len(parts) > 3 else '0')

    if cmd == 'setflag':
        return _SetFlagWidget(str(args))
    if cmd == 'clearflag':
        return _ClearFlagWidget(str(args))
    if cmd == 'checkflag':
        return _CheckFlagWidget(str(args))

    if cmd == 'setvar':
        parts = _split_args(args)
        return _SetVarWidget(parts[0], parts[1] if len(parts) > 1 else '0')
    if cmd == 'addvar':
        parts = _split_args(args)
        return _AddVarWidget(parts[0], parts[1] if len(parts) > 1 else '1')
    if cmd == 'subvar':
        parts = _split_args(args)
        return _SubVarWidget(parts[0], parts[1] if len(parts) > 1 else '1')
    if cmd == 'compare_var_to_value':
        parts = _split_args(args)
        return _CompareVarWidget(parts[0], parts[1] if len(parts) > 1 else '0')

    # ── Conditional branches (compare) ─────────────────────────────────
    if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt', 'goto_if_ge',
               'goto_if_le', 'goto_if_gt'):
        var = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        val = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        lbl = cmd_tuple[3] if len(cmd_tuple) > 3 else ''
        return _GotoIfCompareWidget(cmd, var, val, lbl)

    # ── Conditional branches (flag) ──────────────────────────────────
    if cmd in ('goto_if_set', 'goto_if_unset'):
        flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        lbl = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        return _GotoIfFlagWidget(cmd, flag, lbl)

    # ── Conditional calls (compare) ──────────────────────────────────
    if cmd in ('call_if_eq', 'call_if_ne', 'call_if_lt', 'call_if_gt',
                'call_if_le', 'call_if_ge'):
        var = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        val = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        lbl = cmd_tuple[3] if len(cmd_tuple) > 3 else ''
        return _CallIfCompareWidget(cmd, var, val, lbl)

    # ── Conditional calls (flag) ─────────────────────────────────────
    if cmd in ('call_if_set', 'call_if_unset'):
        flag = cmd_tuple[1] if len(cmd_tuple) > 1 else ''
        lbl = cmd_tuple[2] if len(cmd_tuple) > 2 else ''
        return _CallIfFlagWidget(cmd, flag, lbl)

    if cmd == 'call':
        return _CallWidget(str(args))
    if cmd == 'goto':
        return _GotoWidget(str(args))
    if cmd == 'end':
        return _EndWidget()
    if cmd == 'return':
        return _ReturnWidget()
    if cmd == 'special':
        # Friendly widget for known specials
        if str(args).strip() == 'HealPlayerParty':
            return _HealPlayerTeamWidget()
        return _SpecialWidget(str(args))
    if cmd == 'specialvar':
        parts = _split_args(str(args))
        dest = parts[0] if len(parts) > 0 else 'VAR_RESULT'
        func = parts[1] if len(parts) > 1 else ''
        return _SpecialVarWidget(dest, func)
    if cmd == 'waitbuttonpress':
        return _WaitbuttonWidget()

    # ── World & Characters (Page 2) ──────────────────────────────────────
    if cmd in ('warp', 'warpsilent', 'warpdoor', 'warphole', 'warpteleport'):
        # 5 elements = map, warpId, x, y.  4 = map, x, y.  Fewer = partial.
        if len(cmd_tuple) >= 5:
            return _WarpWidget(cmd, cmd_tuple[1], _safe_int(cmd_tuple[3]),
                               _safe_int(cmd_tuple[4]), warp_id=cmd_tuple[2])
        if len(cmd_tuple) == 4:
            return _WarpWidget(cmd, cmd_tuple[1], _safe_int(cmd_tuple[2]),
                               _safe_int(cmd_tuple[3]))
        if len(cmd_tuple) == 3:
            return _WarpWidget(cmd, cmd_tuple[1], 0, 0, warp_id=cmd_tuple[2])
        parts = _split_args(args)
        return _WarpWidget(cmd, parts[0] if parts else '',
                           _safe_int(parts[1]) if len(parts) > 1 else 0,
                           _safe_int(parts[2]) if len(parts) > 2 else 0)

    if cmd == 'applymovement':
        if len(cmd_tuple) >= 3:
            return _ApplyMovementWidget(cmd_tuple[1], cmd_tuple[2])
        parts = _split_args(args)
        return _ApplyMovementWidget(parts[0], parts[1] if len(parts) > 1 else '')

    if cmd == 'waitmovement':
        return _WaitMovementWidget(str(args) if args else '0')

    if cmd == 'removeobject':
        return _RemoveObjectWidget(str(args))
    if cmd == 'addobject':
        return _AddObjectWidget(str(args))
    if cmd == 'showobjectat':
        parts = _split_args(args)
        return _ShowObjectWidget(parts[0], parts[1] if len(parts) > 1 else '')
    if cmd == 'hideobjectat':
        parts = _split_args(args)
        return _HideObjectWidget(parts[0], parts[1] if len(parts) > 1 else '')
    if cmd == 'faceplayer':
        return _FacePlayerWidget()
    if cmd == 'turnobject':
        parts = _split_args(args)
        return _TurnObjectWidget(parts[0], parts[1] if len(parts) > 1 else 'DIR_SOUTH')
    if cmd in ('setobjectxy', 'setobjectxyperm'):
        parts = _split_args(args)
        return _SetObjectXYWidget(parts[0], _safe_int(parts[1]) if len(parts) > 1 else 0,
                                  _safe_int(parts[2]) if len(parts) > 2 else 0,
                                  cmd=cmd)
    if cmd == 'setobjectgraphics':
        parts = _split_args(args)
        return _SetObjectGraphicsWidget(
            parts[0] if parts else '',
            parts[1] if len(parts) > 1 else '')
    if cmd == 'setobjectmovementtype':
        parts = _split_args(args)
        return _SetObjectMovementTypeWidget(
            parts[0] if parts else '',
            parts[1] if len(parts) > 1 else '')

    if cmd == 'lock':
        return _LockWidget('lock')
    if cmd == 'lockall':
        return _LockWidget('lockall')
    if cmd == 'release':
        return _ReleaseWidget('release')
    if cmd == 'releaseall':
        return _ReleaseWidget('releaseall')

    if cmd == 'fadescreen':
        return _FadeScreenWidget(str(args))
    if cmd == 'fadescreenspeed':
        parts = _split_args(args)
        return _FadeScreenSpeedWidget(parts[0], _safe_int(parts[1]) if len(parts) > 1 else 0)

    if cmd == 'playse':
        # Handle both old tuple format (name, vol, pitch) and new (just name)
        if len(cmd_tuple) >= 2:
            return _PlaySEWidget(str(cmd_tuple[1]))
        return _PlaySEWidget(str(args))
    if cmd == 'waitse':
        return _WaitSEWidget()
    if cmd == 'playfanfare':
        if len(cmd_tuple) >= 2:
            return _PlayFanfareWidget(str(cmd_tuple[1]))
        return _PlayFanfareWidget(str(args))
    if cmd == 'waitfanfare':
        return _WaitFanfareWidget()
    if cmd == 'playbgm':
        # Default OFF when the flag is absent or unreadable — see _PlayBGMWidget
        # for why "on" is both the rarer case and the damaging one to guess.
        if len(cmd_tuple) >= 3:
            return _PlayBGMWidget(str(cmd_tuple[1]),
                                  bool(_safe_int(cmd_tuple[2], 0)))
        parts = _split_args(args)
        return _PlayBGMWidget(parts[0],
                              bool(_safe_int(parts[1], 0)) if len(parts) > 1
                              else False)
    if cmd == 'fadeoutbgm':
        return _FadeOutBGMWidget(_safe_int(args, 4))
    if cmd == 'fadeinbgm':
        return _FadeInBGMWidget(_safe_int(args, 4))

    if cmd == 'setweather':
        return _SetWeatherWidget(str(args))
    if cmd == 'doweather':
        return _DoWeatherWidget()
    if cmd == 'resetweather':
        return _ResetWeatherWidget()

    if cmd == 'delay':
        return _DelayWidget(_safe_int(args, 60))
    if cmd == 'setflashlevel':
        return _SetFlashLevelWidget(_safe_int(args, 0))
    if cmd == 'playmoncry':
        parts = _split_args(args)
        return _PlayMonCryWidget(
            parts[0] if parts else '',
            parts[1] if len(parts) > 1 else '0')

    # ── Battles, Items & System (Page 3) ─────────────────────────────────
    if cmd in ('trainerbattle', 'trainerbattle_single', 'trainerbattle_no_intro',
                'trainerbattle_earlyrival', 'trainerbattle_double',
                'trainerbattle_rematch', 'trainerbattle_rematch_double'):
        parts = _split_args(args)
        # Args layout depends on variant (type is in the command name, NOT in args):
        #   _single:     TRAINER, INTRO, DEFEAT [, CONTINUE]
        #   _double:     TRAINER, INTRO, DEFEAT, NOT_ENOUGH [, CONTINUE]
        #   _no_intro:   TRAINER, DEFEAT
        #   _earlyrival: TRAINER, FLAGS, DEFEAT, VICTORY
        trainer = parts[0] if parts else ''
        if cmd == 'trainerbattle_no_intro':
            return _TrainerBattleWidget(cmd, trainer,
                                        '', parts[1] if len(parts) > 1 else '')
        elif cmd == 'trainerbattle_earlyrival':
            return _TrainerBattleWidget(cmd, trainer,
                                        parts[1] if len(parts) > 1 else '',  # flags
                                        parts[2] if len(parts) > 2 else '',  # defeat
                                        parts[3] if len(parts) > 3 else '')  # victory
        elif cmd == 'trainerbattle_rematch':
            return _TrainerBattleWidget(cmd, trainer,
                                        parts[1] if len(parts) > 1 else '',  # intro
                                        parts[2] if len(parts) > 2 else '')  # defeat
        elif cmd in ('trainerbattle_double', 'trainerbattle_rematch_double'):
            return _TrainerBattleWidget(cmd, trainer,
                                        parts[1] if len(parts) > 1 else '',  # intro
                                        parts[2] if len(parts) > 2 else '',  # defeat
                                        parts[3] if len(parts) > 3 else '',  # not_enough
                                        parts[4] if len(parts) > 4 else '')  # continue
        else:  # trainerbattle_single or plain trainerbattle
            return _TrainerBattleWidget(cmd, trainer,
                                        parts[1] if len(parts) > 1 else '',  # intro
                                        parts[2] if len(parts) > 2 else '',  # defeat
                                        parts[3] if len(parts) > 3 else '')  # continue

    if cmd == 'wildbattle':
        return _WildBattleWidget(
            cmd_tuple[1] if len(cmd_tuple) > 1 else '',
            cmd_tuple[2] if len(cmd_tuple) > 2 else 1,
            cmd_tuple[3] if len(cmd_tuple) > 3 else False)

    if cmd == 'givemon':
        parts = _split_args(args)
        return _GiveMonWidget(
            parts[0] if parts else '',
            _safe_int(parts[1], 5) if len(parts) > 1 else 5,
            parts[2] if len(parts) > 2 else 'ITEM_NONE',
            parts[3:7] if len(parts) > 3 else None)

    if cmd == 'giveegg':
        return _GiveEggWidget(str(args))

    if cmd == 'finditem':
        parts = _split_args(args)
        return _FindItemWidget(parts[0] if parts else '')
    if cmd == 'checkitemspace':
        parts = _split_args(args)
        return _CheckItemSpaceWidget(parts[0] if parts else '',
                                      _safe_int(parts[1], 1) if len(parts) > 1 else 1)
    if cmd in ('additem', 'giveitem'):
        parts = _split_args(args)
        return _GiveItemWidget(parts[0] if parts else '',
                               _safe_int(parts[1], 1) if len(parts) > 1 else 1,
                               cmd=cmd)
    if cmd == 'removeitem':
        parts = _split_args(args)
        return _RemoveItemWidget(parts[0] if parts else '',
                                 _safe_int(parts[1], 1) if len(parts) > 1 else 1)
    if cmd == 'checkitem':
        parts = _split_args(args)
        return _CheckItemWidget(parts[0] if parts else '',
                                _safe_int(parts[1], 1) if len(parts) > 1 else 1)

    if cmd == 'addmoney':
        parts = _split_args(args)
        return _AddMoneyWidget(_safe_int(parts[0], 100))
    if cmd == 'removemoney':
        parts = _split_args(args)
        return _RemoveMoneyWidget(_safe_int(parts[0], 100))
    if cmd == 'checkmoney':
        parts = _split_args(args)
        return _CheckMoneyWidget(_safe_int(parts[0], 100))
    if cmd == 'addcoins':
        return _AddCoinsWidget(_safe_int(args, 1))
    if cmd == 'removecoins':
        return _RemoveCoinsWidget(_safe_int(args, 1))

    if cmd == 'setrespawn':
        return _SetRespawnWidget(str(args))
    if cmd == 'checkpartymove':
        return _CheckPartyMoveWidget(str(args))

    if cmd == 'bufferspeciesname':
        parts = _split_args(args)
        return _BufferSpeciesWidget(parts[0] if parts else '0',
                                    parts[1] if len(parts) > 1 else '')
    if cmd == 'bufferitemname':
        parts = _split_args(args)
        return _BufferItemWidget(parts[0] if parts else '0',
                                 parts[1] if len(parts) > 1 else '')
    if cmd == 'buffermovename':
        parts = _split_args(args)
        return _BufferMoveWidget(parts[0] if parts else '0',
                                 parts[1] if len(parts) > 1 else '')

    # ── Doors ────────────────────────────────────────────────────────────
    if cmd == 'opendoor':
        parts = _split_args(args)
        return _OpenDoorWidget(_safe_int(parts[0]), _safe_int(parts[1]) if len(parts) > 1 else 0)
    if cmd == 'closedoor':
        parts = _split_args(args)
        return _CloseDoorWidget(_safe_int(parts[0]), _safe_int(parts[1]) if len(parts) > 1 else 0)
    if cmd == 'waitdooranim':
        return _WaitDoorAnimWidget()

    # ── Decorations ──────────────────────────────────────────────────────
    if cmd == 'adddecoration':
        return _AddDecorationWidget(str(args))
    if cmd == 'removedecoration':
        return _RemoveDecorationWidget(str(args))

    # ── Misc no-arg commands ─────────────────────────────────────────────
    if cmd == 'getpartysize':
        return _GetPartySizeWidget()
    if cmd == 'checkplayergender':
        return _CheckPlayerGenderWidget()
    if cmd == 'waitmessage':
        return _WaitMessageWidget()
    if cmd == 'closemessage':
        return _CloseMessageWidget()

    # ── Pokemon moves ────────────────────────────────────────────────────
    if cmd == 'setmonmove':
        return _SetMonMoveWidget(str(args))
    if cmd == 'showmonpic':
        parts = _split_args(args)
        return _ShowMonPicWidget(parts[0] if parts else '',
                                 _safe_int(parts[1], 10) if len(parts) > 1 else 10,
                                 _safe_int(parts[2], 3) if len(parts) > 2 else 3)
    if cmd == 'hidemonpic':
        return _HideMonPicWidget()

    # ── PokeMart ─────────────────────────────────────────────────────────
    if cmd == 'pokemart':
        label = str(args) if isinstance(args, str) else ''
        items = cmd_tuple[2] if len(cmd_tuple) > 2 and isinstance(cmd_tuple[2], list) else None
        return _PokeMartWidget(label, items)

    # ── Additional var commands ──────────────────────────────────────────
    if cmd == 'copyvar':
        parts = _split_args(args)
        return _CopyVarWidget(parts[0] if parts else '', parts[1] if len(parts) > 1 else '')
    if cmd == 'compare_var_to_var':
        parts = _split_args(args)
        return _CompareVarToVarWidget(parts[0] if parts else '', parts[1] if len(parts) > 1 else '')

    # ── Waitstate ────────────────────────────────────────────────────────
    if cmd == 'waitstate':
        return _WaitstateWidget()

    # ── Set Metatile ─────────────────────────────────────────────────────
    if cmd == 'setmetatile':
        parts = _split_args(args)
        return _SetMetatileWidget(
            _safe_int(parts[0]), _safe_int(parts[1]) if len(parts) > 1 else 0,
            parts[2] if len(parts) > 2 else '',
            parts[3] == '1' if len(parts) > 3 else False)

    # ── New commands ───────────────────────────────────────────────────────
    if cmd == 'getplayerxy':
        parts = _split_args(args)
        return _GetPlayerXYWidget(parts[0] if parts else 'VAR_0x8004',
                                   parts[1] if len(parts) > 1 else 'VAR_0x8005')
    if cmd == 'random':
        return _RandomWidget(_safe_int(args, 10))
    if cmd == 'healplayerteam':
        return _HealPlayerTeamWidget()
    if cmd == 'savebgm':
        return _SaveBgmWidget(str(args) if args else '')
    if cmd == 'fadedefaultbgm':
        return _FadeDefaultBgmWidget()
    if cmd == 'buffernumberstring':
        parts = _split_args(args)
        return _BufferNumberWidget(parts[0] if parts else '0',
                                    parts[1] if len(parts) > 1 else '0')
    if cmd == 'bufferstring':
        parts = _split_args(args)
        return _BufferStringWidget(parts[0] if parts else '0',
                                    parts[1] if len(parts) > 1 else '')

    # ── A command the project added and described itself ─────────────────
    pc = _project_command(cmd)
    if pc is not None:
        return _ProjectCommandWidget(pc, str(args) if args else '')

    # ── Fallback ─────────────────────────────────────────────────────────
    return _GenericWidget(cmd, str(args))


# ═════════════════════════════════════════════════════════════════════════════
# 3-Page Command Selector Dialog (RPG Maker XP style)
# ═════════════════════════════════════════════════════════════════════════════

# Each page is a list of (section_name, [(friendly_label, raw_command), ...])
# ── Page 1: Everyday Scripting ──────────────────────────────────────────────
# The commands you reach for most when writing NPC scripts, cutscenes,
# trainer encounters, and item hand-outs.  "Open palette → click" with
# zero page-switching for the 80% case.
_PAGE_1_COMMANDS = [
    # "Everyday" is a shortcut, not a category: every command in it also
    # appears under its own heading further down. Two buttons for one command
    # is fine — they are the same command, and search matches both.
    ('Everyday', [
        ('Show Message', 'message'),
        ('Give Item', 'giveitem'),
        ('Set Flag', 'setflag'),
        ('If Flag \u2192 Goto', 'goto_if_set'),
        ('Set Move Route', 'applymovement'),
        ('Wait for Movement', 'waitmovement'),
        ('Play Sound Effect', 'playse'),
        ('Change Graphic', 'setobjectgraphics'),
    ]),
    ('Dialogue', [
        ('Show Message', 'message'),
        ('Show Choices: Yes/No', 'choice_yesno'),
        ('Multi-Choice Box', 'multichoice'),
        ('Wait for Message', 'waitmessage'),
        ('Close Message', 'closemessage'),
        ('Yes/No Box (advanced)', 'yesnobox'),
    ]),
    ('Movement', [
        ('Set Move Route', 'applymovement'),
        ('Wait for Movement', 'waitmovement'),
        ('Turn NPC', 'turnobject'),
    ]),
    ('Battles', [
        ('Trainer Battle (Single)', 'trainerbattle_single'),
        ('Trainer Battle (Double)', 'trainerbattle_double'),
        ('Trainer Battle (No Intro)', 'trainerbattle_no_intro'),
        ('Trainer Battle (Rematch)', 'trainerbattle_rematch'),
        ('Wild Battle', 'wildbattle'),
    ]),
    ('Items & Rewards', [
        ('Give Item', 'giveitem'),
        ('Add Item (no message)', 'additem'),
        ('Find Item (Item Ball)', 'finditem'),
        ('Check for Item', 'checkitem'),
        ('Check Item Space', 'checkitemspace'),
        ('Remove Item', 'removeitem'),
        ('PokéMart', 'pokemart'),
    ]),
    ('Flags & Variables', [
        ('Set Flag', 'setflag'),
        ('Clear Flag', 'clearflag'),
        ('Set Variable', 'setvar'),
        ('Add to Variable', 'addvar'),
        ('Subtract from Variable', 'subvar'),
    ]),
    ('Flow Control', [
        ('If Flag → Goto', 'goto_if_set'),
        ('If Flag (Off) → Goto', 'goto_if_unset'),
        ('If Variable → Goto', 'goto_if_eq'),
        ('If Variable → Call', 'call_if_eq'),
        ('If Flag → Call', 'call_if_set'),
        ('If Flag (Off) → Call', 'call_if_unset'),
        ('Call Script', 'call'),
        ('Goto', 'goto'),
        ('End Script', 'end'),
        ('Return', 'return'),
    ]),
    # Last on purpose: EVENTide already brackets a script with these, so
    # reaching for one by hand is the exception.
    ('Freeze & Release (usually automatic)', [
        ('Lock Player', 'lock'),
        ('Lock All', 'lockall'),
        ('Face Player', 'faceplayer'),
        ('Release', 'release'),
        ('Release All', 'releaseall'),
    ]),
]

# ── Page 2: World, Characters & Effects ─────────────────────────────────────
# NPC manipulation, warps, camera, sound, screen effects, timing —
# everything about the world and presentation.
_PAGE_2_COMMANDS = [
    ('NPC & Object Control', [
        ('Remove NPC/Object', 'removeobject'),
        ('Add NPC/Object', 'addobject'),
        ('Show NPC/Object', 'showobjectat'),
        ('Hide NPC/Object', 'hideobjectat'),
        ('Set NPC Position', 'setobjectxy'),
        ('Set NPC Position (Permanent)', 'setobjectxyperm'),
        ('Set NPC Movement Type', 'setobjectmovementtype'),
        ('Change Graphic', 'setobjectgraphics'),
        ('Get Player Position', 'getplayerxy'),
    ]),
    ('Warps & Teleportation', [
        ('Warp Player', 'warp'),
        ('Warp (Silent)', 'warpsilent'),
        ('Warp Through Door', 'warpdoor'),
        ('Fall Through Hole', 'warphole'),
        ('Teleport Player', 'warpteleport'),
    ]),
    ('Camera', [
        ('Move Camera (Cutscene)', 'movecamera'),
    ]),
    ('Screen Effects', [
        ('Fade Screen', 'fadescreen'),
        ('Fade Screen (Speed)', 'fadescreenspeed'),
        ('Set Flash Level', 'setflashlevel'),
    ]),
    ('Doors', [
        ('Open Door', 'opendoor'),
        ('Close Door', 'closedoor'),
        ('Wait for Door Animation', 'waitdooranim'),
    ]),
    ('Sound & Music', [
        ('Play Sound Effect', 'playse'),
        ('Wait for Sound', 'waitse'),
        ('Play Fanfare', 'playfanfare'),
        ('Wait for Fanfare', 'waitfanfare'),
        ('Play Music', 'playbgm'),
        ('Fade Out Music', 'fadeoutbgm'),
        ('Fade In Music', 'fadeinbgm'),
        ('Override Map Music', 'savebgm'),
        ('Back to Map Music', 'fadedefaultbgm'),
    ]),
    ('Weather', [
        ('Set Weather', 'setweather'),
        ('Trigger Weather', 'doweather'),
        ('Reset Weather', 'resetweather'),
    ]),
    ('Timing', [
        ('Delay (Frames)', 'delay'),
        ('Wait State', 'waitstate'),
        ('Wait for Button Press', 'waitbuttonpress'),
    ]),
    ('Map', [
        ('Set Metatile', 'setmetatile'),
        ('Set World Map Flag', 'setworldmapflag'),
    ]),
    ('Text Formatting', [
        ('Text Color', 'textcolor'),
        ('Sign Message Mode', 'signmsg'),
        ('Normal Message Mode', 'normalmsg'),
    ]),
]

# ── Page 3: Data, System & Advanced ─────────────────────────────────────────
# Pokémon party manipulation, money, buffers, advanced flow control,
# specials, and everything else.
_PAGE_3_COMMANDS = [
    ('Pokémon', [
        ('Give Pokémon', 'givemon'),
        ('Give Egg', 'giveegg'),
        ('Heal Player Team', 'healplayerteam'),
        ('Set Pokémon Move', 'setmonmove'),
        ('Check Party for Move', 'checkpartymove'),
        ('Get Party Size', 'getpartysize'),
        ('Check Player Gender', 'checkplayergender'),
        ('Show Pokémon Picture', 'showmonpic'),
        ('Hide Pokémon Picture', 'hidemonpic'),
        ('Play Pokémon Cry', 'playmoncry'),
    ]),
    ('Money & Coins', [
        ('Give Money', 'addmoney'),
        ('Take Money', 'removemoney'),
        ('Check Money', 'checkmoney'),
        ('Give Coins', 'addcoins'),
        ('Take Coins', 'removecoins'),
    ]),
    ('Buffers', [
        ('Buffer Species Name', 'bufferspeciesname'),
        ('Buffer Item Name', 'bufferitemname'),
        ('Buffer Move Name', 'buffermovename'),
        ('Buffer Number', 'buffernumberstring'),
        ('Buffer String', 'bufferstring'),
    ]),
    ('Advanced Flow Control', [
        ('If Var ≠ → Goto', 'goto_if_ne'),
        ('If Var < → Goto', 'goto_if_lt'),
        ('If Var > → Goto', 'goto_if_gt'),
        ('If Var ≤ → Goto', 'goto_if_le'),
        ('If Var ≥ → Goto', 'goto_if_ge'),
        ('If Var ≠ → Call', 'call_if_ne'),
        ('If Var < → Call', 'call_if_lt'),
        ('If Var > → Call', 'call_if_gt'),
        ('If Var ≤ → Call', 'call_if_le'),
        ('If Var ≥ → Call', 'call_if_ge'),
        ('Check Flag', 'checkflag'),
        ('Compare Variable to Value', 'compare_var_to_value'),
        ('Compare Variable to Variable', 'compare_var_to_var'),
        ('Copy Variable', 'copyvar'),
        ('Random Number', 'random'),
    ]),
    ('Specials & System', [
        ('Call Standard', 'callstd'),
        ('Goto Standard', 'gotostd'),
        ('Special Function', 'special'),
        ('Special Var', 'specialvar'),
        ('Set Respawn Point', 'setrespawn'),
    ]),
    ('Trainer Battle Variants', [
        ('Trainer Battle (Early Rival)', 'trainerbattle_earlyrival'),
        ('Trainer Battle (Rematch Double)', 'trainerbattle_rematch_double'),
    ]),
    ('Decorations', [
        ('Add Decoration', 'adddecoration'),
        ('Remove Decoration', 'removedecoration'),
    ]),
]


# ── Recently used commands (session-persistent) ────────────────────────────
_RECENT_COMMANDS: list[str] = []  # raw cmd names, most-recent first
_RECENT_MAX = 8                    # how many recent entries to show

# Build a reverse lookup: raw_cmd → friendly name
_CMD_FRIENDLY_NAMES: dict[str, str] = {}
for _page_cmds in (_PAGE_1_COMMANDS, _PAGE_2_COMMANDS, _PAGE_3_COMMANDS):
    for _section_name, _cmds in _page_cmds:
        for _friendly, _raw in _cmds:
            _CMD_FRIENDLY_NAMES[_raw] = _friendly


#: Heading for project commands that did not name a section of their own.
_PROJECT_SECTION = "This Project's Commands"


def _pages_with_project_commands() -> list:
    """The Add Command pages, plus every command the project described itself.

    A described command joins the heading it names when one exists on any
    page, so an item command can sit beside Give Item. Any other heading is
    made on page 1, just above the Freeze & Release section that is kept last
    on purpose. The module-level page lists are never modified.
    """
    pages = [('1', [(n, list(c)) for n, c in _PAGE_1_COMMANDS]),
             ('2', [(n, list(c)) for n, c in _PAGE_2_COMMANDS]),
             ('3', [(n, list(c)) for n, c in _PAGE_3_COMMANDS])]
    try:
        from eventide.backend.macro_params import get_project_commands
        described = get_project_commands(_PROJECT_ROOT)
    except Exception:
        described = {}
    for pc in described.values():
        if pc.name in _CMD_FRIENDLY_NAMES:
            continue                     # the editor already offers it
        want = (pc.section or _PROJECT_SECTION).strip()
        target = next((cmds for _, secs in pages for name, cmds in secs
                       if name.lower() == want.lower()), None)
        if target is None:
            first = pages[0][1]
            at = len(first) - 1 if first and first[-1][0].startswith('Freeze') \
                else len(first)
            target = []
            first.insert(at, (want, target))
        target.append((pc.label, pc.name))
    return pages


def _record_recent(cmd: str):
    """Record a command as recently used (most-recent first, no duplicates)."""
    if cmd in _RECENT_COMMANDS:
        _RECENT_COMMANDS.remove(cmd)
    _RECENT_COMMANDS.insert(0, cmd)
    if len(_RECENT_COMMANDS) > _RECENT_MAX:
        _RECENT_COMMANDS.pop()


_CMD_TOOLTIPS: dict[str, str] = {
    # ── Page 1: Dialogue ─────────────────────────────────────────────
    'message': 'Display a text box with dialogue\nSupports \\n, \\p, \\l line breaks and {COMMANDS}',
    'yesnobox': 'Show a Yes/No choice prompt\nResult stored in VAR_RESULT (1=Yes, 0=No)',
    'multichoice': 'Show a list of choices for the player to pick from\nResult stored in VAR_RESULT (0-based index)',
    'waitmessage': 'Pause the script until the current message finishes displaying',
    'closemessage': 'Close any open message box on screen',

    # ── Page 1: Flags & Variables ────────────────────────────────────
    'setflag': 'Turn a flag ON — it stays on until cleared\nFlags are permanent on/off switches',
    'clearflag': 'Turn a flag OFF — resets it to its default state',
    'checkflag': 'Test if a flag is ON or OFF\nUse with goto_if/call_if to branch',
    'setvar': 'Set a variable to a specific number (0–65535)\nVariables store numeric values',
    'addvar': 'Add to a variable (variable += amount)',
    'subvar': 'Subtract from a variable (variable -= amount)',
    'copyvar': 'Copy the value of one variable into another',
    'compare_var_to_value': 'Compare a variable against a number\nUse with goto_if/call_if to branch on the result',
    'compare_var_to_var': 'Compare two variables against each other\nUse with goto_if/call_if to branch on the result',

    # ── Page 1: Flow Control ─────────────────────────────────────────
    'goto_if_eq': 'If a variable matches a value, jump to a label\nAlso supports !=, <, >=, <=, > comparisons',
    'goto_if_set': 'If a flag is ON (or OFF), jump to a label\nExecution does NOT return to this point',
    'call_if_eq': 'If a variable matches a value, call a sub-script\nExecution returns here when the called script ends',
    'call_if_set': 'If a flag is ON (or OFF), call a sub-script\nExecution returns here when the called script ends',
    'call': 'Call a sub-script by label\nExecution returns here when it hits "return"',
    'goto': 'Jump to another script label permanently\nExecution does NOT return to this point',
    'callstd': 'Call a standard library script by ID\n(nurse healing, PC access, etc.)',
    'gotostd': 'Jump to a standard library script by ID',
    'end': 'End the current script — stops execution entirely',
    'return': 'Return from a called script\nResumes at the point after the "call" command',
    'special': 'Call a built-in C function by name\n(e.g. HealPlayerParty, ShakeScreen, ChoosePartyMon)',
    'specialvar': 'Call a special function and store its result in a variable\nUsually stores into VAR_RESULT',
    'waitbuttonpress': 'Pause the script until the player presses A or B',

    # ── Page 2: Warps & Teleportation ────────────────────────────────
    'warp': 'Teleport the player to a different map\nShows the standard screen transition',
    'warpsilent': 'Teleport the player with no screen transition\nUseful for seamless map connections',
    'warpdoor': 'Teleport with a door-opening animation\nUsed for building entrances',
    'warphole': 'Teleport with a falling animation\nUsed for holes, trapdoors, ledge falls',
    'warpteleport': 'Teleport with the Teleport/Fly animation effect',

    # ── Page 2: NPC & Object Control ─────────────────────────────────
    'applymovement': 'Assign a movement route to an NPC or the player\nOpens the Move Route editor for step-by-step paths',
    'waitmovement': 'Pause the script until movement finishes\n0 = wait for all objects, or specify a local ID',
    'removeobject': 'Remove an NPC from the map (disappear)\nUsed for one-time encounters or cutscene exits',
    'addobject': 'Add a previously removed NPC back to the map',
    'showobjectat': 'Show a hidden NPC at a specific position',
    'hideobjectat': 'Hide an NPC at a specific position\nNPC stays in memory but becomes invisible',
    'faceplayer': 'Make the current NPC turn to face the player\nUsually the first command in an NPC script',
    'turnobject': 'Turn an NPC to face a specific direction\n(Down/Up/Left/Right — saved as firered DIR_SOUTH/NORTH/WEST/EAST)',

    # ── Page 2: Movement Locking ─────────────────────────────────────
    'lock': 'Freeze the talking NPC in place during the script\nPrevents them from walking their route',
    'lockall': 'Freeze ALL NPCs on the map during the script',
    'release': 'Unfreeze the player and everyone frozen, and send the NPC you\ntalked to back to their normal movement. Use this after Face Player.',
    'releaseall': 'Unfreeze the player and everyone frozen.\nAn NPC turned by Face Player stays stuck facing the player:\nuse Release for a talking NPC.',

    # ── Page 2: Camera ───────────────────────────────────────────────
    'movecamera': 'Open the cutscene camera editor\nPan, fade, shake, weather, sound — all in one dialog\nAuto-generates the full command sequence',

    # ── Page 2: Screen Effects ───────────────────────────────────────
    'fadescreen': 'Fade the screen to/from black or white\nDefault speed — use Fade Screen (Speed) for custom timing',
    'fadescreenspeed': 'Fade the screen with a custom speed\nLower = slower fade, higher = faster fade',
    'setflashlevel': 'Set cave flash darkness instantly\n0 = fully lit, 8 = completely dark',

    # ── Page 2: Doors ────────────────────────────────────────────────
    'opendoor': 'Play the door-opening animation at X/Y coordinates',
    'closedoor': 'Play the door-closing animation at X/Y coordinates',
    'waitdooranim': 'Pause the script until the door animation finishes',

    # ── Page 2: Sound & Music ────────────────────────────────────────
    'playse': 'Play a one-shot sound effect (SE_PIN, SE_DOOR, etc.)',
    'waitse': 'Pause the script until the sound effect finishes',
    'playfanfare': 'Play a short jingle over the BGM\n(item received, evolution, etc.)',
    'waitfanfare': 'Pause the script until the fanfare jingle finishes',
    'playbgm': 'Change the background music\nReplaces whatever is currently playing',
    'fadeoutbgm': 'Gradually fade the background music to silence',
    'fadeinbgm': 'Gradually fade the background music back in',

    # ── Page 2: Weather ──────────────────────────────────────────────
    'setweather': 'Set the weather type (rain, snow, fog, etc.)\nDoesn\'t show until you use Trigger Weather',
    'doweather': 'Activate the weather set by Set Weather\nMakes the weather effect visible on screen',
    'resetweather': 'Clear custom weather and return to the map default',

    # ── Page 2: Timing ───────────────────────────────────────────────
    'delay': 'Pause the script for a number of frames\n60 frames ≈ 1 second',
    'waitstate': 'Wait for a pending game state change to complete\n(field effects, animations, etc.)',

    # ── Page 2: Map ──────────────────────────────────────────────────
    'setmetatile': 'Change a map tile at X/Y to a different metatile\nUsed for breaking rocks, cutting trees, etc.',
    'setworldmapflag': 'Mark a section as visited on the world map\nReveals the name on the Town Map',

    # ── Page 2: Text Formatting ──────────────────────────────────────
    'textcolor': 'Change the text color for subsequent messages\n(0=dark, 1=red, 2=blue, etc.)',
    'signmsg': 'Switch to signpost message box style\nChanges the text box appearance',
    'normalmsg': 'Switch back to normal dialogue box style',

    # ── Page 3: Battles ──────────────────────────────────────────────
    'trainerbattle_single': 'Start a 1v1 trainer battle\nIncludes intro text, defeat text, and optional continue script',
    'trainerbattle_double': 'Start a 2v2 trainer battle\nIncludes "not enough" text if player has only 1 party member',
    'trainerbattle_no_intro': 'Start a trainer battle with no intro dialogue\nJumps straight into battle',
    'wildbattle': 'Start a wild encounter with a specific species and level',

    # ── Page 3: Pokémon ──────────────────────────────────────────────
    'givemon': 'Give the player a creature\nSet species, level, held item, and optional custom moves',
    'giveegg': 'Give the player an egg of a species',
    'setmonmove': 'Change a move on a party member\'s moveset',
    'checkpartymove': 'Check if any party member knows a move\nUsed for field moves (Cut, Surf, Strength, etc.)',
    'getpartysize': 'Store the number of party members into VAR_RESULT',
    'checkplayergender': 'Store the player\'s gender into VAR_RESULT\n(0=male, 1=female)',
    'showmonpic': 'Display a species sprite on screen\nUsed for "received" popups and dex displays',
    'hidemonpic': 'Remove the species sprite from screen',
    'playmoncry': 'Play the cry sound for a species',

    # ── Page 3: Items ────────────────────────────────────────────────
    'finditem': 'Item ball pickup — give item + set flag + show message\nUsed for ground items the player picks up',
    'additem': 'Add an item to the player\'s bag\nNo message shown — use finditem for item balls',
    'removeitem': 'Remove an item from the player\'s bag',
    'checkitem': 'Check if the player has an item\nResult stored in VAR_RESULT (1=yes, 0=no)',
    'checkitemspace': 'Check if the player has room for an item\nResult stored in VAR_RESULT (1=yes, 0=no)',
    'pokemart': 'Open a shop with a list of items to buy\nUses a mart item list defined in the game data',

    # ── Page 3: Money & Coins ────────────────────────────────────────
    'addmoney': 'Give money to the player',
    'removemoney': 'Take money from the player',
    'checkmoney': 'Check if the player has at least this much money\nResult stored in VAR_RESULT',
    'addcoins': 'Give Game Corner coins to the player',
    'removecoins': 'Take Game Corner coins from the player',

    # ── Page 3: Buffers ──────────────────────────────────────────────
    'bufferspeciesname': 'Store a species name in a text buffer\nUse {STR_VAR_1}, {STR_VAR_2}, or {STR_VAR_3} in messages to display it',
    'bufferitemname': 'Store an item name in a text buffer\nUse {STR_VAR_1}, {STR_VAR_2}, or {STR_VAR_3} in messages to display it',
    'buffermovename': 'Store a move name in a text buffer\nUse {STR_VAR_1}, {STR_VAR_2}, or {STR_VAR_3} in messages to display it',

    # ── Page 3: Decorations ──────────────────────────────────────────
    'adddecoration': 'Add a decoration to the player\'s Secret Base inventory',
    'removedecoration': 'Remove a decoration from the player\'s Secret Base inventory',

    # ── Page 3: System ───────────────────────────────────────────────
    'setrespawn': 'Set where the player respawns after whiting out\nUsually the nearest healing location',

    # ── New commands ─────────────────────────────────────────────────
    'goto_if_unset': 'If a flag is OFF, jump to a label\nExecution does NOT return to this point',
    'call_if_unset': 'If a flag is OFF, call a sub-script\nExecution returns here when the called script ends',
    'goto_if_ne': 'If a variable does NOT equal a value, jump to a label',
    'goto_if_lt': 'If a variable is LESS than a value, jump to a label',
    'goto_if_gt': 'If a variable is GREATER than a value, jump to a label',
    'goto_if_le': 'If a variable is ≤ a value, jump to a label',
    'goto_if_ge': 'If a variable is ≥ a value, jump to a label',
    'call_if_ne': 'If a variable does NOT equal a value, call a sub-script',
    'call_if_lt': 'If a variable is LESS than a value, call a sub-script',
    'call_if_gt': 'If a variable is GREATER than a value, call a sub-script',
    'call_if_le': 'If a variable is ≤ a value, call a sub-script',
    'call_if_ge': 'If a variable is ≥ a value, call a sub-script',
    'trainerbattle_rematch': 'Start a rematch trainer battle\nUsed with the VS Seeker system',
    'trainerbattle_earlyrival': 'Start an early rival battle\nSpecial variant with unique intro handling',
    'trainerbattle_rematch_double': 'Start a rematch double battle\nVS Seeker system with two-on-two format',
    'setobjectxy': 'Move an NPC to a new position instantly\nOnly lasts until the map reloads',
    'setobjectxyperm': 'Move an NPC to a new position permanently\nPersists across map reloads until flag/var resets it',
    'setobjectmovementtype': 'Change an NPC\'s movement behavior\n(e.g. from standing still to walking a route)',
    'setobjectgraphics': 'Swap any event\'s sprite mid-script — the player too.\n'
                         'Use it for carry poses, emotions, a door opening.\n'
                         'Needs the Sprite Swap patch (Tools > Engine Patches) once per project.',
    'getplayerxy': 'Store the player\'s X and Y position into two variables',
    'random': 'Generate a random number from 0 to (max-1)\nResult stored in VAR_RESULT',
    'savebgm': 'Override the map’s music: the song plays instead of the map’s\n'
               'own for the rest of the visit and comes back after battles\n'
               '(MUS_DUMMY or leaving the map clears it).\n'
               'Stock pokefirered does not start the song at this line —\n'
               'install the Music Override patch (Tools > Engine Patches),\n'
               'or use Play Music.',
    'fadedefaultbgm': 'Fade back to the music this map normally plays',
    'healplayerteam': 'Fully heal the player\'s entire party\n(HP, PP, status — like visiting a healing center)',
    'buffernumberstring': 'Store a number as text in a buffer\nUse {STR_VAR_1}, {STR_VAR_2}, or {STR_VAR_3} in messages',
    'bufferstring': 'Store a raw text string in a buffer\nUse {STR_VAR_1}, {STR_VAR_2}, or {STR_VAR_3} in messages',
}


_GFX_THUMB_CACHE: dict = {}


def _gfx_thumbnail(gfx_const: str):
    """A transparent-backed thumbnail of a sprite's first frame, or None.

    Goes through ``core.sprite_render`` rather than a flat ``QPixmap(path)``,
    per the project's sprite rule. Overworld palettes are not siblings of the
    PNG — they live under graphics/object_events/palettes keyed by palette
    tag — so this renders the PNG's own baked palette, which is what the
    sheet on disk looks like.
    """
    if gfx_const in _GFX_THUMB_CACHE:
        return _GFX_THUMB_CACHE[gfx_const]
    pm = None
    path = ConstantsManager.OBJECT_GFX_PATHS.get(gfx_const)
    if path:
        from core.sprite_render import load_sprite_pixmap
        sheet = load_sprite_pixmap(str(path), None)
        if sheet is not None and not sheet.isNull():
            from eventide.ui.widgets import overworld_frame_width
            fw = overworld_frame_width(sheet.width(), sheet.height())
            frame = sheet.copy(0, 0, min(fw, sheet.width()), sheet.height())
            # GBA palette slot 0 is the background, and that is the top-left
            # pixel. Indexed PNGs here carry no tRNS, so without this every
            # tile sits in a coloured box.
            bg = frame.toImage().pixel(0, 0)
            frame.setMask(frame.createMaskFromColor(
                bg, Qt.MaskMode.MaskInColor))
            pm = frame.scaled(frame.width() * 2, frame.height() * 2,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.FastTransformation)
    _GFX_THUMB_CACHE[gfx_const] = pm
    return pm


def _gfx_label(gfx_const: str) -> str:
    """OBJ_EVENT_GFX_CUTTABLE_TREE -> 'Cuttable Tree'."""
    return (gfx_const.replace('OBJ_EVENT_GFX_', '')
            .replace('_', ' ').title() or gfx_const)


class _SpriteGalleryDialog(QDialog):
    """Choose an overworld sprite by looking at it.

    A dropdown of OBJ_EVENT_GFX_* names tells you what a sprite is called,
    which is only useful to someone who already knows what the name looks
    like. This is the same list as a grid of pictures.

    Sprites the project defines but ships no picture for are still listed —
    they are valid choices, they just show as a name with no tile.
    """

    _ICON = 72

    def __init__(self, current: str = '', parent=None):
        super().__init__(parent)
        self.setWindowTitle('Choose a Sprite')
        self.resize(640, 560)
        self.selected = None

        layout = QVBoxLayout(self)

        self.search = QLineEdit()
        self.search.setPlaceholderText('Type part of a sprite name...')
        self.search.setToolTip(_tt('Filter the sprites below.'))
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(self._ICON, self._ICON))
        self.list.setGridSize(QSize(self._ICON + 40, self._ICON + 34))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setSpacing(2)
        self.list.itemDoubleClicked.connect(lambda *_: self._accept())
        self.list.currentItemChanged.connect(self._on_current)
        layout.addWidget(self.list, 1)

        # Shows the real constant, so what goes into the script is never a
        # mystery — the tiles are labelled with the readable name.
        self._const_lbl = QLabel('')
        self._const_lbl.setStyleSheet('color: #8fb7d4;')
        layout.addWidget(self._const_lbl)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._populate(current)
        self.search.setFocus()

    def _populate(self, current: str):
        for gfx in sorted(ConstantsManager.OBJECT_GFX):
            item = QListWidgetItem(_gfx_label(gfx))
            item.setData(Qt.ItemDataRole.UserRole, gfx)
            item.setToolTip(gfx)
            pm = _gfx_thumbnail(gfx)
            if pm is not None:
                item.setIcon(QIcon(pm))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter |
                                  Qt.AlignmentFlag.AlignTop)
            self.list.addItem(item)
            if gfx == current:
                self.list.setCurrentItem(item)
        cur = self.list.currentItem()
        if cur is not None:
            self.list.scrollToItem(cur)

    def _on_current(self, item, _prev=None):
        self._const_lbl.setText(
            item.data(Qt.ItemDataRole.UserRole) if item else '')

    def _filter(self, text: str):
        text = text.lower().strip()
        for i in range(self.list.count()):
            item = self.list.item(i)
            raw = str(item.data(Qt.ItemDataRole.UserRole)).lower()
            item.setHidden(bool(text) and text not in item.text().lower()
                           and text not in raw)

    def _accept(self):
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return
        self.selected = item.data(Qt.ItemDataRole.UserRole)
        self.accept()

    @staticmethod
    def get_sprite(current='', parent=None):
        dlg = _SpriteGalleryDialog(current, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.selected
        return None


def _make_browse_button(getter, setter, parent=None):
    """A small Browse button that opens the sprite gallery beside a picker.

    *getter* returns the currently chosen constant, *setter* takes the one
    the user picked. Kept as a factory so both the NPC's Graphic field and
    the Change Graphic command get exactly the same button.
    """
    btn = QPushButton('Browse\u2026')
    btn.setFixedWidth(84)
    btn.setToolTip(_tt('Pick a sprite by looking at it, instead of by name.'))

    def _open():
        chosen = _SpriteGalleryDialog.get_sprite(getter() or '', btn.window())
        if chosen:
            setter(chosen)

    btn.clicked.connect(_open)
    return btn


class _CommandSelectorDialog(QDialog):
    """3-page tabbed command selector modeled after RPG Maker XP.

    Each page uses a 2-column button grid layout matching the RMXP
    Event Commands dialog screenshot. A "Recent" row at the top shows
    the last 8 commands the user picked (session-persistent).
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Event Commands')
        self.resize(560, 620)
        self.selected = None
        # Which command each button stands for, so hovering one can show its
        # description in the hint strip at the bottom.
        self._btn_cmd: dict = {}
        # (heading label, its buttons) per section, so search can hide a
        # heading whose commands have all been filtered out.
        self._sections: list = []

        # Buttons are left-aligned and low-contrast on purpose. A wall of
        # 125 centred high-contrast buttons is the thing that was hard to
        # read: centring makes every label start in a different place, so
        # there is no edge for the eye to run down.
        self.setStyleSheet('''
            QPushButton[cmdBtn="true"] {
                text-align: left;
                padding: 3px 10px;
                border: 1px solid #3a4046;
                border-radius: 4px;
                background: #31363b;
                color: #d6dbe0;
            }
            QPushButton[cmdBtn="true"]:hover {
                background: #3c4349;
                border-color: #6ba3d6;
                color: #ffffff;
            }
            QLabel#cmdSection {
                color: #7fb0d8;
                font-weight: 600;
                font-size: 11px;
                padding: 10px 2px 1px 2px;
                border-bottom: 1px solid #343a40;
            }
        ''')

        layout = QVBoxLayout(self)

        # Search bar
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel('Search:'))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText('Type to filter commands...')
        self.search_edit.textChanged.connect(self._on_search)
        search_row.addWidget(self.search_edit, 1)
        layout.addLayout(search_row)

        # ── Recent commands row ─────────────────────────────────────────
        self._recent_frame = QWidget()
        recent_layout = QVBoxLayout(self._recent_frame)
        recent_layout.setContentsMargins(0, 0, 0, 4)
        lbl = QLabel('<b>Recent</b>')
        recent_layout.addWidget(lbl)
        self._recent_btn_layout = QHBoxLayout()
        self._recent_btn_layout.setSpacing(4)
        self._recent_buttons: list[tuple[QPushButton, str, str]] = []
        self._populate_recent()
        recent_layout.addLayout(self._recent_btn_layout)
        layout.addWidget(self._recent_frame)
        if not _RECENT_COMMANDS:
            self._recent_frame.hide()

        # 3-page tabs (labeled 1, 2, 3 like RMXP)
        self.tabs = QTabWidget()
        self._all_buttons: list[tuple[QPushButton, str, str]] = []

        for page_name, sections in _pages_with_project_commands():
            page_widget = QWidget()
            page_layout = QVBoxLayout(page_widget)
            page_layout.setSpacing(4)

            # One grid per page, but each section gets a heading row spanning
            # both columns and restarts the column counter, so a section
            # always begins at the left edge instead of wherever the previous
            # one happened to stop.
            from PyQt6.QtWidgets import QGridLayout
            grid = QGridLayout()
            grid.setSpacing(4)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 1)
            row = 0

            for section_name, cmds in sections:
                hdr = QLabel(section_name)
                hdr.setObjectName('cmdSection')
                grid.addWidget(hdr, row, 0, 1, 2)
                row += 1
                section_btns = []
                for i, (friendly, raw) in enumerate(cmds):
                    btn = QPushButton(f'{friendly}...' if friendly[-3:] != '...' else friendly)
                    btn.setMinimumHeight(26)
                    btn.setProperty('cmdBtn', True)
                    tip = _CMD_TOOLTIPS.get(raw, '') or _command_help(raw)
                    if tip:
                        btn.setToolTip(_tt(tip))
                    btn.clicked.connect(lambda _, c=raw: self._choose(c))
                    btn.installEventFilter(self)
                    self._btn_cmd[btn] = raw
                    grid.addWidget(btn, row + i // 2, i % 2)
                    self._all_buttons.append((btn, friendly.lower(), raw))
                    section_btns.append(btn)
                row += (len(cmds) + 1) // 2
                # Remembered so a search that matches nothing in this section
                # can hide its heading too, instead of leaving a label with
                # empty space under it.
                self._sections.append((hdr, section_btns))

            page_layout.addLayout(grid)
            page_layout.addStretch()
            scroll = QScrollArea()
            scroll.setWidget(page_widget)
            scroll.setWidgetResizable(True)
            self.tabs.addTab(scroll, page_name)

        layout.addWidget(self.tabs, 1)

        # Hint strip: always-visible plain-English description of whichever
        # command the mouse is over, so nobody has to hover and wait.
        self._hint = QLabel('Point at a command to see what it does.')
        self._hint.setWordWrap(True)
        self._hint.setMinimumHeight(38)
        self._hint.setStyleSheet(
            'color: #cfd8dc; background: #2b3034; border: 1px solid #3a4046;'
            ' border-radius: 4px; padding: 5px 8px;')
        layout.addWidget(self._hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def eventFilter(self, obj, event):
        """Show a hovered command's description in the hint strip."""
        if event.type() == QEvent.Type.Enter:
            cmd = self._btn_cmd.get(obj)
            if cmd:
                text = (_command_help(cmd)
                        or _CMD_TOOLTIPS.get(cmd, '').replace('\n', ' ')
                        or 'No description yet.')
                self._hint.setText(text)
        elif event.type() == QEvent.Type.Leave and obj in self._btn_cmd:
            self._hint.setText('Point at a command to see what it does.')
        return super().eventFilter(obj, event)

    def _populate_recent(self):
        """Build buttons for recently used commands."""
        # Clear existing buttons
        for btn, _, _ in self._recent_buttons:
            btn.deleteLater()
        self._recent_buttons.clear()
        for cmd in _RECENT_COMMANDS:
            pc = (None if cmd in _CMD_FRIENDLY_NAMES
                  else _project_command(cmd))
            friendly = (pc.label if pc is not None else
                        _CMD_FRIENDLY_NAMES.get(cmd, cmd.replace('_', ' ').title()))
            btn = QPushButton(friendly)
            btn.setMinimumHeight(24)
            btn.setStyleSheet('font-size: 11px;')
            tip = _CMD_TOOLTIPS.get(cmd, '') or _command_help(cmd)
            if tip:
                btn.setToolTip(_tt(tip))
            btn.clicked.connect(lambda _, c=cmd: self._choose(c))
            btn.installEventFilter(self)
            self._btn_cmd[btn] = cmd
            self._recent_btn_layout.addWidget(btn)
            self._recent_buttons.append((btn, friendly.lower(), cmd))
        self._recent_btn_layout.addStretch()

    def _choose(self, cmd):
        _record_recent(cmd)
        self.selected = cmd
        self.accept()

    def _on_search(self, text):
        text = text.lower().strip()
        for btn, friendly, raw in self._all_buttons:
            visible = not text or text in friendly or text in raw
            btn.setVisible(visible)
        # Also filter recent buttons
        for btn, friendly, raw in self._recent_buttons:
            visible = not text or text in friendly or text in raw
            btn.setVisible(visible)
        # A heading with nothing left under it is noise — hide it with its
        # commands.
        # isHidden(), not isVisible(): a button on a tab that is not the
        # front one is not visible, but it has not been filtered out either.
        for hdr, btns in self._sections:
            hdr.setVisible(any(not b.isHidden() for b in btns))
        # Show/hide the recent section based on whether any match
        if text:
            any_visible = any(btn.isVisible() for btn, _, _ in self._recent_buttons)
            self._recent_frame.setVisible(any_visible)
        else:
            self._recent_frame.setVisible(bool(_RECENT_COMMANDS))

    @staticmethod
    def get_command(parent=None):
        dlg = _CommandSelectorDialog(parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.selected
        return None


# ═════════════════════════════════════════════════════════════════════════════
# Hidden Item property panel (replaces command list for hidden_item bg_events)
# ═════════════════════════════════════════════════════════════════════════════

#: The two small sprite buttons that sit under the Graphic picker.
_SPRITE_BTN_SS = (
    "background: #2a2a3a; color: #aac; border: 1px solid #3a3a4a; "
    "padding: 3px 6px; border-radius: 3px; font-size: 10px;"
)


#: pokefirered's hidden-item quantity field is 7 bits wide. Used only when a
#: project's own header cannot be read.
_VANILLA_HIDDEN_ITEM_QUANTITY_MAX = 127


def _hidden_item_quantity_max(root) -> int:
    """The most a hidden item can hold in the project at *root*:
    ``(1 << HIDDEN_ITEM_QUANTITY_BITS) - 1`` from its own
    ``include/global.fieldmap.h``, so a project that widened the field gets
    its real limit. Falls back to vanilla's when the header or the define
    is missing or not a plain number."""
    if not root:
        return _VANILLA_HIDDEN_ITEM_QUANTITY_MAX
    path = Path(root) / 'include' / 'global.fieldmap.h'
    try:
        text = path.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return _VANILLA_HIDDEN_ITEM_QUANTITY_MAX
    m = re.search(r'^\s*#\s*define\s+HIDDEN_ITEM_QUANTITY_BITS\s+(\d+)\b',
                  text, re.M)
    if not m or not 1 <= int(m.group(1)) <= 31:
        return _VANILLA_HIDDEN_ITEM_QUANTITY_MAX
    return (1 << int(m.group(1))) - 1


class _HiddenItemPanel(QWidget):
    """Property editor shown instead of the command list when a hidden item
    bg_event is selected.  Hidden items are pure data — no script needed."""

    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 0, 0)

        # Header
        header = QLabel('Hidden Item Properties')
        header.setStyleSheet('font-size: 14px; font-weight: bold; margin-bottom: 4px;')
        layout.addWidget(header)
        note = QLabel('This is a hidden item — the player finds it by pressing A '
                       'on this tile (or using Itemfinder).\nNo script needed — '
                       'the game engine handles pickup automatically.')
        note.setWordWrap(True)
        note.setStyleSheet('color: #999; font-size: 11px; margin-bottom: 8px;')
        layout.addWidget(note)

        form = QFormLayout()
        form.setSpacing(8)

        # Item picker
        self.item_picker = ConstantPicker(ConstantsManager.ITEMS, prefix='ITEM_')
        self.item_picker.setToolTip(_tt(
            'Which item the player picks up from this tile'))
        self.item_picker.wheelEvent = lambda e: e.ignore()
        self.item_picker.currentIndexChanged.connect(self._emit_changed)
        form.addRow('Item:', self.item_picker)

        # Flag picker
        self.flag_picker = ConstantPicker(ConstantsManager.FLAGS, prefix='FLAG_')
        self.flag_picker.setToolTip(_tt(
            'Flag that tracks whether this item was already collected\n'
            'Once set, the item won\'t appear again'))
        self.flag_picker.wheelEvent = lambda e: e.ignore()
        self.flag_picker.currentIndexChanged.connect(self._emit_changed)
        form.addRow('Flag:', self.flag_picker)

        # Quantity. The top of the range is the PROJECT's own limit, read
        # from its headers on every load (_hidden_item_quantity_max). The box
        # used to stop at a fixed 99, so merely SHOWING a vanilla 100-coin
        # item turned it into 99 on the next save.
        self.qty_spin = QSpinBox()
        self.qty_spin.setRange(1, _VANILLA_HIDDEN_ITEM_QUANTITY_MAX)
        self.qty_spin.setValue(1)
        self.qty_spin.setToolTip(_tt('How many of this item to give (usually 1)'))
        self.qty_spin.valueChanged.connect(self._emit_changed)
        form.addRow('Quantity:', self.qty_spin)

        # Position
        pos_row = QHBoxLayout()
        self.x_spin = QSpinBox()
        self.x_spin.setRange(0, 999)
        self.x_spin.setToolTip(_tt('X position on the map (tiles from left edge)'))
        self.x_spin.valueChanged.connect(self._emit_changed)
        pos_row.addWidget(QLabel('X:'))
        pos_row.addWidget(self.x_spin)
        self.y_spin = QSpinBox()
        self.y_spin.setRange(0, 999)
        self.y_spin.setToolTip(_tt('Y position on the map (tiles from top edge)'))
        self.y_spin.valueChanged.connect(self._emit_changed)
        pos_row.addWidget(QLabel('Y:'))
        pos_row.addWidget(self.y_spin)
        pos_row.addStretch()
        form.addRow('Position:', pos_row)

        # Elevation
        self.elev_spin = QSpinBox()
        self.elev_spin.setRange(0, 15)
        self.elev_spin.setValue(0)
        self.elev_spin.setToolTip(_tt(
            'Tile elevation layer (0 = ground, 3 = standard walkable)'))
        self.elev_spin.valueChanged.connect(self._emit_changed)
        form.addRow('Elevation:', self.elev_spin)

        # Underfoot checkbox
        self.underfoot_check = QCheckBox('Requires Itemfinder')
        self.underfoot_check.setToolTip(_tt(
            'If checked, the item is only detectable with the Itemfinder —\n'
            'pressing A alone won\'t find it'))
        self.underfoot_check.stateChanged.connect(self._emit_changed)
        form.addRow('', self.underfoot_check)

        layout.addLayout(form)
        layout.addStretch()

        # Delete button
        self.btn_delete = QPushButton('Delete This Hidden Item')
        self.btn_delete.setToolTip(_tt('Remove this hidden item from the map'))
        self.btn_delete.setStyleSheet(
            'QPushButton { color: #e74c3c; }'
            'QPushButton:hover { background: #3a1a1a; }')
        layout.addWidget(self.btn_delete)

    def _emit_changed(self):
        self.changed.emit()

    #: Number fields whose stored value is handed back unchanged unless the
    #: user changed the box: a value the box cannot show (out of range, not
    #: a whole number) must not be rewritten by being LOOKED at.
    _KEPT_FIELDS = ('quantity', 'x', 'y', 'elevation')

    def load(self, obj: dict, quantity_max: int | None = None):
        """Populate fields from a hidden_item bg_event dict. *quantity_max*
        is the open project's limit (``_hidden_item_quantity_max``)."""
        self.blockSignals(True)
        if quantity_max:
            self.qty_spin.setMaximum(quantity_max)
        self.item_picker.set_constant(obj.get('item', ''))
        self.flag_picker.set_constant(obj.get('flag', ''))
        self.qty_spin.setValue(int(obj.get('quantity', 1)))
        self.x_spin.setValue(int(obj.get('x', 0)))
        self.y_spin.setValue(int(obj.get('y', 0)))
        self.elev_spin.setValue(int(obj.get('elevation', 0)))
        self.underfoot_check.setChecked(bool(obj.get('underfoot', False)))
        self._loaded = {k: obj[k] for k in self._KEPT_FIELDS if k in obj}
        self._shown = self._spin_values()
        self.blockSignals(False)

    def _spin_values(self) -> dict:
        return {'quantity': self.qty_spin.value(), 'x': self.x_spin.value(),
                'y': self.y_spin.value(), 'elevation': self.elev_spin.value()}

    def collect(self) -> dict:
        """Return field values as a dict (keys match map.json)."""
        out = {
            'item': self.item_picker.selected_constant(),
            'flag': self.flag_picker.selected_constant(),
            **self._spin_values(),
            'underfoot': self.underfoot_check.isChecked(),
        }
        shown = getattr(self, '_shown', {})
        for key, value in getattr(self, '_loaded', {}).items():
            if out[key] == shown.get(key):
                out[key] = value          # untouched: keep what was stored
        return out


# ═════════════════════════════════════════════════════════════════════════════
# Drag-reorderable command list
# ═════════════════════════════════════════════════════════════════════════════

def _make_insertion_line() -> QListWidgetItem:
    """The trailing "@>" line: a place to insert at, not a command.

    The rest of the editor assumes this line is LAST, and that it is the only
    row with no command behind it, so it must not be possible to pick it up
    and drop it somewhere in the middle. Dropping another row ONTO it stays
    allowed, because that is how someone says "move this to the end".

    Its data being None is how every loop that walks the widget tells it
    apart from a real command.
    """
    item = QListWidgetItem('@>')
    item.setData(Qt.ItemDataRole.UserRole, None)
    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
    return item


# ═════════════════════════════════════════════════════════════════════════════
# Add Map Script
# ═════════════════════════════════════════════════════════════════════════════

class _AddMapScriptDialog(QDialog):
    """Pick the moment a new map script should run at.

    The moments come from the project's own ``map_scripts.h`` rather than a
    list in here, and whether each one's target is a plain script or a table
    of ``map_script_2`` rows is read from the engine — see
    :mod:`eventide.backend.map_script_types`. Two of them (On Frame, On Warp
    In) only run while a variable holds a particular value, so those grow a
    variable row; the rest hide it, because offering a condition the engine
    will never consult is how a user ends up with a scene that silently never
    fires.
    """

    def __init__(self, types: list, map_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Add Map Script')
        self._types = list(types)
        self.resize(560, 0)

        root = QVBoxLayout(self)
        blurb = QLabel(
            f'A map script runs on its own, without the player talking to '
            f'anyone or stepping on anything. Pick when it should run on '
            f'<b>{map_name}</b>.')
        blurb.setWordWrap(True)
        root.addWidget(blurb)

        form = QFormLayout()
        self.moment = QComboBox()
        for t in self._types:
            label = t.label
            if t.unused:
                label += '  — not used by this engine'
            self.moment.addItem(label, t.const)
        self.moment.wheelEvent = lambda e: e.ignore()
        self.moment.currentIndexChanged.connect(self._sync)
        form.addRow('Runs:', self.moment)

        self._when = QLabel('')
        self._when.setWordWrap(True)
        self._when.setStyleSheet('color: #9e9e9e;')
        form.addRow('', self._when)

        # Only shown for the table moments. A ConstantPicker so the user picks
        # a named variable rather than typing a slot number.
        self._var = ConstantPicker(ConstantsManager.VARS, prefix='VAR_')
        self._var.setToolTip(_tt(
            'The variable the engine checks. The script runs only while this\n'
            'variable holds the value below — that is how a scene plays once\n'
            'and then stops: the scene itself sets the variable to something\n'
            'else on its way out.'))
        self._var_row = form.rowCount()
        form.addRow('Only when:', self._var)

        self._value = QSpinBox()
        self._value.setRange(0, 65535)
        self._value.setToolTip(_tt(
            'The value that variable must hold for the script to run.\n'
            'A brand-new variable starts at 0, so 0 means "right from the\n'
            'start of the game".'))
        self._value.wheelEvent = lambda e: e.ignore()
        self._value_row = form.rowCount()
        form.addRow('…is exactly:', self._value)

        root.addLayout(form)

        self._warn = QLabel('')
        self._warn.setWordWrap(True)
        self._warn.setStyleSheet('color: #ffb74d;')
        root.addWidget(self._warn)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._form = form
        self._sync()

    def _sync(self):
        t = self.chosen()
        if t is None:
            return
        self._when.setText(t.when)
        needs_var = t.is_table
        for row in (self._var_row, self._value_row):
            lbl = self._form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            fld = self._form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            for item in (lbl, fld):
                if item is not None and item.widget() is not None:
                    item.widget().setVisible(needs_var)
        self._warn.setText(
            'This engine does not run this moment, so the script would never '
            'fire. Added anyway if you want it.' if t.unused else '')
        self.adjustSize()

    def chosen(self):
        """The selected :class:`MapScriptType`, or None."""
        const = self.moment.currentData()
        return next((t for t in self._types if t.const == const), None)

    def condition(self) -> tuple[str, int]:
        """The variable and value for a table moment. ('' , 0) for the rest."""
        t = self.chosen()
        if t is None or not t.is_table:
            return '', 0
        return self._var.selected_constant().strip(), int(self._value.value())


class _ContentWidthScrollArea(QScrollArea):
    """A vertical-only scroll area that can never be squished narrower than
    its content's minimum width.

    QScrollArea's own minimumSizeHint ignores its widget even when the
    horizontal scrollbar is AlwaysOff (measured: 68px for a form whose rows
    need 620px), so a splitter is free to shrink the pane and silently clip
    the right edge of every row — there is no scrollbar to reveal what was
    cut off. Reporting the content's minimum width (plus frame and the
    vertical scrollbar) as our own makes the splitter honour it, both for the
    initial layout and when the user drags the handle. The hint is re-queried
    whenever the content relayouts, so rows that appear later (condition
    pages, state appearance) widen the floor with them.
    """

    def setWidget(self, widget: QWidget) -> None:  # noqa: N802 (Qt API)
        super().setWidget(widget)
        if widget is not None:
            widget.installEventFilter(self)

    def eventFilter(self, obj, ev):  # noqa: N802 (Qt API)
        if obj is self.widget() and ev.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().eventFilter(obj, ev)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        hint = super().minimumSizeHint()
        inner = self.widget()
        if inner is not None:
            needed = inner.minimumSizeHint().width() + 2 * self.frameWidth()
            bar = self.verticalScrollBar()
            if bar is not None:
                needed += bar.sizeHint().width()
            hint.setWidth(max(hint.width(), needed))
        return hint


class _NewTriggerDialog(QDialog):
    """Create a walking trigger: where it sits, and how often it runs.

    Deliberately small — the full condition controls (the "Fires while" row,
    Run once, Find unused) live in the editor itself and apply to the new
    trigger the moment it is created. This asks only what cannot be defaulted:
    the tile.
    """
    def __init__(self, parent=None, *, x=0, y=0, elevation=3):
        super().__init__(parent)
        self.setWindowTitle('New Walking Trigger')
        form = QFormLayout(self)
        self.x_spin = QSpinBox()
        self.x_spin.setRange(0, 999)
        self.x_spin.setValue(int(x))
        self.x_spin.setToolTip(_tt(
            'Tile column, counted from the map’s left edge — the same '
            'X Porymap shows'))
        self.y_spin = QSpinBox()
        self.y_spin.setRange(0, 999)
        self.y_spin.setValue(int(y))
        self.y_spin.setToolTip(_tt(
            'Tile row, counted from the map’s top edge — the same '
            'Y Porymap shows'))
        pos_row = QHBoxLayout()
        pos_row.addWidget(QLabel('X:'))
        pos_row.addWidget(self.x_spin)
        pos_row.addWidget(QLabel('Y:'))
        pos_row.addWidget(self.y_spin)
        pos_row.addStretch()
        form.addRow('Tile:', pos_row)
        self.elev_spin = QSpinBox()
        self.elev_spin.setRange(0, 15)
        self.elev_spin.setValue(int(elevation))
        self.elev_spin.setToolTip(_tt(
            'Height layer the player must be on — 3 is the ordinary ground '
            'level and almost always right'))
        form.addRow('Elevation:', self.elev_spin)
        self.run_once = QCheckBox('Run once, then never again')
        self.run_once.setToolTip(_tt(
            'Claims a free saved variable so the trigger stays done forever\n'
            '(even after saving and reloading the game). Leave unchecked\n'
            'for a trigger that fires every time the player steps on the\n'
            'tile. Either way you can change it later in the editor.'))
        form.addRow('', self.run_once)
        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok |
            QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)


# ═════════════════════════════════════════════════════════════════════════════
# Main Event Editor Tab
# ═════════════════════════════════════════════════════════════════════════════

class EventEditorTab(QWidget):
    # Emitted when the user makes any edit (commands, properties, pages).
    # The main window connects this to setWindowModified(True).
    data_changed = pyqtSignal()

    # Phase 3: cross-editor navigation signals
    # Emitted when user double-clicks a TRAINER_ constant → jump to Trainers tab
    jump_to_trainer = pyqtSignal(str)   # trainer constant e.g. "TRAINER_HIKER_BOB"
    # Emitted when user double-clicks an ITEM_ constant → jump to Items tab
    jump_to_item = pyqtSignal(str)      # item constant e.g. "ITEM_POTION"
    # Emitted when user wants to edit a flag/var label → jump to Label Manager
    jump_to_label = pyqtSignal(str)     # flag/var constant e.g. "FLAG_GOT_STARTER"
    # Phase 7: Porymap sync — emitted when a map is loaded so Porymap can follow
    map_loaded = pyqtSignal(str)         # map folder name e.g. "PalletTown"

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self._mw = main_window
        self.project_info = None
        self._root_dir = None
        self._map_dir = None
        self._map_data = None
        self._objects = []
        self._texts = OrderedDict()
        self._local_text_labels: set[str] = set()
        # Labels this map USES but does not OWN: shared files
        # (data/scripts/*.inc, data/event_scripts.s) and other maps'
        # scripts.inc. Never written into this map's own file.
        self._external_script_labels: set[str] = set()
        self._external_script_files: dict[str, Path] = {}  # label → source file path
        # Comments / blank lines inside each external block, and the commands
        # exactly as read. _save_external_scripts needs both so it can replay
        # the comments and skip shared scripts the user never touched.
        self._external_hidden_lines: dict[str, list] = {}
        self._external_baseline: dict[str, list] = {}
        # The same pair again for TEXT this map SHOWS but does not OWN.
        # A borrowed text lives in another map's text.inc, which
        # parse_all_texts never reads, so without these the editor showed the
        # bare symbol and an edit to it was dropped on save.
        self._external_text_files: dict[str, Path] = {}
        self._external_text_baseline: dict[str, str] = {}
        # Content hash of every file this tab READ, taken at read time. Save
        # re-checks them and refuses to write over a file something else has
        # changed since. See _changed_on_disk().
        self._disk_state: dict[Path, str | None] = {}
        self._hidden_lines = {}
        self._pages = {}
        self._page_types = {}
        self._current_obj_idx = -1
        self._current_page_idx = 0
        self._cmd_tuples: list[tuple] = []
        self._loading = False  # True while populating UI fields (suppress dirty)
        self._script_index = None  # Built in load_project()
        # Let command widgets inside modal dialogs reach the project's flag
        # search without every widget needing a pointer back here.
        global _FIND_UNUSED_FLAG_CB, _FIND_UNUSED_VAR_CB
        _FIND_UNUSED_FLAG_CB = self._find_unused_flags
        _FIND_UNUSED_VAR_CB = self._claim_free_variable
        self._build_ui()

    def _mark_dirty(self):
        """Mark the project as having unsaved changes."""
        if not self._loading:
            self._touch_current_labels()
            self._log_first_dirty()
            # Commit the active page's live command edits back into both
            # the per-event page dict AND _all_scripts[label] so other
            # tabs (e.g. Trainers → Dialogue) can see in-RAM script edits
            # without needing the user to save first.
            self._sync_live_script_state()
            self.data_changed.emit()

    def _touch_current_labels(self) -> None:
        """Record which script labels the current edit may have changed.

        The save path only re-renders labels the user touched (or whose
        commands actually differ from the load-time baseline); everything
        else keeps its exact bytes on disk. Touching is deliberately
        coarse — the whole displayed object's labels — because the equality
        check against the baseline filters out the ones that did not really
        change.
        """
        if not hasattr(self, '_touched_labels'):
            self._touched_labels = set()
        if not (0 <= getattr(self, '_current_obj_idx', -1)
                < len(self._objects or [])):
            return
        obj = self._objects[self._current_obj_idx]
        script = str(obj.get('script') or '')
        if script and not _is_no_script(script):
            self._touched_labels.add(script)
        for page in obj.get('_pages', []) or []:
            lbl = str(page.get('_label') or '')
            if lbl and not _is_no_script(lbl):
                self._touched_labels.add(lbl)
            for sub in page.get('_sub_labels', []) or []:
                if sub and not _is_no_script(str(sub)):
                    self._touched_labels.add(str(sub))
        # The first modification of an event is the moment to say whether
        # its script is shared with other maps — once per event per load,
        # cached, never on mere browsing.
        try:
            self._warn_cross_map_on_first_edit(obj)
        except Exception:
            logging.exception('cross-map warning failed')

    def _log_first_dirty(self) -> None:
        """Record WHERE the first unsaved change came from, and on which map.

        A map that is only being looked at must never come up dirty, and when
        one does the question is always the same: what marked it? Without this
        the only answer is a debugger, which rules out the people who hit it.

        It goes to `porysuite/eventide.log`, not only to the window's Log
        panel: the panel is no use to someone who is not already looking at
        it, while a file can be opened after the fact and sent on.

        Only the clean -> dirty transition is logged, so this is one line per
        editing session, not one per keystroke, and it records code positions
        and the map's name — never the project's own content. It can never
        raise: a diagnostic must not be able to break an edit.
        """
        try:
            if self._mw.isWindowModified():
                return
            import traceback
            chain = [f for f in traceback.extract_stack()[:-2]
                     if f.name not in ('_mark_dirty', '_log_first_dirty')]
            where = ' < '.join(
                f'{f.name}:{f.lineno}' for f in reversed(chain[-3:]))
            mapname = self._map_dir.name if self._map_dir else 'no map'
            line = f'FIRST UNSAVED CHANGE on {mapname} — {where}'
            try:
                _log.info(line)
            except Exception:
                pass
            self._mw.log_message(f'Event Editor: {line}')
        except Exception:
            pass

    def _sync_message_texts(self) -> None:
        """Push every labeled message tuple's TEXT into ``self._texts``.

        Called by the save path before text.inc is written. Events are
        walked with the currently-selected one LAST — the same stale-copy
        rule the script save uses: several events can reference one text
        label (each holding its own embedded copy from load), only one
        event is editable at a time, so the current event's copy is the
        newest and must win. Untouched events' copies equal what is in
        ``self._texts`` already, so they change nothing.

        Scope: LOCAL labels only (the ones the early text.inc write
        reads). External/shared labels owned by other files already
        land on the first save — their writer runs AFTER the script
        render that mirrors tuple text into ``self._texts`` — and they
        can also be edited through ``self._texts`` directly, which a
        tuple sync would clobber with the stale embedded copy."""
        from eventide.backend.eventide_utils import _BRAILLE_PREFIX
        local = getattr(self, '_local_text_labels', set()) or set()
        ordered = list(self._objects)
        if 0 <= self._current_obj_idx < len(ordered):
            ordered.append(ordered.pop(self._current_obj_idx))
        for obj in ordered:
            for page in obj.get('_pages', []) or []:
                for ct in page.get('commands', []) or []:
                    if (not ct or ct[0] != 'message' or len(ct) < 3
                            or not ct[1] or ct[2] is None
                            or ct[1] not in local):
                        continue
                    text = str(ct[2])
                    render = ct[4] if len(ct) > 4 else 'normal'
                    if (render == 'braille'
                            and not text.startswith(_BRAILLE_PREFIX)):
                        text = _BRAILLE_PREFIX + text
                    self._texts[ct[1]] = text

    def _sync_live_script_state(self) -> None:
        """Push live script edits into _all_scripts so cross-tab readers
        can see them without a save first.

        Two steps:
          1. Commit the active page's _cmd_tuples back into its page
             dict (canonical per-event store).
          2. Mirror EVERY page of the current event into
             _all_scripts[page_label]. This covers the active page AND
             any non-active pages that were edited directly (e.g.
             _on_rename_page rewrites commands across sibling pages).

        _ALL_SCRIPTS is the same dict object as self._all_scripts (set
        at map-load time), so updating self._all_scripts implicitly
        updates the module-level mirror that other tabs consume.
        Idempotent — safe to call after every _mark_dirty().
        """
        if self._current_obj_idx < 0 or self._current_obj_idx >= len(self._objects):
            return
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages', [])
        # (1) Flush _cmd_tuples into the active page dict. Desugar the display
        # markers back to raw primitives so the page dict AND the _all_scripts
        # mirror below stay in the canonical (non-marker) form other tabs read.
        if 0 <= self._current_page_idx < len(pages):
            from eventide.backend.eventide_utils import desugar_choices
            page = pages[self._current_page_idx]
            base = page.get('_label') or obj.get('script') or 'EventScript'
            page['commands'] = desugar_choices(list(self._cmd_tuples), base)
        # (2) Mirror every page's commands into _all_scripts[label].
        default_label = obj.get('script', '')
        for page in pages:
            label = page.get('_label') or default_label
            if _is_no_script(label):
                continue
            cmds = page.get('commands', [])
            if isinstance(cmds, list):
                self._all_scripts[label] = list(cmds)

    # ─────────────────────────────────────────────────────────────────────
    # External-change detection
    #
    # The editor holds a whole map parsed in memory and rewrites it wholesale
    # on Save. If anything else changes one of those files in the meantime —
    # Porymap, a git pull or checkout, a text editor, Tools > Repair Map
    # Script Damage, another PorySuite window — then saving writes the
    # editor's older copy straight over it and the other change is gone with
    # no warning. There IS a file watcher wired to reload_current_map(), but a
    # watcher is a best-effort notification, not a guarantee: it can be missed
    # while the app is backgrounded, on a network or VM filesystem, or when
    # two writes land inside its debounce window. Worse, the watcher's own
    # "External Changes Detected" prompt offers Save, which lands right back
    # in _on_save().
    #
    # So the check belongs at the point of writing, where it cannot be
    # bypassed, and it is based on what was actually READ rather than on
    # having been told. Never remove this in favour of trusting the watcher.
    # ─────────────────────────────────────────────────────────────────────

    def _remember_disk_state(self, *paths) -> None:
        """Record the on-disk content hash of each file just read."""
        from eventide.backend.eventide_utils import file_fingerprint
        for p in paths:
            if p is not None:
                self._disk_state[Path(p)] = file_fingerprint(Path(p))

    def _changed_on_disk(self) -> list[Path]:
        """Files this tab read that something else has changed since.

        Pure and side-effect free so it can be tested directly — the Save
        path's dialog is not what needs covering, this is.
        """
        from eventide.backend.eventide_utils import file_fingerprint
        return [p for p, seen in sorted(self._disk_state.items())
                if file_fingerprint(p) != seen]

    def _confirm_overwrite_external(self, stale: list[Path]) -> bool:
        """Ask what to do about externally-changed files. True = go on saving."""
        from PyQt6.QtWidgets import QMessageBox
        names = '\n'.join(f'  • {p.name}  (in {p.parent.name})'
                          for p in stale[:12])
        if len(stale) > 12:
            names += f'\n  … and {len(stale) - 12} more'
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle('Changed Outside the Event Editor')
        box.setText(
            'These files have changed on disk since this map was opened '
            'here:\n\n' + names)
        box.setInformativeText(
            'Something else edited them — Porymap, a git pull, a text '
            'editor, or Tools → Repair Map Script Damage.\n\n'
            'Saving now would replace those changes with the version this '
            'editor loaded earlier, and they would be lost.\n\n'
            'Reload from disk   — take what is on disk and lose unsaved edits here.\n'
            'Save anyway        — keep this editor’s version and lose the other change.\n'
            'Cancel             — change nothing.')
        reload_btn = box.addButton('Reload from disk',
                                   QMessageBox.ButtonRole.AcceptRole)
        force_btn = box.addButton('Save anyway',
                                  QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(box.button(QMessageBox.StandardButton.Cancel))
        box.exec()
        clicked = box.clickedButton()
        if clicked is reload_btn:
            self._mw.log_message(
                'Event Editor: reloading from disk — the save was abandoned '
                'so the external changes stay.')
            self._load_map(self._map_dir)
            return False
        if clicked is force_btn:
            self._mw.log_message(
                f'Event Editor: WARNING — overwriting {len(stale)} externally '
                f'changed file(s) at the user’s request.')
            return True
        self._mw.log_message('Event Editor: save cancelled, nothing written.')
        return False

    def has_unsaved_changes(self) -> bool:
        """Return True if the window has been marked as modified."""
        return self._mw.isWindowModified()

    def _check_unsaved_before_map_switch(self) -> bool:
        """Check for unsaved changes before loading a different map.

        Returns True if it's OK to proceed (saved, discarded, or no changes).
        Returns False if the user cancelled.
        """
        if not self._mw.isWindowModified():
            return True
        from app_util import create_unsaved_changes_dialog
        ret = create_unsaved_changes_dialog(
            self, 'You have unsaved changes to the current map.\n'
                  'Would you like to save before switching?')
        from PyQt6.QtWidgets import QMessageBox
        if ret == QMessageBox.StandardButton.Save:
            # A returning `_on_save` is NOT proof of a save. It catches its
            # own write errors, shows its own dialog and returns normally,
            # and it has early returns that write nothing (no map directory,
            # overwrite declined). The window-modified flag it clears on
            # success is the proof.
            #
            # Before 2026-11-08 this returned True regardless, so a save that
            # never happened was followed by loading a different map — which
            # discards exactly the edits the user had just asked to keep.
            # Same defect as the close and refresh paths; this one fires in
            # ordinary use, every time a different map is clicked.
            try:
                self._on_save()
            except Exception as e:
                self._mw.log_message(
                    f"Save failed, so EVENTide did not switch map: {e}")
                QMessageBox.warning(
                    self, "Your changes were NOT saved",
                    f"EVENTide could not save this map, so it has not "
                    f"switched away from it.\n\n{e}\n\nYour unsaved work "
                    f"is still here.")
                return False
            if self._mw.isWindowModified():
                self._mw.log_message(
                    "Save did not take, so EVENTide did not switch map.")
                QMessageBox.warning(
                    self, "Your changes were NOT saved",
                    "The save did not go through, so EVENTide has not "
                    "switched map.\n\nLook for the editor's own error "
                    "message. Your unsaved work is still here.")
                return False
            return True
        elif ret == QMessageBox.StandardButton.Discard:
            return True
        else:  # Cancel
            return False

    @staticmethod
    def _divider_line():
        """Return a thin vertical separator line for toolbar rows."""
        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        line.setFixedWidth(2)
        return line

    # ── Live settings reload ─────────────────────────────────────────────
    def reload_settings(self):
        """Re-read ALL event editor settings and apply immediately.

        Called by the unified main window after the Settings dialog closes.
        Handles colors, tooltips, and anything else cached at import time.
        """
        # 1. Reload colors + tooltip flag from settings.ini
        _load_color_settings()

        # 2. Recolor every item in the current command list
        from PyQt6.QtGui import QBrush
        for i in range(self._cmd_list.count()):
            item = self._cmd_list.item(i)
            if item:
                cmd_tuple = item.data(Qt.ItemDataRole.UserRole)
                if cmd_tuple:
                    # Reset to default foreground, then re-apply category color
                    item.setForeground(QBrush())
                    _apply_cmd_color(item, cmd_tuple)

        # 3. Toggle tooltip visibility
        _apply_tooltip_visibility(self, _EVENT_TOOLTIPS_ENABLED)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        # ── Top bar: map selector ────────────────────────────────────────
        top = QHBoxLayout()
        top.addWidget(QLabel('Map:'))
        self.map_combo = QComboBox()
        self.map_combo.setEditable(True)
        self.map_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.map_combo.setMinimumWidth(320)
        self.map_combo.setEnabled(False)
        self.map_combo.lineEdit().setPlaceholderText(
            'Type any part of a map name\u2026')
        self.map_combo.setToolTip(_tt(
            'The map being edited.\n'
            'Type any part of a name to narrow the list, then press Enter or\n'
            'pick from the drop-down.'))
        # A stray scroll here would load a different map and lose your place,
        # so the wheel does nothing unless the list is actually open.
        self.map_combo.wheelEvent = lambda e: e.ignore()
        _map_completer = QCompleter(self.map_combo.model(), self.map_combo)
        _map_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        # Contains, not starts-with: nobody remembers which prefix a map got.
        _map_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        _map_completer.setCompletionMode(
            QCompleter.CompletionMode.PopupCompletion)
        self.map_combo.setCompleter(_map_completer)
        self.map_combo.activated.connect(self._on_map_combo_chosen)
        self.map_combo.lineEdit().returnPressed.connect(
            self._on_map_combo_entered)
        top.addWidget(self.map_combo)
        self.map_label = QLabel('No map loaded')
        self.map_label.setToolTip(_tt('Currently loaded map name'))
        top.addWidget(self.map_label, 1)
        root.addLayout(top)

        # ── Page control row (RMXP-style: page buttons at top) ───────────
        page_ctrl = QHBoxLayout()
        btn_add = QPushButton('New Page')
        btn_add.setToolTip(_tt('Add a new script page to this event.\nEach page can have its own conditions — the game runs the\nfirst page whose conditions are all met (top page = default).'))
        btn_add.clicked.connect(self._on_add_page)
        btn_rename = QPushButton('Rename')
        btn_rename.setToolTip(_tt('Rename the current page label\nAlso updates all goto/call references to the old name'))
        btn_rename.clicked.connect(self._on_rename_page)
        btn_del = QPushButton('Delete Page')
        btn_del.setToolTip(_tt('Delete the current page and all its commands'))
        btn_del.clicked.connect(self._on_del_page)
        btn_del_event = QPushButton('Delete Event')
        btn_del_event.setToolTip(_tt(
            'Delete this whole event from the map AND its script.\n'
            'Removes the object/sign/trigger from map.json and strips its\n'
            'script block(s) from scripts.inc on Save. Use this to get rid of\n'
            'an event entirely (Delete Page only removes one page).'))
        btn_del_event.clicked.connect(self._on_delete_event)
        self._btn_new_script = QPushButton('New Script ▾')
        self._btn_new_script.setToolTip(_tt(
            'Create a new script from a template'))
        self._btn_new_script.clicked.connect(self._on_new_npc_script)
        self._btn_add_map_script = QPushButton('Add Map Script')
        self._btn_add_map_script.setToolTip(_tt(
            'Give this map a script that runs on its own — no NPC to talk to\n'
            'and no tile to step on. Use it to set the map up before the\n'
            'player sees it: move people where the story needs them, hide\n'
            'someone who should not be there yet, change tiles.\n'
            'You choose when it runs (as the map loads, on arrival, once a\n'
            'variable reaches a value, and so on).'))
        self._btn_add_map_script.clicked.connect(self._on_add_map_script)
        btn_find_flag = QPushButton('Find Unused Flag')
        btn_find_flag.setToolTip(_tt('Scan project for the next available unused flag'))
        btn_find_flag.clicked.connect(self._on_find_unused_flag)
        self._btn_vars = QPushButton('Variables && Flags')
        self._btn_vars.setToolTip(_tt(
            'Name and reuse the game\'s variable and flag slots, like RPG\n'
            'Maker\'s Variables and Switches. Create new ones, or repurpose\n'
            'the vanilla ones you don\'t need — no file editing.'))
        self._btn_vars.clicked.connect(lambda: self._open_var_flag_manager())
        btn_find_script = QPushButton('Find Script')
        btn_find_script.setToolTip(_tt('Search for script labels across all maps (Ctrl+Shift+F)'))
        btn_find_script.clicked.connect(self._on_find_script)
        # None of the things this finds say anything in game — a trigger that
        # never fires, a scene that replays, a command missing a value. Without
        # one list, the only way to find them is to open every event and look.
        self._btn_problems = QPushButton('Problems')
        self._btn_problems.setToolTip(_tt(
            'Check every event on this map for things that will not work:\n'
            'a trigger that can never fire or never stops, a command missing\n'
            'a value the build needs, steps shared with another scene.'))
        self._btn_problems.clicked.connect(self._on_show_problems)
        self._btn_edit_raw = QPushButton('Edit Raw Code')
        self._btn_edit_raw.setToolTip(_tt(
            'Open this whole script as raw code in a pop-up.\n'
            'Edit the actual .inc text — script commands AND the message\n'
            'strings (including {COLOR}/{SHADOW} blocks you want to remove).\n'
            'Save applies your edits; Cancel discards them.'))
        self._btn_edit_raw.clicked.connect(self._on_edit_raw_code)
        self._btn_new_event = QPushButton('New Event ▾')
        self._btn_new_event.setToolTip(_tt(
            'Create a new event on this map — no Porymap needed.\n'
            'A walking trigger runs its script when the player steps on\n'
            'a tile you choose.'))
        self._btn_new_event.clicked.connect(self._on_new_event_menu)
        self._btn_dup_event = QPushButton('Duplicate Event')
        self._btn_dup_event.setToolTip(_tt(
            'Make a copy of this whole event — its map entry AND its\n'
            'script, under a new name of its own. The copy starts on the\n'
            'same tile; move it or change when it fires afterwards.\n'
            '(The Duplicate button below copies one command, not the '
            'event.)'))
        self._btn_dup_event.clicked.connect(self._on_duplicate_event)
        page_ctrl.addWidget(self._btn_new_event)
        page_ctrl.addWidget(self._btn_dup_event)
        page_ctrl.addWidget(self._divider_line())
        page_ctrl.addWidget(btn_add)
        page_ctrl.addWidget(btn_rename)
        page_ctrl.addWidget(btn_del)
        page_ctrl.addWidget(btn_del_event)
        page_ctrl.addWidget(self._divider_line())
        page_ctrl.addWidget(self._btn_new_script)
        page_ctrl.addWidget(self._btn_add_map_script)
        page_ctrl.addWidget(btn_find_flag)
        page_ctrl.addWidget(self._btn_vars)
        page_ctrl.addWidget(btn_find_script)
        page_ctrl.addWidget(self._btn_problems)
        page_ctrl.addWidget(self._btn_edit_raw)
        page_ctrl.addWidget(self._divider_line())
        self._btn_open_porymap = QPushButton('Open in Porymap')
        self._btn_open_porymap.setToolTip('Open the current map in Porymap (Ctrl+F7)')
        self._btn_open_porymap.clicked.connect(self._on_open_in_porymap)
        page_ctrl.addWidget(self._btn_open_porymap)
        page_ctrl.addStretch()
        self.btn_save = QPushButton('Save')
        self.btn_save.setToolTip(_tt('Save all changes to scripts.inc, text.inc, and map.json (Ctrl+S)'))
        self.btn_save.clicked.connect(self._on_save)
        page_ctrl.addWidget(self.btn_save)
        root.addLayout(page_ctrl)

        # ── Map-file repair banner ───────────────────────────────────────
        # Shown when this map's files carry known damage an older version
        # left behind (a NULL:: stub block, a text block duplicated between
        # scripts.inc and text.inc). Saving NEVER fixes these silently —
        # the user reads what is wrong here and chooses Repair themselves.
        self.repair_banner = QWidget()
        _rb = QHBoxLayout(self.repair_banner)
        _rb.setContentsMargins(4, 2, 4, 2)
        self.repair_lbl = QLabel('')
        self.repair_lbl.setWordWrap(True)
        self.repair_lbl.setStyleSheet('color:#ffb74d;font-size:11px;')
        _rb.addWidget(self.repair_lbl, 1)
        self._btn_repair = QPushButton('Repair…')
        self._btn_repair.setToolTip(_tt(
            'Remove the damaged blocks listed in this notice.\n'
            'Nothing else in the files is touched, and nothing happens\n'
            'until you confirm.'))
        self._btn_repair.clicked.connect(self._on_repair_script_issues)
        _rb.addWidget(self._btn_repair)
        self.repair_banner.hide()
        root.addWidget(self.repair_banner)

        # ── Page tabs (script labels as RMXP event pages) ────────────────
        self.page_tabs = QTabWidget()
        self.page_tabs.setTabPosition(QTabWidget.TabPosition.North)
        self.page_tabs.setUsesScrollButtons(True)
        self.page_tabs.setMaximumHeight(40)
        self.page_tabs.setToolTip(_tt(
            'Script pages. Page 1 is the default; add more pages with\n'
            'their own conditions to change what this event does as the\n'
            'story progresses. The game runs the first page whose\n'
            'conditions are all met.\n\n'
            'On an NPC or sign, drag a condition tab left or right to\n'
            'change which page is checked first. The default page stays\n'
            'pinned in the first slot — it is the fallback, checked last\n'
            'no matter what.'))
        self.page_tabs.currentChanged.connect(self._on_page_changed)
        # Drag-to-reorder (NPCs/signs only — _display_object turns it on
        # per event type). Qt emits tabMoved BEFORE currentChanged, so the
        # handler mirrors the move into the page data and fixes
        # _current_page_idx first; the currentChanged that follows then
        # flushes the live command list into the RIGHT page dict.
        # The default page is pinned: _on_page_tab_moved undoes any move
        # touching slot 0 while the default sits there (guarded by
        # _tab_move_reverting so the undo's own tabMoved is ignored), and
        # the press filter below stops that drag before it starts.
        self._tab_move_reverting = False
        self._default_tab_press_block = False
        self.page_tabs.tabBar().tabMoved.connect(self._on_page_tab_moved)
        self.page_tabs.tabBar().installEventFilter(self)
        root.addWidget(self.page_tabs)

        # ── Main splitter: properties (left) + commands (right) ──────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # ── Left: event selector + properties (RMXP left panel) ──────────
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)

        obj_row = QHBoxLayout()
        obj_row.addWidget(QLabel('Event:'))
        self.obj_combo = QComboBox()
        self.obj_combo.setToolTip(_tt('Select an event on this map to edit\nShows NPCs, triggers, signs, and map scripts'))
        self.obj_combo.wheelEvent = lambda e: e.ignore()
        self.obj_combo.currentIndexChanged.connect(self._on_object_changed)
        obj_row.addWidget(self.obj_combo, 1)
        ll.addLayout(obj_row)

        # ── Conditions GroupBox (RMXP-style — above Event Properties) ───
        self._conditions_box = QGroupBox('Conditions')
        self._conditions_box.setToolTip(_tt(
            'Set when this page activates — like RPG Maker event page conditions\n'
            'Flag and Variable are mutually exclusive (only one can be active)'))
        cond_layout = QVBoxLayout(self._conditions_box)
        cond_layout.setContentsMargins(8, 8, 8, 8)
        cond_layout.setSpacing(6)

        # ── "Active when" header (every page type) ──────────────────────
        # One bold sentence, in the same spot for every kind of event,
        # saying when the page on screen runs. For a walking trigger that
        # is the engine gate (the stacked coord event fires while the
        # counter variable equals its stage value) and the editable
        # "Fires while" row lives right under it — ONE place to edit the
        # gate, not a second copy off in Event Properties. For an NPC or
        # sign it is built from the page's own flag/variable conditions.
        self._stage_box = QWidget()
        _sgl = QVBoxLayout(self._stage_box)
        _sgl.setContentsMargins(0, 0, 0, 4)
        _sgl.setSpacing(4)
        self._stage_lbl = QLabel('')
        self._stage_lbl.setWordWrap(True)
        self._stage_lbl.setStyleSheet('font-weight: bold;')
        _sgl.addWidget(self._stage_lbl)

        # ── Gate editor (walking triggers only) ─────────────────────────
        # A trigger fires when the player steps on its tile AND its
        # variable equals its value. That pair decides whether the trigger
        # ever runs again, so it is the most important thing about a
        # trigger — and it used to be shown twice (here read-only, and
        # editable under Event Properties) with nothing saying the two
        # were the same thing. Now the editor sits directly under the
        # sentence it edits.
        #
        # The common mistake this protects against is a trigger on
        # VAR_TEMP_0. Temp variables reset on every map load, so the
        # condition is always true and the trigger fires on every single
        # step onto the tile — forever, re-running its script, and because
        # a running script hides the HUD (script.c
        # LockPlayerFieldControls) the HUD flashes each time.
        self.trigger_row = QWidget()
        trig_lay = QHBoxLayout(self.trigger_row)
        trig_lay.setContentsMargins(0, 0, 0, 0)
        trig_lay.addWidget(QLabel('Fires while:'))
        self.trigger_var_picker = ConstantPicker(ConstantsManager.VARS,
                                                 prefix='VAR_')
        self.trigger_var_picker.setToolTip(_tt(
            'The trigger only fires while this variable equals the value on '
            'the right.\n\n'
            'Avoid VAR_TEMP_*: temp variables reset every time the map loads, '
            'so the trigger fires again on every visit — set a lasting '
            'variable here and set it at the end of the scene so it stops.'))
        trig_lay.addWidget(self.trigger_var_picker, 1)
        trig_lay.addWidget(QLabel('equals'))
        self.trigger_val_combo = _make_value_combo('0')
        self.trigger_val_combo.setToolTip(_tt(
            'The trigger fires only while the variable holds this value.'))
        trig_lay.addWidget(self.trigger_val_combo)
        # The flag side has this shortcut in three places (top bar, Hide when
        # flag, Set Flag); the variable a trigger fires on had none, so
        # picking one meant scrolling thousands of names and hoping.
        self._btn_find_trigger_var = QPushButton('Find unused')
        self._btn_find_trigger_var.setMaximumWidth(92)
        self._btn_find_trigger_var.setToolTip(_tt(
            'Pick a lasting variable nothing else in the project uses.\n'
            'Never VAR_TEMP_*, plain numbered slots preferred over named '
            'ones.'))
        self._btn_find_trigger_var.clicked.connect(
            self._on_find_unused_trigger_var)
        trig_lay.addWidget(self._btn_find_trigger_var)
        _sgl.addWidget(self.trigger_row)
        self.trigger_warn_lbl = QLabel('')
        self.trigger_warn_lbl.setStyleSheet('color:#ffb74d;font-size:10px;')
        self.trigger_warn_lbl.setWordWrap(True)
        _sgl.addWidget(self.trigger_warn_lbl)
        self.trigger_var_picker.currentTextChanged.connect(
            self._update_trigger_warning)
        self.trigger_val_combo.currentTextChanged.connect(
            self._update_trigger_warning)
        # Live write-back: a stack shows a different stage value per page,
        # so waiting for the next full collect (which only happens when the
        # user switches EVENTS) would lose a value typed on page 2 the
        # moment they clicked page 1. Also marks the editor dirty — gate
        # edits used to leave the window-modified flag untouched entirely.
        self.trigger_var_picker.currentTextChanged.connect(
            self._on_trigger_gate_edited)
        self.trigger_val_combo.currentTextChanged.connect(
            self._on_trigger_gate_edited)

        # Plain-words footnote for the header: HOW the condition above is
        # checked (engine gate vs. talk-time branch), and for triggers the
        # difference between the gate and the extra conditions below it.
        self._cond_note_lbl = QLabel('')
        self._cond_note_lbl.setWordWrap(True)
        self._cond_note_lbl.setStyleSheet('color:#9aa0a6;font-size:10px;')
        self._cond_note_lbl.hide()
        _sgl.addWidget(self._cond_note_lbl)
        # Dead-page warning: a later condition page whose conditions are
        # provably covered by an earlier tab's can never run (pages are
        # checked in tab order, first match wins). Only shown when the
        # implication is certain — see eventide_utils.page_shadowed_by.
        self._page_shadow_lbl = QLabel('')
        self._page_shadow_lbl.setWordWrap(True)
        self._page_shadow_lbl.setStyleSheet(
            'color:#ffb74d;font-size:10px;')
        self._page_shadow_lbl.hide()
        _sgl.addWidget(self._page_shadow_lbl)
        self._stage_box.hide()
        cond_layout.addWidget(self._stage_box)

        # Flag/variable condition rows share one container so Raw Pages —
        # where the script is NOT parsed into pages and these controls
        # would silently do nothing — can hide them while the gate editor
        # above stays live (the gate is map.json data, always safe).
        self._cond_rows_box = QWidget()
        cond_rows_lay = QVBoxLayout(self._cond_rows_box)
        cond_rows_lay.setContentsMargins(0, 0, 0, 0)
        cond_rows_lay.setSpacing(6)
        cond_layout.addWidget(self._cond_rows_box)

        # Flag condition row — editable
        flag_row = QHBoxLayout()
        self._cond_flag_check = QCheckBox('Flag')
        self._cond_flag_check.setToolTip(_tt(
            'Enable a flag condition for this page\n'
            'The page activates when the chosen flag is ON or OFF'))
        self._cond_flag_check.toggled.connect(self._on_cond_flag_toggled)
        flag_row.addWidget(self._cond_flag_check)
        self._cond_flag_picker = QComboBox()
        self._cond_flag_picker.setEditable(True)
        self._cond_flag_picker.setMinimumWidth(120)
        self._cond_flag_picker.setToolTip(_tt('Choose which flag controls this page — type to search'))
        self._cond_flag_picker.wheelEvent = lambda e: e.ignore()
        self._cond_flag_picker.setEnabled(False)
        self._cond_flag_picker.currentTextChanged.connect(self._on_cond_changed)
        flag_row.addWidget(self._cond_flag_picker, 1)
        self._cond_flag_state = QComboBox()
        self._cond_flag_state.addItems(['is ON', 'is OFF'])
        self._cond_flag_state.setToolTip(_tt('Page activates when flag is ON or OFF'))
        self._cond_flag_state.wheelEvent = lambda e: e.ignore()
        self._cond_flag_state.setEnabled(False)
        self._cond_flag_state.currentIndexChanged.connect(self._on_cond_changed)
        flag_row.addWidget(self._cond_flag_state)
        self._btn_flag_manage = QPushButton('＋')
        self._btn_flag_manage.setFixedWidth(28)
        self._btn_flag_manage.setToolTip(_tt(
            'New / manage flags — name a new flag or reuse a vanilla one.'))
        self._btn_flag_manage.clicked.connect(
            lambda: self._open_var_flag_manager('flag', new=True))
        flag_row.addWidget(self._btn_flag_manage)
        cond_rows_lay.addLayout(flag_row)

        # Variable condition row — editable
        var_row = QHBoxLayout()
        self._cond_var_check = QCheckBox('Variable')
        self._cond_var_check.setToolTip(_tt(
            'Enable a variable condition for this page\n'
            'The page activates when the variable meets the comparison'))
        self._cond_var_check.toggled.connect(self._on_cond_var_toggled)
        var_row.addWidget(self._cond_var_check)
        self._cond_var_picker = QComboBox()
        self._cond_var_picker.setEditable(True)
        self._cond_var_picker.setMinimumWidth(120)
        self._cond_var_picker.setToolTip(_tt('Choose which variable controls this page — type to search'))
        self._cond_var_picker.wheelEvent = lambda e: e.ignore()
        self._cond_var_picker.setEnabled(False)
        self._cond_var_picker.currentTextChanged.connect(self._on_cond_changed)
        var_row.addWidget(self._cond_var_picker, 1)
        self._cond_var_op = QComboBox()
        # Order must stay eq/ne/lt/ge/le/gt — op_cmds and op_map
        # below read this combo by index.
        self._cond_var_op.addItems(['is exactly', 'is NOT',
                                    'is less than', 'is at least',
                                    'is at most', 'is more than'])
        self._cond_var_op.setToolTip(_tt('Comparison operator — how the variable is compared to the value'))
        self._cond_var_op.wheelEvent = lambda e: e.ignore()
        self._cond_var_op.setEnabled(False)
        self._cond_var_op.currentIndexChanged.connect(self._on_cond_changed)
        var_row.addWidget(self._cond_var_op)
        self._cond_var_val = QSpinBox()
        self._cond_var_val.setRange(0, 65535)
        self._cond_var_val.setToolTip(_tt('The value to compare the variable against (0–65535)'))
        self._cond_var_val.setEnabled(False)
        self._cond_var_val.valueChanged.connect(self._on_cond_changed)
        var_row.addWidget(self._cond_var_val)
        self._btn_var_manage = QPushButton('＋')
        self._btn_var_manage.setFixedWidth(28)
        self._btn_var_manage.setToolTip(_tt(
            'New / manage variables — name a new variable or reuse a vanilla '
            'one.'))
        self._btn_var_manage.clicked.connect(
            lambda: self._open_var_flag_manager('var', new=True))
        var_row.addWidget(self._btn_var_manage)
        cond_rows_lay.addLayout(var_row)

        # Additional ANDed conditions — the page also requires ALL of these on
        # top of the primary flag/variable above (RPG-Maker multi-condition page).
        self._extra_conditions: list = []
        extra_hdr = QHBoxLayout()
        _elbl = QLabel('Also require (all):')
        _elbl.setStyleSheet('color:#9aa0a6;font-size:11px;')
        extra_hdr.addWidget(_elbl)
        extra_hdr.addStretch()
        self._btn_add_cond = QPushButton('+ Add condition')
        self._btn_add_cond.setMaximumWidth(140)
        self._btn_add_cond.setToolTip(_tt(
            'Require another flag or variable on top of the one above.\n'
            'All conditions must be true for this page to run (AND).'))
        self._btn_add_cond.clicked.connect(self._on_add_extra_condition)
        extra_hdr.addWidget(self._btn_add_cond)
        cond_rows_lay.addLayout(extra_hdr)
        self._extra_cond_layout = QVBoxLayout()
        self._extra_cond_layout.setSpacing(2)
        self._extra_cond_layout.setContentsMargins(4, 0, 0, 0)
        cond_rows_lay.addLayout(self._extra_cond_layout)

        ll.addWidget(self._conditions_box)

        # ── After this page (walking triggers only) ─────────────────────
        # Progression is NOT a condition — Conditions answer "when does
        # this page run", this box answers "what happens once it has run".
        # Mixing the two in one box was exactly the confusion the split
        # fixes, so the selector lives in its own group below Conditions.
        self._after_box = QGroupBox('After this page')
        self._after_box.setToolTip(_tt(
            'What the story counter does once this page has run.\n'
            'This is progression, not a condition — it decides which page\n'
            '(if any) takes over next time the player steps here.'))
        _after_lay = QVBoxLayout(self._after_box)
        _after_lay.setContentsMargins(8, 8, 8, 8)
        _after_lay.setSpacing(4)
        self._after_combo = QComboBox()
        self._after_combo.setToolTip(_tt(
            'What happens once this page has run.\n'
            'Advance: the next page takes over from the next step-on.\n'
            'Run again: nothing changes — it fires every time.\n'
            'Never again: the counter moves past every page.\n'
            'Another event decides: this page leaves the counter alone;\n'
            'some other script or map script moves the story on.'))
        self._after_combo.wheelEvent = lambda e: e.ignore()
        self._after_combo.currentIndexChanged.connect(self._on_after_changed)
        _after_lay.addWidget(self._after_combo)
        self._stage_note_lbl = QLabel('')
        self._stage_note_lbl.setWordWrap(True)
        self._stage_note_lbl.setStyleSheet(
            'color:#d9a441;font-size:10px;')
        self._stage_note_lbl.hide()
        _after_lay.addWidget(self._stage_note_lbl)
        self._after_box.hide()
        ll.addWidget(self._after_box)

        # ── State Appearance (per-page NPC look / behaviour) ─────────────
        # A condition page can change how this NPC LOOKS and ACTS while that
        # story state is active — most importantly its movement (e.g. jump in
        # place until the player talks to them) and where it stands. Because an
        # NPC's own script only runs when talked to, these passive changes are
        # driven by the map's On Transition script, which EVENTide writes for
        # the user from what they set here. Only shown on condition pages; the
        # NPC's normal look lives in Event Properties below.
        self._appearance_box = QGroupBox('State Appearance (this page)')
        self._appearance_box.setToolTip(_tt(
            'Change how this NPC looks and acts while this page is active.\n'
            "Happens automatically when the player enters the map — they do\n"
            "NOT have to talk to the NPC. Leave a row unchecked to keep the\n"
            "NPC's normal look from Event Properties."))
        appr_layout = QVBoxLayout(self._appearance_box)
        appr_layout.setContentsMargins(8, 8, 8, 8)
        appr_layout.setSpacing(6)

        mv_row = QHBoxLayout()
        self._appr_move_check = QCheckBox('Movement')
        self._appr_move_check.setToolTip(_tt(
            'Give this NPC a different movement while this page is active\n'
            '(e.g. jump in place, or stand still).'))
        self._appr_move_check.toggled.connect(self._on_appearance_edited)
        mv_row.addWidget(self._appr_move_check)
        self._appr_move_combo = QComboBox()
        self._appr_move_combo.setEditable(True)
        self._appr_move_combo.setMinimumWidth(160)
        self._appr_move_combo.setToolTip(_tt('MOVEMENT_TYPE_* — type to search'))
        self._appr_move_combo.wheelEvent = lambda e: e.ignore()
        self._appr_move_combo.setEnabled(False)
        self._appr_move_combo.currentTextChanged.connect(self._on_appearance_edited)
        mv_row.addWidget(self._appr_move_combo, 1)
        appr_layout.addLayout(mv_row)

        pos_row = QHBoxLayout()
        self._appr_pos_check = QCheckBox('Position')
        self._appr_pos_check.setToolTip(_tt(
            'Move this NPC to a different tile while this page is active.'))
        self._appr_pos_check.toggled.connect(self._on_appearance_edited)
        pos_row.addWidget(self._appr_pos_check)
        pos_row.addWidget(QLabel('X'))
        self._appr_pos_x = QSpinBox()
        self._appr_pos_x.setRange(0, 1000)
        self._appr_pos_x.setEnabled(False)
        self._appr_pos_x.valueChanged.connect(self._on_appearance_edited)
        pos_row.addWidget(self._appr_pos_x)
        pos_row.addWidget(QLabel('Y'))
        self._appr_pos_y = QSpinBox()
        self._appr_pos_y.setRange(0, 1000)
        self._appr_pos_y.setEnabled(False)
        self._appr_pos_y.valueChanged.connect(self._on_appearance_edited)
        pos_row.addWidget(self._appr_pos_y)
        pos_row.addStretch()
        appr_layout.addLayout(pos_row)

        _appr_note = QLabel(
            'Applied automatically when the player enters the map — no talking '
            'needed.')
        _appr_note.setStyleSheet('color:#9aa0a6;font-size:11px;')
        _appr_note.setWordWrap(True)
        appr_layout.addWidget(_appr_note)

        self._appearance_box.hide()
        ll.addWidget(self._appearance_box)

        # Object properties
        props = QGroupBox('Event Properties')
        props.setToolTip(_tt('Properties of the currently selected event object'))
        pf = QFormLayout(props)
        # Rows were far enough apart that the sprite preview fell below the
        # fold on a normal window.
        pf.setVerticalSpacing(3)
        pf.setHorizontalSpacing(6)
        pf.setContentsMargins(8, 4, 8, 4)
        pf.setLabelAlignment(Qt.AlignmentFlag.AlignRight
                             | Qt.AlignmentFlag.AlignVCenter)
        self.gfx_combo = QComboBox()
        self.gfx_combo.setEditable(True)
        self.gfx_combo.setToolTip(_tt(
            'The sprite graphic for this NPC\n'
            'OBJ_EVENT_GFX constants — type to search'))
        self.gfx_combo.wheelEvent = lambda e: e.ignore()
        # It now shares its row with the preview and a Browse button, so it
        # needs a floor or a narrow panel squeezes it to nothing.
        self.gfx_combo.setMinimumWidth(150)
        self.gfx_combo.currentTextChanged.connect(self._on_gfx_changed)
        # Sprite preview sits IN this row, not at the bottom of the column:
        # the picture is the whole point of the field and it was the one thing
        # you had to scroll for.
        self.sprite_preview = SpritePreview()
        self.sprite_preview.setToolTip(_tt(
            'Animated preview of the selected NPC sprite'))

        # Short labels: these two sit side by side under the picker now,
        # and the tooltips carry the full wording.
        self._open_sprite_btn = QPushButton('Open PNG')
        self._open_sprite_btn.setToolTip(_tt(
            'Open the sprite PNG file in your file manager for manual editing'))
        self._open_sprite_btn.setStyleSheet(_SPRITE_BTN_SS)
        self._open_sprite_btn.clicked.connect(self._open_sprite_folder)

        self._open_ow_graphics_btn = QPushButton('OW Graphics')
        self._open_ow_graphics_btn.setToolTip(_tt(
            'Select this sprite in the Overworld Graphics editor tab'))
        self._open_ow_graphics_btn.setStyleSheet(_SPRITE_BTN_SS)
        self._open_ow_graphics_btn.clicked.connect(self._open_sprite_in_ow_tab)

        gfx_right = QVBoxLayout()
        gfx_right.setContentsMargins(0, 0, 0, 0)
        gfx_right.setSpacing(3)
        gfx_pick = QHBoxLayout()
        gfx_pick.setContentsMargins(0, 0, 0, 0)
        gfx_pick.addWidget(self.gfx_combo, 1)
        gfx_pick.addWidget(_make_browse_button(
            self.gfx_combo.currentText, self.gfx_combo.setCurrentText))
        gfx_right.addLayout(gfx_pick)
        gfx_btns = QHBoxLayout()
        gfx_btns.setContentsMargins(0, 0, 0, 0)
        gfx_btns.setSpacing(3)
        gfx_btns.addWidget(self._open_sprite_btn)
        gfx_btns.addWidget(self._open_ow_graphics_btn)
        gfx_right.addLayout(gfx_btns)

        gfx_row = QHBoxLayout()
        gfx_row.setContentsMargins(0, 0, 0, 0)
        gfx_row.setSpacing(6)
        gfx_row.addWidget(self.sprite_preview, 0,
                          Qt.AlignmentFlag.AlignTop)
        gfx_row.addLayout(gfx_right, 1)
        pf.addRow('Graphic:', gfx_row)

        self.obj_id_edit = QLineEdit()
        self.obj_id_edit.setPlaceholderText('a name, e.g. Jim (or leave blank)')
        self.obj_id_edit.setToolTip(_tt(
            'A NAME for this event so scripts can target it (applymovement,\n'
            'removeobject, etc.) — NOT a number. Type a plain word like "Jim";\n'
            'it becomes a LOCALID_<MAP>_<NAME> constant behind the scenes (shown\n'
            'below). Leave blank if nothing refers to this event by name.'))
        pf.addRow('ID:', self.obj_id_edit)
        self.obj_id_resolved_lbl = QLabel('')
        self.obj_id_resolved_lbl.setStyleSheet('color:#8a8a8a;font-size:10px;')
        self.obj_id_resolved_lbl.setWordWrap(True)
        pf.addRow('', self.obj_id_resolved_lbl)

        # The trigger gate ("Fires while") used to live here as a second
        # copy of the Conditions header's variable — the same activation
        # value shown in two unexplained places. It now lives once, in the
        # Conditions box under "Active when". (The old "Run once" tick box
        # lived here too; its job moved whole into the "After this page"
        # selector — "Never run again" is that behavior — in Phase 2.)
        self._set_trigger_row_visible(False)
        pos_row = QHBoxLayout()
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 999)
        self.x_spin.setToolTip(_tt('X position on the map (tiles from left edge)'))
        pos_row.addWidget(QLabel('X:')); pos_row.addWidget(self.x_spin)
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 999)
        self.y_spin.setToolTip(_tt('Y position on the map (tiles from top edge)'))
        pos_row.addWidget(QLabel('Y:')); pos_row.addWidget(self.y_spin)
        pf.addRow('Position:', pos_row)
        self.script_edit = QLineEdit()
        self.script_edit.setPlaceholderText('script label')
        self.script_edit.setToolTip(_tt(
            'The script label this event runs when activated\n'
            'This is the entry point label in scripts.inc\n'
            'Type a name here to give a scriptless event a script.'))
        self.script_edit.editingFinished.connect(self._on_script_edit_finished)
        pf.addRow('Script:', self.script_edit)

        self.movement_combo = QComboBox()
        self.movement_combo.setEditable(True)
        self.movement_combo.setToolTip(_tt(
            "How this NPC stands / idles by default (MOVEMENT_TYPE_*).\n"
            "IMPORTANT: 'None' fully freezes the sprite — with it, lock and\n"
            "faceplayer can't turn the NPC toward the player. For a normal\n"
            "talking NPC use Face Down, Look Around, or a Wander type."))
        self.movement_combo.wheelEvent = lambda e: e.ignore()
        self.movement_combo.currentTextChanged.connect(
            lambda: self._mark_dirty())
        pf.addRow('Movement:', self.movement_combo)
        # ── Visibility flag ─────────────────────────────────────────────
        # map.json's own `flag` field: while it is SET the engine does not
        # spawn this event at all. It is how a collected item ball stays gone and
        # a one-off NPC stays gone, and it is NOT the same as a flag a script
        # checks — this one hides the object itself. Porymap has always been
        # able to set it; EVENTide could not, which meant the project's own
        # documented item-ball workflow needed a trip to Porymap halfway through.
        flag_row = QHBoxLayout()
        flag_row.setContentsMargins(0, 0, 0, 0)
        self.obj_flag_combo = ConstantPicker(ConstantsManager.FLAGS,
                                             prefix='FLAG_')
        self.obj_flag_combo.setToolTip(_tt(
            "Hide this event once the flag is SET.\n"
            "The engine skips spawning it entirely — use it for an item ball\n"
            "already picked up, a gift already given, or an NPC who has left.\n"
            "Leave blank for an event that is always there.\n"
            "This is the OBJECT's own flag, not a flag your script checks."))
        self.obj_flag_combo.currentTextChanged.connect(lambda: self._mark_dirty())
        flag_row.addWidget(self.obj_flag_combo, 1)
        self._btn_obj_flag_find = QPushButton('Find unused')
        self._btn_obj_flag_find.setMaximumWidth(92)
        self._btn_obj_flag_find.setToolTip(_tt(
            'Pick the next flag nothing else in the project uses.'))
        self._btn_obj_flag_find.clicked.connect(self._on_pick_unused_object_flag)
        flag_row.addWidget(self._btn_obj_flag_find)
        self._btn_obj_flag_clear = QPushButton('✕')
        self._btn_obj_flag_clear.setMaximumWidth(28)
        self._btn_obj_flag_clear.setToolTip(_tt('Clear — always show this event'))
        self._btn_obj_flag_clear.clicked.connect(
            lambda: (self.obj_flag_combo.setEditText(''), self._mark_dirty()))
        flag_row.addWidget(self._btn_obj_flag_clear)
        pf.addRow('Hide when flag:', flag_row)

        self.elev_spin = QSpinBox()
        self.elev_spin.setRange(0, 15)
        self.elev_spin.setToolTip(_tt(
            'Height layer. 3 is normal ground level; 0 means "same level as\n'
            'whatever tile it stands on". Used for bridges and raised floors.'))
        self.elev_spin.valueChanged.connect(lambda: self._mark_dirty())
        pf.addRow('Elevation:', self.elev_spin)

        # A gentle inline warning when the selected type can't face the player.
        self.movement_warn_lbl = QLabel('')
        self.movement_warn_lbl.setStyleSheet(
            'color:#d9a441;font-size:10px;')
        self.movement_warn_lbl.setWordWrap(True)
        pf.addRow('', self.movement_warn_lbl)
        self.movement_combo.currentTextChanged.connect(
            self._update_movement_warning)

        # Same quiet style: Face Player + Release All leaves this NPC frozen.
        # Refreshed from _reindent_list, which every command edit runs.
        self.release_warn_lbl = QLabel('')
        self.release_warn_lbl.setStyleSheet(
            'color:#d9a441;font-size:10px;')
        self.release_warn_lbl.setWordWrap(True)
        pf.addRow('', self.release_warn_lbl)

        # Mark dirty when the user edits any property field
        self.obj_id_edit.textEdited.connect(
            lambda: (self._mark_dirty(), self._update_resolved_local_id()))
        self.x_spin.valueChanged.connect(lambda: self._mark_dirty())
        self.y_spin.valueChanged.connect(lambda: self._mark_dirty())
        self.script_edit.textEdited.connect(lambda: self._mark_dirty())
        self.gfx_combo.currentIndexChanged.connect(lambda: self._mark_dirty())
        ll.addWidget(props)

        # Cross-reference: scripts that modify this object's position
        self._xref_label = QLabel('')
        self._xref_label.setWordWrap(True)
        self._xref_label.setTextFormat(Qt.TextFormat.RichText)
        self._xref_label.setOpenExternalLinks(False)
        self._xref_label.setStyleSheet(
            'font-size: 11px; padding: 2px 4px;')
        self._xref_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction)
        self._xref_label.linkActivated.connect(self._on_xref_clicked)
        self._xref_label.hide()
        ll.addWidget(self._xref_label)

        # Shown for an event whose script EVENTide cannot re-render exactly
        # as written (an unusual hand-written shape). While untouched it is
        # preserved byte-for-byte; this says, BEFORE the user edits, that an
        # edit will rewrite the script's structure.
        self.fragile_warn_lbl = QLabel('')
        self.fragile_warn_lbl.setStyleSheet(
            'color:#ffb74d;font-size:11px;padding:2px 4px;')
        self.fragile_warn_lbl.setWordWrap(True)
        self.fragile_warn_lbl.hide()
        ll.addWidget(self.fragile_warn_lbl)

        # Shown when this event's script is also used by other events on
        # the map — an edit here changes all of them (Phase 3).
        self.shared_info_lbl = QLabel('')
        self.shared_info_lbl.setStyleSheet(
            'color:#d9a441;font-size:11px;padding:2px 4px;')
        self.shared_info_lbl.setWordWrap(True)
        self.shared_info_lbl.hide()
        ll.addWidget(self.shared_info_lbl)

        # Related walking triggers (Phase 4 — recognition and navigation
        # only, never merging): other tiles that start the same scene, with
        # click-through links to inspect them.
        self.related_info_lbl = QLabel('')
        self.related_info_lbl.setWordWrap(True)
        self.related_info_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.related_info_lbl.setStyleSheet(
            'font-size:11px;padding:2px 4px;')
        self.related_info_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextBrowserInteraction)
        self.related_info_lbl.linkActivated.connect(self._on_related_clicked)
        self.related_info_lbl.hide()
        ll.addWidget(self.related_info_lbl)

        ll.addStretch()
        # Wrap the properties column in a scroll area so it NEVER squishes its
        # contents (Conditions + State Appearance + Event Properties can exceed
        # the window height on a condition page — without this the Event
        # Properties form rows compress until they overlap and become unusable).
        left_scroll = _ContentWidthScrollArea()
        left_scroll.setObjectName('event_left_scroll')
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_scroll.setWidget(left)
        # No setMinimumWidth here: an explicit minimum OVERRIDES the
        # content-tracking minimumSizeHint above, which is exactly how the
        # panel got squished to a fixed 360px while its rows needed more
        # (2026-11-25 regression; the same panel squished vertically in July
        # 2026, which the scroll area itself fixed).
        splitter.addWidget(left_scroll)

        # ── Right: RMXP-style command list (primary area) ────────────────
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.addWidget(QLabel('List of Event Commands:'))

        # ── Inline search bar (Ctrl+F) ─────────────────────────────────
        self._search_bar = QWidget()
        sb_layout = QHBoxLayout(self._search_bar)
        sb_layout.setContentsMargins(0, 0, 0, 2)
        sb_layout.addWidget(QLabel('Find:'))
        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText('Search commands... (Ctrl+F)')
        self._search_edit.textChanged.connect(self._on_search_commands)
        self._search_edit.returnPressed.connect(self._on_search_next)
        sb_layout.addWidget(self._search_edit, 1)
        btn_next = QPushButton('Next')
        btn_next.setToolTip(_tt('Jump to next matching command (Enter)'))
        btn_next.clicked.connect(self._on_search_next)
        btn_next.setMaximumWidth(50)
        sb_layout.addWidget(btn_next)
        btn_prev = QPushButton('Prev')
        btn_prev.setToolTip(_tt('Jump to previous matching command'))
        btn_prev.clicked.connect(self._on_search_prev)
        btn_prev.setMaximumWidth(50)
        sb_layout.addWidget(btn_prev)
        self._search_count_lbl = QLabel('')
        self._search_count_lbl.setToolTip(_tt('Number of commands matching the search'))
        sb_layout.addWidget(self._search_count_lbl)
        btn_close_search = QPushButton('×')
        btn_close_search.setToolTip(_tt('Close search bar (Esc)'))
        btn_close_search.setMaximumWidth(24)
        btn_close_search.clicked.connect(self._close_search)
        sb_layout.addWidget(btn_close_search)
        self._search_bar.hide()
        rl.addWidget(self._search_bar)

        # Ctrl+F shortcut (in-page search)
        from PyQt6.QtGui import QShortcut, QKeySequence
        find_shortcut = QShortcut(QKeySequence('Ctrl+F'), self)
        find_shortcut.activated.connect(self._toggle_search)
        # Ctrl+Shift+F shortcut (project-wide script search)
        # The command list is a list; it should behave like one. These are
        # scoped to this tab so they cannot fire while another tab has focus.
        for keys, slot in (
                # StandardKey.Delete only -- registering 'Del' as well makes
                # Qt call the pair ambiguous and fire NEITHER.
                (QKeySequence.StandardKey.Delete, self._on_del_command),
                ('Ctrl+C', self._on_copy),
                ('Ctrl+X', self._on_cut),
                ('Ctrl+V', self._on_paste),
                ('Ctrl+D', self._on_duplicate),
                ('Ctrl+Z', self._on_undo),
                ('Ctrl+Shift+Z', self._on_redo),
                ('Ctrl+Y', self._on_redo),
                ('Alt+Up', self._on_move_up),
                ('Alt+Down', self._on_move_down)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

        find_script_shortcut = QShortcut(QKeySequence('Ctrl+Shift+F'), self)
        find_script_shortcut.activated.connect(self._on_find_script)

        self._cmd_list = ReorderableListWidget()
        self._cmd_list.setToolTip(_tt(
            'Script commands for this event page\n'
            'Double-click to edit • Right-click for context menu • Drag to reorder'))
        # Ctrl-click and Shift-click to pick several commands. Delete, Copy
        # and Cut all act on the whole selection.
        self._cmd_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection)
        self._cmd_list.setWordWrap(True)
        self._cmd_list.itemDoubleClicked.connect(self._on_edit_command)
        self._cmd_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._cmd_list.customContextMenuRequested.connect(self._on_cmd_context_menu)
        self._cmd_list.rows_move_requested.connect(
            self._on_rows_move_requested)
        self._cmd_list.setObjectName('cmdList')
        self._cmd_list.setStyleSheet(
            '#cmdList { font-size: 12px; }'
            '#cmdList::item { padding: 2px 4px; }'
            '#cmdList::item:selected { background: #3498db; color: white; }'
            '#cmdList::item:hover { background: palette(midlight); }')
        rl.addWidget(self._cmd_list, 1)

        # Command action buttons
        cmd_btns = QHBoxLayout()
        self.btn_add_cmd = QPushButton('Add Command')
        self.btn_add_cmd.setToolTip(_tt('Insert a new command at the selected position\nOpens the command selector with all available script commands'))
        self.btn_add_cmd.clicked.connect(self._on_add_command)
        cmd_btns.addWidget(self.btn_add_cmd)
        self.btn_insert_template = QPushButton('Insert Template ▾')
        self.btn_insert_template.setToolTip(_tt(
            'Insert one of My Templates below the selected command.\n'
            'Only adds its commands — the rest of this script, its other\n'
            'pages and the event settings are left as they are.'))
        self.btn_insert_template.clicked.connect(self._on_insert_template_button)
        cmd_btns.addWidget(self.btn_insert_template)
        self.btn_del_cmd = QPushButton('Delete')
        self.btn_del_cmd.setToolTip(_tt('Delete the selected command from the list'))
        self.btn_del_cmd.clicked.connect(self._on_del_command)
        cmd_btns.addWidget(self.btn_del_cmd)
        self.btn_move_up = QPushButton('▲ Up')
        self.btn_move_up.setToolTip(_tt('Move the selected command up one position'))
        self.btn_move_up.clicked.connect(self._on_move_up)
        self.btn_move_up.setMaximumWidth(60)
        cmd_btns.addWidget(self.btn_move_up)
        self.btn_move_down = QPushButton('▼ Down')
        self.btn_move_down.setToolTip(_tt('Move the selected command down one position'))
        self.btn_move_down.clicked.connect(self._on_move_down)
        self.btn_move_down.setMaximumWidth(60)
        cmd_btns.addWidget(self.btn_move_down)
        self.btn_duplicate = QPushButton('Duplicate')
        self.btn_duplicate.setToolTip(_tt('Create a copy of the selected command below it'))
        self.btn_duplicate.clicked.connect(self._on_duplicate)
        cmd_btns.addWidget(self.btn_duplicate)
        self.btn_goto = QPushButton('Go To →')
        self.btn_goto.setToolTip(_tt(
            'Follow a goto/call/trainerbattle target to its script'))
        self.btn_goto.clicked.connect(self._on_goto_target)
        cmd_btns.addWidget(self.btn_goto)
        cmd_btns.addStretch()
        rl.addLayout(cmd_btns)

        # Second row: copy/cut/paste
        cmd_btns2 = QHBoxLayout()
        btn_copy = QPushButton('Copy')
        btn_copy.setToolTip(_tt('Copy the selected command to the clipboard'))
        btn_copy.clicked.connect(self._on_copy)
        cmd_btns2.addWidget(btn_copy)
        btn_cut = QPushButton('Cut')
        btn_cut.setToolTip(_tt('Cut the selected command (copy and delete)'))
        btn_cut.clicked.connect(self._on_cut)
        cmd_btns2.addWidget(btn_cut)
        btn_paste = QPushButton('Paste')
        btn_paste.setToolTip(_tt(
            'Paste below the selection.\n'
            'Script text on the clipboard is parsed into commands — copy lines\n'
            'out of a .inc file, a wiki or another map and paste them straight\n'
            'in. Otherwise pastes the command you last copied here.'))
        btn_paste.clicked.connect(self._on_paste)
        cmd_btns2.addWidget(btn_paste)
        btn_copy_script = QPushButton('Copy as Script')
        btn_copy_script.setToolTip(_tt(
            'Copy this event as real .inc text — exactly what Save would\n'
            'write. Paste it into a file, a wiki, or another event.'))
        btn_copy_script.clicked.connect(self._on_copy_script)
        cmd_btns2.addWidget(btn_copy_script)
        btn_open_file = QPushButton('Open .inc')
        btn_open_file.setToolTip(_tt(
            "Open this map's scripts.inc in your usual editor.\n"
            'Warns first if you have unsaved changes, since the file on disk\n'
            'would not show them yet.'))
        btn_open_file.clicked.connect(self._on_open_script_file)
        cmd_btns2.addWidget(btn_open_file)
        btn_find = QPushButton('Find (Ctrl+F)')
        btn_find.setToolTip(_tt('Search within the current command list\nHighlights matching commands with Next/Prev navigation'))
        btn_find.clicked.connect(self._toggle_search)
        cmd_btns2.addWidget(btn_find)
        cmd_btns2.addStretch()
        rl.addLayout(cmd_btns2)

        # ── Hidden Item panel (shown instead of commands for hidden_item) ──
        self._hidden_item_panel = _HiddenItemPanel()
        self._hidden_item_panel.changed.connect(self._on_hidden_item_changed)
        self._hidden_item_panel.btn_delete.clicked.connect(
            self._delete_hidden_item)

        # ── Raw Page panel (shown instead of commands for scripts the ──
        # page pipeline cannot reproduce without changing their layout).
        # The script is preserved exactly as written; this shows it.
        self._raw_panel = QWidget()
        _rl = QVBoxLayout(self._raw_panel)
        _rl.setContentsMargins(4, 4, 4, 4)
        _rl.setSpacing(6)
        self._raw_explain = QLabel(self._RAW_EXPLAIN_TEXT)
        self._raw_explain.setWordWrap(True)
        self._raw_explain.setStyleSheet(
            'color:#ffb74d;font-size:11px;padding:2px 4px;')
        _rl.addWidget(self._raw_explain)
        self._raw_view = QPlainTextEdit()
        self._raw_view.setReadOnly(True)
        _mono = self._raw_view.font()
        _mono.setFamily('Consolas')
        self._raw_view.setFont(_mono)
        self._raw_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        _rl.addWidget(self._raw_view, 1)
        _raw_btn_row = QHBoxLayout()
        self._btn_raw_edit = QPushButton('Edit Raw Code…')
        self._btn_raw_edit.setToolTip(_tt(
            'Edit this script as text. The editor checks that the result '
            'still parses before applying anything, and your exact text — '
            'formatting and comments included — is what gets saved.'))
        self._btn_raw_edit.clicked.connect(self._on_edit_raw_code)
        _raw_btn_row.addWidget(self._btn_raw_edit)
        _raw_btn_row.addStretch()
        _rl.addLayout(_raw_btn_row)

        # Stack: 0 = command list, 1 = hidden item editor, 2 = raw page
        self._right_stack = QStackedWidget()
        self._right_stack.addWidget(right)
        self._right_stack.addWidget(self._hidden_item_panel)
        self._right_stack.addWidget(self._raw_panel)

        splitter.addWidget(self._right_stack)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)

        # The mouse wheel must never change a value. CLAUDE.md states this for
        # every spin box and dropdown in the project, and this tab was the one
        # place that imported the guard and then only used it on the command
        # dialog — the Event Properties panel itself was bare.
        #
        # What that cost (2026-11-25): the user scrolls this panel with a
        # two-finger gesture over Chrome Remote Desktop. The cursor passing
        # across the X box silently stepped the NPC's position and marked the
        # map dirty, so every map came up with unsaved changes it had never
        # been given. The reported symptom was the warning; the real damage was
        # that characters were being moved on maps nobody had edited.
        install_scroll_guard_recursive(self)

    def _guard_new_widgets(self) -> None:
        """Re-guard after widgets are built that did not exist at start-up.

        `install_scroll_guard_recursive` is a snapshot of the tree it is given.
        Page tabs, condition rows and parameter widgets are created as events
        are opened, so each arrives unguarded. Re-running is explicitly safe —
        one shared filter, re-installing is a no-op in effect.
        """
        try:
            install_scroll_guard_recursive(self)
        except Exception:
            # A guard that cannot install must not stop a map from opening.
            pass

    # ─────────────────────────────────────────────────────────────────────
    # Project loading
    # ─────────────────────────────────────────────────────────────────────

    def load_project(self, project_info: dict):
        self.project_info = project_info
        self._root_dir = Path(project_info.get('dir', ''))
        # The free-flag scan is memoised per project; opening or reloading one
        # must not reuse the previous tree's answer.
        var_flag_manager.invalidate_cache()

        # Load all constants via ConstantsManager
        try:
            ConstantsManager.load(str(self._root_dir))
        except Exception as e:
            self._mw.log_message(f'Event Editor: constants load error: {e}')

        # Also load the old module-level constants for the script parser
        from eventide.backend.eventide_utils import load_project_constants
        try:
            load_project_constants(str(self._root_dir))
        except Exception:
            pass

        # GFX combo
        self._refresh_gfx_combo()

        self._populate_map_combo()

        # If a map was already open, reload it from disk to pick up any
        # on-disk changes and discard unsaved in-memory edits.
        if self._map_dir and self._map_dir.is_dir():
            try:
                self._load_map(self._map_dir)
            except Exception as e:
                self._mw.log_message(f'Event Editor: map reload error: {e}')
                self.map_label.setText('No map loaded')
        else:
            self.map_label.setText('No map loaded')

        # Build project-wide script label index
        from eventide.backend.script_index import ScriptIndex
        self._script_index = ScriptIndex()
        n_labels = self._script_index.build_index(self._root_dir)

        counts = (f'{len(ConstantsManager.ITEMS)} items, '
                  f'{len(ConstantsManager.SPECIES)} species, '
                  f'{len(ConstantsManager.MOVES)} moves, '
                  f'{len(ConstantsManager.FLAGS)} flags, '
                  f'{len(ConstantsManager.TRAINERS)} trainers, '
                  f'{n_labels} script labels')
        self._mw.log_message(f'Event Editor: ready ({counts})')

    def _refresh_gfx_combo(self) -> None:
        """Repopulate the graphics dropdown from ConstantsManager.

        Called during load_project and whenever new OW sprites are added
        so the event editor immediately sees new OBJ_EVENT_GFX_ constants.
        """
        prev = self.gfx_combo.currentText()
        # Block signals during repopulation — changing the combo index
        # fires currentIndexChanged → _mark_dirty, which falsely marks
        # EVENTide as having unsaved changes.
        self.gfx_combo.blockSignals(True)
        self.gfx_combo.clear()
        for gfx_const in sorted(ConstantsManager.OBJECT_GFX):
            self.gfx_combo.addItem(gfx_const)
        # Restore previous selection if it still exists
        if prev:
            idx = self.gfx_combo.findText(prev)
            if idx >= 0:
                self.gfx_combo.setCurrentIndex(idx)
        self.gfx_combo.blockSignals(False)

    def refresh_gfx_constants(self) -> None:
        """Public method for cross-tab refresh of GFX constants.

        Called by the unified main window when the Overworld editor adds
        new sprites. Re-reads ConstantsManager and repopulates the combo.
        """
        self._refresh_gfx_combo()

    # ─────────────────────────────────────────────────────────────────────
    # Map loading
    # ─────────────────────────────────────────────────────────────────────

    def _map_names(self) -> list:
        """Every map folder that actually holds a map.json, sorted."""
        if not self._root_dir:
            return []
        maps_dir = self._root_dir / 'data' / 'maps'
        if not maps_dir.is_dir():
            return []
        return sorted(name for name in os.listdir(maps_dir)
                      if (maps_dir / name / 'map.json').is_file())

    def _populate_map_combo(self):
        """Fill the toolbar's map box, keeping whatever is open selected."""
        names = self._map_names()
        self.map_combo.blockSignals(True)
        self.map_combo.clear()
        self.map_combo.addItems(names)
        self.map_combo.blockSignals(False)
        self._sync_map_combo()
        self.map_combo.setEnabled(bool(names))

    def _sync_map_combo(self):
        """Point the box at the map that is actually open.

        Called after a load and after a cancelled switch, because a box
        showing a map you are not editing is worse than no box at all.
        """
        self.map_combo.blockSignals(True)
        current = self._map_dir.name if self._map_dir else ''
        idx = self.map_combo.findText(current) if current else -1
        self.map_combo.setCurrentIndex(idx)
        if idx < 0:
            self.map_combo.setEditText('')
        self.map_combo.blockSignals(False)

    def _on_map_combo_chosen(self, index: int):
        """A map was picked from the drop-down."""
        if index >= 0:
            self._open_map_named(self.map_combo.itemText(index))

    def _on_map_combo_entered(self):
        """Enter pressed in the box — take the first map that matches."""
        text = self.map_combo.currentText().strip()
        if not text:
            return
        idx = self.map_combo.findText(text, Qt.MatchFlag.MatchFixedString)
        if idx < 0:
            # Half a name is enough; the completer shows what will be taken.
            lowered = text.lower()
            for i in range(self.map_combo.count()):
                if lowered in self.map_combo.itemText(i).lower():
                    idx = i
                    break
        if idx < 0:
            QMessageBox.information(
                self, 'Open Map', f'No map name contains "{text}".')
            self._sync_map_combo()
            return
        self._open_map_named(self.map_combo.itemText(idx))

    def _open_map_named(self, name: str):
        """Load a map by folder name, honouring the unsaved-changes guard."""
        if not name or not self._root_dir:
            return
        if self._map_dir and name == self._map_dir.name:
            return  # already open; don't reload over unsaved edits
        if not self._check_unsaved_before_map_switch():
            self._sync_map_combo()   # cancelled — the box must not lie
            return
        map_dir = self._root_dir / 'data' / 'maps' / name
        if not (map_dir / 'map.json').is_file():
            QMessageBox.warning(self, 'Open Map',
                                f'{name} has no map.json.')
            self._sync_map_combo()
            return
        self._load_map(map_dir)

    def open_map_and_select(self, map_name: str, local_id: str = '',
                            trainer_const: str = '',
                            text_label: str = '', mart_label: str = ''):
        """Public API: load a map and optionally select an NPC or find a trainer.

        Called by the unified window for cross-editor navigation.
        *map_name*: folder name like "PalletTown"
        *local_id*: object local_id to select (e.g. "LOCALID_PALLET_FAT_MAN")
        *trainer_const*: trainer constant to find (e.g. "TRAINER_HIKER_FATBOY")
        *text_label*: text constant to find (e.g. "PalletTown_Text_CanStoreItemsAndMonsInPC")
                      — searches every NPC's full command tree for a msgbox
                      referencing this text, regardless of script chain depth.
        *mart_label*: shop item-list label (e.g. "ViridianCity_Mart_Items") —
                      selects the NPC whose script opens that mart via a
                      `pokemart <label>` command.
        """
        if not self._root_dir:
            return
        map_dir = self._root_dir / 'data' / 'maps' / map_name
        if not (map_dir / 'map.json').is_file():
            return
        self._load_map(map_dir)

        # Try to select by local_id first
        if local_id:
            for i, obj in enumerate(self._objects):
                if obj.get('local_id') == local_id:
                    self.obj_combo.setCurrentIndex(i)
                    return

        # Try to find NPC whose script tree contains a msgbox with this text
        if text_label:
            for i, obj in enumerate(self._objects):
                for page in obj.get('_pages', []):
                    for cmd in page.get('commands', []):
                        if not cmd or len(cmd) < 2:
                            continue
                        if cmd[0] in ('msgbox', 'message'):
                            # Args may be separate elements or comma-joined
                            args = ' '.join(str(a) for a in cmd[1:])
                            if text_label in args:
                                self.obj_combo.setCurrentIndex(i)
                                return

        # Try to find NPC with trainerbattle referencing this trainer constant
        if trainer_const:
            for i, obj in enumerate(self._objects):
                for page in obj.get('_pages', []):
                    for cmd in page.get('commands', []):
                        if (cmd and len(cmd) >= 2 and
                            'trainerbattle' in cmd[0] and
                            trainer_const in cmd[1]):
                            self.obj_combo.setCurrentIndex(i)
                            return

        # Try to find the NPC whose script opens this shop (pokemart <label>)
        if mart_label:
            for i, obj in enumerate(self._objects):
                for page in obj.get('_pages', []):
                    for cmd in page.get('commands', []):
                        if not cmd or len(cmd) < 2 or cmd[0] != 'pokemart':
                            continue
                        arg = str(cmd[1]).strip().split()
                        if arg and arg[0] == mart_label:
                            self.obj_combo.setCurrentIndex(i)
                            return

    def _resolve_external_texts(self):
        """Load dialogue this map SHOWS but does not OWN, and remember where.

        ``parse_all_texts`` reads this map's ``text.inc`` and
        ``data/text/*.inc`` — nothing else. But a shared script prints text
        belonging to whichever map happened to define it: every PC in the
        game shows ``OneIsland_PokemonCenter_1F_Text_UsualPCServicesUnavailable``,
        which lives in One Island's ``text.inc``. On any other map that label
        resolved to nothing, so the command list showed the bare symbol where
        the words should be, and an edit to it was silently dropped on save
        because the label is not one of ``_local_text_labels``.

        Mirrors ``_resolve_external_scripts``: record the owning file and a
        baseline of the text as read, so ``_save_external_texts`` can write
        back the ones the user actually changed and leave the rest alone.
        """
        if not self._root_dir:
            return
        from eventide.backend.eventide_utils import (
            find_text_definitions, parse_text_inc, _strip_braille_prefix,
        )

        def _message_labels(cmds):
            for cmd in cmds or ():
                if (cmd and cmd[0] == 'message' and len(cmd) > 1
                        and cmd[1] and not (len(cmd) > 2 and cmd[2])):
                    yield str(cmd[1]).strip()

        def _walk(value):
            """Every command list inside *value*, whatever shape it is.

            `_all_scripts` holds label -> list of command tuples, while
            `_pages` holds label -> list of PAGE DICTS, each with its own
            'commands'. Treating the second as the first reads a dict as a
            tuple.
            """
            if isinstance(value, dict):
                yield from _walk(value.get('commands'))
                return
            if not isinstance(value, list):
                return
            pages = [v for v in value if isinstance(v, dict)]
            if pages:
                for v in pages:
                    yield from _walk(v)
            else:
                yield value

        def _command_lists():
            for cmds in list(self._all_scripts.values()):
                yield from _walk(cmds)
            for page in list(self._pages.values()):
                yield from _walk(page)

        wanted = set()
        for cmds in _command_lists():
            wanted.update(_message_labels(cmds))
        wanted -= set(self._texts.keys())
        if not wanted:
            return

        by_file: dict = {}
        for label, src in find_text_definitions(self._root_dir, wanted).items():
            by_file.setdefault(src, []).append(label)
        for src, labels in by_file.items():
            block = parse_text_inc(src)
            for label in labels:
                if label not in block:
                    continue
                self._texts[label] = block[label]
                self._external_text_files[label] = src
                self._external_text_baseline[label] = block[label]
            self._remember_disk_state(src)

        # The text is baked into each command tuple when the script is parsed
        # (`texts.get(label, '')`), so the tuples built before this ran still
        # carry an empty string. Fill those in, or the list still shows the
        # symbol. Only empty ones are touched — a command that already has
        # its words keeps them.
        for cmds in _command_lists():
            for i, cmd in enumerate(cmds):
                if (cmd and cmd[0] == 'message' and len(cmd) > 2
                        and not cmd[2] and cmd[1] in self._texts):
                    fixed = list(cmd)
                    fixed[2] = _strip_braille_prefix(self._texts[cmd[1]])
                    cmds[i] = tuple(fixed)

    def _resolve_external_scripts(self, missing: set[str]):
        """Search every OTHER script file for missing labels.

        Overworld item ball scripts, shared trainer scripts, etc. live in
        data/scripts/*.inc instead of the map's own scripts.inc.  Common
        scripts (nurse, union room, etc.) may also live in
        data/event_scripts.s.  And a map may simply point an event at a
        script that ANOTHER MAP's scripts.inc defines.  This method searches
        all three, in that order, and adds found scripts to
        self._all_scripts so the Event Editor can display them.

        Found labels are tracked in ``_external_script_labels`` so the save
        logic knows not to write them into the map's scripts.inc.

        Two things are recorded alongside the commands, both for
        ``_save_external_scripts``:

        * ``_external_hidden_lines`` — the blank lines and ``@`` comments
          inside each block, positioned the same way ``parse_scripts_inc``
          records them. Without these the save path rewrote shared files with
          every comment stripped out.
        * ``_external_baseline`` — the commands exactly as they were read, so
          the save path can tell an untouched shared script from an edited one
          and leave the untouched ones alone.
        """
        from eventide.backend.eventide_utils import _parse_script_lines

        found = 0
        label_re = re.compile(r'^([A-Za-z0-9_]+)::')

        # Build list of files to search:
        # 1) All .inc files in data/scripts/
        # 2) data/event_scripts.s (common shared scripts)
        search_files: list[Path] = []

        shared_dir = self._root_dir / 'data' / 'scripts'
        if shared_dir.is_dir():
            for f in shared_dir.iterdir():
                if f.suffix == '.inc' and f.is_file():
                    search_files.append(f)

        event_scripts_s = self._root_dir / 'data' / 'event_scripts.s'
        if event_scripts_s.is_file():
            search_files.append(event_scripts_s)

        # 3) Every OTHER map's own scripts.inc, searched last so a label a
        #    shared file defines is still found there first. A map row may
        #    name a script another map owns: the three bike signs outside
        #    the Cerulean bike shop, every Trainer Tower floor, a shop that
        #    reuses another shop's clerk. `_label_defined_in_project`
        #    always counted those files, so such a script was never
        #    "missing" (Save must not define it again), but nothing LOADED
        #    it either: the event became a Raw Page with no text in it and
        #    "Nothing to edit" behind its Edit Raw Code button. In vanilla
        #    FireRed that was 44 events.
        maps_dir = self._root_dir / 'data' / 'maps'
        own_map = self._map_dir.name if self._map_dir else ''
        if maps_dir.is_dir():
            for other in sorted(maps_dir.iterdir()):
                if other.name == own_map:
                    continue
                other_inc = other / 'scripts.inc'
                if other_inc.is_file():
                    search_files.append(other_inc)

        for src_file in search_files:
            if not missing:
                break  # found everything

            try:
                text = src_file.read_text(encoding='utf-8')
            except Exception:
                continue

            # Quick check: does any missing label appear in this file?
            if not any(lbl in text for lbl in missing):
                continue

            # Parse label blocks from this file
            current_label = None
            current_lines: list[str] = []
            hidden_buf: list[tuple[int, str]] = []

            def _adopt(label, lines, hidden):
                """Record one resolved external label."""
                cmds = _parse_script_lines(lines, self._texts)
                self._all_scripts[label] = cmds
                self._external_script_labels.add(label)
                self._external_script_files[label] = src_file
                self._external_hidden_lines[label] = list(hidden)
                # Shared files are written back by _save_external_scripts, so
                # they need the same protection as the map's own files.
                self._remember_disk_state(src_file)
                # Deep-copy the baseline: _all_scripts[label] is handed around
                # live, so a shallow alias would compare equal to itself and
                # every shared script would look untouched.
                self._external_baseline[label] = [tuple(c) for c in cmds]
                missing.discard(label)

            for line in text.splitlines():
                m = label_re.match(line.strip())
                if m:
                    # Flush previous label
                    if current_label and current_label in missing:
                        _adopt(current_label, current_lines, hidden_buf)
                        found += 1
                    current_label = m.group(1)
                    current_lines = []
                    hidden_buf = []
                    continue
                stripped = line.strip()
                if not current_label:
                    continue
                if stripped and not stripped.startswith('@'):
                    current_lines.append(line)
                else:
                    # Blank line or comment — remember WHERE it sat so the
                    # save path can put it back between the same commands.
                    hidden_buf.append((len(current_lines), line))

            # Flush final label
            if current_label and current_label in missing:
                _adopt(current_label, current_lines, hidden_buf)
                found += 1

        if found:
            self._mw.log_message(
                f'Event Editor: resolved {found} external script(s) '
                f'from shared files and other maps')

    def _load_map(self, map_dir: Path):
        # Reset current selection index BEFORE rebuilding _objects.
        # Without this, _collect_current() (called from _on_object_changed)
        # can corrupt new map data by writing stale UI values from the
        # previous map into the new _objects list at the old index.
        # Remember where the user was BEFORE the list is torn down, so an
        # external save (Porymap, a git pull, the repair tool) puts them back
        # on the same event and page instead of bouncing to the first NPC.
        # Captured here because _current_obj_idx is about to be reset.
        #
        # Only for a RELOAD OF THE SAME MAP. "Where the user was" is a place in
        # the map being left; a different map has no such place, and matching
        # into it restores onto whatever event happens to key the same —
        # scriptless NPCs and shared map scripts (CableClub_OnResume is in
        # every Pokemon Center) key identically across maps, so opening a map
        # landed the user on an arbitrary event instead of its first one.
        same_map = self._map_dir is not None and Path(self._map_dir) == Path(map_dir)
        prev_key = (self._object_identity(self._objects[self._current_obj_idx])
                    if same_map and 0 <= self._current_obj_idx < len(self._objects)
                    else None)
        prev_page = self._current_page_idx if same_map else 0

        self._current_obj_idx = -1
        # Every external-script record is per-map — clear all four together or
        # a shared script resolved for the PREVIOUS map stays eligible for
        # write-back while editing this one.
        self._external_script_labels = set()
        self._external_script_files = {}
        self._external_hidden_lines = {}
        self._external_baseline = {}
        self._external_text_files = {}
        self._external_text_baseline = {}
        self._disk_state = {}

        self._map_dir = map_dir
        map_json = map_dir / 'map.json'
        name = map_dir.name

        from eventide.backend.eventide_utils import (
            parse_scripts_inc, parse_all_texts, parse_script_pages,
        )

        try:
            with map_json.open(encoding='utf-8') as fh:
                self._map_data = json.load(fh)
            name = self._map_data.get('name', name)
        except Exception as e:
            QMessageBox.critical(self, 'Load Map', f'Failed to read map.json:\n{e}')
            return

        try:
            # Load local text labels first so we know which ones to write back
            from eventide.backend.eventide_utils import parse_text_inc
            local_texts = parse_text_inc(map_dir / 'text.inc')
            self._local_text_labels = set(local_texts.keys())
            self._texts = parse_all_texts(map_dir, self._root_dir)
            # Verbatim-unless-edited, text side: the map's own text as
            # parsed. An untouched text.inc is not rewritten on save (the
            # writer re-renders wrapping and quoting, which changed bytes on
            # 80+ maps of the reference sweep without a single edit).
            self._texts_baseline = {
                k: v for k, v in self._texts.items()
                if k in self._local_text_labels}
            scripts, self._hidden_lines = parse_scripts_inc(map_dir, self._texts)
            self._pages, self._page_types = parse_script_pages(map_dir, self._texts)
        except Exception as e:
            self._mw.log_message(f'Event Editor: script parse error: {e}')
            scripts = {}
            self._hidden_lines = {}
            self._pages = {}
            self._page_types = {}

        # ── Populate module-level context for widget dropdowns ───────
        global _SCRIPT_LABELS, _OBJECT_LOCAL_IDS, _MOVEMENT_LABELS, _ALL_SCRIPTS
        _SCRIPT_LABELS = sorted(set(list(scripts.keys()) + list(self._pages.keys())))

        # Where to find this project's macro definitions, and a fresh read of
        # them: a project can add commands or change which parameters are
        # required, and the check has to follow the project, not an assumption.
        global _PROJECT_ROOT
        _PROJECT_ROOT = str(self._root_dir or '')
        try:
            from eventide.backend.macro_params import clear_cache
            clear_cache()
        except Exception:
            pass

        # Collect this map's object events, each with a readable label, so
        # the command dialogs can ask "which character?" in plain words.
        # The two fixed entries come first because they are what scripts use
        # most: the event being edited, and the player.
        global _OBJECT_CHOICES
        choices: list[tuple[str, str]] = [
            ('0', 'This event (the one you are editing)'),
            ('LOCALID_PLAYER', 'The player'),
        ]
        seen = {raw for raw, _ in choices}
        # An object's local id is its 1-BASED POSITION in this list. map.json
        # does not store it as a field — the build writes it out positionally,
        # so a map's map.json objects become `object_event 1 ... object_event 8`
        # in events.inc, in exactly this order.
        #
        # Reading a `local_id` key instead meant `obj.get('local_id')` was None
        # for every object, every one was skipped, and the dropdown offered
        # nothing but the two fixed entries however many characters a map had.
        # With no list to pick from, the only way to aim a move route at a
        # character was to type something in — and the obvious-looking
        # `OBJ_EVENT_GFX_MAN` is a GRAPHICS constant (25), not an object id, so
        # the move route addressed object 25 of a map that has 8 and the
        # character never moved.
        #
        # A fork that does write `local_id` is still honoured.
        for idx, obj in enumerate(self._map_data.get('object_events', []), 1):
            lid = obj.get('local_id')
            raw = str(lid).strip() if lid not in (None, '') else str(idx)
            if raw in seen:
                continue
            seen.add(raw)
            choices.append((raw, _object_choice_label(raw, obj)))
        _OBJECT_CHOICES = choices
        _OBJECT_LOCAL_IDS = [raw for raw, _ in choices]

        # Collect movement labels (labels containing "Movement" in their name)
        _MOVEMENT_LABELS = sorted(
            lbl for lbl in _SCRIPT_LABELS
            if 'Movement' in lbl or 'movement' in lbl
        )

        # Build a unified label→commands dict from BOTH parsers.
        # parse_scripts_inc gives {label: [cmd_tuples]} for each label.
        # parse_script_pages gives {label: [page_dicts]} — extract commands.
        self._all_scripts: dict[str, list] = dict(scripts)
        for label, page_list in self._pages.items():
            if label not in self._all_scripts and page_list:
                if isinstance(page_list[0], dict):
                    self._all_scripts[label] = page_list[0].get('commands', [])

        # Verbatim-unless-edited baseline (Phase 0 of the pages redesign):
        # a pristine copy of every label's commands AS PARSED. At save time,
        # any label whose commands still equal this — or that the user never
        # touched — is left out of the rewrite so its bytes on disk survive
        # untouched. _all_scripts itself mutates during editing, so the
        # snapshot must be taken here, before anything runs.
        self._script_baseline: dict[str, list] = {
            label: [tuple(c) for c in cmds]
            for label, cmds in self._all_scripts.items()}
        self._touched_labels: set[str] = set()

        # ── Resolve external scripts (item balls, shared scripts) ────
        # Collect all script labels referenced by map events, then find
        # any that aren't in the map's own scripts.inc.  Search for them
        # in data/scripts/*.inc and data/event_scripts.s.
        # After resolving, scan loaded scripts for goto/call targets that
        # also need resolution (recursive — follows the full dependency
        # chain so scripts like Common_EventScript_UnionRoomAttendant →
        # call CableClub_EventScript_UnionRoomAttendant all get loaded).
        referenced_labels = set()
        for ev_list_key in ('object_events', 'coord_events', 'bg_events'):
            for ev in self._map_data.get(ev_list_key, []):
                s = ev.get('script', '')
                if not _is_no_script(s):
                    referenced_labels.add(s)

        # Also scan map's own scripts for goto/call to external labels
        for cmds in self._all_scripts.values():
            if not isinstance(cmds, list):
                continue
            for cmd in cmds:
                target = self._extract_goto_target(cmd) if cmd else None
                if target:
                    referenced_labels.add(target)

        missing = referenced_labels - set(self._all_scripts.keys())
        if missing and self._root_dir:
            # Recursive resolution: keep resolving until no new labels found
            max_passes = 5  # safety limit
            for _ in range(max_passes):
                before = len(self._all_scripts)
                self._resolve_external_scripts(missing)
                if len(self._all_scripts) == before:
                    break  # nothing new found
                # Scan newly loaded scripts for more goto/call targets
                new_refs = set()
                for label in list(self._external_script_labels):
                    cmds = self._all_scripts.get(label, [])
                    if not isinstance(cmds, list):
                        continue
                    for cmd in cmds:
                        target = self._extract_goto_target(cmd) if cmd else None
                        if target:
                            new_refs.add(target)
                missing = new_refs - set(self._all_scripts.keys())
                if not missing:
                    break

        # Borrowed dialogue can only be looked for once the scripts that
        # reference it are loaded — the PC script comes from data/scripts/,
        # so its message labels are not known until the step above ran.
        self._resolve_external_texts()

        # Make available to stringizer for movement step lookups
        # Also stash texts under a special key so trainer battle stringizer
        # can look up intro/defeat dialogue.
        #
        # IMPORTANT: share texts by REFERENCE, not copy. The trainer battle
        # widget captures this dict and writes user edits back into it; if
        # we copy here, those edits never flow back to self._texts and get
        # silently dropped at save time. Sharing the reference also lets
        # the Trainers tab Dialogue view peek at live in-RAM edits before
        # the user saves the project.
        _ALL_SCRIPTS = self._all_scripts
        _ALL_SCRIPTS['__texts__'] = self._texts
        _ALL_SCRIPTS['__texts_map__'] = (
            self._map_dir.name if self._map_dir else None)

        # Build position override lookup from OnTransition scripts
        self._build_position_overrides()
        self._current_pos_override_source = None  # tracks if active page has override

        self._objects = []
        self.obj_combo.blockSignals(True)
        self.obj_combo.clear()

        # ── Object events (NPCs + item balls) ────────────────────────
        for obj in self._map_data.get('object_events', []):
            script = obj.get('script', '')
            obj['_event_type'] = 'object'
            if not _is_no_script(script) and script in self._all_scripts:
                obj['_pages'] = self._build_script_pages(
                    script, self._all_scripts, adopt_orphans=True)
            else:
                # SELF-HEAL: an object whose script field is NULL/empty but whose
                # derived script (from its local_id, e.g. LOCALID_PEWTERCITY_JOE →
                # PewterCity_EventScript_Joe) still exists in scripts.inc got its
                # link severed (a bad save wrote NULL while the script block stayed
                # behind, orphaned). Re-adopt it so the NPC's pages/tabs come back
                # instead of showing empty — and so the next save writes the link
                # back to map.json. Matching by the exact derived name is safe:
                # that name is unique to this object's local_id.
                adopted = ''
                if _is_no_script(script):
                    cand = self._derived_script_name(obj)
                    if cand and cand in self._all_scripts:
                        adopted = cand
                if adopted:
                    obj['script'] = adopted
                    obj['_pages'] = self._build_script_pages(
                        adopted, self._all_scripts, adopt_orphans=True)
                    self._mw.log_message(
                        f'Event Editor: reconnected {obj.get("local_id") or "an NPC"} '
                        f'to its orphaned script {adopted}.')
                else:
                    obj['_pages'] = [{'commands': [], '_label': script or '(empty)',
                                      '_short_label': script or '(empty)'}]
            self._objects.append(obj)

            # Item balls get a special [Item] tag with the item name
            gfx = obj.get('graphics_id', '')
            if gfx == 'OBJ_EVENT_GFX_ITEM_BALL':
                # Try to extract item name from the finditem command
                item_display = ''
                for page in obj.get('_pages', []):
                    for cmd in page.get('commands', []):
                        if cmd and cmd[0] == 'finditem' and len(cmd) > 1:
                            item_const = cmd[1].strip().split(',')[0].strip()
                            item_display = _resolve_name(item_const)
                            break
                    if item_display:
                        break
                if not item_display:
                    # Fallback: derive from script label
                    short = script
                    if '_EventScript_' in script:
                        short = script.split('_EventScript_', 1)[1]
                    item_display = short
                self.obj_combo.addItem(f'[Item] {item_display}')
            else:
                lid = obj.get('local_id') or script or 'object'
                self.obj_combo.addItem(f'[NPC] {lid}')

        # ── Coord events (triggers — step-on tiles) ─────────────────
        # Same-tile triggers sharing one variable with distinct values are
        # the engine's native staging mechanism (the first whose value
        # matches runs — Oak's Lab stacks "don't leave yet" and the rival
        # battle this way). Those load as ONE event whose pages are the
        # stages. Grouping is a VIEW computed fresh on every load, never
        # stored: map.json keeps its ordinary rows and Porymap sees them
        # unchanged. Everything that doesn't match the exact vanilla stack
        # shape loads one-entry-per-row exactly as before.
        from eventide.backend.trigger_stages import group_stage_rows
        coord_rows = self._map_data.get('coord_events', [])
        for i, ev in enumerate(coord_rows):
            ev['_event_type'] = 'coord'
            # Original file position: saves re-emit rows in this order so
            # an untouched map stays byte-identical even though vanilla
            # interleaves its stacks (Route 22 stores all value-1 rows,
            # then all value-3 rows).
            ev['_coord_order'] = i
        stage_groups, _singles = group_stage_rows(coord_rows)
        _row_group = {}
        for g in stage_groups:
            for r in g:
                _row_group[id(r)] = g
        _groups_added = set()
        for i, ev in enumerate(coord_rows):
            script = ev.get('script', '')
            group = _row_group.get(id(ev))
            if group is None:
                ev.pop('_stage_rows', None)
                if script and script in self._all_scripts:
                    ev['_pages'] = self._build_script_pages(
                        script, self._all_scripts)
                else:
                    ev['_pages'] = [
                        {'commands': [], '_label': script or '(empty)',
                         '_short_label': script or '(empty)'}]
                self._objects.append(ev)
                label = script or f'trigger_{i}'
                # Shorten: remove map prefix for display
                short = label
                if '_EventScript_' in label:
                    short = label.split('_EventScript_', 1)[1]
                self.obj_combo.addItem(f'[Trigger] {short}')
                continue
            if id(group[0]) in _groups_added:
                continue        # the whole stack was added at its first row
            _groups_added.add(id(group[0]))
            primary = group[0]  # lowest stage value = Page 1
            primary['_stage_rows'] = group
            pages: list = []
            for si, row in enumerate(group):
                rscript = row.get('script', '')
                if rscript and rscript in self._all_scripts:
                    rpages = self._build_script_pages(
                        rscript, self._all_scripts)
                else:
                    rpages = [{'commands': [],
                               '_label': rscript or '(empty)',
                               '_short_label': rscript or '(empty)'}]
                for p in rpages:
                    p['_stage'] = si
                pages.extend(rpages)
            primary['_pages'] = pages
            self._objects.append(primary)
            label = primary.get('script', '') or f'trigger_{i}'
            short = label
            if '_EventScript_' in label:
                short = label.split('_EventScript_', 1)[1]
            self.obj_combo.addItem(
                f'[Trigger] {short} ({len(group)} stages)')

        # ── BG events (signs, hidden items) ──────────────────────────
        for i, ev in enumerate(self._map_data.get('bg_events', [])):
            script = ev.get('script', '')
            ev['_event_type'] = 'bg'
            if script and script in self._all_scripts:
                ev['_pages'] = self._build_script_pages(
                    script, self._all_scripts, adopt_orphans=True)
            else:
                ev['_pages'] = [{'commands': [], '_label': script or '(empty)',
                                 '_short_label': script or '(empty)'}]
            self._objects.append(ev)
            raw_type = ev.get('type', 'sign')
            if raw_type == 'hidden_item':
                # Show the item's display name instead of "bg_0"
                item_const = ev.get('item', '')
                item_name = _resolve_name(item_const) if item_const else f'bg_{i}'
                self.obj_combo.addItem(f'[Hidden Item] {item_name}')
            else:
                # Regular sign — show script short name
                label = script or f'bg_{i}'
                short = label
                if '_EventScript_' in label:
                    short = label.split('_EventScript_', 1)[1]
                bg_label = raw_type.replace('_', ' ').title()
                self.obj_combo.addItem(f'[{bg_label}] {short}')

        # ── Map scripts (on-transition, on-frame, etc.) ──────────────
        # These live in scripts.inc as <MapName>_MapScripts:: with
        # map_script commands pointing to sub-labels.
        map_scripts_label = f'{name}_MapScripts'
        map_script_cmds = self._all_scripts.get(map_scripts_label, [])
        if map_script_cmds:
            # Build a summary of script types for the main label
            script_types = []
            for ct in map_script_cmds:
                if ct and ct[0] == 'map_script' and len(ct) > 1:
                    type_arg = str(ct[1]).split(',')[0].strip()
                    script_types.append(_MAP_SCRIPT_TYPES.get(type_arg, type_arg))
                elif ct and ct[0] == 'map_script_2':
                    script_types.append('Conditional')
            type_summary = ', '.join(script_types) if script_types else 'Scripts'

            # The MapScripts label itself is a pseudo-event
            ms_entry = {
                'script': map_scripts_label,
                '_event_type': 'map_script',
                '_pages': self._build_script_pages(
                    map_scripts_label, self._all_scripts),
            }
            self._objects.append(ms_entry)
            self.obj_combo.addItem(f'[MapScript] Script Table ({type_summary})')

            # Also add each individual map_script target as its own entry
            for cmd_tuple in map_script_cmds:
                if not cmd_tuple:
                    continue
                cmd = cmd_tuple[0]
                if cmd in ('map_script', 'map_script_2') and len(cmd_tuple) > 1:
                    args = str(cmd_tuple[1]).split(',')
                    # map_script: TYPE, LABEL
                    # map_script_2: VAR, VALUE, LABEL
                    if cmd == 'map_script' and len(args) >= 2:
                        script_type = _MAP_SCRIPT_TYPES.get(args[0].strip(), args[0].strip())
                    else:
                        script_type = 'Conditional'
                    target_label = args[-1].strip() if args else ''
                    if target_label and target_label in self._all_scripts:
                        ms_sub = {
                            'script': target_label,
                            '_event_type': 'map_script',
                            '_pages': self._build_script_pages(
                                target_label, self._all_scripts),
                        }
                        self._objects.append(ms_sub)
                        short = target_label
                        if '_' in short:
                            short = target_label.split(f'{name}_', 1)[-1]
                        self.obj_combo.addItem(f'[MapScript] {script_type}: {short}')

            # Each hook now has its own row; hide the table's row when it
            # would only repeat them (see the method's docstring).
            self._update_map_script_table_row_visibility(
                ms_entry, self._objects.index(ms_entry))

        # Fold any existing On Transition scene states into the NPCs' condition
        # pages so the State Appearance boxes show them (and round-trip cleanly).
        self._fold_scene_appearance(name)

        self.obj_combo.blockSignals(False)

        self.map_label.setText(f'Map: {name}')
        self._sync_map_combo()
        n_npc = len(self._map_data.get('object_events', []))
        n_trig = len(self._map_data.get('coord_events', []))
        n_bg = len(self._map_data.get('bg_events', []))
        n_ms = 1 if map_script_cmds else 0
        self._mw.log_message(
            f'Event Editor: loaded {name} — '
            f'{n_npc} NPC(s), {n_trig} trigger(s), {n_bg} sign(s), '
            f'{n_ms} map script(s)')

        # Snapshot what we just read, so Save can tell if anything else
        # changes these files in the meantime. External script files are
        # recorded separately as _resolve_external_scripts adopts them.
        self._remember_disk_state(map_json, map_dir / 'scripts.inc',
                                  map_dir / 'text.inc')

        # Finding 0j. The map's state has now been fully and successfully
        # replaced from disk, so deletions staged against the PREVIOUS state
        # no longer describe anything real. This is the verified transition
        # boundary — deliberately here, at the END of a load that worked, and
        # NOT on entering one: a load that fails partway must leave pending
        # deletions alone rather than silently discarding recoverable work.
        #
        # This is what makes Delete → F5 → Save safe. Without it the set
        # survived the revert and the next save stripped a label that map.json
        # had just been reloaded still pointing at, and the project stopped
        # linking with `undefined reference`.
        self.reset_deleted_script_labels()
        # Finding 0f, same boundary and same reasoning: movement edits staged
        # against the map we just replaced do not describe this one.
        self.reset_modified_movements()

        # ── Self-verification: warn about problems the user should know ──
        self._verify_loaded_events(name)

        # Detect known file damage (NULL:: stubs, duplicated text blocks)
        # and SHOW it — repairing is a deliberate user action, never a save
        # side effect. The at-load duplicate set also tells the save path
        # which duplicates are pre-existing (left alone) versus introduced
        # by the save itself (still cleaned up).
        from eventide.backend.eventide_utils import find_duplicate_text_blocks
        self._dup_texts_at_load = set(find_duplicate_text_blocks(
            map_dir / 'scripts.inc', self._local_text_labels))
        self._refresh_repair_banner()

        # Raw Pages (Phase 3): events whose scripts the page pipeline
        # cannot reproduce without changing their layout are presented as
        # preserved text, never as rebuildable visual pages.
        self._detect_raw_events()
        # Cross-map shared-script knowledge is per-load: references
        # elsewhere may have changed while this map was closed.
        self._xmap_ref_cache = {}
        self._xmap_warned_ids = set()

        if self._objects:
            # Put the user back where they were if that event still exists
            # (same map reloaded); otherwise start at the first one.
            idx = self._find_object_by_identity(prev_key)
            restored = idx >= 0
            if not restored:
                idx = 0
            self.obj_combo.blockSignals(True)
            self.obj_combo.setCurrentIndex(idx)
            self.obj_combo.blockSignals(False)
            self._on_object_changed(idx)
            # And the same page of it, when it still has that many.
            if restored and 0 < prev_page < self.page_tabs.count():
                self.page_tabs.setCurrentIndex(prev_page)

        # Phase 7: notify listeners (e.g. Porymap sync) that a map was loaded
        self.map_loaded.emit(name)

    # ─────────────────────────────────────────────────────────────────────
    # Self-verification — log warnings when data looks wrong
    # ─────────────────────────────────────────────────────────────────────

    def _verify_loaded_events(self, map_name: str):
        """Check loaded data for problems and log warnings.

        This runs after every map load so issues are immediately visible
        in the log panel — no silent failures.
        """
        warnings = []

        # Check 1: Any events with scripts that weren't found in scripts.inc
        missing_scripts = []
        for obj in self._objects:
            script = obj.get('script', '')
            etype = obj.get('_event_type', 'object')
            if _is_no_script(script):
                continue
            pages = obj.get('_pages', [])
            # If all pages are empty, the script label wasn't in scripts.inc
            if pages and all(not p.get('commands') for p in pages):
                missing_scripts.append(f'{script} ({etype})')
        if missing_scripts:
            warnings.append(
                f'Scripts not found in scripts.inc: {", ".join(missing_scripts)}')

        # Check 2: scripts.inc had labels that no event references (orphans)
        referenced = set()
        for obj in self._objects:
            for page in obj.get('_pages', []):
                referenced.add(page.get('_label', ''))
        all_labels = set(self._all_scripts.keys())
        orphans = sorted(all_labels - referenced)
        # Filter out movement labels and .equ directives — those are expected
        orphans = [o for o in orphans if 'Movement' not in o
                   and not o.startswith('.')]
        if orphans and len(orphans) <= 10:
            warnings.append(
                f'{len(orphans)} unreferenced label(s) in scripts.inc: '
                f'{", ".join(orphans[:5])}{"..." if len(orphans) > 5 else ""}')

        # Check 3: Empty map (no events at all)
        if not self._objects:
            warnings.append('No events found — map has no scripts to edit')

        # Check 4: Verify event type counts match map.json
        type_counts = {}
        for obj in self._objects:
            t = obj.get('_event_type', 'object')
            type_counts[t] = type_counts.get(t, 0) + 1
        expected_obj = len(self._map_data.get('object_events', []))
        actual_obj = type_counts.get('object', 0)
        if actual_obj != expected_obj:
            warnings.append(
                f'Object count mismatch: map.json has {expected_obj}, '
                f'loaded {actual_obj}')

        for w in warnings:
            self._mw.log_message(f'Event Editor WARNING: {w}')

        if not warnings:
            self._mw.log_message(
                f'Event Editor: {map_name} verified — all events and scripts OK')

    # ─────────────────────────────────────────────────────────────────────
    # Script page building — collect reachable sub-labels as tabs
    # ─────────────────────────────────────────────────────────────────────

    _CONDITION_CMDS = frozenset({
        'goto_if_set', 'goto_if_unset',
        'goto_if_eq', 'goto_if_ne', 'goto_if_lt',
        'goto_if_ge', 'goto_if_le', 'goto_if_gt',
    })

    def _shorten_label(self, label: str) -> str:
        """Remove the common map prefix from a label for display."""
        if '_EventScript_' in label:
            return label.split('_EventScript_', 1)[1]
        if '_' in label:
            parts = label.split('_', 1)
            if len(parts) > 1:
                return parts[1]
        return label

    def _condition_text(self, cmd_tuple: tuple) -> str:
        """Return a human-readable condition string for the conditions banner.

        Produces text like:
            Flag: [Temp 2] is ON
            Variable: [Map Scene] is exactly 2
        """
        if not cmd_tuple:
            return ''
        cmd = cmd_tuple[0]
        if cmd == 'goto_if_set' and len(cmd_tuple) > 1:
            name = _resolve_name(str(cmd_tuple[1]))
            return f'Flag: [{name}] is ON'
        if cmd == 'goto_if_unset' and len(cmd_tuple) > 1:
            name = _resolve_name(str(cmd_tuple[1]))
            return f'Flag: [{name}] is OFF'
        if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                    'goto_if_ge', 'goto_if_le', 'goto_if_gt'):
            # _OP_DISPLAY is the one place the comparison wording lives,
            # so the condition summary reads the same as the dropdowns.
            op = _OP_DISPLAY.get(cmd, '?')
            var = _resolve_name(str(cmd_tuple[1])) if len(cmd_tuple) > 1 else '?'
            val = _resolve_name(str(cmd_tuple[2])) if len(cmd_tuple) > 2 else '?'
            return f'Variable: [{var}] {op} {val}'
        return ''

    def _update_conditions_box(self, page: dict | None, pages: list[dict] | None = None):
        """Populate the RMXP-style Conditions GroupBox from a page dict."""
        # The stage header (triggers) lives at the top of the same box and
        # follows the same page changes.
        self._refresh_stage_header()
        # Block signals while populating to avoid triggering _on_cond_changed
        self._cond_flag_check.blockSignals(True)
        self._cond_flag_picker.blockSignals(True)
        self._cond_flag_state.blockSignals(True)
        self._cond_var_check.blockSignals(True)
        self._cond_var_picker.blockSignals(True)
        self._cond_var_op.blockSignals(True)
        self._cond_var_val.blockSignals(True)

        # Populate flag/var pickers if not already done
        if self._cond_flag_picker.count() == 0:
            flags = sorted(ConstantsManager.FLAGS)
            self._cond_flag_picker.addItems(flags)
            completer = QCompleter(flags, self._cond_flag_picker)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            self._cond_flag_picker.setCompleter(completer)
        if self._cond_var_picker.count() == 0:
            vars_ = sorted(ConstantsManager.VARS)
            self._cond_var_picker.addItems(vars_)
            completer = QCompleter(vars_, self._cond_var_picker)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            self._cond_var_picker.setCompleter(completer)

        # Reset
        self._cond_flag_check.setChecked(False)
        self._cond_flag_picker.setCurrentIndex(-1)
        self._cond_flag_picker.setEditText('')
        self._cond_flag_picker.setEnabled(False)
        self._cond_flag_state.setCurrentIndex(0)
        self._cond_flag_state.setEnabled(False)
        self._cond_var_check.setChecked(False)
        self._cond_var_picker.setCurrentIndex(-1)
        self._cond_var_picker.setEditText('')
        self._cond_var_picker.setEnabled(False)
        self._cond_var_op.setCurrentIndex(0)
        self._cond_var_op.setEnabled(False)
        self._cond_var_val.setValue(0)
        self._cond_var_val.setEnabled(False)

        self._extra_conditions = []
        if page:
            conds = self._page_conditions(page)
            primary = conds[0] if conds else None
            self._extra_conditions = [tuple(c) for c in conds[1:]]
            if primary:
                cmd = primary[0]
                if cmd in ('goto_if_set', 'goto_if_unset'):
                    self._cond_flag_check.setChecked(True)
                    flag = str(primary[1]) if len(primary) > 1 else ''
                    idx = self._cond_flag_picker.findText(flag)
                    if idx >= 0:
                        self._cond_flag_picker.setCurrentIndex(idx)
                    else:
                        self._cond_flag_picker.setEditText(flag)
                    self._cond_flag_picker.setEnabled(True)
                    state_idx = 0 if cmd == 'goto_if_set' else 1
                    self._cond_flag_state.setCurrentIndex(state_idx)
                    self._cond_flag_state.setEnabled(True)
                elif cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                              'goto_if_ge', 'goto_if_le', 'goto_if_gt'):
                    self._cond_var_check.setChecked(True)
                    var = str(primary[1]) if len(primary) > 1 else ''
                    idx = self._cond_var_picker.findText(var)
                    if idx >= 0:
                        self._cond_var_picker.setCurrentIndex(idx)
                    else:
                        self._cond_var_picker.setEditText(var)
                    self._cond_var_picker.setEnabled(True)
                    op_map = {'goto_if_eq': 0, 'goto_if_ne': 1,
                              'goto_if_lt': 2, 'goto_if_ge': 3,
                              'goto_if_le': 4, 'goto_if_gt': 5}
                    self._cond_var_op.setCurrentIndex(op_map.get(cmd, 0))
                    self._cond_var_op.setEnabled(True)
                    raw_val = str(primary[2]) if len(primary) > 2 else '0'
                    try:
                        self._cond_var_val.setValue(int(raw_val))
                    except (ValueError, TypeError):
                        self._cond_var_val.setValue(0)
                    self._cond_var_val.setEnabled(True)
        self._render_extra_conditions()

        # Unblock signals
        self._cond_flag_check.blockSignals(False)
        self._cond_flag_picker.blockSignals(False)
        self._cond_flag_state.blockSignals(False)
        self._cond_var_check.blockSignals(False)
        self._cond_var_picker.blockSignals(False)
        self._cond_var_op.blockSignals(False)
        self._cond_var_val.blockSignals(False)

    def _on_cond_flag_toggled(self, checked: bool):
        """User toggled the Flag checkbox in the Conditions box."""
        self._cond_flag_picker.setEnabled(checked)
        self._cond_flag_state.setEnabled(checked)
        if checked:
            # If Variable is also checked, uncheck it (flag/var are exclusive
            # for a single condition page — matches RMXP behavior)
            self._cond_var_check.setChecked(False)
        self._apply_condition_edit()

    def _on_cond_var_toggled(self, checked: bool):
        """User toggled the Variable checkbox in the Conditions box."""
        self._cond_var_picker.setEnabled(checked)
        self._cond_var_op.setEnabled(checked)
        self._cond_var_val.setEnabled(checked)
        if checked:
            self._cond_flag_check.setChecked(False)
        self._apply_condition_edit()

    def _on_cond_changed(self, *_args):
        """User changed a flag/var picker, operator, or value."""
        self._apply_condition_edit()

    def _apply_condition_edit(self):
        """Write the edited condition back into the current page's data."""
        if self._loading:
            return
        if self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages', [])
        idx = self._current_page_idx
        if idx < 0 or idx >= len(pages):
            return
        page = pages[idx]

        # Build the primary (target-less) condition from the flag/var rows.
        # Typed text is canonicalized to a real constant ('402C' →
        # 'VAR_0x402C'): the saved script and map.json need a C-visible
        # name, and the raw text would break the game build.
        primary = None
        if self._cond_flag_check.isChecked():
            flag = ConstantsManager.canonical_flag_or_var(
                self._cond_flag_picker.currentText(), 'FLAG_')
            if flag:
                state_idx = self._cond_flag_state.currentIndex()
                cmd = 'goto_if_set' if state_idx == 0 else 'goto_if_unset'
                primary = (cmd, flag)
        elif self._cond_var_check.isChecked():
            var = ConstantsManager.canonical_flag_or_var(
                self._cond_var_picker.currentText(), 'VAR_')
            if var:
                op_cmds = ['goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                           'goto_if_ge', 'goto_if_le', 'goto_if_gt']
                op_idx = self._cond_var_op.currentIndex()
                cmd = op_cmds[op_idx] if 0 <= op_idx < len(op_cmds) else 'goto_if_eq'
                primary = (cmd, var, str(self._cond_var_val.value()))

        # Combine primary + additional ANDed conditions into the page's list.
        conditions = ([primary] if primary else []) + list(self._extra_conditions)
        if conditions:
            page['_conditions'] = conditions
            page['_condition'] = self._conditions_text(conditions)
        else:
            page['_conditions'] = []
            page['_condition'] = None
        # Drop the legacy single-condition key so it can't shadow the list.
        page.pop('_condition_cmd', None)
        # A page only shows the State Appearance box once it has a condition —
        # refresh now so it appears/disappears the instant one is set/cleared.
        self._display_page_appearance(obj, page)
        # The "Active when" header reads these conditions back to the user,
        # so it must follow every edit immediately — not on the next page
        # switch. The tab labels too: conditioning page 1 un-defaults it,
        # which drops its '(default)' marking and its pin.
        self._refresh_stage_header()
        self._renumber_page_tabs()
        self._mark_dirty()

    # ── Additional (ANDed) condition rows ────────────────────────────────
    def _render_extra_conditions(self):
        """Rebuild the read-only chip rows for the additional AND conditions."""
        lay = self._extra_cond_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        for i, cond in enumerate(self._extra_conditions):
            row = QWidget()
            hb = QHBoxLayout(row)
            hb.setContentsMargins(0, 0, 0, 0)
            hb.setSpacing(4)
            tag = QLabel(f'and  {self._condition_text(cond)}')
            tag.setStyleSheet('font-size:11px;')
            hb.addWidget(tag, 1)
            btn = QPushButton('✕')
            btn.setFixedWidth(24)
            btn.setToolTip(_tt('Remove this condition'))
            btn.clicked.connect(lambda _c, ix=i: self._remove_extra_condition(ix))
            hb.addWidget(btn)
            lay.addWidget(row)

    def _remove_extra_condition(self, index: int):
        if 0 <= index < len(self._extra_conditions):
            del self._extra_conditions[index]
            self._render_extra_conditions()
            self._apply_condition_edit()

    def _on_add_extra_condition(self):
        """Prompt for another flag/variable check the page also requires."""
        cond = self._prompt_condition()
        if cond:
            self._extra_conditions.append(cond)
            self._render_extra_conditions()
            self._apply_condition_edit()

    def _prompt_condition(self):
        """Small dialog to build one target-less condition tuple, or None."""
        from PyQt6.QtWidgets import (
            QVBoxLayout, QLabel, QComboBox, QSpinBox, QHBoxLayout)
        dlg = QDialog(self)
        dlg.setWindowTitle('Add Condition')
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel('This page also requires:'))
        kind = QComboBox()
        kind.addItems(['Flag', 'Variable'])
        v.addWidget(kind)
        # Flag row
        frow = QWidget(); fh = QHBoxLayout(frow); fh.setContentsMargins(0, 0, 0, 0)
        fpick = QComboBox(); fpick.setEditable(True); fpick.setMinimumWidth(160)
        fpick.addItems(sorted(ConstantsManager.FLAGS))
        fcomp = QCompleter(sorted(ConstantsManager.FLAGS), fpick)
        fcomp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        fcomp.setFilterMode(Qt.MatchFlag.MatchContains); fpick.setCompleter(fcomp)
        fstate = QComboBox(); fstate.addItems(['is ON', 'is OFF'])
        fh.addWidget(fpick, 1); fh.addWidget(fstate)
        v.addWidget(frow)
        # Var row
        vrow = QWidget(); vh = QHBoxLayout(vrow); vh.setContentsMargins(0, 0, 0, 0)
        vpick = QComboBox(); vpick.setEditable(True); vpick.setMinimumWidth(160)
        vpick.addItems(sorted(ConstantsManager.VARS))
        vcomp = QCompleter(sorted(ConstantsManager.VARS), vpick)
        vcomp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        vcomp.setFilterMode(Qt.MatchFlag.MatchContains); vpick.setCompleter(vcomp)
        vop = QComboBox(); vop.addItems(['==', '!=', '<', '>=', '<=', '>'])
        vval = QSpinBox(); vval.setRange(0, 65535)
        vh.addWidget(vpick, 1); vh.addWidget(vop); vh.addWidget(vval)
        v.addWidget(vrow)
        vrow.setVisible(False)
        kind.currentIndexChanged.connect(
            lambda ix: (frow.setVisible(ix == 0), vrow.setVisible(ix == 1)))
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        # Canonicalize typed text ('402C' → 'VAR_0x402C') — the saved
        # script needs a real constant, never the raw characters.
        if kind.currentIndex() == 0:
            flag = ConstantsManager.canonical_flag_or_var(
                fpick.currentText(), 'FLAG_')
            if not flag:
                return None
            return ('goto_if_set' if fstate.currentIndex() == 0
                    else 'goto_if_unset', flag)
        var = ConstantsManager.canonical_flag_or_var(
            vpick.currentText(), 'VAR_')
        if not var:
            return None
        op_cmds = ['goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                   'goto_if_ge', 'goto_if_le', 'goto_if_gt']
        return (op_cmds[vop.currentIndex()], var, str(vval.value()))

    def _merge_sublabels(self, entry_label: str, scripts: dict,
                         exclude: set[str] | None = None) -> list[tuple]:
        """Follow goto/call targets from entry_label and merge into one list.

        Sub-labels are joined with _label_marker pseudo-commands between
        sections.  Labels in ``exclude`` are skipped (they belong to other
        condition pages).
        """
        if exclude is None:
            exclude = set()

        visited = set()
        ordered: list[str] = []
        queue = [entry_label]

        while queue:
            label = queue.pop(0)
            if label in visited or label in exclude:
                continue
            visited.add(label)

            cmds = scripts.get(label, [])
            if not cmds and label not in scripts:
                continue

            ordered.append(label)

            for ct in cmds:
                target = self._extract_goto_target(ct) if ct else None
                if target and target not in visited and target not in exclude:
                    queue.append(target)

        merged: list[tuple] = []
        for i, label in enumerate(ordered):
            if i > 0:
                merged.append(('_label_marker', label))
            merged.extend(scripts.get(label, []))

        return merged

    @staticmethod
    def _page_conditions(page: dict) -> list:
        """Return a page's AND-condition list, migrating the legacy single
        `_condition_cmd` form to the list form transparently."""
        from eventide.backend.eventide_utils import _cond_without_target
        conds = list(page.get('_conditions') or [])
        if not conds and page.get('_condition_cmd'):
            conds = [_cond_without_target(page['_condition_cmd'])]
        return conds

    def _page_is_default(self, page: dict) -> bool:
        """A page is the default (fall-through) page when it carries NO
        conditions at all."""
        return (not self._page_conditions(page)
                and page.get('_condition') is None)

    def _ensure_default_page(self, obj: dict, entry_label: str,
                             pages: list | None = None,
                             stage: int | None = None) -> None:
        """Guarantee the event has one DEFAULT (unconditional) page labeled
        *entry_label* to act as its entry point. Without this, an event whose
        only page carries a condition would save a bodyless / self-referencing
        script (the condition can't lower with nothing to fall through to).

        For a stage-grouped trigger, ``pages`` is that stage's sublist and
        ``stage`` its index; a synthesized default page then lands in
        ``obj['_pages']`` right before the stage's first page, carrying the
        stage annotation, so the flattened view and the unit view agree.
        """
        unit_scoped = pages is not None
        if not unit_scoped:
            pages = obj.get('_pages')
        if not pages:
            new_page = {'commands': [], '_label': entry_label,
                        '_conditions': []}
            if unit_scoped:
                if stage is not None:
                    new_page['_stage'] = stage
                obj.setdefault('_pages', []).append(new_page)
                pages.append(new_page)
            else:
                obj['_pages'] = [new_page]
            return
        default_page = next(
            (p for p in pages if self._page_is_default(p)), None)
        # A CONDITION page must never carry the entry label. It happens
        # when the user conditions the default page itself (ticking
        # Variable on tab 1): the page keeps its entry label while a new
        # default is found or synthesized under the same name. Two pages
        # sharing the entry label saved a selector that jumps to the
        # ENTRY ITSELF (`goto_if_eq VAR, 0, <entry>` — an in-game
        # infinite loop) and let one page's body overwrite the other's.
        # Give every non-default page holding the entry label a fresh
        # numbered sub-label BEFORE the default claims the entry.
        self._relabel_shadowed_entry_pages(entry_label, pages,
                                           default_page)
        if default_page is not None:
            old = default_page.get('_label') or ''
            if old != entry_label:
                # The default page IS the event's entry point — its label MUST
                # be the script name. When a CONDITION page has its condition
                # cleared it becomes the default but keeps its old sub-label
                # (e.g. MomHeal). Without this reset the save writes the cleared
                # content to that old label while the REAL entry block (Mom::,
                # holding the goto that drives the condition) is preserved
                # untouched — so the cleared condition/text "comes back" on
                # reload. Reset the label to the entry and drop the now-orphaned
                # old block (only if nothing else references it).
                if (old and not _is_no_script(old)
                        and not self._label_referenced_elsewhere(
                            old, self._all_scripts, entry_label)):
                    if not hasattr(self, '_deleted_script_labels'):
                        self._deleted_script_labels = set()
                    self._deleted_script_labels.add(old)
                default_page['_label'] = entry_label
            return
        # Every page is conditional — give each its own body label and prepend
        # an empty default page under the entry label.
        for i, p in enumerate(pages):
            if _is_no_script(p.get('_label') or ''):
                p['_label'] = f'{entry_label}_When{i + 1}'
        new_page = {'commands': [], '_label': entry_label,
                    '_conditions': []}
        if unit_scoped:
            if stage is not None:
                new_page['_stage'] = stage
            all_pages = obj.get('_pages') or []
            try:
                at = all_pages.index(pages[0])
            except ValueError:
                at = len(all_pages)
            all_pages.insert(at, new_page)
        pages.insert(0, new_page)

    def _relabel_shadowed_entry_pages(self, entry_label: str, pages: list,
                                      keep: dict | None) -> None:
        """Rename every page other than *keep* whose label IS the entry
        label to a fresh `{entry}_N` sub-label (N avoiding every label in
        this event and in the loaded scripts). The entry label belongs to
        exactly one page — the default — because the save writes the
        entry block from it and writes every other page as a goto target:
        a second page under the same name produced a self-referencing
        goto and content overwriting each other."""
        taken = {str(p.get('_label') or '') for p in pages}
        taken |= set(self._all_scripts or ())
        for p in pages:
            if p is keep or (p.get('_label') or '') != entry_label:
                continue
            n = 2
            while f'{entry_label}_{n}' in taken:
                n += 1
            new = f'{entry_label}_{n}'
            taken.add(new)
            p['_label'] = new
            p['_short_label'] = self._shorten_label(new)
            subs = p.get('_sub_labels')
            p['_sub_labels'] = ([new] + list(subs[1:])) if subs else [new]

    def _script_units(self, obj: dict) -> list:
        """The ``(script, pages)`` pairs a save renders for this object.

        An ordinary event is one unit: its script and all its pages. A
        stage-grouped trigger is one unit PER STAGE — each stacked row's
        script with the pages annotated for that stage — so every stage
        saves exactly like an independent trigger (which, on disk, it is).
        """
        rows = obj.get('_stage_rows')
        if not rows:
            return [(str(obj.get('script', '') or ''),
                     obj.get('_pages', [{'commands': []}]))]
        pages = obj.get('_pages') or []
        units = []
        for si, row in enumerate(rows):
            sub = [p for p in pages
                   if p.get('_stage', 0 if si == 0 else -1) == si]
            units.append((str(row.get('script', '') or ''), sub))
        return units

    def _normalize_page_labels(self, obj: dict, entry_label: str,
                               pages: list | None = None) -> None:
        """Fix stale condition-page labels.

        A page added while the NPC still had no script (script == NULL) got a
        label like ``NULL_Sub2`` from ``_on_add_page`` and kept it even after the
        script was named — producing garbage labels (and a `#define`/goto to a
        NULL-prefixed symbol). Rename any condition page whose label doesn't
        belong to this script to ``<entry_label>_<n>``, and mark the old label
        for removal so its orphaned block is stripped from scripts.inc.

        ``pages`` limits the repair to one stage unit of a grouped trigger;
        by default the object's whole page list is processed.
        """
        if pages is None:
            pages = obj.get('_pages', []) or []
        ext = getattr(self, '_external_script_labels', set()) or set()
        existing = {p.get('_label') for p in pages}
        n = 1
        for page in pages:
            if self._page_is_default(page):
                continue
            n += 1
            lbl = page.get('_label') or ''
            if lbl in ext:
                continue
            # ONLY repair a label that is actually stale — one minted while the
            # NPC had no script yet, so it starts with the reserved sentinel
            # 'NULL' (e.g. 'NULL_Sub2'), or is empty. A legitimate hand-named
            # sub-label (e.g. a shared battle script) must NEVER be renamed just
            # because it doesn't start with this NPC's entry label — doing that
            # silently rewrote other NPCs' labels and broke their gotos.
            if not (lbl.startswith('NULL') or _is_no_script(lbl)):
                continue
            new = f'{entry_label}_{n}'
            while new in existing:
                n += 1
                new = f'{entry_label}_{n}'
            if lbl and not _is_no_script(lbl):
                if not hasattr(self, '_deleted_script_labels'):
                    self._deleted_script_labels = set()
                self._deleted_script_labels.add(lbl)
            existing.discard(lbl)
            existing.add(new)
            page['_label'] = new

    _PREAMBLE_CMDS = frozenset({'lock', 'lockall', 'faceplayer', 'textcolor'})

    def _strip_leading_preamble(self, cmds: list) -> list:
        """Drop leading shared-preamble commands (lock/lockall/faceplayer/
        textcolor) from a condition page's body — it inherits them from the
        entry, and a duplicate set breaks faceplayer (see _build_script_pages)."""
        out: list = []
        past = False
        for ct in cmds or []:
            if not past and ct and ct[0] in self._PREAMBLE_CMDS:
                continue
            past = True
            out.append(ct)
        return out

    def _lower_page_conditions(self, pages: list, script: str):
        """Return ``(entry_label, condition_gotos)`` for a set of pages: the
        default page's label, and the flat command tuples that select each
        condition page (single positive jump, or a guard block for 2+ ANDed
        checks). Shared by both save paths so they can't drift."""
        from eventide.backend.eventide_utils import lower_conditions_to_gotos
        entry_label = script
        for page in pages:
            if self._page_is_default(page):
                entry_label = page.get('_label', script)
                break
        condition_gotos: list = []
        skip_n = 0
        for page in pages:
            conds = self._page_conditions(page)
            if not conds:
                continue
            skip_n += 1
            page_label = page.get('_label', script)
            condition_gotos.extend(lower_conditions_to_gotos(
                conds, page_label, f'{entry_label}_Skip{skip_n}'))
        return entry_label, condition_gotos

    def _label_defined_in_project(self, label: str) -> bool:
        """True when ``label::`` is defined ANYWHERE in the project —
        this map, another map's scripts.inc, data/scripts/*.inc, or
        data/event_scripts.s. Tells a genuinely dangling reference
        (defining it fixes the build) from a script that lives in
        another file (defining it AGAIN would duplicate the label and
        break the build — Trainer Tower's cross-floor shared scripts
        are the canonical case). The project-wide index is built once
        per session and labels created later are caught by the
        _all_scripts check first."""
        label = str(label or '')
        if not label:
            return False
        if (label in (self._all_scripts or {})
                or label in (getattr(self, '_script_baseline', {}) or {})):
            return True
        root = getattr(self, '_root_dir', None)
        if not root:
            return False
        if (getattr(self, '_project_label_index', None) is None
                or getattr(self, '_project_label_index_root', None)
                != str(root)):
            idx: set = set()
            label_re = re.compile(r'^([A-Za-z0-9_]+)::', re.M)
            files: list = []
            maps_dir = Path(root) / 'data' / 'maps'
            if maps_dir.is_dir():
                files += [p / 'scripts.inc' for p in maps_dir.iterdir()
                          if (p / 'scripts.inc').is_file()]
            shared = Path(root) / 'data' / 'scripts'
            if shared.is_dir():
                files += [f for f in shared.iterdir()
                          if f.suffix == '.inc' and f.is_file()]
            es = Path(root) / 'data' / 'event_scripts.s'
            if es.is_file():
                files.append(es)
            for f in files:
                try:
                    idx.update(label_re.findall(
                        f.read_text(encoding='utf-8', errors='replace')))
                except OSError:
                    continue
            self._project_label_index = idx
            self._project_label_index_root = str(root)
        return label in self._project_label_index

    def _object_touched(self, obj: dict) -> bool:
        """Did the user edit this event since the map was loaded?

        The one test both save paths use: any label the event owns or
        shows (its script, each stacked trigger row's script, every page
        label, every script listed inside a page) was marked by an edit.
        """
        touched = getattr(self, '_touched_labels', set()) or set()
        if not touched:
            return False
        labels = {str(obj.get('script') or '')}
        for row in (obj.get('_stage_rows') or ()):
            labels.add(str(row.get('script') or ''))
        for page in obj.get('_pages', []) or []:
            labels.add(str(page.get('_label') or ''))
            labels.update(str(s) for s in (page.get('_sub_labels') or []))
        labels.discard('')
        return bool(labels & touched)

    @staticmethod
    def _borrowed_compare_key(cmds) -> list:
        """A borrowed script's commands in the form two versions of it are
        compared in.

        A LABELED message's embedded words are left out: the script file
        only ever holds `message <label>` — the words live in a text file
        and are saved by the TEXT writer. What was read at load is captured
        before the words are filled in, so comparing them made every
        message-bearing shared script look permanently "changed" and
        rewrote its file (comment/whitespace churn) on every untouched
        save. An INLINE message (no label) embeds its words in the script
        line, so those still compare.
        """
        out = []
        for c in cmds or []:
            t = tuple(c)
            if t and t[0] == 'message' and len(t) > 2 and t[1]:
                t = t[:2] + ('',) + t[3:]
            out.append(t)
        return out

    def _borrowed_blocks_that_differ(self, obj: dict) -> dict:
        """``{label: commands}`` for every script this event holds that
        lives in ANOTHER file and would be written differently from what
        was read there. Empty for an event that would save every borrowed
        script back exactly as it is — which is nearly all of them."""
        ext = getattr(self, '_external_script_labels', set()) or set()
        if not ext:
            return {}
        base = getattr(self, '_external_baseline', {}) or {}
        out: dict = {}
        blocks = self._object_to_save_pages(obj, borrowed_only=True)
        for label, cmds in blocks.items():
            if (label not in base
                    or self._borrowed_compare_key(cmds)
                    != self._borrowed_compare_key(base[label])):
                out[label] = cmds
        return out

    def _event_rewrites_unfaithfully(self, obj: dict) -> bool:
        """Would saving this event's pages change a script nobody edited?

        Compares what the save path would write for this object against the
        load-time baseline. True means the script's shape is one the page
        pipeline re-renders differently from what is on disk (an inline
        guard chain, an unusual hand-written structure). Such a script is
        preserved byte-for-byte while untouched (the verbatim-unless-edited
        rule); this check exists so the user can be told BEFORE they edit
        that an edit will rewrite the structure.
        """
        if obj.get('_raw_mode'):
            # Already a Raw Page: unedited labels save as their baseline,
            # edits as the user's own text — nothing is restructured.
            return False
        # A script that lives in ANOTHER file counts too. The shared-file
        # save writes an edited event's borrowed scripts back to their
        # owner, so a borrowed script the pages cannot reproduce is
        # restructured by the first edit exactly like a local one — in a
        # file the rest of the project uses.
        try:
            if self._borrowed_blocks_that_differ(obj):
                return True
        except Exception:
            return False
        baseline = getattr(self, '_script_baseline', {}) or {}
        if not baseline:
            return False
        try:
            blocks = self._object_to_save_pages(obj)
        except Exception:
            return False
        # An event whose ENTRY script is referenced by map.json but not
        # defined anywhere on disk is a dangling reference — the game
        # build fails on it ("undefined reference to <label>"). There is
        # nothing on disk to preserve, so minting that definition is the
        # REPAIR, not a rewrite: such an event must stay in the visual
        # editor (where Save creates the script), never be locked into a
        # Raw Page with zero pages and an "advanced commands" message
        # that blames commands which do not exist.
        ext = getattr(self, '_external_script_labels', set()) or set()
        missing_entries = set()
        for ent in [obj.get('script')] + [
                r.get('script') for r in (obj.get('_stage_rows') or ())]:
            ent = str(ent or '')
            if (ent and not _is_no_script(ent) and ent not in baseline
                    and ent not in ext
                    and not self._label_defined_in_project(ent)):
                missing_entries.add(ent)
        for label, cmds in blocks.items():
            if label not in baseline:
                if any(label == ent or label.startswith(ent + '_')
                       for ent in missing_entries):
                    continue  # defining a missing script is the fix
                return True  # would mint a label that is not on disk
            if [tuple(c) for c in (cmds or [])] != baseline[label]:
                return True
        return False

    def _update_fragile_banner(self, obj: dict) -> None:
        lbl = getattr(self, 'fragile_warn_lbl', None)
        if lbl is None:
            return
        if obj.get('_raw_mode'):
            # The Raw Page panel carries its own explanation.
            lbl.hide()
            return
        try:
            fragile = self._event_rewrites_unfaithfully(obj)
        except Exception:
            fragile = False
        if fragile:
            lbl.setText(
                'This script is written in a shape EVENTide cannot rewrite '
                'exactly as-is. It is kept byte-for-byte as long as you do '
                'not edit it here; editing and saving will restructure it '
                '(same behavior, different layout). To keep the exact '
                'layout, edit the .inc file directly instead.')
            lbl.show()
            return
        # A dangling reference: the map names a script that no file
        # defines. The game build fails on it until the definition
        # exists, so say it HERE, with the way out — not at link time
        # hours later as an error nothing connects back to this event.
        baseline = getattr(self, '_script_baseline', {}) or {}
        entry = str(obj.get('script') or '')
        if (baseline and entry and not _is_no_script(entry)
                and entry not in baseline
                and entry not in (
                    getattr(self, '_external_script_labels', set()) or set())
                and not self._label_defined_in_project(entry)):
            lbl.setText(
                f'The script "{entry}" is not defined anywhere yet — the '
                'game build fails with an undefined reference until it '
                'is. Add commands here (or just Save) and the script is '
                'created for you.')
            lbl.show()
        else:
            lbl.hide()

    # ─────────────────────────────────────────────────────────────────────
    # Raw Pages (Phase 3) — scripts the page pipeline cannot reproduce
    # without changing their layout are shown and edited as TEXT, never
    # decomposed, never re-rendered, never "simplified".
    # ─────────────────────────────────────────────────────────────────────

    def _convert_to_raw_mode(self, obj: dict) -> None:
        """Switch an event to Raw Page presentation.

        Called at load for an event whose normally-built pages would save
        differently from what is on disk (`_event_rewrites_unfaithfully`).
        The event's labels keep their BASELINE commands as page data — so
        an unedited save still compares equal and preserves every byte —
        and the UI shows the on-disk text instead of a command list.
        """
        baseline = getattr(self, '_script_baseline', {}) or {}
        ext = getattr(self, '_external_script_labels', set()) or set()
        wanted: set = set()

        def _want(lbl):
            lbl = str(lbl or '')
            if lbl and not _is_no_script(lbl) and lbl in baseline \
                    and lbl not in ext:
                wanted.add(lbl)

        _want(obj.get('script'))
        for row in obj.get('_stage_rows') or ():
            _want(row.get('script'))
        for p in obj.get('_pages') or []:
            _want(p.get('_label'))
            for s in p.get('_sub_labels') or ():
                _want(s)
            for cmd in p.get('commands') or ():
                if cmd and cmd[0] == '_label_marker' and len(cmd) > 1:
                    _want(cmd[1])
        # Follow goto/call targets through the baseline to a fixpoint, so
        # a block only reachable as a jump target (e.g. the fallback of an
        # inline guard chain, which page building deliberately excludes
        # from merging) is still part of the event's raw text.
        frontier = list(wanted)
        hops = 0
        while frontier and hops < 4096:
            lbl = frontier.pop()
            for cmd in baseline.get(lbl, ()):
                hops += 1
                try:
                    tgt = self._extract_goto_target(cmd)
                except Exception:
                    tgt = None
                if tgt and tgt not in wanted:
                    _want(tgt)
                    if tgt in wanted:
                        frontier.append(tgt)
        # Baseline order == file order, so the raw view reads like the file.
        ordered = [l for l in baseline if l in wanted]
        # A script this event ENTERS but this map does not own (a shared
        # file, another map's scripts.inc) is still what the event runs:
        # the raw view shows it, from the file that owns it, and Edit Raw
        # Code changes it there. Leaving these out is what produced a Raw
        # Page with an empty box and "Nothing to edit".
        ext_base = getattr(self, '_external_baseline', {}) or {}
        raw_files: dict = {}
        foreign: list = []
        for ent in [obj.get('script')] + [
                r.get('script') for r in (obj.get('_stage_rows') or ())]:
            for lbl in self._foreign_raw_labels(str(ent or '')):
                if lbl not in raw_files:
                    raw_files[lbl] = self._external_script_files[lbl]
                    foreign.append(lbl)
        # The event's own entry reads first.
        if str(obj.get('script') or '') in raw_files:
            shown = foreign + ordered
        else:
            shown = ordered + foreign
        obj['_raw_mode'] = True
        obj['_raw_labels'] = shown
        obj['_raw_files'] = raw_files
        obj['_raw_edits'] = {}
        obj['_pages'] = [
            {'commands': [tuple(c) for c in (
                ext_base.get(l, ()) if l in raw_files else baseline[l])],
             '_label': l,
             '_short_label': self._shorten_label(l),
             '_raw': True}
            for l in shown]

    def _foreign_raw_labels(self, entry: str) -> list:
        """The blocks a Raw Page shows for an ENTRY script this map does
        not own: the entry itself and everything it jumps to inside the
        SAME file, in that file's order. Empty for a local or unknown
        entry.

        The same-file limit is deliberate. A local Raw Page stops at this
        map's own file; this stops at the entry's. Following a call out
        into the project-wide common scripts would put routines half the
        game depends on into one event's edit box.
        """
        ext = getattr(self, '_external_script_labels', set()) or set()
        files = getattr(self, '_external_script_files', {}) or {}
        base = getattr(self, '_external_baseline', {}) or {}
        owner = files.get(entry)
        if not entry or entry not in ext or owner is None:
            return []
        seen = {entry}
        frontier = [entry]
        hops = 0
        while frontier and hops < 4096:
            lbl = frontier.pop()
            for cmd in base.get(lbl, ()):
                hops += 1
                try:
                    tgt = self._extract_goto_target(cmd)
                except Exception:
                    tgt = None
                if (tgt and tgt not in seen and tgt in ext
                        and files.get(tgt) == owner):
                    seen.add(tgt)
                    frontier.append(tgt)
        return [l for l in self._label_blocks_of(owner) if l in seen]

    def _label_blocks_of(self, path) -> dict:
        """``{label: exact block text}`` of a script file as it is on disk
        right now; empty when it cannot be read."""
        from eventide.backend.eventide_utils import split_label_blocks
        try:
            return split_label_blocks(Path(path).read_text(encoding='utf-8'))
        except OSError:
            return {}

    def _script_file_display(self, path) -> str:
        """A script file's path the way a person would say it: relative to
        the project when it is inside it, else folder/name."""
        path = Path(path)
        root = getattr(self, '_root_dir', None)
        if root:
            try:
                return path.relative_to(root).as_posix()
            except ValueError:
                pass
        return f'{path.parent.name}/{path.name}'

    def _detect_raw_events(self) -> None:
        """Run after a map load: every event whose pages would not save
        back as the file reads becomes a Raw Page. Detection is empirical
        (compare what Save would write against the load baseline), never a
        guess about which commands look 'advanced'. In vanilla FireRed
        this catches 18 of 2572 events (harbor sailors, prize clerks, a
        few guards). It was 62 until scripts owned by another map were
        loaded: 44 of those were only "raw" because their script had never
        been read, and showed an empty box."""
        n = 0
        for obj in self._objects:
            if obj.get('_event_type') == 'map_script':
                continue
            if obj.get('_event_type') == 'bg' and \
                    obj.get('type') == 'hidden_item':
                continue
            try:
                if self._event_rewrites_unfaithfully(obj):
                    self._convert_to_raw_mode(obj)
                    n += 1
            except Exception:
                logging.exception('raw detection failed; event left visual')
        if n:
            self._mw.log_message(
                f'Event Editor: {n} event(s) on this map use scripts '
                f'EVENTide cannot safely show as visual commands — their '
                f'original scripts are preserved and shown as raw text.')

    def _refuse_if_raw(self, obj: dict, what: str) -> bool:
        """True (and explains why) when *what* cannot run on a Raw Page.

        Structural operations — pages, templates, duplication — work by
        rebuilding the script from parsed pieces, which is exactly what a
        Raw Page exists to prevent. Disabled with a reason, never guessed.
        """
        if not obj.get('_raw_mode'):
            return False
        QMessageBox.information(
            self, what,
            f'This event’s script is preserved exactly as written, '
            f'because EVENTide cannot safely rebuild its structure. '
            f'{what} would have to rewrite it, so it is turned off here '
            f'— use Edit Raw Code to change the script as text '
            f'instead.')
        return True

    def _on_disk_text_of(self, obj: dict) -> str:
        """The event's script blocks as they are on disk RIGHT NOW, with
        any pending raw edits layered on top. This is what the Raw Page
        shows and what Edit Raw Code opens — the truth, not a re-render."""
        # Each block is read from the file that OWNS it: this map's
        # scripts.inc, or — for a script the event borrows — the shared
        # file or other map it lives in.
        own_file = self._map_dir / 'scripts.inc'
        files = obj.get('_raw_files') or {}
        by_file: dict = {}

        def _block(lbl):
            path = files.get(lbl, own_file)
            if path not in by_file:
                by_file[path] = self._label_blocks_of(path)
            return by_file[path].get(lbl, '')

        edits = obj.get('_raw_edits') or {}
        parts: list[str] = []
        for lbl in obj.get('_raw_labels') or []:
            piece = edits.get(lbl, _block(lbl))
            if not piece:
                continue
            if parts and not parts[-1].endswith('\n\n'):
                parts.append('\n')
            parts.append(piece)
        return ''.join(parts)

    _RAW_EXPLAIN_TEXT = (
        'This event’s script uses advanced commands or a structure '
        'EVENTide cannot safely display as visual commands, so its '
        'original script is preserved exactly as written. You can read '
        'it below — and edit it as text with Edit Raw Code, which '
        'checks your changes before applying them.')

    def _raw_explanation(self, obj: dict) -> str:
        """The Raw Page message for *obj*. When the script lives outside
        this map's own file, say WHERE — an edit lands in that file, and
        the user should know it before they make one."""
        text = self._RAW_EXPLAIN_TEXT
        owners: list = []
        for path in (obj.get('_raw_files') or {}).values():
            name = self._script_file_display(path)
            if name not in owners:
                owners.append(name)
        if owners:
            text += (' This script is not in this map’s own file: it '
                     'lives in ' + ', '.join(owners) + '. Editing it '
                     'changes that file, for every event that uses it.')
        return text

    def _refresh_raw_panel(self, obj: dict) -> None:
        view = getattr(self, '_raw_view', None)
        if view is None:
            return
        view.setPlainText(self._on_disk_text_of(obj))
        explain = getattr(self, '_raw_explain', None)
        if explain is not None:
            explain.setText(self._raw_explanation(obj))

    def _event_all_labels(self, obj: dict) -> set:
        """Every script label this event owns or points at."""
        labels = set()

        def _add(lbl):
            lbl = str(lbl or '')
            if lbl and not _is_no_script(lbl):
                labels.add(lbl)

        _add(obj.get('script'))
        for row in obj.get('_stage_rows') or ():
            _add(row.get('script'))
        for p in obj.get('_pages') or []:
            _add(p.get('_label'))
            for s in p.get('_sub_labels') or ():
                _add(s)
            for cmd in p.get('commands') or ():
                if cmd and cmd[0] == '_label_marker' and len(cmd) > 1:
                    _add(cmd[1])
        return labels

    def _refs_project_root(self):
        """The root the reference scans run against: the real project when
        the main window knows it, else the editor's own root."""
        root = (getattr(self._mw, 'project_dir', None)
                or getattr(self._mw, 'root_dir', None))
        if not root:
            proj = getattr(self._mw, 'project_info', None) or {}
            root = proj.get('dir')
        return root or self._root_dir

    def _cross_map_script_users(self, labels) -> dict:
        """Where OTHER maps use any of *labels*: {label: [places]}.

        One project scan per distinct label set per map load, cached —
        called only when the user is actually about to modify a script
        (first edit, or opening the raw editor), never on browsing, so
        selections and page switches stay free.
        """
        cache = getattr(self, '_xmap_ref_cache', None)
        if cache is None:
            cache = self._xmap_ref_cache = {}
        key = frozenset(str(l) for l in labels if l)
        if not key:
            return {}
        if key in cache:
            return cache[key]
        try:
            res = _label_reference_sites(
                self._refs_project_root(), key, exclude_dir=self._map_dir)
        except Exception:
            logging.exception('cross-map reference scan failed')
            res = {}
        cache[key] = res
        return res

    def _cross_map_warning_text(self, xrefs: dict) -> str:
        if not xrefs:
            return ''
        bits = []
        for lbl, places in list(xrefs.items())[:3]:
            shown = ', '.join(places[:3])
            if len(places) > 3:
                shown += f' and {len(places) - 3} more'
            bits.append(f'{lbl} (used in {shown})')
        more = len(xrefs) - 3
        tail = f'; and {more} more script(s)' if more > 0 else ''
        return ('Also used on OTHER maps: ' + '; '.join(bits) + tail
                + ' — changing it here changes it there too.')

    def _warn_cross_map_on_first_edit(self, obj: dict) -> None:
        """The moment an event is first modified, check (once) whether its
        script is used elsewhere in the project, and say so visibly."""
        warned = getattr(self, '_xmap_warned_ids', None)
        if warned is None:
            warned = self._xmap_warned_ids = set()
        if id(obj) in warned:
            return
        warned.add(id(obj))
        xrefs = self._cross_map_script_users(self._event_all_labels(obj))
        if xrefs:
            self._update_shared_banner(obj)
            self._mw.log_message(
                'Event Editor: ⚠ ' + self._cross_map_warning_text(xrefs))

    def _update_shared_banner(self, obj: dict) -> None:
        """Say when this event's script is also used by OTHER events on
        this map — and, once a modification has triggered the (cached)
        project scan, on other maps too, naming them."""
        lbl_w = getattr(self, 'shared_info_lbl', None)
        if lbl_w is None:
            return
        if obj.get('_event_type') == 'map_script':
            lbl_w.hide()
            return
        mine = self._event_all_labels(obj)
        if not mine:
            lbl_w.hide()
            return
        users: list[str] = []
        for i, other in enumerate(self._objects):
            if other is obj or other.get('_event_type') == 'map_script':
                continue
            if mine & self._event_all_labels(other):
                users.append(self.obj_combo.itemText(i)
                             or str(other.get('script') or f'event {i}'))
        parts: list[str] = []
        if users:
            shown = ', '.join(users[:4])
            if len(users) > 4:
                shown += f' and {len(users) - 4} more'
            parts.append(f'Shared script: also used by {shown} — '
                         f'edits here change them too.')
        # Cross-map info comes from the cache only (filled the first time
        # this event is modified, or the raw editor opened) — the banner
        # itself never triggers a project scan.
        cached = (getattr(self, '_xmap_ref_cache', {}) or {}).get(
            frozenset(str(l) for l in mine), {})
        if cached:
            parts.append(self._cross_map_warning_text(cached))
        if parts:
            lbl_w.setText('⚠ ' + '\n⚠ '.join(parts))
            lbl_w.show()
        else:
            lbl_w.hide()

    # ─────────────────────────────────────────────────────────────────────
    # Related walking triggers (Phase 4) — recognize and navigate the
    # tiles that start one scene; never merge, rewrite or relink anything.
    # ─────────────────────────────────────────────────────────────────────

    def _related_triggers_of(self, obj: dict) -> list:
        """Other triggers on this map related to *obj*:
        ``[(index, other, kind), ...]`` — kind per
        ``trigger_stages.relate_triggers`` (conservative; in-memory only,
        no file access)."""
        if obj.get('_event_type') != 'coord':
            return []
        from eventide.backend.trigger_stages import relate_triggers
        rows_me = self._current_coord_rows(obj)
        labels_me = self._event_all_labels(obj)
        out = []
        for i, other in enumerate(self._objects):
            if other is obj or other.get('_event_type') != 'coord':
                continue
            kind = relate_triggers(
                rows_me, labels_me,
                self._current_coord_rows(other),
                self._event_all_labels(other))
            if kind:
                out.append((i, other, kind))
        return out

    _REL_TEXT = {
        'same_script': 'runs the exact same script',
        'shared_scene': 'leads into the same shared scene',
        'same_condition': ('fires on the same condition — possibly '
                           'related; inspect before editing'),
    }

    def _update_related_banner(self, obj: dict) -> None:
        lbl = getattr(self, 'related_info_lbl', None)
        if lbl is None:
            return
        rel = self._related_triggers_of(obj)
        if not rel:
            lbl.hide()
            return
        confirmed = [r for r in rel if r[2] != 'same_condition']
        if confirmed:
            head = (f'Related triggers: this scene can also start from '
                    f'{len(confirmed)} other tile(s).')
        else:
            head = 'Nearby triggers fire on the same condition.'
        items = []
        for i, other, kind in rel:
            x = int(other.get('x', 0) or 0)
            y = int(other.get('y', 0) or 0)
            items.append(
                f'<a href="relidx:{i}">tile ({x}, {y})</a> '
                f'— {self._REL_TEXT.get(kind, kind)}')
        lbl.setText('\U0001f517 ' + head + '<br>' + '<br>'.join(items))
        lbl.show()

    def _on_related_clicked(self, link: str) -> None:
        """Jump to a related trigger; the link back is on its own banner,
        so inspecting a sibling and returning is two clicks."""
        if not str(link).startswith('relidx:'):
            return
        try:
            i = int(str(link).split(':', 1)[1])
        except ValueError:
            return
        if 0 <= i < len(self._objects):
            self.obj_combo.setCurrentIndex(i)

    def _object_to_save_pages(self, obj: dict,
                              with_borrowed_entry: bool = False,
                              borrowed_only: bool = False
                              ) -> "OrderedDict":
        """Flatten ONE object's pages into an ``{label: commands}`` map, exactly
        as the main Save path does (condition-page goto re-insertion, preamble
        sharing, and _label_marker splitting). Read-only — used by the Raw Code
        editor so the raw text it shows matches what would actually be written.

        Kept deliberately parallel to the per-object block inside ``_on_save`` —
        if that logic changes, mirror it here.

        Labels that live in other files are left out, because the map save
        never writes them. ``with_borrowed_entry`` puts back the ones an
        event must be able to SEE: when the event's own entry script lives
        in another file (a shared file, another map), that file's blocks
        are included. Without it Edit Raw Code and Copy as Script had
        nothing at all to show for such an event. Scripts the event merely
        calls in some other file stay out either way.

        ``borrowed_only`` is the other half: ONLY the labels that live in
        other files, every one of them, flattened the same way. This is
        what the shared-file save writes, so a shared script whose opening
        checks were lifted into condition pages gets them put back exactly
        like a script in the map's own file does. A Raw Page contributes
        nothing here: its borrowed blocks are saved as the user's own text.
        """
        from collections import OrderedDict
        out = OrderedDict()
        # A Raw Page event bypasses the page pipeline entirely: unedited
        # labels emit their baseline commands (which the verbatim filter
        # then drops, preserving the file's exact bytes), and a deliberate
        # raw edit emits the user's exact text as a RawBlock the writer
        # splices in verbatim. Nothing is lowered, lifted or relabeled.
        if obj.get('_raw_mode'):
            if borrowed_only:
                return out
            from eventide.backend.eventide_utils import RawBlock
            edits = obj.get('_raw_edits') or {}
            for page in obj.get('_pages') or []:
                lbl = str(page.get('_label') or '')
                if not lbl or _is_no_script(lbl) \
                        or lbl in self._external_script_labels:
                    continue
                if lbl in edits:
                    out[lbl] = RawBlock(edits[lbl])
                else:
                    out[lbl] = [tuple(c)
                                for c in (page.get('commands') or [])]
            return out
        # One unit per script the object renders: a plain event is one;
        # a stage-grouped trigger saves each stacked row's script as its
        # own unit, exactly like an independent trigger.
        units = list(self._script_units(obj))
        ext_files = getattr(self, '_external_script_files', {}) or {}
        entry_files: set = set()
        if with_borrowed_entry:
            for script, _pages in units:
                if (script in self._external_script_labels
                        and script in ext_files):
                    entry_files.add(ext_files[script])

        def _emitted(label):
            borrowed = label in self._external_script_labels
            if borrowed_only:
                return borrowed
            return not borrowed or ext_files.get(label) in entry_files

        for script, pages in units:
            if _is_no_script(script):
                continue

            self._normalize_page_labels(obj, script, pages=pages)
            entry_label, condition_gotos = self._lower_page_conditions(
                pages, script)

            # Mirror of _on_save: only the FIRST default page is the entry; a
            # later condition-less page keeps its own label (BUGS.md 2026-11-25
            # — writing every default under the entry label erased Page 1).
            first_default = next(
                (p for p in pages if self._page_is_default(p)), None)

            _PREAMBLE = frozenset({'lock', 'lockall', 'faceplayer',
                                   'textcolor'})
            for page in pages:
                page_label = page.get('_label', script)
                if _is_no_script(page_label):
                    continue
                all_cmds = page.get('commands', [])
                is_default = page is first_default
                if self._page_is_default(page) and not is_default:
                    if page_label == entry_label:
                        page_label = (
                            f'{entry_label}_{pages.index(page) + 1}')

                if is_default and condition_gotos:
                    preamble_end = 0
                    for ci, ct in enumerate(all_cmds):
                        if ct and ct[0] in _PREAMBLE:
                            preamble_end = ci + 1
                        else:
                            break
                    all_cmds = (list(all_cmds[:preamble_end])
                                + list(condition_gotos)
                                + list(all_cmds[preamble_end:]))
                    page_label = entry_label
                elif not self._page_is_default(page):
                    # Condition page inherits the entry's lock/faceplayer —
                    # strip any leading copy so it doesn't run twice (which
                    # breaks facing).
                    all_cmds = self._strip_leading_preamble(all_cmds)

                current_label = page_label
                current_cmds: list[tuple] = []
                for cmd in all_cmds:
                    if cmd and cmd[0] == '_label_marker':
                        if _emitted(current_label):
                            out[current_label] = current_cmds
                        current_label = (cmd[1] if len(cmd) > 1
                                         else current_label)
                        current_cmds = []
                    else:
                        current_cmds.append(cmd)
                if _emitted(current_label):
                    out[current_label] = current_cmds
        return out

    def _build_script_pages(self, entry_label: str, scripts: dict,
                            adopt_orphans: bool = False) -> list[dict]:
        """Build RMXP-style pages from a script's entry point; with
        ``adopt_orphans`` (NPCs and signs), also re-adopt this event's own
        numbered page labels that nothing references yet — see
        ``_orphan_numbered_pages``. Without it, a New Page saved before its
        condition was set silently vanished from the editor on reload."""
        pages = self._build_script_pages_core(entry_label, scripts)
        if adopt_orphans:
            pages.extend(
                self._orphan_numbered_pages(entry_label, scripts, pages))
        return pages

    def _orphan_numbered_pages(self, entry_label: str, scripts: dict,
                               pages: list[dict]) -> list[dict]:
        """Pages this editor created (``{entry}_N`` labels) that nothing
        references yet — typically a New Page whose condition was not set
        before saving. Unreachable in game, but they hold the user's own
        typed work: dropping them on reload loses it. They come back as
        condition-less pages, in numeric order, and the Conditions header
        tells the user the page needs a condition before it can run.

        Never adopted: labels already inside a page, labels any script
        references (they belong to a flow), another event's entry script
        that merely looks like a page label of this one, and labels that
        live in other files (external)."""
        used: set = {entry_label}
        for p in pages:
            used.update(p.get('_sub_labels') or [])
            if p.get('_label'):
                used.add(p['_label'])
        pat = re.compile(re.escape(entry_label) + r'_(\d+)$')
        entry_scripts: set = set()
        md = getattr(self, '_map_data', None) or {}
        for key in ('object_events', 'bg_events', 'coord_events'):
            for ev in md.get(key, []) or []:
                s = ev.get('script')
                if s:
                    entry_scripts.add(s)
        found: list[tuple[int, str]] = []
        for label in scripts:
            m = pat.fullmatch(label)
            if (not m or label in used or label in entry_scripts
                    or label in self._external_script_labels
                    or self._label_referenced_elsewhere(label, scripts, '')):
                continue
            found.append((int(m.group(1)), label))
        out: list[dict] = []
        for _, label in sorted(found):
            merged = self._merge_sublabels(label, scripts, exclude=used)
            subs = [label] + [ct[1] for ct in merged
                              if ct and ct[0] == '_label_marker'
                              and len(ct) > 1]
            out.append({'commands': merged, '_label': label,
                        '_short_label': self._shorten_label(label),
                        '_sub_labels': subs,
                        '_conditions': [], '_condition': None})
            used.update(subs)
        return out

    def _build_script_pages_core(self, entry_label: str,
                                 scripts: dict) -> list[dict]:
        """Build RMXP-style pages from a script's entry point.

        Leading conditional gotos (goto_if_set, goto_if_eq, etc.) at the
        TOP of the entry script become separate condition pages — like
        RMXP's "Switch [001] is ON" page system.  Each condition page tab
        shows the condition that activates it.

        The default page (commands after the leading conditionals) is
        always Page 1.  Sub-labels reached via goto/call WITHIN a page's
        body are merged inline with _label_marker separators — like
        RMXP's Label / Jump to Label.
        """
        entry_cmds = scripts.get(entry_label, [])
        if not entry_cmds:
            return [{'commands': [], '_label': entry_label,
                     '_short_label': self._shorten_label(entry_label),
                     '_sub_labels': [entry_label]}]

        # ── Step 1: Find leading conditionals ────────────────────────
        # Walk the entry commands from the top.  Commands like lock,
        # faceplayer, etc. are "preamble" — they execute before the
        # conditionals and belong to every page.  Conditional gotos that
        # redirect to another label become condition pages.
        _PREAMBLE_CMDS = frozenset({
            'lock', 'lockall', 'faceplayer', 'textcolor',
        })

        from eventide.backend.eventide_utils import gather_condition_selectors
        (preamble, selectors, default_label, default_body,
         consumed, inline) = gather_condition_selectors(
            entry_label, scripts, _PREAMBLE_CMDS)

        # Simple script — no leading checks at all.
        if not selectors and inline is None:
            merged = self._merge_sublabels(entry_label, scripts)
            return [{
                'commands': merged, '_label': entry_label,
                '_short_label': self._shorten_label(entry_label),
                '_sub_labels': [entry_label], '_conditions': [], '_condition': None,
            }]

        # Hand-written guard chain (2+ shared-target checks then an inline body).
        # Fold it into one AND-page — but only if the fallback block isn't
        # referenced elsewhere (consuming it would break those references).
        # If it is, fall back to a single plain page (non-destructive).
        if inline is not None:
            fallback = inline['skip_label']
            if self._label_referenced_elsewhere(fallback, scripts, entry_label):
                merged = self._merge_sublabels(entry_label, scripts)
                return [{
                    'commands': merged, '_label': entry_label,
                    '_short_label': self._shorten_label(entry_label),
                    '_sub_labels': [entry_label], '_conditions': [],
                    '_condition': None,
                }]
            cond_targets = {s['page_label'] for s in selectors
                            if s.get('page_label')} | set(consumed)
            default_merged = self._merge_sublabels(
                fallback, scripts, exclude=cond_targets)
            body_label = f'{entry_label}_When'
            # The shared preamble runs before the guard, so it belongs to the
            # default (fallback) page too — same reason as the normal case
            # below. Omitting it drops lock/faceplayer on the next save.
            default_merged = list(preamble) + list(default_merged)
            return [
                {'commands': default_merged, '_label': entry_label,
                 '_short_label': self._shorten_label(entry_label),
                 '_sub_labels': [entry_label] + [
                     ct[1] for ct in default_merged
                     if ct and ct[0] == '_label_marker' and len(ct) > 1],
                 '_conditions': [], '_condition': None},
                {'commands': list(default_body),
                 '_label': body_label,
                 '_short_label': self._shorten_label(body_label),
                 '_sub_labels': [body_label],
                 '_conditions': list(inline['conditions']),
                 '_condition': self._conditions_text(inline['conditions'])},
            ]

        # Normal case: a default page + one page per selector (each selector may
        # carry several ANDed checks).
        condition_targets = {s['page_label'] for s in selectors
                             if s.get('page_label')} | set(consumed)

        # Default page: BFS out from the fall-through body, under the entry
        # label so the event's script pointer stays valid. Skip labels absorbed
        # by the chain-walk are excluded so they aren't re-merged.
        #
        # The shared preamble (lock / faceplayer / textcolor) MUST be shown on
        # the default page too — the same way condition pages get it prepended
        # below. Without this, Page 1 hides the lock/faceplayer, and on the next
        # save the reconstruction finds no preamble to keep and silently drops
        # it (the NPC then never faces the player in game).
        default_sublabels = [entry_label]
        default_merged = list(preamble) + list(default_body)
        visited_default = {entry_label, default_label} | condition_targets
        queue = []
        for ct in default_body:
            target = self._extract_goto_target(ct) if ct else None
            if target and target not in visited_default:
                queue.append(target)
        while queue:
            label = queue.pop(0)
            if label in visited_default:
                continue
            visited_default.add(label)
            sub_cmds = scripts.get(label, [])
            if not sub_cmds and label not in scripts:
                continue
            default_sublabels.append(label)
            default_merged.append(('_label_marker', label))
            default_merged.extend(sub_cmds)
            for ct in sub_cmds:
                target = self._extract_goto_target(ct) if ct else None
                if target and target not in visited_default:
                    queue.append(target)

        # If the default (fall-through) page has no meaningful body — only a
        # bare terminator like `end` — AND there are condition pages, the event
        # is CONDITION-ONLY: its entry just dispatches the conditions and ends.
        # Don't surface an empty default TAB for it. That's what made a deleted
        # tab-1 "come back empty": _ensure_default_page recreates the entry on
        # save (correct — the script pointer needs it), and this used to rebuild
        # it into a visible empty page. Now it stays hidden, so the deletion
        # sticks. If the default has real content (dialogue, lock/faceplayer,
        # etc.) it's shown as normal.
        _EMPTY_DEFAULT = frozenset({'end', 'return', 'nop'})
        default_meaningful = any(
            ct and ct[0] not in _EMPTY_DEFAULT for ct in default_merged)
        if selectors and not default_meaningful:
            pages = []
        else:
            pages = [{
                'commands': default_merged, '_label': entry_label,
                '_short_label': self._shorten_label(entry_label),
                '_sub_labels': default_sublabels,
                '_conditions': [], '_condition': None,
            }]

        for sel in selectors:
            target_label = sel['page_label']
            conditions = list(sel['conditions'])
            other_targets = condition_targets - {target_label}
            # A condition page INHERITS the shared preamble (lock / faceplayer /
            # textcolor) from the entry, which runs it once before the goto. The
            # page must NOT carry its own copy: two lock/faceplayer in a row (one
            # in the entry, one here) makes the second `lock` cancel the first
            # faceplayer's turn — so the NPC ends up facing the wrong way on the
            # condition page while facing correctly on the default page. Strip
            # any leading preamble so the page shows/saves only its own body.
            page_cmds = self._strip_leading_preamble(self._merge_sublabels(
                target_label, scripts, exclude=other_targets))
            page_sublabels = [target_label] + [
                ct[1] for ct in page_cmds
                if ct and ct[0] == '_label_marker' and len(ct) > 1]
            pages.append({
                'commands': page_cmds, '_label': target_label,
                '_short_label': self._shorten_label(target_label),
                '_sub_labels': page_sublabels, '_conditions': conditions,
                '_condition': self._conditions_text(conditions),
            })

        return pages

    def _conditions_text(self, conditions: list) -> str:
        """Human-readable 'A AND B' banner for a page's condition list."""
        parts = [self._condition_text(c) for c in conditions if c]
        parts = [p for p in parts if p]
        return ' AND '.join(parts)

    def _label_referenced_elsewhere(self, label: str, scripts: dict,
                                    owner: str) -> bool:
        """True if *label* is a goto/call target in any script other than the
        *owner* entry — i.e. it can't be safely consumed as an inline default."""
        for lbl, cmds in scripts.items():
            if lbl == owner:
                continue
            for ct in cmds or []:
                if not ct:
                    continue
                if ct[0] in ('goto', 'call') and len(ct) > 1 and ct[1] == label:
                    return True
                if self._extract_goto_target(ct) == label:
                    return True
        return False

    # ─────────────────────────────────────────────────────────────────────
    # Object selection
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _object_identity(obj) -> tuple | None:
        """A key for an event that survives a re-parse of the map.

        A reload rebuilds `_objects` from scratch, so the old list index means
        nothing afterwards. This is what lets the editor put the user back on
        the event they were looking at when Porymap (or anything else) saves —
        without it, every external save bounced the view to the first NPC and
        a graphic you had just changed in Porymap appeared not to have taken.

        Returns None when nothing stable identifies the event, in which case
        the caller falls back to the first one rather than guessing.

        "NULL" is not an identity. map.json writes `"script": "NULL"` for an
        event that has no script at all, so it is the ABSENCE of a name, not a
        name — and an event with no local_id either used to key as
        ('object', 'NULL'), which 62 of this project's maps can produce. Any
        two of them then looked like the same event, so switching maps
        "restored" the user onto an unrelated scriptless NPC instead of
        starting at the first event. Positions disambiguate it the same way
        they already do for triggers and signs.
        """
        etype = obj.get('_event_type', 'object')
        placeholders = ('', 'NULL', '0')
        if etype == 'object':
            lid = str(obj.get('local_id') or '').strip()
            if lid and lid not in placeholders:
                return ('object', lid)
            script = str(obj.get('script') or '').strip()
            if script and script not in placeholders:
                return ('object', script)
            # Nameless and scriptless: where it stands is all there is.
            return ('object_at', int(obj.get('x', -1) or -1),
                    int(obj.get('y', -1) or -1))
        if etype == 'coord':
            # A stage group (several stacked rows shown as one event) is
            # identified by its tile and counter — stable however many
            # stages it gains or loses between reloads.
            if obj.get('_stage_rows'):
                return ('coord_stack',
                        int(obj.get('x', -1) or -1),
                        int(obj.get('y', -1) or -1),
                        str(obj.get('var') or ''))
            # Triggers often share a script, so position disambiguates — and
            # two triggers can legitimately share one TILE (the engine fires
            # whichever one's variable matches its value; vanilla stacks
            # stages this way in Oak's Lab and on Route 22), so the gate
            # disambiguates the stack. Without it, selection-restore after a
            # reload always landed on the first trigger of a stack.
            return (etype, str(obj.get('script') or ''),
                    int(obj.get('x', -1) or -1), int(obj.get('y', -1) or -1),
                    str(obj.get('var') or ''), str(obj.get('var_value') or ''))
        if etype == 'bg':
            # Signs share scripts too; position disambiguates.
            return (etype, str(obj.get('script') or ''),
                    int(obj.get('x', -1) or -1), int(obj.get('y', -1) or -1))
        script = str(obj.get('script') or '').strip()
        if not script or script in placeholders:
            return None
        return ('map_script', script)

    def _find_object_by_identity(self, key) -> int:
        """Index of the event matching *key*, or -1."""
        if key is None:
            return -1
        for i, obj in enumerate(self._objects):
            if self._object_identity(obj) == key:
                return i
        return -1

    def _on_object_changed(self, idx):
        # The user picked a different event in the dropdown — save the CURRENT
        # UI back into its object first, then display the newly-selected one.
        self._collect_current()
        self._display_object(idx)

    def _display_object(self, idx):
        """Populate the UI from an object's data WITHOUT collecting the current
        UI back first.

        Use this after a PROGRAMMATIC edit (New Script, a template, rename) so
        the freshly-set script/pages aren't clobbered by a stale-UI collect —
        that collect (script_edit still showing 'NULL', command list still
        empty) was silently wiping every edit, which is why New Script / rename
        appeared to do nothing.
        """
        self._current_obj_idx = idx
        self._loading = True  # Suppress dirty while populating fields
        if idx < 0 or idx >= len(self._objects):
            self._loading = False
            return
        obj = self._objects[idx]
        etype = obj.get('_event_type', 'object')

        # Properties panel — adapt to event type
        if etype == 'object':
            self.obj_id_edit.setText(str(obj.get('local_id', '')))
            self._set_trigger_row_visible(False)
            self._update_resolved_local_id()
            self.obj_id_edit.setEnabled(True)
            self.x_spin.setValue(int(obj.get('x', 0)))
            self.y_spin.setValue(int(obj.get('y', 0)))
            self.x_spin.setEnabled(True)
            self.y_spin.setEnabled(True)
            gfx = obj.get('graphics_id', '')
            gidx = self.gfx_combo.findText(gfx)
            if gidx >= 0:
                self.gfx_combo.setCurrentIndex(gidx)
            else:
                self.gfx_combo.setEditText(str(gfx))
            self.gfx_combo.setEnabled(True)
            self._update_sprite(gfx)
            # Movement type (fill the dropdown once, then select this NPC's).
            # Keep the header/Porymap order — do NOT sort. That order is
            # meaningful (vanilla first, then whatever custom MOVEMENT_TYPE_*
            # the project has added, grouped at the bottom).
            if self.movement_combo.count() == 0:
                mts = list(ConstantsManager.MOVEMENT_TYPES)
                self.movement_combo.addItems(mts)
                comp = QCompleter(mts, self.movement_combo)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                self.movement_combo.setCompleter(comp)
            self.movement_combo.setEnabled(True)
            # map.json stores "no flag" as the literal "0"; show that as blank
            # rather than as a flag called 0.
            raw_flag = str(obj.get('flag', '') or '')
            self.obj_flag_combo.blockSignals(True)
            self.obj_flag_combo.set_constant(
                '' if raw_flag in ('', '0', '0x0') else raw_flag)
            self.obj_flag_combo.blockSignals(False)
            self.obj_flag_combo.setEnabled(True)
            self._btn_obj_flag_find.setEnabled(True)
            self._btn_obj_flag_clear.setEnabled(True)
            self.elev_spin.blockSignals(True)
            self.elev_spin.setValue(int(obj.get('elevation', 3) or 0))
            self.elev_spin.blockSignals(False)
            self.elev_spin.setEnabled(True)

            mv = obj.get('movement_type', '') or ''
            self.movement_combo.blockSignals(True)
            midx = self.movement_combo.findText(mv)
            if midx >= 0:
                self.movement_combo.setCurrentIndex(midx)
            else:
                self.movement_combo.setEditText(str(mv))
            self.movement_combo.blockSignals(False)
            self._update_movement_warning()
        elif etype == 'bg' and obj.get('type') == 'hidden_item':
            # Hidden item — show dedicated panel instead of command list
            self._right_stack.setCurrentIndex(1)
            self._hidden_item_panel.load(
                obj, _hidden_item_quantity_max(getattr(self, '_root_dir', None)))
            self.obj_id_edit.setText('Hidden Item')
            self._set_trigger_row_visible(False)
            self.obj_id_edit.setEnabled(False)
            self.x_spin.setValue(int(obj.get('x', 0)))
            self.y_spin.setValue(int(obj.get('y', 0)))
            self.x_spin.setEnabled(False)
            self.y_spin.setEnabled(False)
            self.gfx_combo.setEditText('')
            self.gfx_combo.setEnabled(False)
            self.movement_combo.setEditText('')
            self.movement_combo.setEnabled(False)
            self._set_object_only_fields_enabled(False)
            self.movement_warn_lbl.setText('')
            self.release_warn_lbl.setText('')
            self.sprite_preview.set_sprite(None)
            self.script_edit.setText('')
            self.script_edit.setEnabled(False)
            self.page_tabs.hide()
            self._conditions_box.hide()
            self._loading = False
            return
        elif etype in ('coord', 'bg'):
            # A trigger's variable belongs in its own editable row, not in the
            # NPC-name box wearing that box's tooltip.
            self.obj_id_edit.setText('' if etype == 'coord'
                                     else obj.get('type', 'sign'))
            self.obj_id_edit.setEnabled(False)
            if etype == 'coord':
                self.trigger_var_picker.set_constant(obj.get('var', '') or '')
                self.trigger_val_combo.set_value(str(obj.get('var_value', '0')))
                self._update_trigger_warning()
            self._set_trigger_row_visible(etype == 'coord')
            self.x_spin.setValue(int(obj.get('x', 0)))
            self.y_spin.setValue(int(obj.get('y', 0)))
            # A trigger IS a tile — moving it is an ordinary edit (Phase 1),
            # so its position spinboxes are live. Signs stay read-only here.
            self.x_spin.setEnabled(etype == 'coord')
            self.y_spin.setEnabled(etype == 'coord')
            self.gfx_combo.setEditText('')
            self.gfx_combo.setEnabled(False)
            self.movement_combo.setEditText('')
            self.movement_combo.setEnabled(False)
            self._set_object_only_fields_enabled(False)
            if etype == 'coord':
                # Triggers do have a height layer (elevation 3 is ground
                # level); _set_object_only_fields_enabled just zeroed and
                # disabled the shared spinbox for the NPC-only fields, so
                # bring it back with the trigger's real value.
                self.elev_spin.blockSignals(True)
                self.elev_spin.setValue(int(obj.get('elevation', 3) or 0))
                self.elev_spin.blockSignals(False)
                self.elev_spin.setEnabled(True)
            self.movement_warn_lbl.setText('')
            self.sprite_preview.set_sprite(None)
        else:  # map_script
            self.obj_id_edit.setText('(map script)')
            self._set_trigger_row_visible(False)
            self.obj_id_edit.setEnabled(False)
            self.x_spin.setValue(0)
            self.y_spin.setValue(0)
            self.x_spin.setEnabled(False)
            self.y_spin.setEnabled(False)
            self.gfx_combo.setEditText('')
            self.gfx_combo.setEnabled(False)
            self.movement_combo.setEditText('')
            self.movement_combo.setEnabled(False)
            self._set_object_only_fields_enabled(False)
            self.movement_warn_lbl.setText('')
            self.sprite_preview.set_sprite(None)

        # Ensure command list panel is shown (hidden items switch away)
        self._right_stack.setCurrentIndex(0)
        self.page_tabs.show()
        self._conditions_box.show()
        self.script_edit.setEnabled(True)
        self.script_edit.setText(obj.get('script', ''))

        pages = obj.get('_pages', [{'commands': []}])
        global _CURRENT_PAGES
        _CURRENT_PAGES = pages
        self.page_tabs.blockSignals(True)
        self.page_tabs.clear()
        for i, page in enumerate(pages):
            self.page_tabs.addTab(QWidget(), str(i + 1))
        self.page_tabs.blockSignals(False)
        # Condition pages are checked in tab order, so on NPCs and signs
        # dragging a tab IS setting priority. A trigger's stages belong
        # to its counter values and a Raw Page is not rebuilt at all, so
        # their tabs stay fixed.
        self.page_tabs.tabBar().setMovable(
            etype in ('object', 'bg') and not obj.get('_raw_mode'))
        self._renumber_page_tabs()
        self._current_page_idx = 0
        if pages:
            self.page_tabs.setCurrentIndex(0)
            self._display_page(pages[0])
            self._update_conditions_box(pages[0], pages)
        else:
            self._update_conditions_box(None)

        # Apply position override for the initial page
        self._apply_position_override(obj, pages[0] if pages else None)
        self._display_page_appearance(obj, pages[0] if pages else None)

        # Scan for cross-references (other scripts that modify this object)
        self._update_xref(obj)
        self._update_fragile_banner(obj)
        self._update_shared_banner(obj)
        self._update_related_banner(obj)
        # Trigger warnings and the Run-once box read the COMMAND LIST, which is
        # only filled in above — asking earlier (from the properties branch)
        # read the previous event's commands, so a correctly arranged trigger
        # showed as not-run-once and a repeating one showed no warning.
        if obj.get('_event_type') == 'coord':
            self._update_trigger_warning()
        # A Raw Page event: everything above still fills the left panel
        # (position, gate, sprite — all map.json, all safe to edit), but
        # the right side shows the preserved script text instead of an
        # editable command list, and the page controls go away — there is
        # exactly one truth for this event: the file.
        if obj.get('_raw_mode'):
            self._right_stack.setCurrentIndex(2)
            self._refresh_raw_panel(obj)
            self.page_tabs.hide()
            # A raw TRIGGER keeps its Conditions box: the gate ("Active
            # when" + Fires while) is map.json data, always safe to edit.
            # _refresh_stage_header hides the flag/variable rows, which
            # would silently do nothing against an unparsed script. Other
            # raw events have no live conditions at all.
            if obj.get('_event_type') != 'coord':
                self._conditions_box.hide()
            self.script_edit.setEnabled(False)
        # Page tabs and condition rows were built just now, so they are not
        # covered by the sweep done when the tab itself was built.
        self._guard_new_widgets()
        self._loading = False

    def _refresh_current_object(self):
        """Re-display the current event from its (just-edited) data WITHOUT
        collecting the UI first, and refresh its dropdown label. Call this after
        New Script / a template / rename so the display shows the new script and
        the label stops saying NULL."""
        idx = self._current_obj_idx
        if idx < 0 or idx >= len(self._objects):
            return
        self._display_object(idx)
        self._update_obj_combo_label(idx)

    def _update_obj_combo_label(self, idx):
        """Recompute one event's dropdown label after its script/local_id
        changed (the combo is otherwise only built at map load, so a renamed or
        newly-scripted event kept showing its old '[NPC] NULL')."""
        if idx < 0 or idx >= len(self._objects) or idx >= self.obj_combo.count():
            return
        obj = self._objects[idx]
        etype = obj.get('_event_type', 'object')
        script = obj.get('script', '') or ''

        def _short(s):
            return s.split('_EventScript_', 1)[1] if '_EventScript_' in s else s

        if etype == 'object':
            label = f'[NPC] {obj.get("local_id") or script or "object"}'
        elif etype == 'coord':
            label = f'[Trigger] {_short(script) or "trigger"}'
            rows = obj.get('_stage_rows')
            if rows and len(rows) > 1:
                label += f' ({len(rows)} stages)'
        elif etype == 'bg':
            label = f'[Sign] {_short(script)}'
        else:
            return  # map scripts / hidden items keep their built label
        self.obj_combo.blockSignals(True)
        self.obj_combo.setItemText(idx, label)
        self.obj_combo.blockSignals(False)

    def _on_script_edit_finished(self):
        """User typed a name directly in the Script field. Assign it, make sure
        there's a page under that name (so a previously-scriptless event becomes
        usable right here — not only via New Script/Rename), and refresh the
        dropdown label. Rejects the NULL/0/0x0 no-script sentinels."""
        if self._loading:
            return
        idx = self._current_obj_idx
        if idx < 0 or idx >= len(self._objects):
            return
        obj = self._objects[idx]
        if obj.get('_event_type') != 'object':
            return  # only object events have an editable script field
        name = self.script_edit.text().strip()
        old = obj.get('script') or ''
        if name == old:
            return
        obj['script'] = name
        if not _is_no_script(name):
            pages = obj.get('_pages') or []
            if _is_no_script(old) or not pages:
                # Was scriptless → give it an entry page named `name`
                # (preserving any commands already on a placeholder page).
                cmds = pages[0].get('commands', []) if pages else []
                obj['_pages'] = [{'commands': cmds, '_label': name,
                                  '_short_label': name.split('_')[-1]}]
            elif pages and pages[0].get('_label') == old:
                pages[0]['_label'] = name
                pages[0]['_short_label'] = name.split('_')[-1]
            self._register_labels([name])
        self._update_obj_combo_label(idx)
        self._mark_dirty()

    def _on_gfx_changed(self, text):
        self._update_sprite(text)
        # Refresh the dialog context so the next-opened message editor
        # previews this NPC's implicit text color.
        self._refresh_message_dialog_context()

    def _update_sprite(self, gfx_const):
        path = ConstantsManager.OBJECT_GFX_PATHS.get(gfx_const)
        self.sprite_preview.set_sprite(path)
        self._current_sprite_path = str(path) if path else ""

    def _refresh_message_dialog_context(self) -> None:
        """Push the current NPC graphic + project root into the
        module-level dialog context so message editors opened after
        this preview the right implicit text color.

        Called when the user picks an event (gfx_combo populated) and
        whenever the gfx changes thereafter.
        """
        try:
            gfx = self.gfx_combo.currentText() if self.gfx_combo else ''
        except Exception:
            gfx = ''
        # Project root: derive from map_dir which is always
        # <root>/data/maps/<MapName>/. Walk up two levels.
        root = None
        try:
            md = getattr(self, '_map_dir', None)
            if md is not None:
                root = str(md.parent.parent.parent)
        except Exception:
            root = None
        _refresh_dialog_context(gfx or None, root)

    def _open_sprite_folder(self):
        from ui.open_folder_util import open_in_folder
        path = getattr(self, "_current_sprite_path", "")
        if path:
            open_in_folder(path)

    def _open_sprite_in_ow_tab(self):
        gfx_const = self.gfx_combo.currentText()
        if gfx_const and _open_ow_sprite_cb:
            _open_ow_sprite_cb(gfx_const)

    def _update_xref(self, obj: dict):
        """Scan all scripts for commands that modify this object's position.

        Shows the actual coordinates from setobjectxyperm/setobjectxy
        commands with clickable labels to navigate there.
        """
        self._xref_label.hide()
        self._xref_label.setText('')

        etype = obj.get('_event_type', 'object')
        if etype != 'object':
            return

        local_id = str(obj.get('local_id', ''))
        if not local_id:
            return

        # Scan all loaded scripts for setobjectxyperm/setobjectxy
        # targeting this NPC, and extract the coordinates
        entries: list[tuple[str, str, str, str]] = []  # (label, x, y, cmd_name)
        seen_labels: set[str] = set()

        for label, cmds in self._all_scripts.items():
            for ct in cmds:
                if not ct:
                    continue
                cmd = ct[0]
                if cmd not in ('setobjectxyperm', 'setobjectxy'):
                    continue
                # Parse args: could be positional tuple or comma-separated
                if len(ct) >= 4:
                    # Positional: (cmd, local_id, x, y)
                    if str(ct[1]).strip() == local_id:
                        entries.append((label, str(ct[2]), str(ct[3]), cmd))
                        seen_labels.add(label)
                elif len(ct) > 1:
                    # Flat args: "LOCALID, x, y"
                    args = str(ct[1])
                    if local_id in args:
                        parts = [p.strip() for p in args.split(',')]
                        if len(parts) >= 3:
                            entries.append((label, parts[1], parts[2], cmd))
                            seen_labels.add(label)

            # Also check for setobjectmovementtype (no coords but relevant)
            if label not in seen_labels:
                for ct in cmds:
                    if not ct or ct[0] != 'setobjectmovementtype':
                        continue
                    args = str(ct[1]) if len(ct) > 1 else ''
                    if local_id in args:
                        # Extract movement type
                        parts = [p.strip() for p in args.split(',')]
                        mvtype = parts[1] if len(parts) >= 2 else '?'
                        mvtype = mvtype.replace('MOVEMENT_TYPE_', '').replace(
                            '_', ' ').title()
                        seen_labels.add(label)
                        break

        if not entries and not seen_labels:
            return

        # Build display with coordinates shown inline
        lines = []
        for label, x, y in [(e[0], e[1], e[2]) for e in entries]:
            short = self._shorten_label(label)
            lines.append(
                f'<a href="{label}" style="color: #e8a838;">{short}</a>'
                f' <span style="color: #aaa;">→ ({x}, {y})</span>')

        if lines:
            html = ('<span style="color: #888;">Position also set by:</span>'
                    '<br>' + '<br>'.join(lines))
            self._xref_label.setText(html)
            self._xref_label.show()

    def _on_xref_clicked(self, link: str):
        """User clicked a cross-reference link — navigate to that script."""
        target = link  # The href is the full label name

        # Search 1: Direct page label or sub-label match
        for ei, ev in enumerate(self._objects):
            pages = ev.get('_pages', [])
            for pi, page in enumerate(pages):
                if page.get('_label') == target:
                    self.obj_combo.setCurrentIndex(ei)
                    if pi != self._current_page_idx:
                        self.page_tabs.setCurrentIndex(pi)
                    self._mw.log_message(
                        f'Event Editor: jumped to "{target}"')
                    return
                for sub in page.get('_sub_labels', []):
                    if sub == target:
                        self.obj_combo.setCurrentIndex(ei)
                        if pi != self._current_page_idx:
                            self.page_tabs.setCurrentIndex(pi)
                        # Scroll to the label marker in the command list
                        # Need to display the page first if we switched events
                        self._display_page(page)
                        for ci in range(self._cmd_list.count()):
                            item = self._cmd_list.item(ci)
                            ct = item.data(Qt.ItemDataRole.UserRole) if item else None
                            if (ct and ct[0] == '_label_marker'
                                    and len(ct) > 1 and ct[1] == target):
                                self._cmd_list.setCurrentRow(ci)
                                self._cmd_list.scrollToItem(
                                    item,
                                    QAbstractItemView.ScrollHint.PositionAtCenter)
                                break
                        self._mw.log_message(
                            f'Event Editor: jumped to "{target}"')
                        return

        # Search 2: The target label might be inside a page's command list
        # as an inline label, even if not tracked in _sub_labels.
        # Scan command lists for _label_marker matching the target.
        for ei, ev in enumerate(self._objects):
            pages = ev.get('_pages', [])
            for pi, page in enumerate(pages):
                for ct in page.get('commands', []):
                    if (ct and ct[0] == '_label_marker'
                            and len(ct) > 1 and ct[1] == target):
                        self.obj_combo.setCurrentIndex(ei)
                        if pi != self._current_page_idx:
                            self.page_tabs.setCurrentIndex(pi)
                        self._display_page(page)
                        for ci in range(self._cmd_list.count()):
                            item = self._cmd_list.item(ci)
                            cd = item.data(Qt.ItemDataRole.UserRole) if item else None
                            if (cd and cd[0] == '_label_marker'
                                    and len(cd) > 1 and cd[1] == target):
                                self._cmd_list.setCurrentRow(ci)
                                self._cmd_list.scrollToItem(
                                    item,
                                    QAbstractItemView.ScrollHint.PositionAtCenter)
                                break
                        self._mw.log_message(
                            f'Event Editor: jumped to "{target}"')
                        return

        # Search 3: Find which parent script calls/gotos this target,
        # then navigate to the parent event
        for ei, ev in enumerate(self._objects):
            script = ev.get('script', '')
            if not script:
                continue
            # Check if this event's script tree references the target
            visited = set()
            queue = [script]
            while queue:
                lbl = queue.pop(0)
                if lbl in visited:
                    continue
                visited.add(lbl)
                if lbl == target:
                    # Found it — navigate to this event
                    self.obj_combo.setCurrentIndex(ei)
                    self._mw.log_message(
                        f'Event Editor: jumped to event containing "{target}"')
                    return
                for ct in self._all_scripts.get(lbl, []):
                    t = self._extract_goto_target(ct) if ct else None
                    if t and t not in visited:
                        queue.append(t)

        self._mw.log_message(
            f'Event Editor: could not find script "{target}"')

    def _build_position_overrides(self):
        """Scan OnTransition / map scripts for setobjectxyperm commands.

        Builds a lookup so condition pages can show the effective NPC
        position instead of the base map.json position.

        The lookup maps:
            (local_id, var_or_flag, value) → (x, y, source_label, cmd_index)

        This works globally for any map — it scans ALL loaded scripts for
        conditional branches that lead to setobjectxyperm.
        """
        self._pos_overrides: dict[tuple, tuple] = {}

        # Find all scripts that contain setobjectxyperm/setobjectxy
        pos_scripts: dict[str, list[tuple[str, str, str]]] = {}  # label → [(local_id, x, y)]
        for label, cmds in self._all_scripts.items():
            for ci, ct in enumerate(cmds):
                if not ct or ct[0] not in ('setobjectxyperm', 'setobjectxy'):
                    continue
                if len(ct) >= 4:
                    pos_scripts.setdefault(label, []).append(
                        (str(ct[1]).strip(), str(ct[2]), str(ct[3])))
                elif len(ct) > 1:
                    parts = [p.strip() for p in str(ct[1]).split(',')]
                    if len(parts) >= 3:
                        pos_scripts.setdefault(label, []).append(
                            (parts[0], parts[1], parts[2]))

        if not pos_scripts:
            return

        # Now find which conditional calls/gotos lead to those scripts.
        # Walk all scripts looking for call_if_*/goto_if_* whose targets
        # (directly or one hop away) contain setobjectxyperm.
        for label, cmds in self._all_scripts.items():
            for ct in cmds:
                if not ct:
                    continue
                cmd = ct[0]

                # Extract condition info and target
                cond_var = None
                cond_val = None
                cond_flag = None
                target = None

                if cmd in ('call_if_eq', 'goto_if_eq') and len(ct) >= 4:
                    cond_var = ct[1]
                    cond_val = str(ct[2])
                    target = str(ct[3]).strip()
                elif cmd in ('call_if_ne', 'goto_if_ne') and len(ct) >= 4:
                    cond_var = ct[1]
                    cond_val = f'!{ct[2]}'
                    target = str(ct[3]).strip()
                elif cmd in ('call_if_set', 'goto_if_set') and len(ct) >= 3:
                    cond_flag = ct[1]
                    cond_val = 'SET'
                    target = str(ct[2]).strip()
                elif cmd in ('call_if_unset', 'goto_if_unset') and len(ct) >= 3:
                    cond_flag = ct[1]
                    cond_val = 'UNSET'
                    target = str(ct[2]).strip()

                if not target:
                    continue

                # Check if target directly has position commands
                positions = pos_scripts.get(target)
                if not positions:
                    # One hop: check targets reachable from the target script
                    for sub_ct in self._all_scripts.get(target, []):
                        sub_target = self._extract_goto_target(sub_ct) if sub_ct else None
                        if sub_target and sub_target in pos_scripts:
                            positions = pos_scripts[sub_target]
                            break

                if not positions:
                    continue

                # Register each position override
                for local_id, x, y in positions:
                    if cond_var:
                        key = (local_id, cond_var, cond_val)
                    elif cond_flag:
                        key = (local_id, cond_flag, cond_val)
                    else:
                        continue
                    self._pos_overrides[key] = (x, y, target)

    def _get_position_for_page(self, obj: dict, page: dict) -> tuple[int, int] | None:
        """Return (x, y) override for a condition page, or None.

        Matches the page's condition var/flag against OnTransition position
        overrides. If the exact (var, value) match isn't found, tries
        matching just the variable name (shows the last known position for
        any state of that variable).
        """
        if not hasattr(self, '_pos_overrides') or not self._pos_overrides:
            return None

        local_id = str(obj.get('local_id', ''))
        if not local_id:
            return None

        _conds = self._page_conditions(page)
        cond_cmd = _conds[0] if _conds else None
        if not cond_cmd:
            return None

        cmd = cond_cmd[0]
        # Extract the var/flag this page checks
        if cmd in ('goto_if_set', 'goto_if_unset'):
            flag = cond_cmd[1] if len(cond_cmd) > 1 else ''
            # For goto_if_set page, the position was set when flag was UNSET
            # (OnTransition set up the position, then something set the flag)
            # Check both orientations
            for check_val in ('SET', 'UNSET'):
                key = (local_id, flag, check_val)
                if key in self._pos_overrides:
                    x, y, _ = self._pos_overrides[key]
                    try:
                        return (int(x), int(y))
                    except ValueError:
                        pass
        elif cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                     'goto_if_ge', 'goto_if_le', 'goto_if_gt'):
            var = cond_cmd[1] if len(cond_cmd) > 1 else ''
            val = str(cond_cmd[2]) if len(cond_cmd) > 2 else ''

            # Exact match first
            key = (local_id, var, val)
            if key in self._pos_overrides:
                x, y, _ = self._pos_overrides[key]
                try:
                    return (int(x), int(y))
                except ValueError:
                    pass

            # Fuzzy: any position override for this NPC + this variable
            # (different value — the position was set for a previous state)
            for okey, (x, y, _src) in self._pos_overrides.items():
                if okey[0] == local_id and okey[1] == var:
                    try:
                        return (int(x), int(y))
                    except ValueError:
                        pass

        return None

    def _save_position_to_script(self, obj: dict, new_x: int, new_y: int):
        """Write edited X/Y back to the setobjectxyperm command in a script.

        When a condition page shows an overridden position from OnTransition,
        editing X/Y should update the script command, not the base map.json.
        """
        source = self._current_pos_override_source
        if not source or source not in self._all_scripts:
            return

        local_id = str(obj.get('local_id', ''))
        cmds = self._all_scripts[source]
        for i, ct in enumerate(cmds):
            if not ct or ct[0] not in ('setobjectxyperm', 'setobjectxy'):
                continue
            # Match the local_id
            if len(ct) >= 4 and str(ct[1]).strip() == local_id:
                cmds[i] = (ct[0], ct[1], str(new_x), str(new_y))
                return
            elif len(ct) > 1:
                parts = [p.strip() for p in str(ct[1]).split(',')]
                if len(parts) >= 3 and parts[0] == local_id:
                    cmds[i] = (ct[0], f'{local_id}, {new_x}, {new_y}')
                    return

    def _apply_position_override(self, obj: dict, page: dict | None):
        """Update X/Y spinboxes if this page has a position override.

        When an OnTransition script sets a different position for this NPC
        based on a flag/var condition that matches this page's condition,
        the spinboxes show that position instead of the base map.json one.
        A tooltip indicates the override source.
        """
        self._current_pos_override_source = None

        if not page or obj.get('_event_type') != 'object':
            # Reset to base position styling
            self.x_spin.setToolTip('')
            self.y_spin.setToolTip('')
            self.x_spin.setStyleSheet('')
            self.y_spin.setStyleSheet('')
            return

        # Block signals so spinbox changes don't trigger dirty tracking
        self.x_spin.blockSignals(True)
        self.y_spin.blockSignals(True)

        override = self._get_position_for_page(obj, page)
        if override:
            x, y = override
            self.x_spin.setValue(x)
            self.y_spin.setValue(y)
            # Find the source label for the tooltip
            source = ''
            if self._page_conditions(page) and hasattr(self, '_pos_overrides'):
                local_id = str(obj.get('local_id', ''))
                for okey, (ox, oy, src) in self._pos_overrides.items():
                    if okey[0] == local_id and ox == str(x) and oy == str(y):
                        source = src
                        break
            self._current_pos_override_source = source
            tip = f'Position set by script: {source}' if source else 'Position from OnTransition script'
            self.x_spin.setToolTip(tip)
            self.y_spin.setToolTip(tip)
            self.x_spin.setStyleSheet('QSpinBox { background-color: #3a3a20; }')
            self.y_spin.setStyleSheet('QSpinBox { background-color: #3a3a20; }')
        else:
            # Reset to base position from the object dict
            self.x_spin.setValue(int(obj.get('x', 0)))
            self.y_spin.setValue(int(obj.get('y', 0)))
            self.x_spin.setToolTip('')
            self.y_spin.setToolTip('')
            self.x_spin.setStyleSheet('')
            self.y_spin.setStyleSheet('')

        self.x_spin.blockSignals(False)
        self.y_spin.blockSignals(False)

    # ─────────────────────────────────────────────────────────────────────
    # State Appearance (per-page NPC look / behaviour → On Transition script)
    # ─────────────────────────────────────────────────────────────────────
    def _display_page_appearance(self, obj: dict, page: dict | None):
        """Show/populate the State Appearance box for a condition page.

        Only object events on a non-default (condition) page get this box —
        the default page's look is the NPC's base look from Event Properties.
        """
        box = self._appearance_box
        if (not page or obj.get('_event_type') != 'object'
                or self._page_is_default(page)):
            box.hide()
            return

        # Read the stored appearance and BLOCK the widgets' signals BEFORE doing
        # anything to them. Populating the combo with addItems() fires
        # currentTextChanged (it moves '' → the first item), which — if not
        # blocked — runs _on_appearance_edited → _collect_page_appearance with
        # the widgets still empty/unchecked, silently wiping the movement out of
        # this page's _appearance the instant tab 2 is first opened. That was the
        # "State Appearance never saves" bug.
        appr = page.get('_appearance') or {}
        widgets = (self._appr_move_check, self._appr_move_combo,
                   self._appr_pos_check, self._appr_pos_x, self._appr_pos_y)
        for w in widgets:
            w.blockSignals(True)

        # Fill the movement dropdown once (search-as-you-type). Keep header/
        # Porymap order — do NOT sort (custom types stay grouped at the bottom).
        if self._appr_move_combo.count() == 0:
            moves = list(ConstantsManager.MOVEMENT_TYPES)
            self._appr_move_combo.addItems(moves)
            comp = QCompleter(moves, self._appr_move_combo)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            comp.setFilterMode(Qt.MatchFlag.MatchContains)
            self._appr_move_combo.setCompleter(comp)

        has_move = bool(appr.get('movement'))
        self._appr_move_check.setChecked(has_move)
        self._appr_move_combo.setEnabled(has_move)
        if has_move:
            mv = str(appr['movement'])
            i = self._appr_move_combo.findText(mv)
            if i >= 0:
                self._appr_move_combo.setCurrentIndex(i)
            else:
                self._appr_move_combo.setEditText(mv)
        else:
            self._appr_move_combo.setCurrentIndex(-1)
            self._appr_move_combo.setEditText('')

        has_pos = appr.get('x') is not None and appr.get('y') is not None
        self._appr_pos_check.setChecked(has_pos)
        self._appr_pos_x.setEnabled(has_pos)
        self._appr_pos_y.setEnabled(has_pos)
        self._appr_pos_x.setValue(int(appr.get('x', obj.get('x', 0))))
        self._appr_pos_y.setValue(int(appr.get('y', obj.get('y', 0))))

        for w in widgets:
            w.blockSignals(False)
        box.show()

    def _fold_scene_appearance(self, map_name: str):
        """Read the map's existing On Transition and fold each NPC scene state
        into the matching condition page's State Appearance — but ONLY for
        'pure' scene Set scripts (movement / position / graphic + return). A Set
        script that also runs other commands stays as a read-only map-script
        pseudo-event and is preserved verbatim on save, so nothing is lost."""
        from eventide.backend.eventide_utils import (
            parse_scene_scripts, _scene_argparts)

        try:
            states, _preamble = parse_scene_scripts(map_name, self._all_scripts)
        except Exception as e:
            return
        if not states:
            return

        _PURE = {'setobjectmovementtype', 'setobjectxyperm', 'setvar', 'return'}

        def _is_pure(set_label):
            body = self._all_scripts.get(set_label, []) or []
            for b in body:
                if not b:
                    continue
                if b[0] == 'setvar':
                    p = _scene_argparts(b)
                    if not p or 'VAR_OBJ_GFX_ID_0' not in p[0]:
                        return False
                elif b[0] not in _PURE:
                    return False
            return True

        def _norm(cond):
            return tuple(str(x) for x in cond)

        for obj in self._objects:
            if obj.get('_event_type') != 'object':
                continue
            lid = self._normalize_local_id(str(obj.get('local_id', '')))
            if not lid:
                continue
            pages = obj.get('_pages', []) or []
            for s in states:
                if s.get('localid') != lid:
                    continue
                set_label = s.get('set_label', '')
                if not _is_pure(set_label):
                    continue  # complex script — leave it read-only
                appr: dict = {'_set_label': set_label}
                if s.get('movement'):
                    appr['movement'] = s['movement']
                if s.get('x') is not None and s.get('y') is not None:
                    appr['x'] = s['x']
                    appr['y'] = s['y']
                if len(appr) == 1:  # only the label, nothing to show
                    continue
                # Attach to the page whose primary condition matches this state.
                cond = _norm(s['condition'])
                for p in pages:
                    if self._page_is_default(p):
                        continue
                    conds = self._page_conditions(p)
                    if conds and _norm(conds[0]) == cond:
                        p['_appearance'] = appr
                        break

    def _update_release_warning(self):
        """Show RELEASE_ALL_WARNING for an NPC whose current page needs it."""
        lbl = getattr(self, 'release_warn_lbl', None)
        if lbl is None:
            return
        idx = getattr(self, '_current_obj_idx', -1)
        objs = getattr(self, '_objects', None) or []
        is_npc = (0 <= idx < len(objs)
                  and objs[idx].get('_event_type', 'object') == 'object')
        lbl.setText(RELEASE_ALL_WARNING
                    if is_npc and release_all_leaves_npc_frozen(
                        getattr(self, '_cmd_tuples', None))
                    else '')

    def _update_movement_warning(self, *_):
        """Warn when the chosen base movement type can't turn to face the player.

        MOVEMENT_TYPE_NONE (and INVISIBLE) use an empty engine callback that
        never processes held movements — so `lock`/`faceplayer` set the turn but
        nothing applies it, and the NPC stays frozen facing its spawn direction.
        """
        mv = self.movement_combo.currentText().strip().upper()
        frozen = mv in ('MOVEMENT_TYPE_NONE', 'MOVEMENT_TYPE_INVISIBLE')
        if frozen:
            self.movement_warn_lbl.setText(
                "⚠ This freezes the sprite — faceplayer can't turn this NPC. "
                "Use Face Down / Look Around for a talking NPC.")
        else:
            self.movement_warn_lbl.setText('')

    def _on_appearance_edited(self, *_):
        """A State Appearance widget changed — enable/disable rows, store it."""
        if self._loading:
            return
        self._appr_move_combo.setEnabled(self._appr_move_check.isChecked())
        self._appr_pos_x.setEnabled(self._appr_pos_check.isChecked())
        self._appr_pos_y.setEnabled(self._appr_pos_check.isChecked())
        self._collect_page_appearance()
        self._mark_dirty()

    def _collect_page_appearance(self):
        """Write the State Appearance widgets into the current page's data."""
        if self._current_obj_idx < 0 or self._current_obj_idx >= len(self._objects):
            return
        obj = self._objects[self._current_obj_idx]
        if obj.get('_event_type') != 'object':
            return
        pages = obj.get('_pages', [])
        idx = self._current_page_idx
        if idx < 0 or idx >= len(pages):
            return
        page = pages[idx]
        if self._page_is_default(page):
            page.pop('_appearance', None)
            return
        appr: dict = {}
        # Remember the original Set-script label (from a folded-in scene) so a
        # round-trip keeps the same label instead of renaming it.
        prev = page.get('_appearance') or {}
        if prev.get('_set_label'):
            appr['_set_label'] = prev['_set_label']
        if self._appr_move_check.isChecked():
            mv = self._appr_move_combo.currentText().strip()
            if mv:
                appr['movement'] = mv
        if self._appr_pos_check.isChecked():
            appr['x'] = self._appr_pos_x.value()
            appr['y'] = self._appr_pos_y.value()
        # Keep the appearance if it has real content, OR if it remembers a
        # folded-in Set label (so clearing it can REMOVE the on-map state on
        # save rather than silently leaving the old scene script in place).
        if ('movement' in appr) or ('x' in appr) or ('_set_label' in appr):
            page['_appearance'] = appr
        else:
            page.pop('_appearance', None)

    # ─────────────────────────────────────────────────────────────────────
    # Page display
    # ─────────────────────────────────────────────────────────────────────

    def _default_tab_pinned(self) -> bool:
        """True when the first page tab is the default page of an NPC or
        sign — the one tab that never moves. The default is the fallback,
        checked last no matter where its tab sits, so letting it drag (or
        letting another tab displace it) would show an order the engine
        ignores."""
        if not (0 <= self._current_obj_idx < len(self._objects)):
            return False
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages') or []
        return (obj.get('_event_type') in ('object', 'bg')
                and not obj.get('_raw_mode')
                and bool(pages)
                and self._page_is_default(pages[0]))

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """Stop a drag of the pinned default tab before it starts:
        pressing the first tab while the default sits there turns tab
        dragging off until the mouse is released, so the tab never even
        wiggles (selecting it still works — the press itself is not
        consumed). The tabMoved undo in _on_page_tab_moved remains the
        backstop, and also catches another tab being dropped INTO
        slot 0."""
        bar = self.page_tabs.tabBar()
        if watched is bar:
            if (event.type() == QEvent.Type.MouseButtonPress
                    and bar.isMovable()
                    and self._default_tab_pinned()
                    and bar.tabAt(event.position().toPoint()) == 0):
                bar.setMovable(False)
                self._default_tab_press_block = True
            elif (event.type() == QEvent.Type.MouseButtonRelease
                  and self._default_tab_press_block):
                self._default_tab_press_block = False
                bar.setMovable(True)
        return super().eventFilter(watched, event)

    def _on_page_tab_moved(self, frm: int, to: int):
        """The user dragged a page tab: mirror the move into the page
        list, immediately, so tab order and check order stay one thing.

        Qt has already moved the tab when this runs, and emits the
        follow-up currentChanged AFTER it — so `_current_page_idx` must
        be adjusted here, before that signal flushes the live command
        list into `pages[_current_page_idx]`. The tab widgets themselves
        are empty placeholders; the page dicts are the only state."""
        if self._tab_move_reverting:
            return
        if self._loading or not (0 <= self._current_obj_idx
                                 < len(self._objects)):
            return
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages') or []
        # Movability is off for triggers (stage order belongs to the
        # counter values) and Raw Pages; this is only a backstop.
        if (obj.get('_event_type') not in ('object', 'bg')
                or obj.get('_raw_mode')
                or not (0 <= frm < len(pages) and 0 <= to < len(pages))
                or frm == to):
            return
        # The default page is pinned to the first tab. Undo any move that
        # touches slot 0 while the default sits there — the page data is
        # never mirrored for an undone move, so nothing can corrupt the
        # default; condition tabs (slot 1 onward) still drag freely.
        # Probe-verified: a nested moveTab inside this handler restores
        # the order cleanly, and the single currentChanged Qt emits
        # afterwards carries the final (unchanged) index.
        if (frm == 0 or to == 0) and self._page_is_default(pages[0]):
            self._tab_move_reverting = True
            try:
                self.page_tabs.tabBar().moveTab(to, frm)
            finally:
                self._tab_move_reverting = False
            return
        pages.insert(to, pages.pop(frm))
        cur = self._current_page_idx
        if cur == frm:
            cur = to
        elif frm < cur <= to:
            cur -= 1
        elif to <= cur < frm:
            cur += 1
        self._current_page_idx = cur
        self._renumber_page_tabs()
        self._refresh_stage_header()
        self._mark_dirty()

    def _on_page_changed(self, idx):
        self._collect_current_page()
        self._current_page_idx = idx
        if self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages', [])
        if 0 <= idx < len(pages):
            self._display_page(pages[idx])
            self._update_conditions_box(pages[idx], pages)
            self._apply_position_override(obj, pages[idx])
            self._display_page_appearance(obj, pages[idx])

    def _display_page(self, page: dict):
        from eventide.backend.eventide_utils import resugar_choices
        # A new page means a new history: replaying an undo onto a different
        # page's commands would be silent corruption.
        self._clear_undo()
        self._cmd_list.clear()
        self._cmd_tuples: list[tuple] = []

        # The page dict stores raw pokefirered primitives (msgbox YESNO +
        # compare/goto + sub-labels). Collapse that idiom into RMXP-style
        # Show-Choices / When[Yes] / When[No] / Branch-End markers for display.
        commands = resugar_choices(page.get('commands', []))
        for cmd_tuple in commands:
            # During initial load, append directly (don't use insert-before-empty logic)
            text = _stringize(cmd_tuple)
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, cmd_tuple)
            _apply_cmd_color(item, cmd_tuple)
            self._cmd_list.addItem(item)
            self._cmd_tuples.append(cmd_tuple)

        # Add the empty @> insertion line at the bottom (like RMXP)
        self._cmd_list.addItem(_make_insertion_line())
        self._reindent_list()

    def _add_list_item(self, cmd_tuple: tuple, at_idx: int = -1):
        """Add a command tuple to the list as a display string."""
        text = _stringize(cmd_tuple)

        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, cmd_tuple)
        _apply_cmd_color(item, cmd_tuple)

        if at_idx < 0:
            # Insert before the empty @> line at the bottom — and before any
            # trailing `end`/`return`, or the appended command would sit
            # after the script terminator where the game never runs it
            # (confirmed 2026-11-26: a fresh run-once trigger plus one
            # appended command saved the command as dead code after `end`).
            pos = len(self._cmd_tuples)
            while (pos > 0 and self._cmd_tuples[pos - 1]
                   and str(self._cmd_tuples[pos - 1][0]) in ('end', 'return')):
                pos -= 1
            self._cmd_list.insertItem(pos, item)
            self._cmd_tuples.insert(pos, cmd_tuple)
        else:
            self._cmd_list.insertItem(at_idx, item)
            self._cmd_tuples.insert(at_idx, cmd_tuple)
        self._reindent_list()
        return item

    def _refresh_item(self, idx: int):
        """Update the display text for a single list item."""
        if 0 <= idx < len(self._cmd_tuples):
            item = self._cmd_list.item(idx)
            if item:
                cmd_tuple = self._cmd_tuples[idx]
                item.setText(_stringize(cmd_tuple))
                item.setData(Qt.ItemDataRole.UserRole, cmd_tuple)
                # Reset to default color, then apply type-based color
                item.setForeground(self._cmd_list.palette().text().color())
                _apply_cmd_color(item, cmd_tuple)

    def refresh_display_names(self):
        """Re-render all command list items with current display names.

        Called after _set_display_data() updates the module-level name dicts,
        so that items already on screen pick up the new friendly names and
        color coding.
        """
        for i in range(self._cmd_list.count()):
            item = self._cmd_list.item(i)
            if item is None:
                continue
            cmd_tuple = item.data(Qt.ItemDataRole.UserRole)
            if cmd_tuple is None:
                continue  # the empty @> insertion line
            item.setText(_stringize(cmd_tuple))
            item.setForeground(self._cmd_list.palette().text().color())
            _apply_cmd_color(item, cmd_tuple)

    def _collect_current_page(self):
        if self._current_obj_idx < 0 or self._current_obj_idx >= len(self._objects):
            return
        obj = self._objects[self._current_obj_idx]
        # A hidden item is edited in its own panel; the command list is not
        # its UI and still holds whatever was displayed before — including
        # the PREVIOUS MAP's commands. Syncing those into its page made the
        # save auto-create a phantom script for it and write a stray
        # "script" key into map.json (caught by the untouched-save sweep,
        # 2026-11-25). There is nothing of a hidden item's to collect here.
        if (obj.get('_event_type') == 'bg'
                and str(obj.get('type') or '') == 'hidden_item'):
            return
        # A Raw Page's UI is the text view, not the command list — the list
        # still holds whatever was displayed before (same contamination
        # shape as hidden items above). Raw pages change only through the
        # Raw Code editor.
        if obj.get('_raw_mode'):
            return
        pages = obj.get('_pages', [])
        if 0 <= self._current_page_idx < len(pages):
            from eventide.backend.eventide_utils import desugar_choices
            page = pages[self._current_page_idx]
            # Expand the display markers back into raw primitives so the page
            # dict, cross-tab mirrors, save and navigation all see real
            # pokefirered commands (msgbox YESNO + compare/goto + sub-labels).
            base = page.get('_label') or (obj.get('script') or 'EventScript')
            page['commands'] = desugar_choices(list(self._cmd_tuples), base)
        # Also capture any per-page State Appearance edits for this page.
        self._collect_page_appearance()

    def _normalize_local_id(self, raw: str) -> str:
        """Turn whatever the user typed in the ID field into a VALID
        LOCALID_<MAP>_<NAME> C constant (or '' if blank).

        The build turns an object's local_id into `#define <local_id> <index>`,
        so a macro name that starts with a digit or has punctuation (e.g. the
        user typing `001`) breaks the compile. This lets the user type a plain
        word — `Jim` → `LOCALID_PEWTERCITY_JIM`, `001` → `LOCALID_PEWTERCITY_001` —
        and keeps an already-valid `LOCALID_*` unchanged."""
        raw = (raw or '').strip()
        if not raw:
            return ''
        if re.fullmatch(r'LOCALID_[A-Za-z0-9_]+', raw):
            return raw
        map_name = self._map_dir.name if self._map_dir else 'MAP'
        map_up = re.sub(r'[^A-Za-z0-9]+', '_', map_name).upper().strip('_')
        name_up = re.sub(r'[^A-Za-z0-9]+', '_', raw).upper().strip('_')
        if not name_up:
            return ''
        return f'LOCALID_{map_up}_{name_up}' if map_up else f'LOCALID_{name_up}'

    def _set_trigger_row_visible(self, visible: bool):
        """Show the trigger gate editor only for coord_events. The row sits
        inside the Active-when header box, which every event type shares, so
        the row itself must come and go with the event type."""
        for w in (getattr(self, 'trigger_row', None),
                  getattr(self, 'trigger_warn_lbl', None)):
            if w is not None:
                w.setVisible(visible)

    # ─────────────────────────────────────────────────────────────────────
    # Stage pages (Phase 2) — the header, the After-this-page selector
    # ─────────────────────────────────────────────────────────────────────

    @staticmethod
    def _current_coord_rows(obj: dict) -> list:
        """The map.json rows behind this trigger: its stack, or itself."""
        return obj.get('_stage_rows') or [obj]

    def _stage_page_row(self, obj: dict, page: dict) -> dict:
        rows = self._current_coord_rows(obj)
        si = page.get('_stage', 0) if isinstance(page, dict) else 0
        return rows[si] if 0 <= si < len(rows) else rows[0]

    def _stage_numeric_values(self, obj: dict) -> list:
        from eventide.backend.trigger_stages import _parse_stage_value
        return [_parse_stage_value(r.get('var_value'))
                for r in self._current_coord_rows(obj)]

    def _page_live_commands(self, obj: dict, page: dict) -> list:
        """A page's commands, reading the live list when it is on screen."""
        pages = obj.get('_pages') or []
        try:
            is_current = (self._objects[self._current_obj_idx] is obj
                          and pages.index(page) == self._current_page_idx)
        except (ValueError, IndexError):
            is_current = False
        if is_current and self._cmd_tuples is not None:
            return list(self._cmd_tuples)
        return list(page.get('commands') or [])

    def _page_progression_locked(self, obj: dict, page: dict):
        """(locked, why): may the After selector rewrite this page's tail?

        Locked when the write would land in someone else's script: a page
        whose merged commands include a sub-label another event uses, or a
        stage whose script IS another trigger's script (vanilla's
        multi-tile rows share one script across tiles — a per-tile edit
        would silently change all of them).
        """
        page_label = str(page.get('_label') or obj.get('script') or '')
        cmds = self._page_live_commands(obj, page)
        for cmd in cmds:
            if cmd and cmd[0] == '_label_marker' and len(cmd) > 1:
                sub = str(cmd[1])
                if self._label_referenced_elsewhere(
                        sub, self._all_scripts, page_label):
                    return True, (
                        'Part of this page is a script other events also '
                        'use, so the editor won’t rewrite its ending '
                        'here — use Edit Raw Code to change it '
                        'deliberately.')
        row = self._stage_page_row(obj, page)
        rscript = str(row.get('script') or '')
        if rscript:
            for other in self._objects:
                if other is obj:
                    continue
                if str(other.get('script') or '') == rscript:
                    return True, (
                        'This page’s script is shared with another '
                        'trigger (a multi-tile row) — changing its '
                        'ending here would change every tile. Use Edit '
                        'Raw Code to do that deliberately.')
                for r in other.get('_stage_rows') or ():
                    if str(r.get('script') or '') == rscript:
                        return True, (
                            'This page’s script is shared with '
                            'another trigger (a multi-tile row) — '
                            'changing its ending here would change every '
                            'tile. Use Edit Raw Code to do that '
                            'deliberately.')
        return False, ''

    def _condition_validity_text(self, conds) -> str:
        """An in-editor warning when a condition references something
        the game build cannot accept, instead of letting it fail hours
        later as an assembler error nothing connects back to this page.

        Two levels: text that is not even a C identifier (spaces,
        punctuation) is a hard error — the build WILL fail. An
        identifier without the family prefix that the project's own
        headers don't define is flagged as probably wrong, but not
        condemned: a constant can live in another header. Nothing is
        ever discarded; the warning names the field and the fix."""
        problems: list[str] = []
        for c in conds or []:
            if not c or len(c) < 2:
                continue
            kind = ('flag' if c[0] in ('goto_if_set', 'goto_if_unset')
                    else 'variable')
            name = str(c[1]).strip()
            if not re.fullmatch(r'[A-Za-z_]\w*', name):
                problems.append(
                    f'“{name}” is not a usable {kind} name — the game '
                    f'build would fail on it. Pick one from the '
                    f'{kind.capitalize()} list above, or type its hex '
                    'id (e.g. 0x4050).')
                continue
            known = (ConstantsManager.FLAGS_ALL if kind == 'flag'
                     else ConstantsManager.VARS_ALL)
            if (known and not name.startswith(('VAR_', 'FLAG_'))
                    and name not in known):
                problems.append(
                    f'“{name}” is not a known {kind} in this project — '
                    'if it is not defined anywhere, the game build '
                    'will fail. Pick one from the list above or type '
                    'its hex id.')
        return '\n'.join(problems)

    def _page_shadow_text(self, pages: list, idx: int) -> str:
        """A warning when the condition page at *idx* can provably never
        run: some EARLIER condition page (pages are checked in tab order)
        matches in every situation this one would. Empty when nothing is
        provable — a missing warning never means a page is reachable,
        only that the editor cannot be sure. Default pages never shadow:
        they are checked last regardless of their tab."""
        from eventide.backend.eventide_utils import page_shadowed_by
        mine = self._page_conditions(pages[idx])
        if not mine:
            return ''
        for j in range(idx):
            earlier = self._page_conditions(pages[j])
            if earlier and page_shadowed_by(earlier, mine):
                return (f'This page can never run: page {j + 1} is '
                        'checked first and already matches whenever '
                        'these conditions hold. Move this page to an '
                        'earlier tab to give it priority.')
        return ''

    def _refresh_stage_header(self):
        """Fill the Active-when header for the current page — every event
        type gets one, in the same spot — plus, for walking triggers, the
        gate explainer and the After-this-page box."""
        box = getattr(self, '_stage_box', None)
        if box is None:
            return
        obj = (self._objects[self._current_obj_idx]
               if 0 <= self._current_obj_idx < len(self._objects) else None)
        etype = obj.get('_event_type') if obj else None
        if obj is None or etype not in ('coord', 'object', 'bg'):
            box.hide()
            self._after_box.hide()
            self._cond_rows_box.show()
            return
        if obj.get('_raw_mode'):
            # Raw Page: the script is preserved verbatim, not parsed into
            # pages, so the flag/variable condition rows have nothing to
            # edit and hide. A raw TRIGGER's gate is map.json data — always
            # safe — so its header and editor stay live.
            self._after_box.hide()
            self._cond_rows_box.hide()
            if etype != 'coord':
                box.hide()
                return
            var = str(obj.get('var') or '').strip()
            value = str(obj.get('var_value', '0'))
            self._stage_lbl.setText(
                f'Active when: {var or "(no variable)"} = {value}')
            self._cond_note_lbl.setText(
                'The engine checks this before the script runs — '
                'stepping on the tile does nothing unless it matches.')
            self._cond_note_lbl.show()
            self._page_shadow_lbl.hide()
            box.show()
            return
        self._cond_rows_box.show()
        pages = obj.get('_pages') or []
        if not (0 <= self._current_page_idx < len(pages)):
            box.hide()
            self._after_box.hide()
            return
        page = pages[self._current_page_idx]

        if etype != 'coord':
            # NPC / sign: the header is built from the page's own flag and
            # variable conditions — the SAME sentence shape triggers use,
            # so "when does this page run" always reads from one place.
            # Engine truth stays intact: these conditions are checked when
            # the player interacts, not by stepping on a tile, and the
            # note says so. The unconditioned page is named for what it
            # IS — the fallback the saved script reaches only when no
            # condition page matched — never "always active", which reads
            # as if it beat the other pages.
            self._after_box.hide()
            conds = self._page_conditions(page)
            n = len(pages)
            i = self._current_page_idx
            verb = ('talks to this NPC' if etype == 'object'
                    else 'interacts with this event')
            box.setToolTip(_tt(
                'How the game picks a page: when the player '
                f'{verb.replace("this NPC", "the NPC")}, each condition '
                'page is checked in tab order and the FIRST one whose '
                'conditions all match runs. The default page runs only '
                'when none match.'))
            shadow = ''
            if conds:
                head = f'Active when: {self._conditions_text(conds)}'
                if n > 1:
                    head += f'   — page {i + 1} of {n}'
                note = (f'Checked when the player {verb} — condition '
                        'pages are checked in tab order, and the first '
                        'one whose conditions match runs.')
                shadow = '\n'.join(s for s in (
                    self._condition_validity_text(conds),
                    self._page_shadow_text(pages, i)) if s)
            elif n > 1:
                # Only the FIRST condition-less page is the event's
                # fallback (its entry point). A later page without
                # conditions is simply unreachable — usually a New Page
                # whose condition hasn't been set yet — and calling it
                # "Default" would be a lie.
                first_def = next(
                    (j for j, p2 in enumerate(pages)
                     if self._page_is_default(p2)), None)
                if i == first_def:
                    head = ('Default page — runs when no other page '
                            f'matches   — page {i + 1} of {n}')
                    note = (f'The fallback: when the player {verb}, '
                            'every condition page is checked first (in '
                            'tab order); this page runs only when none '
                            'of them match.')
                    if i != 0:
                        # Condition edits can leave the fallback off the
                        # first tab (dragging no longer can — moves
                        # touching the pinned default's slot are undone).
                        # Nothing changes — the fallback is checked last
                        # wherever its tab sits — and reopening shows the
                        # canonical order.
                        note += (' Its tab position makes no difference, '
                                 'and reopening the map shows it first '
                                 'again.')
                else:
                    head = f'No conditions yet   — page {i + 1} of {n}'
                    note = (f'When the player {verb}, condition pages '
                            'are checked first and the default page '
                            'answers every remaining case — so a page '
                            'without a condition never gets a turn.')
                    shadow = ('This page can never run until you give '
                              'it a condition. Tick Flag or Variable '
                              'above to say when it applies.')
            else:
                head = 'Default page — this event’s only page'
                note = (f'It runs every time the player {verb}. Pages '
                        'added later are checked before it, in tab '
                        'order.')
            self._stage_lbl.setText(head)
            self._cond_note_lbl.setText(note)
            self._cond_note_lbl.setVisible(bool(note))
            self._page_shadow_lbl.setText(shadow)
            self._page_shadow_lbl.setVisible(bool(shadow))
            box.show()
            return

        from eventide.backend.trigger_stages import (
            AFTER_ADVANCE, AFTER_CUSTOM, AFTER_NEVER,
            classify_progression, is_boulder_pad, is_temp_var,
            _parse_stage_value)
        self._page_shadow_lbl.hide()
        box.setToolTip(_tt(
            'A walking trigger: the engine compares its counter variable '
            'BEFORE running any script — the tile does nothing unless '
            'the value matches. Stages are the values that one counter '
            'steps through.'))
        rows = self._current_coord_rows(obj)
        row = self._stage_page_row(obj, page)
        var = str(obj.get('var') or '').strip()
        value = str(row.get('var_value', '0'))
        n = len(rows)
        stage_idx = page.get('_stage', 0)

        self._stage_ui_updating = True
        try:
            # Keep the Fires-while value box and the height layer in step
            # with THIS page's stage.
            if n > 1:
                self.trigger_val_combo.set_value(value)
                self.elev_spin.blockSignals(True)
                self.elev_spin.setValue(int(row.get('elevation', 3) or 0))
                self.elev_spin.blockSignals(False)

            if is_boulder_pad(row):
                self._stage_lbl.setText(
                    'Boulder switch: runs when a boulder lands on this '
                    'tile. Walking over it never fires it, and the '
                    'variable is ignored.')
                self._after_combo.hide()
                self._after_box.hide()
                self._cond_note_lbl.hide()
                self._stage_note_lbl.hide()
                box.show()
                return

            head = f'Active when: {var or "(no variable)"} = {value}'
            if n > 1:
                head += f'   — stage {stage_idx + 1} of {n}'
            self._stage_lbl.setText(head)

            # The gate explainer: what the counter above IS, and how it
            # differs from the flag/variable condition rows below it.
            gate_notes = ['The engine checks this before the script runs '
                          '— stepping on the tile does nothing unless the '
                          'counter matches. Flag and Variable below are '
                          'extra checks inside the script, on top of it.']
            if is_temp_var(var):
                gate_notes.append(
                    'Temporary variable: it resets to 0 every time the '
                    'map loads, so progress only lasts the visit.')
            self._cond_note_lbl.setText('\n'.join(gate_notes))
            self._cond_note_lbl.show()

            notes: list[str] = []

            cmds = self._page_live_commands(obj, page)
            values = self._stage_numeric_values(obj)
            own = _parse_stage_value(value)
            kind, written = classify_progression(
                cmds, var, {v for v in values if v is not None})
            if kind == AFTER_ADVANCE and written == own:
                # Writing its own gate value re-arms the page — honest
                # custom scripting (per-visit state machines do this).
                kind = AFTER_CUSTOM

            locked, why = self._page_progression_locked(obj, page)

            combo = self._after_combo
            combo.blockSignals(True)
            combo.clear()
            selected = -1
            if kind == AFTER_CUSTOM:
                # Shown as the current state, but never a lock: picking a
                # standard outcome below REPLACES the script's own counter
                # writes — that is how a backwards arrangement (fires on
                # the value it sets) gets repaired.
                combo.addItem('Custom — the script manages the '
                              'counter itself', ('custom', None))
                selected = 0
                notes.append(
                    'This script changes its counter in its own way. '
                    'Picking an option below replaces those counter '
                    'writes.')
            for j, r in enumerate(rows):
                if r is row:
                    continue
                v = _parse_stage_value(r.get('var_value'))
                if v is None:
                    continue
                combo.addItem(f'Advance — page {j + 1} takes '
                              f'over (sets {var} to {v})',
                              ('advance', v))
                if kind == AFTER_ADVANCE and written == v:
                    selected = combo.count() - 1
            combo.addItem('Run again every time', ('repeat', None))
            if kind == AFTER_NEVER and is_temp_var(var):
                retire_label = ('Not again this visit (temporary '
                                'variable — resets when the map '
                                'reloads)')
            elif is_temp_var(var):
                retire_label = ('Not again this visit (temporary '
                                'variable)')
            else:
                retire_label = 'Never run again'
            if kind == AFTER_NEVER:
                retire_label += f' (sets {var} to {written})'
                combo.addItem(retire_label, ('retire', written))
                selected = combo.count() - 1
            else:
                combo.addItem(retire_label, ('retire', None))
            combo.addItem('Another event decides — this page '
                          'leaves the counter alone',
                          ('elsewhere', None))
            if selected < 0:
                # No counter write in the script: temp vars genuinely
                # repeat; a lasting counter is usually moved on by
                # something else (the dominant vanilla pattern). The two
                # read identically from the saved game, so say so rather
                # than pretend the editor can tell them apart.
                want = 'repeat' if is_temp_var(var) else 'elsewhere'
                for i in range(combo.count()):
                    if combo.itemData(i)[0] == want:
                        selected = i
                        break
                if not is_temp_var(var):
                    notes.append(
                        'This script leaves the counter alone. "Run '
                        'again" and "Another event decides" save '
                        'identically — the choice is a description, '
                        'not a script change.')
            combo.setCurrentIndex(max(0, selected))
            combo.blockSignals(False)
            combo.setEnabled(not locked)
            combo.show()
            if locked and why:
                notes.append(why)
            self._stage_note_lbl.setText('\n'.join(notes))
            self._stage_note_lbl.setVisible(bool(notes))
            box.show()
            self._after_box.show()
        finally:
            self._stage_ui_updating = False

    def _on_trigger_gate_edited(self, *_):
        """A hand edit to the Fires-while variable or value: write it to
        the stage the user is looking at, immediately."""
        if (self._loading or getattr(self, '_stage_ui_updating', False)
                or not (0 <= self._current_obj_idx < len(self._objects))):
            return
        obj = self._objects[self._current_obj_idx]
        if obj.get('_event_type') != 'coord':
            return
        rows = self._current_coord_rows(obj)
        changed = False
        var = self.trigger_var_picker.selected_constant().strip()
        if var:
            for row in rows:
                if str(row.get('var') or '') != var:
                    row['var'] = var
                    changed = True
        value = str(self.trigger_val_combo.selected_value()).strip()
        pages = obj.get('_pages') or []
        cur_row = (self._stage_page_row(obj, pages[self._current_page_idx])
                   if 0 <= self._current_page_idx < len(pages) else obj)
        if value and str(cur_row.get('var_value')) != value:
            cur_row['var_value'] = value
            changed = True
        if changed:
            self._mark_dirty()
            self._refresh_stage_header()

    def _remove_progression_setvars(self, var: str):
        from eventide.backend.trigger_stages import find_progression_setvars
        hits = find_progression_setvars(self._cmd_tuples, var)
        for i in reversed(hits):
            self._cmd_tuples.pop(i)
            self._cmd_list.takeItem(i)
        if hits:
            self._reindent_list()

    def _insert_progression_setvar(self, var: str, value):
        """Place the counter write where vanilla puts it: at the tail of
        the script, before any trailing release/releaseall and the
        terminator — the point of successful completion. (Verified against
        Route 22, Oak's Lab and Pallet Town, which all advance their scene
        counters there; placing it at the start would mark the scene done
        even when a battle loss or an early exit cut it short.)"""
        pos = len(self._cmd_tuples)
        while (pos > 0 and self._cmd_tuples[pos - 1]
               and str(self._cmd_tuples[pos - 1][0]) in ('end', 'return')):
            pos -= 1
        while (pos > 0 and self._cmd_tuples[pos - 1]
               and str(self._cmd_tuples[pos - 1][0]) in ('release',
                                                         'releaseall')):
            pos -= 1
        self._add_list_item(('setvar', f'{var}, {value}'), pos)

    def _on_after_changed(self, idx: int):
        """Apply the After-this-page choice to the page's own script."""
        if (self._loading or getattr(self, '_stage_ui_updating', False)
                or idx < 0):
            return
        data = self._after_combo.itemData(idx)
        if not data:
            return
        kind, value = data
        if kind == 'custom':
            return
        if not (0 <= self._current_obj_idx < len(self._objects)):
            return
        obj = self._objects[self._current_obj_idx]
        if obj.get('_event_type') != 'coord':
            return
        pages = obj.get('_pages') or []
        if not (0 <= self._current_page_idx < len(pages)):
            return
        page = pages[self._current_page_idx]
        rows = self._current_coord_rows(obj)
        row = self._stage_page_row(obj, page)
        var = str(self.trigger_var_picker.selected_constant()
                  or obj.get('var') or '').strip()

        if kind in ('repeat', 'elsewhere'):
            from eventide.backend.trigger_stages import (
                find_progression_setvars)
            if not find_progression_setvars(self._cmd_tuples, var):
                # Both no-write choices save identically — with no counter
                # write to remove, flipping between them is a description,
                # not an edit. Marking it dirty would re-render an
                # untouched script for nothing (save-safety audit).
                self._refresh_stage_header()
                return
            self._push_undo()
            self._remove_progression_setvars(var)
        else:
            self._push_undo()
            if kind == 'retire' and value is None:
                if len(rows) == 1:
                    # The old Run-once repair, kept verbatim: a lasting
                    # variable, armed while it is 0, retired by setting 1.
                    if not var or var.startswith('VAR_TEMP'):
                        if var.startswith('VAR_TEMP'):
                            # The user may WANT once-per-visit; keep their
                            # temporary variable and retire within the
                            # visit instead of claiming silently.
                            value = 1
                        else:
                            var = self._claim_free_variable()
                            if not var:
                                QMessageBox.warning(
                                    self, 'Never run again',
                                    'No free saved variable could be '
                                    'found. Free one up in Variables && '
                                    'Flags first.')
                                self._refresh_stage_header()
                                return
                            self.trigger_var_picker.set_constant(var)
                            for r in rows:
                                r['var'] = var
                    if value is None:
                        value = 1
                    self._stage_ui_updating = True
                    try:
                        self.trigger_val_combo.set_value('0')
                    finally:
                        self._stage_ui_updating = False
                    row['var_value'] = '0'
                else:
                    from eventide.backend.trigger_stages import (
                        next_free_stage_value)
                    value = next_free_stage_value(
                        {v for v in self._stage_numeric_values(obj)
                         if v is not None})
            self._remove_progression_setvars(var)
            self._insert_progression_setvar(var, value)
        self._mark_dirty()
        self._update_trigger_warning()
        self._refresh_stage_header()

    def _commands_of(self, idx: int, obj: dict) -> list:
        """This event's commands, taking unsaved edits into account.

        The selected event's live list is what the user is looking at and what
        Save will write, so the scan must read it rather than the copy loaded
        from disk — otherwise fixing something leaves it listed as a problem,
        and breaking something shows nothing.
        """
        if idx == self._current_obj_idx and self._cmd_tuples is not None:
            return list(self._cmd_tuples)
        out: list = []
        for page in obj.get('_pages', []) or []:
            out.extend(page.get('commands', []) or [])
        return out

    def scan_problems(self) -> list[dict]:
        """Everything wrong with this map's events, worst first.

        Every check here already exists somewhere in the editor and already
        reports in the one dialog it belongs to. The point of gathering them is
        that none of these failures says anything IN GAME — a trigger that
        never fires, a scene that replays, a command missing a value — so
        without a list the only way to find them is to open every event and
        look. They are also exactly the problems this map had.

        Returns dicts of {severity, event, event_idx, cmd_idx, text}.
        """
        problems: list[dict] = []
        for idx, obj in enumerate(getattr(self, '_objects', None) or []):
            etype = obj.get('_event_type', 'object')
            name = self.obj_combo.itemText(idx) if idx < self.obj_combo.count() \
                else (obj.get('script') or f'event {idx}')
            commands = self._commands_of(idx, obj)

            if etype == 'coord' and obj.get('_stage_rows'):
                # A staged trigger: the single-trigger checks mislead here
                # (a stage armed by its sibling page would be called
                # "never fires"). Instead: every stage whose value nothing
                # in the stack writes — and that is not the counter's
                # starting 0 — gets a NOTE pointing at the vanilla
                # armed-elsewhere pattern, never an error.
                from eventide.backend.trigger_stages import (
                    find_progression_setvars, setvar_value, is_temp_var)
                var = str(obj.get('var') or '')
                armed = {'0'}
                for p in obj.get('_pages') or []:
                    pcmds = self._page_live_commands(obj, p)
                    for i in find_progression_setvars(pcmds, var):
                        armed.add(str(setvar_value(pcmds[i])))
                if not is_temp_var(var):
                    for si, row in enumerate(obj['_stage_rows']):
                        v = str(row.get('var_value', ''))
                        if v not in armed:
                            problems.append({
                                'severity': 'note', 'event': name,
                                'event_idx': idx, 'cmd_idx': None,
                                'text': (
                                    f'page {si + 1} fires while {var} == '
                                    f'{v}, and nothing on this tile sets '
                                    f'that value — make sure another '
                                    f'event arms it.')})
            elif etype == 'coord':
                found = trigger_condition_problem(
                    obj.get('var', ''), obj.get('var_value', '0'), commands)
                if found:
                    problems.append({'severity': found[0], 'event': name,
                                     'event_idx': idx, 'cmd_idx': None,
                                     'text': found[1]})

            for cmd_idx, cmd in enumerate(commands):
                if not cmd:
                    continue
                # A required parameter left empty fails the BUILD, so it is the
                # most severe thing on this list.
                try:
                    from eventide.backend.macro_params import (
                        missing_required, describe_missing)
                    missing = missing_required(_PROJECT_ROOT, str(cmd[0]),
                                               cmd[1:])
                except Exception:
                    missing = []
                if missing:
                    problems.append({
                        'severity': 'error', 'event': name, 'event_idx': idx,
                        'cmd_idx': cmd_idx,
                        'text': describe_missing(str(cmd[0]), missing
                                                 ).split('\n')[0]})
                # Steps shared with another scene: editing here changes there.
                if str(cmd[0]) == 'applymovement' and len(cmd) > 2:
                    users = _movement_users(str(cmd[2]).strip())
                    if len(users) > 1:
                        problems.append({
                            'severity': 'note', 'event': name,
                            'event_idx': idx, 'cmd_idx': cmd_idx,
                            'text': f'Movement {cmd[2]} is shared by '
                                    f'{len(users)} scenes — editing its '
                                    f'steps changes all of them.'})

        order = {'error': 0, 'warning': 1, 'note': 2}
        problems.sort(key=lambda p: (order.get(p['severity'], 3), p['event']))
        return problems

    _SEVERITY_FACE = {
        'error':   ('✕', '#e74c3c', 'Will not work'),
        'warning': ('⚠', '#ffb74d', 'Works, but not as intended'),
        'note':    ('ℹ', '#64b5f6', 'Worth knowing'),
    }

    def _on_show_problems(self):
        """List everything wrong with this map, and jump to any of it."""
        problems = self.scan_problems()
        dlg = QDialog(self)
        dlg.setWindowTitle('Problems on this map')
        dlg.resize(760, 420)
        lay = QVBoxLayout(dlg)

        if not problems:
            lay.addWidget(QLabel(
                'Nothing to report — every trigger fires and stops when '
                'it should, every command has the values the build needs, and '
                'no scene is sharing another’s steps.'))
        else:
            counts = {}
            for p in problems:
                counts[p['severity']] = counts.get(p['severity'], 0) + 1
            summary = ', '.join(
                f'{counts[s]} {self._SEVERITY_FACE[s][2].lower()}'
                for s in ('error', 'warning', 'note') if s in counts)
            lay.addWidget(QLabel(f'{len(problems)} found — {summary}. '
                                 f'Double-click one to go to it.'))

        lst = QListWidget()
        lst.setAlternatingRowColors(True)
        for p in problems:
            face, colour, _title = self._SEVERITY_FACE.get(
                p['severity'], ('•', '#cccccc', ''))
            where = p['event']
            if p['cmd_idx'] is not None:
                where = f'{where}, step {p["cmd_idx"] + 1}'
            item = QListWidgetItem(f'{face}  {where}\n      {p["text"]}')
            item.setForeground(QColor(colour))
            item.setData(Qt.ItemDataRole.UserRole, p)
            lst.addItem(item)
        lay.addWidget(lst, 1)

        def _go(item):
            p = item.data(Qt.ItemDataRole.UserRole)
            if not p:
                return
            dlg.accept()
            self._jump_to_problem(p)

        lst.itemDoubleClicked.connect(_go)

        row = QHBoxLayout()
        row.addStretch()
        btn_go = QPushButton('Go to')
        btn_go.clicked.connect(
            lambda: _go(lst.currentItem()) if lst.currentItem() else None)
        btn_go.setEnabled(bool(problems))
        row.addWidget(btn_go)
        btn_close = QPushButton('Close')
        btn_close.clicked.connect(dlg.reject)
        row.addWidget(btn_close)
        lay.addLayout(row)
        dlg.exec()

    def _jump_to_problem(self, problem: dict):
        """Select the event — and the step — a problem is about."""
        idx = problem.get('event_idx', -1)
        if not (0 <= idx < self.obj_combo.count()):
            return
        self.obj_combo.setCurrentIndex(idx)
        cmd_idx = problem.get('cmd_idx')
        if cmd_idx is not None and 0 <= cmd_idx < len(self._cmd_tuples):
            self._cmd_list.setCurrentRow(cmd_idx)
            self._cmd_list.setFocus()

    def _claim_free_variable(self) -> str:
        """A lasting variable nothing else uses, for a Run-once trigger.

        Prefers a plain numbered slot over a NAMED one: a free-but-named
        variable like VAR_QUEST_LOG_MON_COUNTS is unreferenced today and
        obviously reserved for something, so it must not be handed out without
        being asked for.
        """
        candidates: list[str] = []
        if self._root_dir:
            try:
                candidates = var_flag_manager.auto_claim_names(
                    var_flag_manager.cached_scan(self._root_dir, 'var'))
            except Exception:
                candidates = []
        generic = [v for v in candidates if re.fullmatch(r'VAR_0x[0-9A-Fa-f]+', v)]
        pool = generic or candidates
        # Anything this session has already handed out but not yet saved.
        taken = set()
        for obj in getattr(self, '_objects', None) or []:
            val = str(obj.get('var', '') or '')
            if val.startswith('VAR_'):
                taken.add(val)
            for page in obj.get('_pages', []) or []:
                for cmd in page.get('commands', []) or []:
                    for part in cmd or ():
                        if isinstance(part, str):
                            taken.update(re.findall(r'\bVAR_\w+\b', part))
        for name in pool:
            if name not in taken:
                return name
        return ''

    def _run_once_setvar_index(self, var: str):
        """Where the command list switches this trigger off, if it does.

        A `setvar <var>, <anything but 0>` is the off switch, because the
        condition fires on 0. Returns its index or None.
        """
        if not var:
            return None
        want = var.strip().upper()
        for i, cmd in enumerate(self._cmd_tuples or []):
            if not cmd or str(cmd[0]) != 'setvar' or len(cmd) < 2:
                continue
            parts = [p.strip() for p in str(cmd[1]).split(',')]
            if (parts and parts[0].upper() == want
                    and len(parts) > 1 and parts[1] not in ('0', '')):
                return i
        return None

    # The Run-once tick box and its handlers (`_is_run_once`,
    # `_sync_run_once_check`, `_on_run_once_toggled`) were folded into the
    # "After this page" selector (Phase 2): choosing "Never run again" on a
    # single-stage trigger performs the identical arrangement — claim a
    # lasting variable, arm at 0, retire by setting 1, keep releaseall last
    # — and the selector reads the state back from the script the same way,
    # so it can never claim something the script does not do.

    def _on_find_unused_trigger_var(self):
        """Hand "Fires while:" a variable nothing else in the project uses.

        Same picking rule as "Never run again" (`_claim_free_variable`):
        a lasting variable, plain numbered slots preferred over named ones,
        anything already handed out this session skipped.
        """
        current = self.trigger_var_picker.selected_constant().strip()
        if (current.startswith('VAR_')
                and not current.upper().startswith('VAR_TEMP')):
            body = f'This trigger already fires on {current}.\n\n'
            if self._run_once_setvar_index(current) is not None:
                body += ('Its script sets that variable at the end (the '
                         'never-run-again arrangement). The Set Variable '
                         'step will be moved to the new variable along '
                         'with it.\n\n')
            body += 'Find a different variable anyway?'
            if QMessageBox.question(
                    self, 'Find Unused Variable', body,
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel
            ) != QMessageBox.StandardButton.Yes:
                return
        claimed = self._claim_free_variable()
        if not claimed:
            QMessageBox.information(
                self, 'Find Unused Variable',
                'No free variable could be found in this project.\n\n'
                'Open Variables & Flags to review which ones could be '
                'reclaimed.')
            return
        # Keep the Run-once pair together: the script's closing Set Variable
        # must name the variable the trigger fires on, or the scene plays
        # forever and the tick box quietly unticks itself.
        idx = self._run_once_setvar_index(current) if current else None
        if idx is not None:
            # Undo covers the command list only, so push a snapshot just when
            # the list is about to change.
            self._push_undo()
            old_val = str(self._cmd_tuples[idx][1]).split(',', 1)[1].strip()
            self._cmd_tuples[idx] = ('setvar', f'{claimed}, {old_val}')
            self._refresh_item(idx)
        self.trigger_var_picker.set_constant(claimed)
        self._mark_dirty()
        self._refresh_stage_header()
        self._mw.log_message(
            f'Event Editor: trigger variable set to {claimed}'
            + (f' (was {current})' if current else ''))

    def _update_trigger_warning(self):
        """Explain the three ways a trigger's condition goes wrong.

        All three are invisible in game — the trigger simply does nothing, or
        does it every time — and none of them is reported anywhere else.
        """
        if not hasattr(self, 'trigger_warn_lbl'):
            return
        obj = (self._objects[self._current_obj_idx]
               if 0 <= self._current_obj_idx < len(self._objects) else None)
        if obj is not None and obj.get('_stage_rows'):
            # A staged trigger: the single-trigger checks mislead here (a
            # stage armed by its sibling page would be called "never
            # fires"). A stage's value is fine when it is 0 (a fresh
            # counter), or when SOME page of the stack writes it; anything
            # else may be armed from another map — vanilla's dominant
            # pattern — so it is a pointer, not an error.
            from eventide.backend.trigger_stages import (
                find_progression_setvars, setvar_value, is_temp_var)
            var = str(obj.get('var') or '').strip()
            value = str(self.trigger_val_combo.selected_value()).strip()
            armed = {'0'}
            for p in obj.get('_pages') or []:
                cmds = self._page_live_commands(obj, p)
                for i in find_progression_setvars(cmds, var):
                    armed.add(str(setvar_value(cmds[i])))
            if value not in armed and not is_temp_var(var):
                self.trigger_warn_lbl.setText(
                    f'⚠ Nothing on this tile sets {var} to {value} '
                    f'— make sure another event arms this page, or '
                    f'it will never run.')
            else:
                self.trigger_warn_lbl.setText('')
            return
        problem = trigger_condition_problem(
            self.trigger_var_picker.selected_constant(),
            self.trigger_val_combo.selected_value(),
            self._cmd_tuples)
        self.trigger_warn_lbl.setText(
            f'⚠ {problem[1]}' if problem else '')

    def _update_resolved_local_id(self):
        """Show the LOCALID_* constant the typed name will become."""
        if not hasattr(self, 'obj_id_resolved_lbl'):
            return
        raw = self.obj_id_edit.text().strip()
        if not raw:
            self.obj_id_resolved_lbl.setText('')
            return
        resolved = self._normalize_local_id(raw)
        if resolved == raw:
            self.obj_id_resolved_lbl.setText(f'internal name: {resolved}')
        else:
            self.obj_id_resolved_lbl.setText(f'→ becomes  {resolved}')

    def _collect_current(self):
        self._collect_current_page()
        if self._current_obj_idx < 0 or self._current_obj_idx >= len(self._objects):
            return
        obj = self._objects[self._current_obj_idx]
        etype = obj.get('_event_type', 'object')
        if etype == 'coord':
            rows = self._current_coord_rows(obj)
            # Blank variable is left alone rather than written as an empty
            # string, which the build rejects. One counter drives every
            # stage of a stack, so the variable applies to all rows; the
            # value belongs to the stage the user is looking at.
            var = self.trigger_var_picker.selected_constant().strip()
            if var:
                for row in rows:
                    row['var'] = var
                pages = obj.get('_pages') or []
                cur_row = (self._stage_page_row(
                    obj, pages[self._current_page_idx])
                    if 0 <= self._current_page_idx < len(pages) else obj)
                cur_row['var_value'] = str(
                    self.trigger_val_combo.selected_value()).strip() or '0'
            # Position and height layer are editable for triggers (Phase 1)
            # — the spinboxes show the real values, so writing them back is
            # a no-op until the user actually moves the trigger. A stack
            # IS its tile, so moving it moves every stage together; the
            # height layer stays per stage (vanilla legally mixes a 0
            # wildcard into a stack, and flattening that would change rows
            # nobody edited).
            for row in rows:
                row['x'] = self.x_spin.value()
                row['y'] = self.y_spin.value()
            pages = obj.get('_pages') or []
            elev_row = (self._stage_page_row(
                obj, pages[self._current_page_idx])
                if 0 <= self._current_page_idx < len(pages) else obj)
            elev_row['elevation'] = self.elev_spin.value()
        # Only write back editable properties for NPC object events
        if etype == 'object':
            # A clone mirrors an object that lives on ANOTHER map: it has no
            # script, flag or elevation of its own, and its x can be
            # negative (a border object drawn beyond this map's edge). The
            # NPC widgets cannot represent that — the X spinbox clamps -8
            # to 0 — so writing them back MOVED the clone and stamped NPC
            # keys onto it on a save with no edits (caught by the
            # untouched-save sweep, 2026-11-25). Until the editor has real
            # clone fields, a clone's map.json entry is read-only here.
            if str(obj.get('type') or '') == 'clone':
                return
            # Only write local_id if non-empty.  An empty string causes
            # the build to fail with "local_id cannot be empty".  Objects
            # that never had a local_id should not get one added.
            lid = self._normalize_local_id(self.obj_id_edit.text())
            if lid:
                obj['local_id'] = lid
            elif 'local_id' in obj and not self.obj_id_edit.text().strip():
                # Field cleared — drop the id rather than write an empty one
                # (an empty local_id fails the build).
                obj.pop('local_id', None)

            # If current page has a position override from a script,
            # save edited X/Y back to the setobjectxyperm command in
            # _all_scripts rather than the base map.json position.
            if self._current_pos_override_source:
                self._save_position_to_script(
                    obj, self.x_spin.value(), self.y_spin.value())
            else:
                obj['x'] = self.x_spin.value()
                obj['y'] = self.y_spin.value()

            obj['script'] = self.script_edit.text()
            obj['graphics_id'] = self.gfx_combo.currentText()
            mv = self.movement_combo.currentText().strip()
            if mv:
                obj['movement_type'] = mv

            # Visibility flag. "0" is how map.json spells "no flag" — write
            # that rather than an empty string, which the build rejects.
            flag = self.obj_flag_combo.selected_constant().strip()
            obj['flag'] = flag if flag else '0'
            obj['elevation'] = self.elev_spin.value()
        elif etype == 'bg' and obj.get('type') == 'hidden_item':
            data = self._hidden_item_panel.collect()
            obj['item'] = data['item']
            obj['flag'] = data['flag']
            obj['quantity'] = data['quantity']
            obj['x'] = data['x']
            obj['y'] = data['y']
            obj['elevation'] = data['elevation']
            obj['underfoot'] = data['underfoot']

    # ─────────────────────────────────────────────────────────────────────
    # Command editing (double-click to open dialog)
    # ─────────────────────────────────────────────────────────────────────

    def _selected_cmd_idx(self) -> int:
        """Return the index of the currently selected command, or -1.

        The trailing "@>" line is recognised by having no command behind it
        rather than by being past the end of the list. Asking its POSITION
        meant that any time the list and the commands fell out of step, a real
        command was mistaken for the insertion line.
        """
        row = self._cmd_list.currentRow()
        if row < 0 or self._command_item(row) is None:
            return -1
        return row

    def _on_cmd_context_menu(self, pos):
        """Right-click context menu on the command list — Edit, Cut, Copy, Paste, Delete."""
        item = self._cmd_list.itemAt(pos)
        # Only move the selection when the click lands OUTSIDE it. Calling
        # setCurrentItem unconditionally collapses a multi-selection, so
        # right-clicking three selected rows to delete them deleted one.
        if item and not item.isSelected():
            self._cmd_list.setCurrentItem(item)
        idx = self._selected_cmd_idx()
        has_cmd = idx >= 0
        n_sel = len(self._selected_cmd_rows())
        many = f' ({n_sel})' if n_sel > 1 else ''

        menu = QMenu(self)
        act_undo = menu.addAction('Undo\tCtrl+Z')
        act_undo.setEnabled(bool(getattr(self, '_undo_stack', None)))
        act_redo = menu.addAction('Redo\tCtrl+Shift+Z')
        act_redo.setEnabled(bool(getattr(self, '_redo_stack', None)))
        menu.addSeparator()
        act_edit = menu.addAction('Edit')
        act_edit.setEnabled(has_cmd)
        menu.addSeparator()
        act_cut = menu.addAction(f'Cut{many}\tCtrl+X')
        act_cut.setEnabled(has_cmd)
        act_copy = menu.addAction(f'Copy{many}\tCtrl+C')
        act_copy.setEnabled(has_cmd)
        act_paste = menu.addAction('Paste\tCtrl+V')
        act_paste.setEnabled(bool(EventEditorTab._clipboard))
        act_dup = menu.addAction('Duplicate\tCtrl+D')
        act_dup.setEnabled(has_cmd)
        menu.addSeparator()
        act_up = menu.addAction('Move Up\tAlt+Up')
        act_up.setEnabled(has_cmd and idx > 0)
        act_down = menu.addAction('Move Down\tAlt+Down')
        act_down.setEnabled(has_cmd and idx < len(self._cmd_tuples) - 1)
        menu.addSeparator()
        act_insert = menu.addAction('Insert Command...')
        # Each entry inserts on its own trigger (lambdas), so nothing below
        # needs to dispatch on it.
        self._add_insert_template_actions(menu.addMenu('Insert Template'))
        act_del = menu.addAction(f'Delete{many}\tDel')
        act_del.setEnabled(has_cmd)
        menu.addSeparator()
        act_goto = menu.addAction('Go To →')
        act_goto.setEnabled(has_cmd)

        # Cross-editor navigation actions
        trainer_const = self._extract_trainer_const(idx) if has_cmd else ''
        item_const = self._extract_item_const(idx) if has_cmd else ''
        flag_var_const = self._extract_flag_var_const(idx) if has_cmd else ''
        sound_const = self._extract_sound_const(idx) if has_cmd else ''
        act_edit_trainer = act_edit_item = act_edit_label = act_open_sound = None
        if trainer_const or item_const or flag_var_const or sound_const:
            menu.addSeparator()
        if trainer_const:
            trainer_name = _resolve_name(trainer_const)
            act_edit_trainer = menu.addAction(
                f'Edit Trainer Party ({trainer_name})')
        if item_const:
            item_name = _resolve_name(item_const)
            act_edit_item = menu.addAction(
                f'Edit Item ({item_name})')
        if flag_var_const:
            label_name = _resolve_name(flag_var_const)
            act_edit_label = menu.addAction(
                f'Edit Label ({label_name})')
        if sound_const and _open_in_sound_editor_cb:
            act_open_sound = menu.addAction(
                f'Open in Sound Editor ({sound_const})')

        action = menu.exec(self._cmd_list.mapToGlobal(pos))
        if action == act_undo:
            self._on_undo()
        elif action == act_redo:
            self._on_redo()
        elif action == act_edit and has_cmd:
            self._on_edit_command(self._cmd_list.currentItem())
        elif action == act_cut:
            self._on_cut()
        elif action == act_copy:
            self._on_copy()
        elif action == act_paste:
            self._on_paste()
        elif action == act_dup:
            self._on_duplicate()
        elif action == act_up:
            self._on_move_up()
        elif action == act_down:
            self._on_move_down()
        elif action == act_insert:
            self._on_add_command()
        elif action == act_del:
            self._on_del_command()
        elif action == act_goto:
            self._on_goto_target()
        elif action and action == act_edit_trainer and trainer_const:
            self.jump_to_trainer.emit(trainer_const)
        elif action and action == act_edit_item and item_const:
            self.jump_to_item.emit(item_const)
        elif action and action == act_edit_label and flag_var_const:
            self.jump_to_label.emit(flag_var_const)
        elif action and action == act_open_sound and sound_const:
            _open_in_sound_editor_cb(sound_const)

    def _extract_trainer_const(self, idx: int) -> str:
        """Return TRAINER_* constant from the command at idx, or ''."""
        if idx < 0 or idx >= len(self._cmd_tuples):
            return ''
        cmd = self._cmd_tuples[idx]
        if not cmd or len(cmd) < 2:
            return ''
        args = cmd[1] if len(cmd) > 1 else ''
        for part in args.replace(',', ' ').split():
            if part.startswith('TRAINER_') and part != 'TRAINER_NONE':
                return part
        return ''

    def _extract_item_const(self, idx: int) -> str:
        """Return ITEM_* constant from the command at idx, or ''."""
        if idx < 0 or idx >= len(self._cmd_tuples):
            return ''
        cmd = self._cmd_tuples[idx]
        if not cmd or len(cmd) < 2:
            return ''
        args = cmd[1] if len(cmd) > 1 else ''
        for part in args.replace(',', ' ').split():
            if part.startswith('ITEM_') and part != 'ITEM_NONE':
                return part
        return ''

    def _extract_flag_var_const(self, idx: int) -> str:
        """Return FLAG_* or VAR_* constant from the command at idx, or ''."""
        if idx < 0 or idx >= len(self._cmd_tuples):
            return ''
        cmd_tuple = self._cmd_tuples[idx]
        if not cmd_tuple or len(cmd_tuple) < 2:
            return ''
        cmd = cmd_tuple[0]
        # Direct flag commands
        if cmd in ('setflag', 'clearflag', 'checkflag'):
            return str(cmd_tuple[1])
        # Direct var commands — the variable is the FIRST argument; with the
        # joined shape str(cmd_tuple[1]) is "VAR_X, value", which matches no
        # variable at all.
        if cmd in ('setvar', 'addvar', 'subvar', 'compare_var_to_value'):
            return _two_args(cmd_tuple)[0]
        # Conditional flag checks
        if cmd in ('goto_if_set', 'goto_if_unset', 'call_if_set', 'call_if_unset'):
            return str(cmd_tuple[1])
        # Conditional var comparisons
        if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt', 'goto_if_ge',
                   'goto_if_le', 'goto_if_gt', 'call_if_eq', 'call_if_ne',
                   'call_if_lt', 'call_if_ge'):
            arg = str(cmd_tuple[1])
            if arg.startswith(('FLAG_', 'VAR_')):
                return arg
        return ''

    def _extract_sound_const(self, idx: int) -> str:
        """Return the sound constant from a playbgm/playse/playfanfare command, or ''."""
        if idx < 0 or idx >= len(self._cmd_tuples):
            return ''
        cmd_tuple = self._cmd_tuples[idx]
        if not cmd_tuple or len(cmd_tuple) < 2:
            return ''
        cmd = cmd_tuple[0]
        if cmd in ('playbgm', 'playse', 'playfanfare'):
            return str(cmd_tuple[1])
        return ''

    def _on_edit_command(self, item: QListWidgetItem):
        """Double-click handler — open edit dialog for the clicked command."""
        idx = self._cmd_list.row(item)
        # The "@>" line is the one row with no command behind it, which is how
        # it is told apart here. Going by POSITION instead meant that once the
        # list and the commands fell out of step, double-clicking a real
        # command ADDED another one rather than opening it for editing — which
        # is what "clicking add text makes two boxes" was.
        if item.data(Qt.ItemDataRole.UserRole) is None:
            self._on_add_command()
            return
        if idx < 0 or idx >= len(self._cmd_tuples):
            return
        cmd_tuple = self._cmd_tuples[idx]
        # Label markers are not editable — they're structural dividers
        if cmd_tuple and cmd_tuple[0] == '_label_marker':
            return
        # Header-only commands (Lock, Face Player, Release All, End, …) have
        # nothing to edit — don't pop a useless "This command has no parameters"
        # dialog on double-click; just do nothing.
        if getattr(_widget_for_tuple(cmd_tuple), '_header_only', False):
            return
        # For applymovement, use the full edit dialog which includes
        # the Edit Steps button for the Move Route editor
        dlg = _CommandEditDialog(cmd_tuple, self)
        result_code = dlg.exec()
        if result_code in (QDialog.DialogCode.Accepted,
                           _CommandEditDialog.GoToResult):
            result = dlg.result_tuple()
            self._push_undo()
            self._cmd_tuples[idx] = result
            # Check if movement steps were modified
            widget = dlg._widget
            if isinstance(widget, _ApplyMovementWidget):
                mod = widget.get_modified_steps()
                if mod:
                    label, new_steps = mod
                    if label:
                        _ALL_SCRIPTS[label] = new_steps
                        if not hasattr(self, '_modified_movements'):
                            self._modified_movements = {}
                        self._modified_movements[label] = new_steps
            self._refresh_item(idx)
            self._reindent_list()
            self._mark_dirty()
            self._maybe_offer_condition_page(result)

            # Go To: navigate to the target label after saving
            if result_code == _CommandEditDialog.GoToResult:
                target = dlg._goto_label
                if target:
                    current_map = (self._map_dir.name
                                   if self._map_dir else None)
                    self._navigate_to_script_label(
                        target, current_map)

    def _maybe_offer_condition_page(self, cmd_tuple) -> None:
        """After a Set Flag edit, offer the obvious follow-up page.

        Setting a flag is almost always "this happened" — and the next thing
        the author wants is a page that runs once it has. Building that by
        hand means New Page, then tick Flag, then find the same flag again in
        a list of thousands. Offering it here is the whole difference between
        the two-page idiom being obvious and being folklore.

        Only fires when the flag is not already driving a page, so it cannot
        nag on a re-edit.
        """
        if (not cmd_tuple or cmd_tuple[0] != 'setflag'
                or len(cmd_tuple) < 2 or not cmd_tuple[1]):
            return
        flag = str(cmd_tuple[1]).strip()
        if not flag or self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages', [])

        # Already wired? Any page whose conditions mention this flag.
        for pg in pages:
            for cond in _pg_cond_tuples(pg):
                if len(cond) > 1 and str(cond[1]) == flag:
                    return

        ret = QMessageBox.question(
            self, 'Add a page for after this?',
            f'{_resolve_name(flag)} is now set by this script.\n\n'
            f'Add a new page that runs once that flag is ON — the "you have '
            f'already done this" version of this event?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if ret != QMessageBox.StandardButton.Yes:
            return

        self._collect_current_page()
        script = obj.get('script', '') or self._suggest_script_name(obj)
        new_label = f'{script}_{len(pages) + 1}'
        pages.append({
            'commands': [],
            '_label': new_label,
            '_short_label': f'Page {len(pages) + 1}',
            # The condition the page runs under. Target-less tuples under
            # `_conditions` — the shape _page_conditions / _pg_cond_tuples
            # read and _lower_page_conditions turns into real gotos on save.
            '_conditions': [('goto_if_set', flag)],
        })
        obj['_pages'] = pages
        self._display_object(self._current_obj_idx)
        self.page_tabs.setCurrentIndex(len(pages) - 1)
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: added page {len(pages)} for {flag}')

    def _on_add_command(self):
        cmd = _CommandSelectorDialog.get_command(self)
        if cmd:
            self._push_undo()
        if not cmd:
            return

        # Move Camera is a multi-command sequence — open the camera dialog
        if cmd == 'movecamera':
            self._on_add_camera_sequence()
            return

        # Show Choices: Yes/No inserts a four-marker branch block
        if cmd == 'choice_yesno':
            self._on_add_yesno_choice()
            return

        # For trainer battle variants, auto-scaffold text labels
        cmd_tuple = self._scaffold_command(cmd)

        idx = self._selected_cmd_idx()
        insert_at = idx + 1 if idx >= 0 else len(self._cmd_tuples)
        self._add_list_item(cmd_tuple, insert_at)
        self._cmd_list.setCurrentRow(insert_at)
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: added {cmd}')

    def _on_add_camera_sequence(self):
        """Open the Camera Move Route dialog and insert the full command sequence."""
        map_name = self._map_dir.name if self._map_dir else 'Map'
        result = _CameraMoveRouteDialog.create_sequence(
            map_name, _ALL_SCRIPTS, parent=self)
        if result is None:
            return

        commands, movements = result

        # Register all generated movement labels
        if not hasattr(self, '_modified_movements'):
            self._modified_movements = {}
        for label, steps in movements.items():
            _ALL_SCRIPTS[label] = steps
            self._all_scripts[label] = steps
            self._modified_movements[label] = steps
            if label not in _MOVEMENT_LABELS:
                _MOVEMENT_LABELS.append(label)

        # Insert all commands at current position
        idx = self._selected_cmd_idx()
        insert_at = idx + 1 if idx >= 0 else len(self._cmd_tuples)
        for i, cmd_tuple in enumerate(commands):
            self._add_list_item(cmd_tuple, insert_at + i)

        # Select the last inserted command
        if commands:
            self._cmd_list.setCurrentRow(insert_at + len(commands) - 1)

        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: added camera sequence ({len(commands)} commands, '
            f'{len(movements)} movement labels)')

    def _on_add_yesno_choice(self):
        """Insert an RPG-Maker-style Yes/No branch: Show Choices + When[Yes] +
        When[No] + Branch End. The user fills each branch by selecting the
        line inside it and adding commands. The question comes from a Text
        command placed ABOVE the Show Choices line."""
        block = [
            ('choice_yesno',),
            ('when_yes',),
            ('when_no',),
            ('branch_end',),
        ]
        idx = self._selected_cmd_idx()
        insert_at = idx + 1 if idx >= 0 else len(self._cmd_tuples)
        for i, ct in enumerate(block):
            self._add_list_item(ct, insert_at + i)
        # select the When[Yes] line so the next command drops into the Yes branch
        self._cmd_list.setCurrentRow(insert_at + 1)
        self._reindent_list()
        self._mark_dirty()
        self._mw.log_message('Event Editor: added Yes/No choice block')
        # nudge: if there's no message directly above, hint the user
        above = self._cmd_tuples[insert_at - 1] if insert_at > 0 else None
        if not (above and above[0] == 'message'):
            self._mw.log_message(
                'Tip: add a "Show Message" command just above the Yes/No block '
                '— its text becomes the question shown with the choice.')

    def _reindent_list(self):
        """Re-apply RMXP-style nesting indentation to every command row based
        on choice/when/branch_end depth. Called after any structural change."""
        depth = 0
        for i, ct in enumerate(self._cmd_tuples):
            head = ct[0] if ct else None
            if head == 'choice_yesno':
                ind = depth
                depth += 1
            elif head in ('when_yes', 'when_no'):
                ind = max(0, depth - 1)
            elif head == 'branch_end':
                depth = max(0, depth - 1)
                ind = depth
            else:
                ind = depth
            item = self._cmd_list.item(i)
            if item is None:
                continue
            if item.data(Qt.ItemDataRole.UserRole) is None:
                # Not a command. Writing a command's text here would turn the
                # trailing "@>" line into a convincing copy of one, and
                # deleting that copy would take a real command with it.
                continue
            pad = '      ' * ind
            base = _stringize(ct)
            item.setText('\n'.join(pad + ln for ln in base.split('\n')))
        self._update_release_warning()

    def _scaffold_command(self, cmd: str) -> tuple:
        """Build a command tuple with auto-created supporting data.

        For trainer battles, this creates text labels in text.inc
        with placeholder content so the game won't crash if built
        before editing.  Uses the map name for label prefixes.
        For applymovement, auto-creates a movement label with step_end.
        For most commands, just returns the bare (cmd,) tuple.
        """
        # Auto-scaffold applymovement with a new movement label
        if cmd == 'applymovement':
            map_name = self._map_dir.name if self._map_dir else 'Map'
            # Find next available movement number
            base = f'{map_name}_Movement_'
            n = 1
            while f'{base}{n}' in _ALL_SCRIPTS or f'{base}{n}' in self._all_scripts:
                n += 1
            mov_label = f'{base}{n}'
            # Create movement with a default face_player + step_end
            _ALL_SCRIPTS[mov_label] = [('face_player',), ('step_end',)]
            self._all_scripts[mov_label] = [('face_player',), ('step_end',)]
            if not hasattr(self, '_modified_movements'):
                self._modified_movements = {}
            self._modified_movements[mov_label] = [('face_player',), ('step_end',)]
            _MOVEMENT_LABELS.append(mov_label)
            return ('applymovement', 'OBJ_EVENT_ID_PLAYER', mov_label)

        if cmd not in ('trainerbattle_single', 'trainerbattle_double',
                        'trainerbattle_no_intro', 'trainerbattle_earlyrival'):
            return (cmd,)

        # Build label prefix from map name
        map_name = self._map_dir.name if self._map_dir else 'Map'
        prefix = f'{map_name}_Text'

        intro_label = f'{prefix}_Intro'
        defeat_label = f'{prefix}_Defeat'

        if cmd == 'trainerbattle_no_intro':
            if defeat_label not in self._texts:
                self._register_text(defeat_label, 'You won...$')
            return (cmd, f'TRAINER_NONE, {defeat_label}')

        elif cmd == 'trainerbattle_earlyrival':
            victory_label = f'{prefix}_Victory'
            if defeat_label not in self._texts:
                self._register_text(defeat_label, 'You won...$')
            if victory_label not in self._texts:
                self._register_text(victory_label, 'I won!$')
            return (cmd, f'TRAINER_NONE, 0, {defeat_label}, {victory_label}')

        else:
            # trainerbattle_single / _double
            if intro_label not in self._texts:
                self._register_text(intro_label, "Let's battle!$")
            if defeat_label not in self._texts:
                self._register_text(defeat_label, 'You won...$')
            if cmd == 'trainerbattle_double':
                not_enough_label = f'{prefix}_NotEnough'
                if not_enough_label not in self._texts:
                    self._register_text(not_enough_label,
                                        "You don't have enough\nPokémon for a battle!$")
                return (cmd, f'TRAINER_NONE, {intro_label}, {defeat_label}, {not_enough_label}')
            return (cmd, f'TRAINER_NONE, {intro_label}, {defeat_label}')

    # ─────────────────────────────────────────────────────────────────
    # Undo / redo for the command list
    #
    # Snapshot-based: a page's commands are a list of small tuples, so a copy
    # per edit costs nothing and cannot drift out of step with the widget the
    # way a stack of command objects can. History belongs to ONE page — it is
    # dropped whenever a different page, event or map is displayed, because an
    # undo that replayed onto someone else's page would be silent corruption.
    # ─────────────────────────────────────────────────────────────────────

    _UNDO_DEPTH = 50

    def _push_undo(self):
        """Remember the command list as it is right now, before changing it."""
        if not hasattr(self, '_undo_stack'):
            self._undo_stack, self._redo_stack = [], []
        self._undo_stack.append([tuple(t) for t in self._cmd_tuples])
        if len(self._undo_stack) > self._UNDO_DEPTH:
            self._undo_stack.pop(0)
        # Any fresh edit invalidates the redo branch.
        self._redo_stack.clear()

    def _clear_undo(self):
        self._undo_stack, self._redo_stack = [], []

    def _rebuild_cmd_list(self, tuples: list):
        """Repaint the list from a plain list of display tuples.

        _display_page() does the same job from the PAGE dict, which means
        re-running resugar_choices; a snapshot already holds the resugared
        display tuples, so only the second half of that work applies.
        """
        self._cmd_list.clear()
        self._cmd_tuples = [tuple(t) for t in tuples]
        for cmd_tuple in self._cmd_tuples:
            item = QListWidgetItem(_stringize(cmd_tuple))
            item.setData(Qt.ItemDataRole.UserRole, cmd_tuple)
            _apply_cmd_color(item, cmd_tuple)
            self._cmd_list.addItem(item)
        self._cmd_list.addItem(_make_insertion_line())
        self._reindent_list()

    def _on_undo(self):
        if not getattr(self, '_undo_stack', None):
            self._mw.log_message('Event Editor: nothing to undo')
            return
        self._redo_stack.append([tuple(t) for t in self._cmd_tuples])
        self._rebuild_cmd_list(self._undo_stack.pop())
        self._mark_dirty()
        self._mw.log_message('Event Editor: undo')

    def _on_redo(self):
        if not getattr(self, '_redo_stack', None):
            self._mw.log_message('Event Editor: nothing to redo')
            return
        self._undo_stack.append([tuple(t) for t in self._cmd_tuples])
        self._rebuild_cmd_list(self._redo_stack.pop())
        self._mark_dirty()
        self._mw.log_message('Event Editor: redo')

    def _selected_cmd_rows(self) -> list:
        """Every selected row that is a real command, lowest index first.

        The trailing empty "@>" line is a drop target, not a command, so it is
        filtered out — otherwise Select-All then Delete would try to delete it.
        """
        rows = sorted(self._cmd_list.row(i)
                      for i in self._cmd_list.selectedItems())
        return [r for r in rows if 0 <= r < len(self._cmd_tuples)]

    def _on_del_command(self):
        """Delete every selected row. EVERY row can be deleted — there is no
        row the editor refuses to remove (owner's rule, 2026-11-15).

        The rows that go are computed up front (`_delete_span` per row, then
        the union), and removed highest first, so a row that takes a whole
        Yes/No block with it can never shift the index of another selected row
        still waiting to be removed.
        """
        rows = self._selected_cmd_rows()
        if not rows:
            idx = self._selected_cmd_idx()
            if idx < 0 or idx >= len(self._cmd_tuples):
                return
            rows = [idx]
        doomed: set = set()
        for r in rows:
            doomed.update(self._delete_span(r))
        if not doomed:
            return
        self._push_undo()
        labels_gone = [self._cmd_tuples[j][1] for j in doomed
                       if self._cmd_tuples[j]
                       and self._cmd_tuples[j][0] == '_label_marker'
                       and len(self._cmd_tuples[j]) > 1]
        for j in sorted(doomed, reverse=True):
            self._cmd_tuples.pop(j)
            self._cmd_list.takeItem(j)
        new_idx = min(min(doomed), len(self._cmd_tuples) - 1)
        if new_idx >= 0:
            self._cmd_list.setCurrentRow(new_idx)
        self._reindent_list()
        self._mark_dirty()
        if len(rows) > 1:
            self._mw.log_message(
                f'Event Editor: deleted {len(doomed)} command(s)')
        self._warn_if_label_still_used(labels_gone)

    def _delete_span(self, idx: int) -> list:
        """The rows that deleting the row at *idx* removes.

        * A Label row goes on its own. The commands under it stay, and now
          belong to the label above.
        * A Show Choices line, or any of its When Yes / When No / Branch End
          lines, removes the WHOLE Yes/No block — a block missing one of those
          lines cannot be saved. These used to refuse; a row that cannot be
          deleted is not allowed in this editor.
        * A Yes/No line whose block is already broken (no matching partner)
          goes on its own, so it can always be cleaned up.
        * Anything else is just that row.
        """
        if idx < 0 or idx >= len(self._cmd_tuples):
            return []
        head = self._cmd_tuples[idx][0] if self._cmd_tuples[idx] else None
        if head in ('choice_yesno', 'when_yes', 'when_no', 'branch_end'):
            start = idx if head == 'choice_yesno' else self._choice_block_start(idx)
            end = self._choice_block_end(start) if start >= 0 else -1
            if start >= 0 and end >= idx:
                return list(range(start, end + 1))
        return [idx]

    def _choice_block_start(self, idx: int) -> int:
        """Index of the Show Choices line whose block holds the row at *idx*
        (a When Yes / When No / Branch End line), or -1 if there is none."""
        depth = 0
        for j in range(idx - 1, -1, -1):
            h = self._cmd_tuples[j][0] if self._cmd_tuples[j] else None
            if h == 'branch_end':
                depth += 1
            elif h == 'choice_yesno':
                if depth == 0:
                    return j
                depth -= 1
        return -1

    def _warn_if_label_still_used(self, labels) -> None:
        """Say so when a deleted Label row is still jumped to on this page.

        Deleting the row is always allowed. But a label this map defines that
        something still does `goto`/`call` to would no longer exist once
        saved, and the build would fail on it — worth one line in the log.
        Shared scripts (Std_ObtainItem and friends) live in their own files, so
        removing their row here never breaks anything.
        """
        external = getattr(self, '_external_script_labels', set()) or set()
        for label in labels:
            if label in external:
                continue
            still_used = any(
                ct and self._extract_goto_target(ct) == label
                for ct in self._cmd_tuples)
            if still_used:
                self._mw.log_message(
                    f'Event Editor: removed the label "{label}", but a command '
                    f'on this page still jumps to it. Point that command '
                    f'somewhere else (or Undo), or the build will fail.')

    def _choice_block_end(self, start: int) -> int:
        """Index of the branch_end matching the choice_yesno at *start*.

        Returns -1 when there is no matching Branch End. This used to fall
        back to the last command in the script, which meant deleting the
        header of an unbalanced block silently deleted everything from it to
        the end of the page. Saying "I could not find it" instead lets the
        callers refuse rather than guess at how much to take.
        """
        depth = 0
        for j in range(start + 1, len(self._cmd_tuples)):
            h = self._cmd_tuples[j][0] if self._cmd_tuples[j] else None
            if h == 'choice_yesno':
                depth += 1
            elif h == 'branch_end':
                if depth == 0:
                    return j
                depth -= 1
        return -1

    def _draggable_rows(self, rows) -> list:
        """The rows a drag is allowed to move, and what travels with them.

        Dragging follows the same structural rules as deleting, because the
        two can break a page in the same way. A Show Choices header carries
        its whole Yes/No block; the When and Branch End markers inside one
        cannot travel on their own, since that would leave the block
        unbalanced; and a label marker stays where it is. Without this, a drag
        could reorder a page into a shape no other part of the editor allows.
        """
        out: set = set()
        refused = False
        for r in rows:
            if not (0 <= r < len(self._cmd_tuples)):
                continue            # the trailing "@>" line is not a command
            head = self._cmd_tuples[r][0] if self._cmd_tuples[r] else None
            if head == '_label_marker':
                continue
            if head in ('when_yes', 'when_no', 'branch_end'):
                refused = True
                continue
            if head == 'choice_yesno':
                end = self._choice_block_end(r)
                if end < 0:
                    refused = True
                    continue
                out.update(range(r, end + 1))
                continue
            out.add(r)
        if refused and not out:
            self._mw.log_message(
                'Drag the "Show Choices" line to move the whole Yes/No block.')
        return sorted(out)

    def _on_rows_move_requested(self, rows, dest: int):
        """Move the dragged commands, then repaint the list from the result.

        The list widget is never asked to move its own rows — see
        ReorderableListWidget and reorder_rows for what Qt does to them if it
        is. Reordering here and repainting from the result also re-pins the
        trailing "@>" line to the bottom, where the rest of the editor
        assumes it is.
        """
        rows = self._draggable_rows(rows)
        if not rows:
            return
        moved, landed = reorder_rows(self._cmd_tuples, rows, dest)
        if moved == list(self._cmd_tuples):
            return                  # dropped where it already was
        self._push_undo()
        self._rebuild_cmd_list(moved)
        if landed:
            # setCurrentRow clears an extended selection, so it goes first.
            self._cmd_list.setCurrentRow(landed[0])
            for r in landed:
                item = self._cmd_list.item(r)
                if item is not None:
                    item.setSelected(True)
        self._mark_dirty()

    def _on_move_up(self):
        idx = self._selected_cmd_idx()
        if idx <= 0 or idx >= len(self._cmd_tuples):
            return
        # Swap in data
        self._cmd_tuples[idx], self._cmd_tuples[idx - 1] = (
            self._cmd_tuples[idx - 1], self._cmd_tuples[idx])
        # Swap in list widget
        self._refresh_item(idx)
        self._refresh_item(idx - 1)
        self._cmd_list.setCurrentRow(idx - 1)
        self._reindent_list()
        self._mark_dirty()

    def _on_move_down(self):
        idx = self._selected_cmd_idx()
        if idx < 0 or idx >= len(self._cmd_tuples) - 1:
            return
        self._cmd_tuples[idx], self._cmd_tuples[idx + 1] = (
            self._cmd_tuples[idx + 1], self._cmd_tuples[idx])
        self._refresh_item(idx)
        self._refresh_item(idx + 1)
        self._cmd_list.setCurrentRow(idx + 1)
        self._reindent_list()
        self._mark_dirty()

    def _on_duplicate(self):
        idx = self._selected_cmd_idx()
        if idx < 0 or idx >= len(self._cmd_tuples):
            return
        head = self._cmd_tuples[idx][0] if self._cmd_tuples[idx] else None
        # Copying one line out of a Yes/No block would leave the page with a
        # block the editor can no longer make sense of, so the same structural
        # rules apply here as to deleting and dragging: the whole block, or
        # nothing.
        if head in ('when_yes', 'when_no', 'branch_end'):
            self._mw.log_message(
                'Duplicate the "Show Choices" line to copy the whole Yes/No '
                'block.')
            return
        block = [self._cmd_tuples[idx]]
        if head == 'choice_yesno':
            end = self._choice_block_end(idx)
            if end < 0:
                self._mw.log_message(
                    'This "Show Choices" line has no "Branch End" to match it, '
                    'so the editor cannot tell what to copy.')
                return
            block = [self._cmd_tuples[j] for j in range(idx, end + 1)]
        self._push_undo()
        insert_at = idx + len(block)
        for i, ct in enumerate(block):
            self._add_list_item(ct, insert_at + i)
        self._cmd_list.setCurrentRow(insert_at)
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: duplicated {len(block)} command(s)')

    # ─────────────────────────────────────────────────────────────────────
    # Go To → navigation (follow goto/call/trainerbattle targets)
    # ─────────────────────────────────────────────────────────────────────

    def _extract_goto_target(self, cmd_tuple: tuple) -> str | None:
        """Extract the script label a command jumps/calls to, or None."""
        if not cmd_tuple:
            return None
        cmd = cmd_tuple[0]

        # Direct goto/call — target is arg[1]
        if cmd in ('goto', 'call') and len(cmd_tuple) > 1:
            return str(cmd_tuple[1]).strip()

        # Conditional variants — target is the LAST argument. Two parsed
        # shapes exist: dedicated regexes split some variants into
        # ('cmd', a, b, target), while the generic fallback keeps
        # ('cmd', 'a, b, target') as one string. The old arity checks only
        # handled the split shape — and call_if_le / call_if_gt were missing
        # from the list entirely — so a sub-label reached only through a
        # generically-parsed conditional was invisible to page merging and
        # never written on save (BUGS.md 2026-11-25). Taking the last
        # argument covers every variant in both shapes.
        if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt',
                   'goto_if_ge', 'goto_if_le', 'goto_if_gt',
                   'call_if_eq', 'call_if_ne', 'call_if_lt',
                   'call_if_ge', 'call_if_le', 'call_if_gt',
                   'goto_if_set', 'goto_if_unset',
                   'call_if_set', 'call_if_unset') and len(cmd_tuple) > 1:
            if len(cmd_tuple) == 2:
                parts = str(cmd_tuple[1]).split(',')
                return parts[-1].strip() if parts else None
            return str(cmd_tuple[-1]).strip()

        # Trainer battle — may have a continue script label
        # trainerbattle TYPE, TRAINER, INTRO_TEXT, DEFEAT_TEXT[, CONTINUE_SCRIPT]
        # trainerbattle_single has continue_script as 4th comma-separated arg
        if cmd in ('trainerbattle', 'trainerbattle_single',
                   'trainerbattle_earlyrival', 'trainerbattle_no_intro',
                   'trainerbattle_rematch', 'trainerbattle_rematch_double'):
            args = str(cmd_tuple[1]) if len(cmd_tuple) > 1 else ''
            parts = [p.strip() for p in args.split(',')]
            # For trainerbattle_single: parts[4] is the continue script
            # For others: check if last part looks like a script label
            for part in reversed(parts):
                if part and not part.startswith(('"', "'")) and '_EventScript_' in part:
                    return part
            # Also check parts[4] specifically (continue script slot)
            if len(parts) > 4 and parts[4]:
                candidate = parts[4].strip()
                if candidate and not candidate.startswith(('0', '1', '"')):
                    return candidate

        # map_script / map_script_2 — target label is the last arg
        if cmd in ('map_script', 'map_script_2') and len(cmd_tuple) > 1:
            args = str(cmd_tuple[1]).split(',')
            target = args[-1].strip() if args else ''
            if target and not target.startswith(('0', '1', '"')):
                return target

        # msgbox with a text label — not a script target, skip
        return None

    def _on_goto_target(self):
        """Navigate to the script label that the selected command jumps to.

        Also handles setflag/clearflag/setvar → jump to the condition page
        that checks that flag/var, if one exists.
        """
        idx = self._selected_cmd_idx()
        if idx < 0 or idx >= len(self._cmd_tuples):
            self._mw.log_message(
                'Event Editor: select a goto/call command first')
            return

        cmd_tuple = self._cmd_tuples[idx]
        cmd = cmd_tuple[0] if cmd_tuple else ''

        # setflag/clearflag → jump to the condition page that checks this flag
        if cmd in ('setflag', 'clearflag') and len(cmd_tuple) > 1:
            flag = cmd_tuple[1]
            check_cmd = 'goto_if_set' if cmd == 'setflag' else 'goto_if_unset'
            obj = self._objects[self._current_obj_idx]
            pages = obj.get('_pages', [])
            for pi, pg in enumerate(pages):
                if any(c[0] == check_cmd and len(c) > 1 and c[1] == flag
                       for c in _pg_cond_tuples(pg)):
                    self.page_tabs.setCurrentIndex(pi)
                    self._mw.log_message(
                        f'Event Editor: jumped to Page {pi + 1} '
                        f'(condition: {pg.get("_condition", "")})')
                    return
            self._mw.log_message(
                f'Event Editor: no condition page found for {flag}')
            return

        # setvar → jump to the condition page that checks this var == value
        if cmd == 'setvar':
            var, val = _two_args(cmd_tuple)
            if not (var and val):
                return
            obj = self._objects[self._current_obj_idx]
            pages = obj.get('_pages', [])
            for pi, pg in enumerate(pages):
                if any(c[0] == 'goto_if_eq' and len(c) > 2
                       and c[1] == var and str(c[2]) == val
                       for c in _pg_cond_tuples(pg)):
                    self.page_tabs.setCurrentIndex(pi)
                    self._mw.log_message(
                        f'Event Editor: jumped to Page {pi + 1} '
                        f'(condition: {pg.get("_condition", "")})')
                    return
            self._mw.log_message(
                f'Event Editor: no condition page found for {var} == {val}')
            return

        target = self._extract_goto_target(cmd_tuple)
        if not target:
            self._mw.log_message(
                f'Event Editor: "{cmd}" has no script target to follow')
            return

        # 1) Check for an inline label marker in the current command list
        #    (sub-labels are now merged into one list with _label_marker)
        for ci, ct in enumerate(self._cmd_tuples):
            if ct and ct[0] == '_label_marker' and len(ct) > 1:
                if ct[1] == target:
                    self._cmd_list.setCurrentRow(ci)
                    self._cmd_list.scrollToItem(
                        self._cmd_list.item(ci),
                        QAbstractItemView.ScrollHint.PositionAtCenter)
                    self._mw.log_message(
                        f'Event Editor: scrolled to label "{target}"')
                    return

        # 2) Check if the target is the entry label of any event
        for ei, ev in enumerate(self._objects):
            pages = ev.get('_pages', [])
            for pi, page in enumerate(pages):
                if page.get('_label') == target:
                    self.obj_combo.setCurrentIndex(ei)
                    if pi != self._current_page_idx:
                        self.page_tabs.setCurrentIndex(pi)
                    self._mw.log_message(
                        f'Event Editor: jumped to event "{target}"')
                    return
                # Also check sub-labels within merged pages
                for sub in page.get('_sub_labels', []):
                    if sub == target:
                        self.obj_combo.setCurrentIndex(ei)
                        if pi != self._current_page_idx:
                            self.page_tabs.setCurrentIndex(pi)
                        # Scroll to the label marker
                        cmds = page.get('commands', [])
                        for ci, ct in enumerate(cmds):
                            if ct and ct[0] == '_label_marker' and len(ct) > 1:
                                if ct[1] == target:
                                    self._cmd_list.setCurrentRow(ci)
                                    self._cmd_list.scrollToItem(
                                        self._cmd_list.item(ci),
                                        QAbstractItemView.ScrollHint.PositionAtCenter)
                                    break
                        self._mw.log_message(
                            f'Event Editor: jumped to label "{target}"')
                        return

        # 3) Try on-demand resolution from external files
        if target not in self._all_scripts and self._root_dir:
            self._resolve_external_scripts({target})

        if target in self._all_scripts:
            # Dynamically add the target as a new tab on the current event
            if self._current_obj_idx >= 0:
                obj = self._objects[self._current_obj_idx]
                new_page = self._build_script_pages(target, self._all_scripts)
                if new_page:
                    pages = obj.get('_pages', [])
                    pages.extend(new_page)
                    obj['_pages'] = pages
                    self.page_tabs.blockSignals(True)
                    for np in new_page:
                        self.page_tabs.addTab(QWidget(), str(self.page_tabs.count() + 1))
                    self.page_tabs.blockSignals(False)
                    self._renumber_page_tabs()
                    self.page_tabs.setCurrentIndex(len(pages) - len(new_page))
                    self._mw.log_message(
                        f'Event Editor: added and jumped to "{target}"')
                    return

        self._mw.log_message(
            f'Event Editor: target "{target}" not found in any loaded script')

    #: Commands copied inside the editor. A LIST, because a selection can be
    #: more than one row; paste already handled a list.
    _clipboard: list | None = None
    #: The script text this editor last put on the SYSTEM clipboard. Paste
    #: compares against it to tell "this is what I copied" from "something
    #: else was copied since" — see _put_on_clipboard and _on_paste.
    _clipboard_text: str | None = None

    def _put_on_clipboard(self, cmds: list) -> None:
        """Copy commands to the editor AND to the system clipboard.

        Keeping them only in `EventEditorTab._clipboard` was the bug behind
        "Ctrl+V pasted a URL": copying a command left the SYSTEM clipboard
        holding whatever was there before, and paste reads that first. So
        Ctrl+C then Ctrl+V pasted whatever had last been copied anywhere else
        on the machine.

        Writing the real script text out also means a command can be pasted
        into a text editor or a wiki, the same way "Copy as Script" works for a
        whole event.
        """
        EventEditorTab._clipboard = list(cmds)
        text = ''
        try:
            from eventide.backend.eventide_utils import lines_from_commands
            text = ''.join(lines_from_commands(cmds, dict(self._texts)))
        except Exception:
            text = ''
        # Remembered so paste can tell "this is what I copied" from "somebody
        # copied something else since".
        EventEditorTab._clipboard_text = text
        if text:
            try:
                from PyQt6.QtWidgets import QApplication
                QApplication.clipboard().setText(text)
            except Exception:
                pass

    def _shared_script_labels(self) -> set:
        """Every label that lives in a SHARED script file, not in a map.

        That is data/scripts/*.inc and data/event_scripts.s — the same files
        `_resolve_external_scripts` searches — plus whatever this map already
        resolved from them. Read fresh each time (copy/paste are rare and the
        files are small), because a map that never called a shared script when
        it was opened has never resolved it, and paste must still recognise it.
        """
        labels = set(getattr(self, '_external_script_labels', set()) or set())
        root = getattr(self, '_root_dir', None)
        if not root:
            return labels
        files = []
        shared_dir = Path(root) / 'data' / 'scripts'
        if shared_dir.is_dir():
            files.extend(f for f in shared_dir.iterdir()
                         if f.suffix == '.inc' and f.is_file())
        es = Path(root) / 'data' / 'event_scripts.s'
        if es.is_file():
            files.append(es)
        label_re = re.compile(r'^([A-Za-z0-9_]+)::', re.MULTILINE)
        for f in files:
            try:
                labels.update(label_re.findall(f.read_text(encoding='utf-8')))
            except Exception:
                continue
        return labels

    def _strip_shared_sections(self, cmds: list) -> "tuple[list, list]":
        """Leave out the shared-script sections a page DISPLAYS.

        A page that calls a shared script shows "Label: Std_ObtainItem" and the
        body of that shared script under its own lines, so the user can see what
        it calls. Those rows are a view of the file under data/scripts/, not
        part of the event, and the event's own `call` already runs them. Copying them
        along made a second definition of the shared script: saved into a map
        that did not call it when opened, that is `Std_ObtainItem::` in the map's
        scripts.inc and a "symbol already defined" build failure; in a map that
        had one, editing the copy edited every event that calls it.

        A section runs from its Label row to the next Label row. Returns
        (kept commands, labels of the sections left out).
        """
        shared = None
        kept: list = []
        dropped: list = []
        skipping = False
        for cmd in cmds:
            if cmd and cmd[0] == '_label_marker':
                label = str(cmd[1]) if len(cmd) > 1 else ''
                if shared is None:
                    shared = self._shared_script_labels()
                skipping = label in shared
                if skipping:
                    dropped.append(label)
                    continue
            if not skipping:
                kept.append(cmd)
        return kept, dropped

    def _say_shared_left_out(self, dropped: list, verb: str) -> None:
        if dropped:
            self._mw.log_message(
                f'Event Editor: {verb} without the shared script'
                f'{"s" if len(dropped) > 1 else ""} {", ".join(dropped)} — '
                f'{"they live" if len(dropped) > 1 else "it lives"} in its own '
                f'file, and the "call" line already runs it.')

    def _on_copy(self):
        rows = self._selected_cmd_rows()
        if not rows:
            return
        cmds, dropped = self._strip_shared_sections(
            [self._cmd_tuples[r] for r in rows])
        self._put_on_clipboard(cmds)
        self._mw.log_message(
            f'Event Editor: copied {len(cmds)} command(s)' if len(cmds) != 1
            else 'Event Editor: copied command')
        self._say_shared_left_out(dropped, 'copied')

    def _on_cut(self):
        rows = self._selected_cmd_rows()
        if not rows:
            return
        cmds, dropped = self._strip_shared_sections(
            [self._cmd_tuples[r] for r in rows])
        self._put_on_clipboard(cmds)
        self._say_shared_left_out(dropped, 'cut')
        self._on_del_command()
        self._mw.log_message(
            f'Event Editor: cut {len(rows)} command(s)' if len(rows) > 1
            else 'Event Editor: cut command')

    def _on_paste(self):
        """Paste a command — or a whole chunk of script text.

        The system clipboard wins when it holds something that parses as
        script, so copying lines out of a reference `.inc`, a wiki or another
        map and pressing Paste just turns them into commands. Falls back to
        the single command copied inside the editor otherwise.
        """
        from PyQt6.QtWidgets import QApplication
        from eventide.backend.eventide_utils import parse_script_snippet

        pasted: list[tuple] = []
        try:
            text = QApplication.clipboard().text()
        except Exception:
            text = ''
        # The comment that used to be here said the clipboard is only treated
        # as script when the editor's own Copy was not the last thing to touch
        # it — but nothing implemented that, and `parse_script_snippet` accepts
        # ANY line as a command:
        #
        #     'https://example.com/a?b=1'  ->  [('https://example.com/a?b=1',)]
        #
        # so a URL copied from a browser pasted in as a command. Two checks
        # now: use the editor's own commands when the clipboard still holds
        # what it put there, and otherwise only accept text that parses into
        # commands this project actually has.
        if text and text.strip():
            if text == getattr(EventEditorTab, '_clipboard_text', None) \
                    and EventEditorTab._clipboard:
                # Same tolerance as the fallback below: the clipboard used to
                # hold ONE bare tuple, and `list(('waitstate',))` turns that
                # into the string 'waitstate', whose first element is 'w'.
                clip = EventEditorTab._clipboard
                pasted = list(clip) if isinstance(clip, list) else [clip]
            elif self._looks_like_script(text):
                pasted = parse_script_snippet(text, self._texts)

        if not pasted:
            if not EventEditorTab._clipboard:
                self._mw.log_message(
                    'Event Editor: nothing to paste — copy a command first, '
                    'or put some script text on the clipboard.')
                return
            clip = EventEditorTab._clipboard
            # Tolerate the old single-tuple clipboard shape.
            pasted = list(clip) if isinstance(clip, list) else [clip]

        pasted = self._drop_pasted_text_definitions(pasted)
        # Script copied elsewhere ("Copy as Script", an older clipboard, a
        # file) can still carry shared-script sections; never paste them.
        pasted, dropped_shared = self._strip_shared_sections(pasted)
        self._say_shared_left_out(dropped_shared, 'pasted')
        if not pasted:
            return
        pasted, copied_moves = self._privatise_pasted_movements(pasted)

        self._push_undo()
        idx = self._selected_cmd_idx()
        insert_at = idx + 1 if idx >= 0 else len(self._cmd_tuples)
        for i, cmd in enumerate(pasted):
            self._add_list_item(cmd, insert_at + i)
        self._cmd_list.setCurrentRow(insert_at + len(pasted) - 1)
        self._reindent_list()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: pasted {len(pasted)} command(s)'
            if len(pasted) > 1 else 'Event Editor: pasted command')
        if copied_moves:
            pairs = ', '.join(f'{old} → {new}'
                              for old, new in copied_moves.items())
            self._mw.log_message(
                f'Event Editor: gave the pasted copy its own movement'
                f'{"s" if len(copied_moves) > 1 else ""} ({pairs}) so editing '
                f'them will not change the original.')

    def _looks_like_script(self, text: str) -> bool:
        """Is this clipboard text actually script, or just text?

        Pasting script copied from a file or a wiki is a real feature, so this
        cannot simply refuse anything that did not come from the editor. But
        the snippet parser treats every line as a command, so without a check
        a copied URL, a file path or a sentence all paste in as commands.

        The test is the project's OWN command list: every non-blank, non-label,
        non-comment line has to start with a macro this project defines. One
        line that does not is enough to say "this is not script" — it is text
        that happens to be on the clipboard, and pasting it would make a mess
        nobody asked for.
        """
        try:
            from eventide.backend.macro_params import get_macros
            macros = get_macros(_PROJECT_ROOT)
        except Exception:
            macros = {}
        if not macros:
            # Nothing to check against; keep the old permissive behaviour
            # rather than refusing to paste at all.
            return True
        saw_command = False
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith(('@', '#', '.')) or line.endswith(':'):
                continue
            head = line.split(None, 1)[0].rstrip(',')
            if head not in macros:
                return False
            saw_command = True
        return saw_command

    def _drop_pasted_text_definitions(self, pasted: list[tuple]):
        """Throw away text DEFINITIONS that arrive with a pasted script.

        "Copy as Script" renders an event and its dialogue, on purpose, so the
        copy is self-contained enough to paste into a file or a wiki. Pasting
        it back into the editor is the one place that is wrong: the map already
        defines those labels in text.inc, and defining them again fails the
        build with "symbol already defined".

        The snippet parser does not recognise a text block, so the label line
        is lost and each `.string` arrives as a nonsense command of its own.
        Those are what get dropped here — the `msgbox` commands keep pointing
        at the labels the map already has, which is what was wanted.
        """
        kept: list[tuple] = []
        dropped = 0
        for cmd in pasted:
            if cmd and str(cmd[0]) in ('.string', '.braille'):
                dropped += 1
                continue
            kept.append(cmd)
        if dropped:
            self._mw.log_message(
                f'Event Editor: ignored {dropped} line(s) of text that came '
                f'with the pasted script — this map already defines them, '
                f'and defining them twice would fail the build.')
        return kept

    def _privatise_pasted_movements(self, pasted: list[tuple]):
        """Give pasted commands their own copy of any movement already in use.

        A movement is a NAMED list of steps shared by everything that points at
        its name, so duplicating a scene by copying its script and pasting it
        produces a second event walking the ORIGINAL's steps — edit either and
        both change. Duplicating a scene almost never means "and share the
        movements", so the copy gets its own, seeded identically.

        Two things are deliberately left shared:

        * the `Common_Movement_*` library (face player, delays, emotes). Those
          ARE meant to be shared, and copying them would litter every map with
          near-duplicates.
        * a label this map has never heard of, which there are no steps to
          copy and no original to protect.

        Returns the rewritten commands and a {old: new} map for the log.
        """
        from eventide.backend.eventide_utils import COMMON_MOVEMENT_LABELS
        renamed: dict[str, str] = {}
        out: list[tuple] = []
        for cmd in pasted:
            if not cmd or str(cmd[0]) != 'applymovement' or len(cmd) < 3:
                out.append(cmd)
                continue
            label = str(cmd[2]).strip()
            if label in renamed:
                # Two pasted commands sharing one movement keep sharing the
                # SAME new one — they are one scene.
                out.append((cmd[0], cmd[1], renamed[label]))
                continue
            if (not label
                    or label in COMMON_MOVEMENT_LABELS
                    or label not in _ALL_SCRIPTS
                    or not _movement_users(label)):
                out.append(cmd)
                continue
            new_label = _fresh_movement_label(label)
            steps = list(_ALL_SCRIPTS.get(label, []))
            _ALL_SCRIPTS[new_label] = steps
            self._all_scripts[new_label] = list(steps)
            if not hasattr(self, '_modified_movements'):
                self._modified_movements = {}
            self._modified_movements[new_label] = list(steps)
            if new_label not in _MOVEMENT_LABELS:
                _MOVEMENT_LABELS.append(new_label)
            renamed[label] = new_label
            out.append((cmd[0], cmd[1], new_label))
        return out, renamed

    def _renumber_page_tabs(self):
        """Keep page tabs labeled 1, 2, 3, … by position (they were a mix of
        '1' and 'Sub2' before). The tab's condition / sub-label goes in its
        hover tooltip so the number stays clean."""
        obj = (self._objects[self._current_obj_idx]
               if 0 <= self._current_obj_idx < len(self._objects) else None)
        pages = obj.get('_pages', []) if obj else []
        pinned = self._default_tab_pinned()
        for i in range(self.page_tabs.count()):
            # The pinned default tab wears its role on its label, so the
            # one tab that will not drag also looks different.
            self.page_tabs.setTabText(
                i, '1 (default)' if pinned and i == 0 else str(i + 1))
            tip = ''
            if i < len(pages):
                p = pages[i]
                if self._page_is_default(p):
                    first_def = next(
                        (j for j, p2 in enumerate(pages)
                         if self._page_is_default(p2)), None)
                    if i == first_def:
                        tip = ('Default page — runs when no other '
                               'page\'s conditions match')
                        if pinned and i == 0:
                            tip += ('\nPinned to the first slot: it is '
                                    'the fallback, checked last no '
                                    'matter what. Drag the condition '
                                    'tabs after it to change their '
                                    'priority.')
                    else:
                        tip = ('No conditions yet — this page can never '
                               'run until you give it one')
                else:
                    conds = self._page_conditions(p)
                    if conds:
                        tip = 'Runs when: ' + self._conditions_text(conds)
                sl = p.get('_short_label')
                if sl and not str(sl).startswith('Sub'):
                    tip = f'{tip}\n({sl})' if tip else str(sl)
            self.page_tabs.setTabToolTip(i, _tt(tip) if tip else '')

    def _on_add_page(self):
        if self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        if self._refuse_if_raw(obj, 'New Page'):
            return
        # A trigger's new page is a new STAGE: its own stacked coord event
        # on the same tile, armed at the next counter value — what the
        # author of "Page 2" almost always means (Phase 2). NPCs and signs
        # keep today's condition pages.
        if obj.get('_event_type') == 'coord':
            self._add_stage_page(obj)
            return
        pages = obj.setdefault('_pages', [])
        # Derive the sub-label base from a REAL script name. If the NPC has no
        # script yet (script == NULL), a suggested name is used instead of the
        # literal 'NULL', so the page never gets a 'NULL_Sub2'-style label that
        # would break the build. (_normalize_page_labels also repairs these on
        # save, but starting clean avoids churn.)
        script = obj.get('script', '') or ''
        if _is_no_script(script):
            script = self._suggest_script_name(obj)
        new_label = f'{script}_{len(pages) + 1}'
        pages.append({'commands': [], '_label': new_label,
                      '_short_label': f'Page {len(pages) + 1}'})
        self.page_tabs.addTab(QWidget(), str(len(pages)))
        self._renumber_page_tabs()
        self.page_tabs.setCurrentIndex(len(pages) - 1)
        self._mark_dirty()

    def _add_stage_page(self, obj: dict) -> int:
        """Add the next stage to a walking trigger: a new stacked coord
        event on the same tile, same counter, next free value, with a
        fresh script of its own. Returns the new page's index, or -1.

        Page 1's own activation is never changed here. The only thing that
        may be ADDED to a previous page is its "advance" write — and only
        after the user says yes to a direct question about it.
        """
        from eventide.backend.trigger_stages import (
            AFTER_NEVER, AFTER_NONE, classify_progression, is_boulder_pad,
            is_temp_var, next_free_stage_value)
        if is_boulder_pad(obj):
            QMessageBox.information(
                self, 'New Page',
                'This is a boulder switch (value 99) — the engine runs it '
                'from the boulder path, not by walking, so stage pages '
                'don’t apply to it.')
            return -1
        self._collect_current()
        rows = self._current_coord_rows(obj)
        var = str(obj.get('var') or '').strip()
        if not var:
            QMessageBox.information(
                self, 'New Page',
                'Give this trigger a variable first (the "Fires while" '
                'row) — stages are the values that one counter steps '
                'through.')
            return -1
        values = [v for v in self._stage_numeric_values(obj)
                  if v is not None]
        if len(values) != len(rows):
            QMessageBox.information(
                self, 'New Page',
                'This trigger’s value is not a plain number, so the '
                'editor can’t pick the next stage safely. Set a '
                'numeric value first.')
            return -1

        # A temporary counter resets every map load — stages would restart
        # from page 1 on every visit. Offer the fix, never force it.
        if is_temp_var(var):
            if QMessageBox.question(
                    self, 'New Page',
                    f'This trigger runs on {var}, a temporary variable '
                    f'that resets to 0 every time the map loads — so the '
                    f'story would restart at Page 1 on every visit.\n\n'
                    f'Switch this event to a free saved variable so '
                    f'progress lasts?',
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes) == \
                    QMessageBox.StandardButton.Yes:
                claimed = self._claim_free_variable()
                if not claimed:
                    QMessageBox.warning(
                        self, 'New Page',
                        'No free saved variable could be found — keeping '
                        f'{var}. Free one up in Variables && Flags later '
                        'and change the "Fires while" row.')
                else:
                    for r in rows:
                        r['var'] = claimed
                    # Any progression writes in the pages must follow.
                    from eventide.backend.trigger_stages import (
                        find_progression_setvars, setvar_value)
                    for p in obj.get('_pages') or []:
                        cmds = list(p.get('commands') or [])
                        for i in find_progression_setvars(cmds, var):
                            cmds[i] = ('setvar',
                                       f'{claimed}, {setvar_value(cmds[i])}')
                        p['commands'] = cmds
                    var = claimed
                    self.trigger_var_picker.set_constant(claimed)

        # The new stage's value: complete an existing "never again" chain
        # (its retire value becomes the new page's cue), else one past the
        # highest stage.
        pages = obj.setdefault('_pages', [])
        prev_stage_idx = len(rows) - 1
        prev_pages = [p for p in pages
                      if p.get('_stage', 0) == prev_stage_idx]
        prev_entry = next(
            (p for p in prev_pages if self._page_is_default(p)),
            prev_pages[0] if prev_pages else None)
        prev_kind, prev_written = (AFTER_NONE, None)
        if prev_entry is not None:
            prev_kind, prev_written = classify_progression(
                self._page_live_commands(obj, prev_entry), var, set(values))
        if (prev_kind == AFTER_NEVER
                and isinstance(prev_written, int)
                and prev_written not in values):
            new_value = prev_written
        else:
            new_value = next_free_stage_value(set(values))

        # A fresh script of its own, named safely.
        base_script = str(obj.get('script') or '')
        taken = self._taken_labels()
        cand = f'{base_script}_Stage{new_value}'
        n = 2
        while cand in taken:
            cand = f'{base_script}_Stage{new_value}_{n}'
            n += 1
        new_script = cand

        if not obj.get('_stage_rows'):
            # First stage added to a plain trigger: it becomes a stack of
            # itself. Its existing pages are stage 0.
            obj['_stage_rows'] = [obj]
            rows = obj['_stage_rows']
            for p in pages:
                p.setdefault('_stage', 0)
        new_row = {
            'type': obj.get('type', 'trigger'),
            'x': obj.get('x', 0),
            'y': obj.get('y', 0),
            'elevation': obj.get('elevation', 3),
            'var': var,
            'var_value': str(new_value),
            'script': new_script,
            '_event_type': 'coord',
        }
        rows.append(new_row)
        new_page = {'commands': [('lock',), ('release',), ('end',)],
                    '_label': new_script,
                    '_short_label': new_script.split('_')[-1],
                    '_stage': len(rows) - 1}
        pages.append(new_page)
        self._register_labels([new_script])
        self._touched_labels.add(new_script)

        # Should the previous page hand over? Only with the user's yes —
        # and never when its tail is shared or custom (the selector's own
        # rules; the header explains).
        if (prev_entry is not None and prev_kind == AFTER_NONE
                and not self._page_progression_locked(obj, prev_entry)[0]):
            if QMessageBox.question(
                    self, 'New Page',
                    f'Should the previous page advance to this one when '
                    f'it finishes?\n\n(Yes adds "set {var} to '
                    f'{new_value}" at the end of its script. No leaves '
                    f'it alone — something else will change the '
                    f'counter.)',
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes) == \
                    QMessageBox.StandardButton.Yes:
                # When the previous page is the one ON SCREEN, the edit
                # must go through the live command list — the page switch
                # below flushes that list back over page['commands'], and
                # a dict-only edit would be overwritten by it.
                try:
                    prev_displayed = (
                        pages.index(prev_entry) == self._current_page_idx)
                except ValueError:
                    prev_displayed = False
                if prev_displayed:
                    self._insert_progression_setvar(var, new_value)
                else:
                    cmds = list(prev_entry.get('commands') or [])
                    pos = len(cmds)
                    while (pos > 0 and cmds[pos - 1]
                           and str(cmds[pos - 1][0]) in ('end', 'return')):
                        pos -= 1
                    while (pos > 0 and cmds[pos - 1]
                           and str(cmds[pos - 1][0]) in ('release',
                                                         'releaseall')):
                        pos -= 1
                    cmds.insert(pos, ('setvar', f'{var}, {new_value}'))
                    prev_entry['commands'] = cmds
                lbl = str(prev_entry.get('_label') or '')
                if lbl:
                    self._touched_labels.add(lbl)
                self._mw.log_message(
                    f'Event Editor: page {prev_stage_idx + 1} now '
                    f'advances to the new page (sets {var} to '
                    f'{new_value}).')

        self.page_tabs.addTab(QWidget(), str(len(pages)))
        self._renumber_page_tabs()
        self._update_obj_combo_label(self._current_obj_idx)
        self.page_tabs.setCurrentIndex(len(pages) - 1)
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: added stage {len(rows)} — a stacked '
            f'trigger on this tile that fires while {var} == {new_value}, '
            f'script {new_script}.')
        return len(pages) - 1

    def _on_rename_page(self):
        """Rename the current page's script label."""
        if self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        if self._refuse_if_raw(obj, 'Rename'):
            return
        pages = obj.get('_pages', [])
        if not pages or self._current_page_idx >= len(pages):
            return
        page = pages[self._current_page_idx]
        old_label = page.get('_label', '')

        new_label, ok = QInputDialog.getText(
            self, 'Rename Page',
            f'New script label for this page:\n(old: {old_label})',
            text=old_label)
        if not ok or not new_label.strip() or new_label.strip() == old_label:
            return

        new_label = new_label.strip()
        # Update the page data
        page['_label'] = new_label
        # Keep the event's script pointer in sync: if we just renamed the entry
        # page (the one the event points at), the object's `script` must follow,
        # or the event would point at a label that no longer exists.
        if old_label and obj.get('script') == old_label:
            obj['script'] = new_label
        # Generate a short label for the tab
        short = new_label
        map_name = self._map_dir.name if self._map_dir else ''
        if map_name and new_label.startswith(f'{map_name}_EventScript_'):
            short = new_label.split('_EventScript_', 1)[1]
        elif map_name and new_label.startswith(f'{map_name}_'):
            short = new_label.split(f'{map_name}_', 1)[1]
        page['_short_label'] = short

        # Update the tab text
        self.page_tabs.setTabText(self._current_page_idx, short)

        # Update any goto/call commands in OTHER pages that reference the old label
        if old_label != new_label:
            updated = 0
            for p in pages:
                for ci, cmd_tuple in enumerate(p.get('commands', [])):
                    if not cmd_tuple:
                        continue
                    cmd = cmd_tuple[0]
                    new_tuple = self._replace_label_in_cmd(cmd_tuple, old_label, new_label)
                    if new_tuple is not cmd_tuple:
                        p['commands'][ci] = new_tuple
                        updated += 1
            if updated:
                self._mw.log_message(
                    f'Event Editor: renamed "{old_label}" → "{new_label}", '
                    f'updated {updated} reference(s)')
                # Refresh current display
                self._display_page(pages[self._current_page_idx])
            else:
                self._mw.log_message(
                    f'Event Editor: renamed page → "{new_label}"')

        # Reflect the rename in the event's dropdown label + Script field so the
        # user actually SEES it change (the combo is otherwise only built at load,
        # so a rename used to leave the event still reading "[NPC] NULL").
        self._update_obj_combo_label(self._current_obj_idx)
        if obj.get('script') == new_label:      # entry page → keep field in sync
            self.script_edit.setText(new_label)
        self._mark_dirty()

    def _render_event_raw(self, obj) -> str | None:
        """Render one event back to real `.inc` text — scripts then texts.

        Exactly what Save would write for this event, which is what makes it
        safe to show, copy out, and (via the Raw Code editor) parse back in.
        Shared by Edit Raw Code and Copy Script so the two can never drift.
        Returns None when the event has nothing to render.
        """
        from eventide.backend.eventide_utils import (
            _BRAILLE_PREFIX, _render_label_block)

        self._collect_current()
        # A Raw Page's truth is the file, not a re-render — showing what
        # the page pipeline WOULD write would show a restructured script
        # that is never actually written.
        if obj.get('_raw_mode'):
            return self._on_disk_text_of(obj) or None
        save_pages = self._object_to_save_pages(
            obj, with_borrowed_entry=True)
        if not save_pages:
            return None

        # Comments and blank lines inside borrowed blocks are kept in
        # their own table; without them the text shown for a shared
        # script would silently lose every comment.
        hidden = self._hidden_lines
        ext_hidden = getattr(self, '_external_hidden_lines', None)
        if ext_hidden:
            hidden = dict(hidden)
            hidden.update(ext_hidden)

        render_texts: dict = {}
        script_lines: list[str] = []
        for label, cmds in save_pages.items():
            script_lines.extend(
                _render_label_block(label, cmds, hidden, render_texts))

        text_lines: list[str] = []
        for tlabel in render_texts:
            content = self._texts.get(tlabel, render_texts.get(tlabel, ''))
            braille = content.startswith(_BRAILLE_PREFIX)
            if braille:
                content = content[len(_BRAILLE_PREFIX):]
            esc = (content.replace('\n\n', '\\p').replace('\n', '\\n')
                          .replace('"', '\\"'))
            directive = '.braille' if braille else '.string'
            text_lines.append(f'{tlabel}::\n')
            text_lines.append(f'    {directive} "{esc}"\n\n')

        raw = ''.join(script_lines)
        if text_lines:
            raw += ('\n@ ==== Text (edit message wording / remove {COLOR} '
                    'blocks here) ====\n\n')
            raw += ''.join(text_lines)
        return raw

    def _on_copy_script(self):
        """Put this event's real `.inc` text on the clipboard.

        The other half of pasting script in: take what is on the page and hand
        back something you can drop in a file, a wiki, or another event.
        """
        if self._current_obj_idx < 0:
            QMessageBox.information(self, 'Copy Script',
                                    'Select an event first.')
            return
        obj = self._objects[self._current_obj_idx]
        raw = self._render_event_raw(obj)
        if not raw:
            QMessageBox.information(self, 'Copy Script',
                                    'This event has no script to copy.')
            return
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(raw)
        n = len(raw.splitlines())
        self._mw.log_message(
            f'Event Editor: copied {n} line(s) of script to the clipboard.')

    def _on_open_script_file(self):
        """Open the map's scripts.inc in whatever the OS uses for .inc files.

        Unsaved edits are still in memory, so say so rather than letting the
        user read a stale file and conclude the editor lost their work.
        """
        if not self._map_dir:
            QMessageBox.information(self, 'Open Script File',
                                    'No map is open.')
            return
        path = self._map_dir / 'scripts.inc'
        if not path.is_file():
            QMessageBox.information(
                self, 'Open Script File',
                f'{self._map_dir.name} has no scripts.inc yet. Save once and '
                f'it will be created.')
            return
        if self._mw.isWindowModified():
            from PyQt6.QtWidgets import QMessageBox as _QMB
            ret = _QMB.question(
                self, 'Open Script File',
                'You have unsaved changes, so the file on disk will not show '
                'them yet.\n\nOpen it anyway?',
                _QMB.StandardButton.Open | _QMB.StandardButton.Cancel,
                _QMB.StandardButton.Cancel)
            if ret != _QMB.StandardButton.Open:
                return
        from PyQt6.QtGui import QDesktopServices
        from PyQt6.QtCore import QUrl
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            # No handler registered for .inc — show it in the file manager
            # instead of failing silently.
            try:
                from ui.open_folder_util import open_folder
                open_folder(str(self._map_dir))
            except Exception as exc:
                QMessageBox.warning(
                    self, 'Open Script File',
                    f'Could not open the file:\n{exc}\n\n{path}')
                return
        self._mw.log_message(f'Event Editor: opened {path}')

    def _on_edit_raw_code(self):
        """Open the current script as raw .inc text (commands + message strings)
        in a pop-up for hand-editing — e.g. to strip {COLOR}/{SHADOW} blocks the
        WYSIWYG text editor hides. Save parses the text back into the event;
        Cancel discards. Only touches the in-memory event; the map's own Save
        still writes it to disk."""
        from PyQt6.QtWidgets import QVBoxLayout, QLabel, QMessageBox
        from PyQt6.QtGui import QFont

        if self._current_obj_idx < 0:
            QMessageBox.information(self, 'Edit Raw Code',
                                   'Select an event first.')
            return
        obj = self._objects[self._current_obj_idx]
        if _is_no_script(obj.get('script', '')):
            QMessageBox.information(
                self, 'Edit Raw Code',
                'This event has no script yet. Use "New Script" to create one '
                'first, then you can edit its raw code here.')
            return

        raw = self._render_event_raw(obj)
        if raw is None:
            QMessageBox.information(self, 'Edit Raw Code',
                                   'Nothing to edit for this event.')
            return
        entry_label = obj.get('script', '')

        # ── Build the dialog ─────────────────────────────────────────────
        dlg = QDialog(self)
        dlg.setWindowTitle(f'Raw Script Code — {entry_label}')
        dlg.resize(760, 620)
        v = QVBoxLayout(dlg)
        hint = QLabel(
            'This is the actual script code. Edit the commands and/or the '
            'message text below (including {COLOR}/{SHADOW} blocks). '
            'Save applies your edits to this event; the map still needs its '
            'own Save to write to disk.')
        hint.setWordWrap(True)
        hint.setStyleSheet('color:#aaa;font-size:11px;')
        v.addWidget(hint)
        # Opening the raw editor IS "about to modify" — the right moment
        # for the cross-map sharing warning (one cached project scan).
        xrefs = self._cross_map_script_users(self._event_all_labels(obj))
        if xrefs:
            shared_hint = QLabel(
                '⚠ ' + self._cross_map_warning_text(xrefs))
            shared_hint.setWordWrap(True)
            shared_hint.setStyleSheet('color:#ffb74d;font-size:11px;')
            v.addWidget(shared_hint)
            self._update_shared_banner(obj)

        editor = QPlainTextEdit()
        editor.setPlainText(raw)
        mono = QFont('Consolas')
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        editor.setFont(mono)
        editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        editor.setTabStopDistance(28)
        v.addWidget(editor, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save |
            QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        v.addWidget(buttons)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        new_raw = editor.toPlainText()
        if new_raw.strip() == raw.strip():
            return  # no change
        self._apply_raw_edit(obj, entry_label, new_raw)

    def _apply_raw_edit(self, obj: dict, entry_label: str,
                        new_raw: str) -> bool:
        """Validate and apply hand-edited raw ``.inc`` text to *obj*.

        Returns True when applied. Refuses — changing NOTHING — when the
        text does not parse or the event's main label is gone. Split from
        the dialog so the refusal/apply contract is directly testable.
        """
        from eventide.backend.eventide_utils import (
            _BRAILLE_PREFIX, parse_raw_script_text)
        # ── Parse the edited text back, with a safety net ────────────────
        try:
            scripts, out_texts, _order = parse_raw_script_text(
                new_raw, self._texts)
        except ValueError as exc:
            QMessageBox.warning(
                self, 'Could Not Apply',
                f'The raw code could not be parsed, so nothing was changed:\n\n'
                f'{exc}\n\nFix the code and try again, or Cancel.')
            return False
        # What the editor SHOWED, parsed the same way as what came back, so
        # "the user changed this" can be told from "this was only listed".
        # Taken now, before anything below alters the event.
        shown_raw = self._render_event_raw(obj) or ''
        try:
            shown_texts = parse_raw_script_text(shown_raw, self._texts)[1]
        except ValueError:
            shown_texts = {}
        if entry_label not in scripts:
            QMessageBox.warning(
                self, 'Main Label Missing',
                f'The main script label "{entry_label}::" is no longer in the '
                f'code, so it can\'t be applied safely. Keep that label (use '
                f'the Rename button to rename a script instead). Nothing was '
                f'changed.')
            return False

        # ── Raw Page: blocks removed from the text get a VISIBLE decision
        # BEFORE anything is applied — never a quiet log line. A block is
        # deleted only when nothing provably still uses it: not the edited
        # text itself, not another event or stacked stage, not any other
        # block of this map, not anything elsewhere in the project. The
        # save-time reference check runs again as a second net.
        raw_deletable: list = []
        raw_kept: list = []
        if obj.get('_raw_mode'):
            from eventide.backend.eventide_utils import split_label_blocks
            _blocks_now = split_label_blocks(new_raw)
            _missing = [l for l in (obj.get('_raw_labels') or [])
                        if l not in _blocks_now]
            if _missing:
                protected: set = set()
                # the edited text still jumps to it
                for cmds in scripts.values():
                    for cmd in cmds:
                        try:
                            tgt = self._extract_goto_target(cmd)
                        except Exception:
                            tgt = None
                        if tgt:
                            protected.add(str(tgt))
                # another event (or a stacked stage) on this map uses it
                for other in self._objects:
                    if other is obj:
                        for row in other.get('_stage_rows') or ():
                            protected.add(str(row.get('script') or ''))
                        continue
                    protected |= self._event_all_labels(other)
                # another block of THIS map's scripts.inc mentions it
                try:
                    local = split_label_blocks(
                        (self._map_dir / 'scripts.inc').read_text(
                            encoding='utf-8'))
                except OSError:
                    local = {}
                own = set(obj.get('_raw_labels') or [])
                for blbl, btxt in local.items():
                    if blbl in own:
                        continue
                    for m in _missing:
                        if m in btxt:
                            protected.add(m)
                # a block that lives in ANOTHER file is never removed from
                # here. The strip that follows a save only knows this map's
                # scripts.inc, and a file other maps build from is not one
                # event's to prune: it stays, and stays visible.
                foreign_files = obj.get('_raw_files') or {}
                protected |= {m for m in _missing if m in foreign_files}
                # anything elsewhere in the project uses it. This map's
                # own files are excluded: its other blocks were checked
                # above, and THIS event's on-disk blocks are the very text
                # this edit replaces — their stale jumps must not keep a
                # block alive that the new text no longer uses.
                try:
                    protected |= set(_label_reference_sites(
                        self._refs_project_root(),
                        set(_missing) - protected,
                        exclude_dir=self._map_dir))
                except Exception:
                    protected |= set(_missing)
                raw_kept = [m for m in _missing if m in protected]
                raw_deletable = [m for m in _missing if m not in protected]
                lines = []
                for m in raw_deletable:
                    lines.append(f'• {m} — nothing else uses it; '
                                 f'it will be removed from the file when '
                                 f'you Save.')
                for m in raw_kept:
                    if m in foreign_files:
                        lines.append(
                            f'• {m} — it lives in '
                            f'{self._script_file_display(foreign_files[m])}'
                            f'. Blocks in another file are never deleted '
                            f'from here, so it stays there unchanged.')
                        continue
                    lines.append(f'• {m} — something else still '
                                 f'uses it, so it CANNOT be deleted; it '
                                 f'stays in the file unchanged.')
                if QMessageBox.question(
                        self, 'Remove Script Blocks?',
                        'Your edit removes these script block(s) from this '
                        'event:\n\n' + '\n'.join(lines)
                        + '\n\nApply the edit this way?',
                        QMessageBox.StandardButton.Yes
                        | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel) != \
                        QMessageBox.StandardButton.Yes:
                    return False        # refused — nothing was changed

        # Apply: update texts, rebuild pages from the edited script dict.
        for tlabel, content in out_texts.items():
            if not self._raw_text_is_this_maps(
                    tlabel, content, shown_texts.get(tlabel)):
                continue
            self._texts[tlabel] = content
            self._register_text(tlabel, content.replace(_BRAILLE_PREFIX, '')
                                if content.startswith(_BRAILLE_PREFIX) else content)
        # A borrowed block the user left exactly as it was shown keeps the
        # commands it was loaded with. Parsing rendered text back is not
        # guaranteed to give identical tuples, and for a script that lives
        # in a shared file "compares different" means "rewrite that file"
        # — for a block nobody touched.
        untouched_borrowed: set = set()
        if not obj.get('_raw_mode') and any(
                l in self._external_script_labels for l in scripts):
            from eventide.backend.eventide_utils import split_label_blocks
            shown = split_label_blocks(shown_raw)
            typed = split_label_blocks(new_raw)
            untouched_borrowed = {
                l for l in scripts
                if l in self._external_script_labels and l in shown
                and shown[l].strip() == typed.get(l, '').strip()}
        # Merge the edited script labels into the global script store so
        # _build_script_pages can follow sub-label gotos.
        for lbl, cmds in scripts.items():
            if lbl in untouched_borrowed:
                continue
            self._all_scripts[lbl] = cmds

        if obj.get('_raw_mode'):
            # A Raw Page edit: the user's EXACT text is what gets saved —
            # each block captured as written (formatting and comments
            # included), validated above, spliced in verbatim at save.
            from eventide.backend.eventide_utils import split_label_blocks
            blocks = split_label_blocks(new_raw)
            edits = obj.setdefault('_raw_edits', {})
            raw_labels = obj.setdefault('_raw_labels', [])
            pages_by_label = {p.get('_label'): p
                              for p in obj.get('_pages') or []}
            for lbl, block_text in blocks.items():
                if lbl in out_texts:
                    continue        # text blocks go through text.inc
                cmds = scripts.get(lbl, [])
                edits[lbl] = block_text
                self._touched_labels.add(lbl)
                if lbl in pages_by_label:
                    pages_by_label[lbl]['commands'] = [
                        tuple(c) for c in cmds]
                else:
                    # A block typed into a script that lives in another
                    # file is saved beside it, in that file, where the raw
                    # view finds it again after a reload. (A label this
                    # map already owns keeps its own home.)
                    home = (obj.get('_raw_files') or {}).get(entry_label)
                    if home is not None and lbl not in (
                            getattr(self, '_script_baseline', {}) or {}):
                        obj['_raw_files'][lbl] = home
                        self._external_script_labels.add(lbl)
                        self._external_script_files[lbl] = home
                    obj['_pages'].append(
                        {'commands': [tuple(c) for c in cmds],
                         '_label': lbl,
                         '_short_label': self._shorten_label(lbl),
                         '_raw': True})
                    raw_labels.append(lbl)
                    self._register_labels([lbl])
            # Removed blocks: the user already saw and confirmed the
            # decision above. Provably-unused ones are deleted for real
            # (staged for the save's reference-checked strip); the rest
            # stay on disk AND stay visible in the raw view, so nothing
            # ever looks deleted while it is not.
            if raw_deletable:
                if not hasattr(self, '_deleted_script_labels'):
                    self._deleted_script_labels = set()
                for m in raw_deletable:
                    self._deleted_script_labels.add(m)
                    if m in raw_labels:
                        raw_labels.remove(m)
                    edits.pop(m, None)
                obj['_pages'] = [p for p in obj['_pages']
                                 if p.get('_label') not in raw_deletable]
                self._mw.log_message(
                    'Event Editor: raw edit removed '
                    + ', '.join(raw_deletable)
                    + ' (deleted from the file on Save).')
            if raw_kept:
                self._mw.log_message(
                    'Event Editor: kept on disk — still used elsewhere: '
                    + ', '.join(raw_kept))
            self._refresh_raw_panel(obj)
            self._mark_dirty()
            self._mw.log_message(
                f'Event Editor: applied raw-code edits to {entry_label} '
                f'(kept exactly as typed)')
            return True

        obj['_pages'] = self._build_script_pages(
            entry_label, self._all_scripts,
            adopt_orphans=obj.get('_event_type') in ('object', 'bg'))

        self._display_object(self._current_obj_idx)
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: applied raw-code edits to {entry_label}')
        return True

    def _raw_text_is_this_maps(self, label: str, content: str,
                               shown) -> bool:
        """Does a text block in hand-edited raw code belong in THIS map's
        text.inc? True: register it as local (this map's own text, or a
        brand-new one). False: it is not this map's to define.

        The raw text lists every message an event prints, so the wording
        can be edited in one place. That used to make every listed text
        "local": applying ANY raw edit copied shared dialogue into this
        map's text.inc — a second definition of a label the project
        already defines, which the build rejects — and wrote an unresolved
        one as an empty string. Listing a text is not a request to copy it.

        * this map's own label → local, as before;
        * a label owned by another file, left as it was shown → nothing;
        * a label owned by another file, reworded → the new words go to
          the file that owns it (``_save_external_texts``);
        * a label defined nowhere → a new text, this map's.
        """
        if label in self._local_text_labels:
            return True
        if shown is not None and content == shown:
            return False
        if label not in self._external_text_files and self._root_dir:
            from eventide.backend.eventide_utils import (
                find_text_definitions, parse_text_inc,
            )
            owner = find_text_definitions(
                self._root_dir, {label}, include_common=True).get(label)
            if owner is not None:
                on_disk = parse_text_inc(owner).get(label)
                if on_disk is not None:
                    self._external_text_files[label] = owner
                    self._external_text_baseline[label] = on_disk
                    self._remember_disk_state(owner)
        if label in self._external_text_files:
            self._texts[label] = content
            return False
        if self._label_defined_in_project(label):
            # Defined somewhere this editor cannot rewrite as text. A copy
            # in this map would be a second definition, which the build
            # rejects, so the wording is left where it is and the user is
            # told.
            self._mw.log_message(
                f'Event Editor: "{label}" is defined in another file and '
                f'could not be changed from here; its wording was left as '
                f'it is.')
            return False
        return True

    def _on_delete_event(self):
        """Delete the whole current event from the map, and (on Save) strip its
        script block(s) from scripts.inc. This is the 'get rid of it entirely'
        action — Delete Page only removes one page of a script."""
        from PyQt6.QtWidgets import QMessageBox
        idx = self._current_obj_idx
        if idx < 0 or idx >= len(self._objects):
            return
        obj = self._objects[idx]
        disp = self.obj_combo.currentText() or 'this event'
        script = obj.get('script', '') or ''

        # The map's script TABLE is not an event and cannot be deleted. The
        # generated map header points at `<Map>_MapScripts`, so removing the
        # label does not simplify anything — it stops the project linking.
        # Emptying it is the supported way to turn every map script off, and
        # deleting the individual entries below does exactly that.
        table_event = self._find_map_scripts_table_event()
        if table_event is not None and obj is table_event:
            QMessageBox.information(
                self, 'Delete Event',
                'This is the map\'s script table, not an event. The map '
                'header points at it, so deleting it would stop the project '
                'building.\n\nDelete the individual map scripts instead — an '
                'empty table is fine and means "this map has no map '
                'scripts".')
            return

        # Collect the event's script labels (entry + every page label).
        labels = set()
        if not _is_no_script(script):
            labels.add(script)
        for p in obj.get('_pages', []):
            lbl = p.get('_label')
            if lbl and not _is_no_script(lbl):
                labels.add(lbl)

        body = f'Delete {disp}?\n\nThis removes the event from the map'
        if labels:
            body += ' and deletes its script:\n  ' + '\n  '.join(sorted(labels))
        body += ('\n\nNothing is written until you Save — and after Save you '
                 'can still revert with Git.')
        if QMessageBox.question(
                self, 'Delete Event', body,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel
        ) != QMessageBox.StandardButton.Yes:
            return

        # Never delete a label another REMAINING event still references (a
        # shared script, e.g. several triggers goto the same battle script).
        remaining = set()
        for i, o in enumerate(self._objects):
            if i == idx:
                continue
            s = o.get('script')
            if s:
                remaining.add(s)
            for p in o.get('_pages', []):
                if p.get('_label'):
                    remaining.add(p['_label'])
        to_delete = labels - remaining
        shared = labels & remaining

        # Schedule the script blocks for removal on Save (write_scripts_inc
        # otherwise PRESERVES them as unmanaged content, leaving them orphaned).
        if not hasattr(self, '_deleted_script_labels'):
            self._deleted_script_labels = set()
        self._deleted_script_labels |= to_delete

        # Remove the event. The save-time map.json split reads self._objects, so
        # dropping it here removes it from map.json on Save.
        self._objects.pop(idx)
        self.obj_combo.blockSignals(True)
        self.obj_combo.removeItem(idx)
        self.obj_combo.blockSignals(False)

        # A map script is reached by a row in a table, so deleting the script
        # without deleting the row leaves the table pointing at a label that
        # no longer exists — the project stops linking. Strip the rows here,
        # in the same action, rather than leaving the user to find them.
        orphaned = self._strip_map_script_rows_pointing_at(script)

        self._mark_dirty()

        # Show a neighbouring event (or clear the panel if none are left).
        if self._objects:
            new_idx = min(idx, len(self._objects) - 1)
            self.obj_combo.blockSignals(True)
            self.obj_combo.setCurrentIndex(new_idx)
            self.obj_combo.blockSignals(False)
            self._display_object(new_idx)
        else:
            self._current_obj_idx = -1

        msg = f'Event Editor: deleted {disp}'
        if to_delete:
            msg += f' + {len(to_delete)} script label(s) (removed on Save)'
        if shared:
            msg += f'; kept {len(shared)} label(s) still used elsewhere'
        if orphaned:
            msg += (f'; removed {orphaned} map script table row(s) that '
                    f'pointed at it')
        self._mw.log_message(msg)

        self._mark_dirty()

        # Keep the module-level label list in step, so a script that no longer
        # exists stops being offered in every goto / call dropdown.
        #
        # This block used to read `old_label` and `new_label` — names from the
        # RENAME path, which do not exist here. So every single Delete Event
        # removed the event and then raised NameError on its way out: the
        # deletion stood, the exception surfaced as a crash, and the label
        # stayed in the dropdowns. Nothing in the function ever set those two
        # names; it could not have worked.
        global _SCRIPT_LABELS
        for gone in to_delete:
            if gone in _SCRIPT_LABELS:
                _SCRIPT_LABELS.remove(gone)

    def _replace_label_in_cmd(self, cmd_tuple: tuple, old: str, new: str) -> tuple:
        """If cmd_tuple references old label, return a new tuple with it replaced."""
        if not cmd_tuple:
            return cmd_tuple
        cmd = cmd_tuple[0]
        # goto/call — target is [1]
        if cmd in ('goto', 'call') and len(cmd_tuple) > 1:
            if str(cmd_tuple[1]).strip() == old:
                return (cmd, new)
        # conditional compare — target is [3]
        if cmd in ('goto_if_eq', 'goto_if_ne', 'goto_if_lt', 'goto_if_ge',
                   'goto_if_le', 'goto_if_gt',
                   'call_if_eq', 'call_if_ne', 'call_if_lt', 'call_if_ge'):
            if len(cmd_tuple) > 3 and str(cmd_tuple[3]).strip() == old:
                return (*cmd_tuple[:3], new)
        # conditional flag — target is [2]
        if cmd in ('goto_if_set', 'goto_if_unset', 'call_if_set', 'call_if_unset'):
            if len(cmd_tuple) > 2 and str(cmd_tuple[2]).strip() == old:
                return (cmd, cmd_tuple[1], new)
        return cmd_tuple

    def _on_del_page(self):
        if self._current_obj_idx < 0:
            return
        obj = self._objects[self._current_obj_idx]
        if self._refuse_if_raw(obj, 'Delete Page'):
            return
        pages = obj.get('_pages', [])
        if len(pages) <= 1:
            QMessageBox.information(self, 'Delete Page', 'Cannot delete the only page.')
            return
        idx = self._current_page_idx
        page = pages[idx] if 0 <= idx < len(pages) else None
        rows = obj.get('_stage_rows')
        if (rows and page is not None and '_stage' in page
                and len([p for p in pages
                         if p.get('_stage') == page['_stage']]) == 1):
            # The page IS a whole stage: deleting it removes that stacked
            # coord event (its map.json row) and, on save, its script —
            # unless something else still uses the script, which the save
            # path's reference check protects as always. The OTHER stages
            # and their scripts are untouched.
            si = page['_stage']
            row = rows[si]
            if QMessageBox.question(
                    self, 'Delete Page',
                    f'This page is stage {si + 1} of this trigger — '
                    f'deleting it removes its stacked trigger (fires '
                    f'while {row.get("var")} == {row.get("var_value")}) '
                    f'and its script '
                    f'{page.get("_label") or row.get("script")}.\n\n'
                    f'The other pages stay. Delete it?',
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != \
                    QMessageBox.StandardButton.Yes:
                return
            pages.pop(idx)
            rows.pop(si)
            for p in pages:
                if p.get('_stage', 0) > si:
                    p['_stage'] = p['_stage'] - 1
            # Stage the dead labels for removal — the save path keeps any
            # label something else still references.
            dead = {str(page.get('_label') or ''),
                    str(row.get('script') or '')}
            dead |= {str(s) for s in (page.get('_sub_labels') or ())}
            dead -= {''}
            remaining = set()
            for other in self._objects:
                if other is obj:
                    continue
                remaining.add(str(other.get('script') or ''))
                for r2 in other.get('_stage_rows') or ():
                    remaining.add(str(r2.get('script') or ''))
            for p in pages:
                remaining.add(str(p.get('_label') or ''))
                remaining.update(
                    str(s) for s in (p.get('_sub_labels') or ()))
            dead -= remaining
            if dead:
                if not hasattr(self, '_deleted_script_labels'):
                    self._deleted_script_labels = set()
                self._deleted_script_labels |= dead
            if si == 0 and rows:
                # The deleted stage was the primary row — the dict that
                # sits in _objects and carries the group. Hand the group
                # to the new first row.
                new_primary = rows[0]
                new_primary['_stage_rows'] = rows
                new_primary['_pages'] = pages
                new_primary['_event_type'] = 'coord'
                # The old primary dict is the deleted row itself — it just
                # left both lists, so its own keys don't matter anymore.
                self._objects[self._current_obj_idx] = new_primary
                obj = new_primary
            if len(rows) == 1:
                # One stage left: back to a plain trigger.
                last = rows[0]
                last.pop('_stage_rows', None)
                for p in pages:
                    p.pop('_stage', None)
                if last is not obj:
                    last['_pages'] = pages
                    last['_event_type'] = 'coord'
                    self._objects[self._current_obj_idx] = last
            self._update_obj_combo_label(self._current_obj_idx)
            self._refresh_current_object()
            self._mark_dirty()
            gone = ', '.join(sorted(dead)) if dead else \
                'script kept — something else still uses it'
            self._mw.log_message(
                f'Event Editor: deleted stage {si + 1} ({gone}).')
            return
        pages.pop(idx)
        # Stage the removed page's own blocks for deletion on save. Without
        # this, the block stayed in scripts.inc as an unreferenced orphan —
        # and one named {entry}_N was re-ADOPTED as a page on the next
        # reload, which made the page undeletable. The save path strips a
        # staged label only when nothing on disk still references it, so a
        # block shared with anything else is kept, as always.
        dead = set()
        if page is not None:
            dead = {str(page.get('_label') or '')}
            dead |= {str(s) for s in (page.get('_sub_labels') or ())}
            dead -= {''}
            keep = {str(obj.get('script') or '')}
            for other in self._objects:
                keep.add(str(other.get('script') or ''))
                for r2 in other.get('_stage_rows') or ():
                    keep.add(str(r2.get('script') or ''))
            for p in pages:
                keep.add(str(p.get('_label') or ''))
                keep.update(str(s) for s in (p.get('_sub_labels') or ()))
            dead -= keep
        if dead:
            if not hasattr(self, '_deleted_script_labels'):
                self._deleted_script_labels = set()
            self._deleted_script_labels |= dead
        self._refresh_current_object()
        self._mark_dirty()

    # ─────────────────────────────────────────────────────────────────────
    # Unused flag finder
    # ─────────────────────────────────────────────────────────────────────

    def _open_var_flag_manager(self, kind: str | None = None, new: bool = False):
        """Jump to the unified Variables & Flags manager (the Label Manager
        tab). Inside the unified window this switches pages; standalone it
        falls back to a modal dialog."""
        if not self._root_dir:
            QMessageBox.information(self, 'Variables & Flags',
                                    'No project loaded.')
            return
        if _open_label_manager_cb:
            _open_label_manager_cb(kind, new)
            return
        # Fallback (EVENTide run on its own, no unified window): modal manager.
        try:
            from ui.label_manager import LabelManagerWidget
            dlg = QDialog(self)
            dlg.setWindowTitle('Variables & Flags')
            dlg.resize(760, 600)
            lay = QVBoxLayout(dlg)
            w = LabelManagerWidget()
            w.load_project(str(self._root_dir))
            w.constants_changed.connect(self._refresh_var_flag_pickers)
            lay.addWidget(w)
            if new and kind:
                w.focus_new(kind)
            dlg.exec()
        except Exception as e:
            QMessageBox.information(self, 'Variables & Flags', str(e))

    def _refresh_var_flag_pickers(self):
        """After a var/flag was created or renamed, repopulate the condition
        pickers so the new name is immediately selectable."""
        # ConstantsManager was already refreshed by the dialog. Repopulate the
        # Conditions-box pickers (they only fill once, so clear then refill).
        try:
            cur_flag = self._cond_flag_picker.currentText()
            cur_var = self._cond_var_picker.currentText()
            self._cond_flag_picker.clear()
            self._cond_var_picker.clear()
            # _update_conditions_box refills empty pickers from ConstantsManager.
            if 0 <= self._current_obj_idx < len(self._objects):
                obj = self._objects[self._current_obj_idx]
                pages = obj.get('_pages', [])
                page = (pages[self._current_page_idx]
                        if 0 <= self._current_page_idx < len(pages) else None)
                self._update_conditions_box(page, pages)
            self._cond_flag_picker.setEditText(cur_flag)
            self._cond_var_picker.setEditText(cur_var)
        except Exception:
            pass

    def _set_object_only_fields_enabled(self, on: bool) -> None:
        """Grey out the fields only an object event has.

        Triggers, signs and map scripts have no sprite to hide and no height
        layer, so showing live controls for them would invite edits that go
        nowhere. Cleared as well as disabled, so a stale value from the
        previously-selected NPC is never left on screen.
        """
        for w in (self.obj_flag_combo, self._btn_obj_flag_find,
                  self._btn_obj_flag_clear, self.elev_spin):
            w.setEnabled(on)
        if not on:
            self.obj_flag_combo.blockSignals(True)
            self.obj_flag_combo.setEditText('')
            self.obj_flag_combo.blockSignals(False)
            self.elev_spin.blockSignals(True)
            self.elev_spin.setValue(0)
            self.elev_spin.blockSignals(False)

    # ── Map scripts ─────────────────────────────────────────────────────
    #
    # A map script runs without the player doing anything to set it off: the
    # engine calls it as the map loads, on arrival, or once a variable reaches
    # a value. EVENTide could always READ one and edit its commands — what it
    # could not do was create one. Any map whose `<Map>_MapScripts::` table
    # held only its terminator (every map that had never needed a scene) was a
    # dead end: a row you could look at with no way to add to it.
    #
    # Hiding someone until a scene starts is the ordinary reason to want one.
    # Vanilla does that with a flag set in a global new-game script, but a map
    # script that sets the same flag on arrival does the job inside one map and
    # needs no engine-wide edit — and the engine runs On Transition well before
    # it spawns any object, so the hidden one is never drawn.

    def _map_label_prefix(self) -> str:
        """The name this map's labels are built from.

        Mirrors `_load_map`, which reads the name inside map.json and falls
        back to the folder. The two agree for every stock map, but the loader
        is the one that finds the table, so building a label off the folder
        name instead risks writing an entry into a table nothing reads.
        """
        name = ''
        if self._map_data:
            name = str(self._map_data.get('name') or '')
        if not name and self._map_dir:
            name = self._map_dir.name
        return name

    def _map_script_moments(self) -> list:
        """The map script moments this project has, read from its own source.

        Cached per project, not per map — the engine's list of moments is a
        property of the project, and re-walking src/ for every dialog would
        be wasteful. Keyed by root so switching projects re-reads.
        """
        root = self._root_dir
        cached = getattr(self, '_msm_cache', None)
        if cached is not None and cached[0] == root:
            return cached[1]
        moments: list = []
        if root:
            try:
                from eventide.backend.map_script_types import discover
                moments = discover(root)
            except Exception as e:
                self._mw.log_message(
                    'Event Editor: could not read the map script moments from '
                    f'this project — {e}')
        self._msm_cache = (root, moments)
        return moments

    def _find_map_scripts_table_event(self) -> dict | None:
        """This map's script table pseudo-event if it already has one.

        Pure lookup. Kept separate from :meth:`_map_scripts_table_event`,
        which CREATES one, so that a caller only asking "is this the table?"
        cannot conjure a table row into a map that has none as a side effect
        of the question.
        """
        prefix = self._map_label_prefix()
        if not prefix:
            return None
        label = f'{prefix}_MapScripts'
        for obj in self._objects:
            if (obj.get('_event_type') == 'map_script'
                    and obj.get('script') == label):
                return obj
        return None

    def _map_scripts_table_event(self) -> dict | None:
        """This map's script table as a pseudo-event, created if it has none.

        The table is `<Map>_MapScripts::` — `map_script` rows ending in
        `.byte 0`. Every stock map has the label, because the map header points
        at it and a missing one would not link, but an unused table holds the
        terminator alone. Returns None only when the map has no name to build
        a label from.
        """
        prefix = self._map_label_prefix()
        if not prefix:
            return None
        existing = self._find_map_scripts_table_event()
        if existing is not None:
            return existing
        label = f'{prefix}_MapScripts'
        entry = {
            'script': label,
            '_event_type': 'map_script',
            '_pages': [{'commands': [('.byte', '0')], '_label': label,
                        '_short_label': 'Script Table', '_conditions': [],
                        '_sub_labels': [label]}],
        }
        self._objects.append(entry)
        self.obj_combo.blockSignals(True)
        self.obj_combo.addItem('[MapScript] Script Table (Scripts)')
        self.obj_combo.blockSignals(False)
        self._register_labels([label])
        return entry

    @staticmethod
    def _table_row_insert(cmds: list, row: tuple, terminator: str) -> list:
        """Put *row* into a script table, keeping the terminator last.

        `.byte 0` ends a `map_script` table and `.2byte 0` ends a
        `map_script_2` one, and the engine walks the table until it reads that
        zero. A row placed after it assembles, links, and is never reached —
        the kind of wrong that only shows up as "my scene doesn't happen".
        """
        out = [c for c in cmds if not (c and c[0] == terminator)]
        out.append(row)
        out.append((terminator, '0'))
        return out

    def _taken_labels(self) -> set:
        """Every script label already spoken for, so a new one can dodge them."""
        taken = set(self._all_scripts or {})
        taken |= set(_SCRIPT_LABELS or [])
        for obj in self._objects:
            s = obj.get('script')
            if s:
                taken.add(s)
            for page in obj.get('_pages', []) or []:
                lbl = page.get('_label')
                if lbl:
                    taken.add(lbl)
        return taken

    def _add_map_script_pseudo_event(self, label: str, commands: list,
                                     caption: str) -> int:
        """Register a new map-script label as an editable pseudo-event.

        Returns its index in `self._objects` / the event dropdown.
        """
        entry = {
            'script': label,
            '_event_type': 'map_script',
            '_pages': [{'commands': list(commands), '_label': label,
                        '_short_label': self._shorten_label(label),
                        '_conditions': [], '_sub_labels': [label]}],
        }
        self._objects.append(entry)
        self.obj_combo.blockSignals(True)
        self.obj_combo.addItem(caption)
        self.obj_combo.blockSignals(False)
        self._register_labels([label])
        # A programmatic creation is a real edit: without this the verbatim
        # filter treats the new label as an untouched object's synthetic
        # and never writes it.
        if not hasattr(self, '_touched_labels'):
            self._touched_labels = set()
        self._touched_labels.add(label)
        return len(self._objects) - 1

    def _on_add_map_script(self):
        """Give this map a script that runs on its own."""
        if not self._map_dir or not self._map_data:
            QMessageBox.information(
                self, 'Add Map Script',
                'Open a map first — a map script belongs to one map.')
            return

        moments = self._map_script_moments()
        if not moments:
            QMessageBox.warning(
                self, 'Add Map Script',
                "This project's list of map script moments "
                "(include/constants/map_scripts.h) could not be read, so "
                "there is no way to tell when its engine runs them.\n\n"
                "Nothing has been changed.")
            return

        table = self._map_scripts_table_event()
        if table is None:
            QMessageBox.warning(
                self, 'Add Map Script',
                'This map has no name, so a script label cannot be built '
                'for it.\n\nNothing has been changed.')
            return

        prefix = self._map_label_prefix()
        dlg = _AddMapScriptDialog(moments, prefix, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        mst = dlg.chosen()
        if mst is None:
            return
        var, value = dlg.condition()
        if mst.is_table and not var:
            QMessageBox.warning(
                self, 'Add Map Script',
                f'{mst.label} only runs while a variable holds a particular '
                f'value, so it needs one chosen.\n\nNothing has been added.')
            return

        from eventide.backend.map_script_types import label_for

        taken = self._taken_labels()
        table_page = table['_pages'][0]
        select_idx = -1

        if mst.is_table:
            # Two labels: the inner table of `map_script_2` rows that the map
            # table points at, and the scene one of those rows runs. The user
            # wants to write the scene, so that is the one we open.
            inner = label_for(self._root_dir, prefix, mst, taken)
            taken.add(inner)
            scene = f'{prefix}_EventScript_{mst.suffix}'
            n = 2
            while scene in taken:
                scene = f'{prefix}_EventScript_{mst.suffix}_{n}'
                n += 1
            taken.add(scene)

            table_page['commands'] = self._table_row_insert(
                table_page.get('commands', []),
                ('map_script', f'{mst.const}, {inner}'), '.byte')
            self._add_map_script_pseudo_event(
                inner,
                [('map_script_2', f'{var}, {value}, {scene}'),
                 ('.2byte', '0')],
                f'[MapScript] {mst.label}: {self._shorten_label(inner)}')
            select_idx = self._add_map_script_pseudo_event(
                scene, [('end',)],
                f'[MapScript] {mst.label} scene: '
                f'{self._shorten_label(scene)}')
            made = f'{inner} + {scene}'
        else:
            target = label_for(self._root_dir, prefix, mst, taken)
            table_page['commands'] = self._table_row_insert(
                table_page.get('commands', []),
                ('map_script', f'{mst.const}, {target}'), '.byte')
            select_idx = self._add_map_script_pseudo_event(
                target, [('end',)],
                f'[MapScript] {mst.label}: {self._shorten_label(target)}')
            made = target

        # Keep the table row's own caption honest — it summarises the moments
        # the table holds, and it just gained one.
        self._refresh_map_script_table_caption(table)

        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: added a {mst.label} map script to {prefix} '
            f'({made}) — nothing on disk until Save')

        if select_idx >= 0:
            self.obj_combo.blockSignals(True)
            self.obj_combo.setCurrentIndex(select_idx)
            self.obj_combo.blockSignals(False)
            self._display_object(select_idx)

    def _strip_map_script_rows_pointing_at(self, label: str) -> int:
        """Remove every table row that runs *label*. Returns how many went.

        Both row shapes name their target LAST — `map_script TYPE, LABEL` and
        `map_script_2 VAR, VALUE, LABEL` — so one rule covers the map's own
        table and the inner `map_script_2` tables alike, and deleting either
        an entry or the scene an entry runs cleans up after itself.

        Rows are matched on the target, never on position: a table the user
        reordered by hand still has the right row removed.
        """
        if not label or _is_no_script(label):
            return 0
        removed = 0
        for obj in self._objects:
            if obj.get('_event_type') != 'map_script':
                continue
            for page in obj.get('_pages', []) or []:
                cmds = page.get('commands') or []
                kept = []
                dropped = 0
                for ct in cmds:
                    if (ct and ct[0] in ('map_script', 'map_script_2')
                            and len(ct) > 1):
                        target = str(ct[1]).split(',')[-1].strip()
                        if target == label:
                            dropped += 1
                            continue
                    kept.append(ct)
                if dropped:
                    page['commands'] = kept
                    removed += dropped
        if removed:
            table = self._find_map_scripts_table_event()
            if table is not None:
                self._refresh_map_script_table_caption(table)
        return removed

    def _refresh_map_script_table_caption(self, table: dict):
        """Re-summarise the moments the map's script table holds.

        Called from the Add Map Script and delete flows right after they
        change the table's rows — so it also marks the table's label touched
        for the verbatim filter (a programmatic row change is a real edit;
        the load path does not come through here).

        The dropdown row for the table reads "Script Table (On Transition, On
        Frame)". Adding or removing an entry changes that list, and a stale
        caption is how a user concludes the entry did not take.
        """
        try:
            idx = self._objects.index(table)
        except ValueError:
            return
        _tbl_label = str(table.get('script') or '')
        if _tbl_label:
            if not hasattr(self, '_touched_labels'):
                self._touched_labels = set()
            self._touched_labels.add(_tbl_label)
        kinds: list[str] = []
        for ct in table.get('_pages', [{}])[0].get('commands', []) or []:
            if not ct:
                continue
            if ct[0] == 'map_script' and len(ct) > 1:
                type_arg = str(ct[1]).split(',')[0].strip()
                kinds.append(_MAP_SCRIPT_TYPES.get(type_arg, type_arg))
            elif ct[0] == 'map_script_2':
                kinds.append('Conditional')
        summary = ', '.join(kinds) if kinds else 'Scripts'
        self.obj_combo.blockSignals(True)
        self.obj_combo.setItemText(
            idx, f'[MapScript] Script Table ({summary})')
        self.obj_combo.blockSignals(False)
        self._update_map_script_table_row_visibility(table, idx)

    def _update_map_script_table_row_visibility(self, table: dict, idx: int):
        """Hide the Script Table's dropdown row when it is pure duplication.

        Every map_script row's target already gets a dropdown entry of its
        own, so showing the table too put the same hook in the list twice
        ("why are there 2 doing the same thing?", 2026-11-25). The table
        object itself stays in _objects — Add Map Script, the delete flow and
        the save path all build on it, and the combo's rows must stay 1:1
        with _objects — only its ROW is hidden from the picker.

        It stays visible when it holds anything the hook entries do not
        represent (a row whose target script was not parsed, or a command
        that is not a map_script row or terminator), so nothing on disk ever
        becomes unreachable from the editor. And it is never hidden while it
        is the current selection — the view the user is looking at must not
        vanish under them; the next refresh after they move on hides it.
        """
        represented = {o.get('script') for o in self._objects
                       if o is not table
                       and o.get('_event_type') == 'map_script'}
        redundant = True
        in_represented_body = False
        for ct in table.get('_pages', [{}])[0].get('commands', []) or []:
            if not ct:
                continue
            cmd = ct[0]
            # The page view inlines a fallthrough script's body behind a
            # label marker. A marker for a script that has its own dropdown
            # entry means everything after it is that entry's content,
            # repeated here — still pure duplication.
            if cmd == '_label_marker':
                label = str(ct[1]).strip() if len(ct) > 1 else ''
                in_represented_body = label in represented
                if not in_represented_body:
                    redundant = False
                    break
                continue
            if in_represented_body:
                continue
            if cmd in ('map_script', 'map_script_2') and len(ct) > 1:
                target = str(ct[1]).split(',')[-1].strip()
                if target not in represented:
                    redundant = False
                    break
            elif cmd in ('.byte', '.2byte'):
                continue
            else:
                redundant = False
                break
        hidden = redundant and self.obj_combo.currentIndex() != idx
        # Hide via the ITEM, never the view's positional row-hiding: rows
        # shift whenever an event above the table is added or deleted, and a
        # positional flag would then hide whatever slid into this index. A
        # zero size hint plus a disabled flag travels with the item — the
        # popup draws it zero-height and keyboard navigation skips it.
        model = self.obj_combo.model()
        item = model.item(idx) if hasattr(model, 'item') else None
        if item is not None:
            if hidden:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setSizeHint(QSize(0, 0))
            else:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEnabled)
                item.setSizeHint(QSize())  # invalid size = back to default

    def _flag_users_on_this_map(self, flag: str) -> list[str]:
        """Scripts on this map that mention *flag*, most useful ones first.

        Used to warn before a flag already doing a job is swapped out. The map
        now open is the right scope: a flag an event HIDES on is nearly always
        set or cleared by a script on the same map, and that pairing is the
        thing a replacement breaks.
        """
        if not flag or not flag.startswith('FLAG_'):
            return []
        users: list[str] = []
        for label, cmds in (self._all_scripts or {}).items():
            if not isinstance(cmds, list) or label.startswith('__'):
                continue
            for ct in cmds:
                if not ct:
                    continue
                if any(isinstance(part, str) and flag in part
                       for part in ct[1:]):
                    users.append(label)
                    break
        return users

    def _on_pick_unused_object_flag(self):
        """Fill the object's visibility flag with the next genuinely unused one.

        Find unused hands out a BRAND-NEW flag. That is right for an event
        that has none and wrong for one that already has a flag its own
        scripts name — which is the normal case for an item ball or a one-off
        NPC. Replacing it leaves the object hiding on the new flag while every
        `setflag` / `clearflag` still names the old one, so the event comes
        back every time the player re-enters the map. The build is fine; only
        playing it shows the fault.
        """
        current = self.obj_flag_combo.selected_constant().strip()
        if current and current.startswith('FLAG_'):
            users = self._flag_users_on_this_map(current)
            body = (f'This event already hides on {_resolve_name(current)} '
                    f'({current}).\n\n')
            if users:
                shown = ', '.join(sorted(set(users))[:4])
                body += (f'{len(set(users))} script(s) on this map still name '
                         f'that flag:\n  {shown}\n\n'
                         f'Replacing it leaves this event hiding on a new '
                         f'flag while those scripts keep setting the old one '
                         f'— so it would stop staying hidden.\n\n')
            else:
                body += ('Nothing on this map names that flag yet, so '
                         'replacing it is probably harmless.\n\n')
            body += 'Find a different flag anyway?'
            if QMessageBox.question(
                    self, 'Find Unused Flag', body,
                    QMessageBox.StandardButton.Yes
                    | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel
            ) != QMessageBox.StandardButton.Yes:
                return

        found = self._find_unused_flags(1)
        if not found:
            QMessageBox.information(
                self, 'Find Unused Flag',
                'No unused flag constants are left in the project.\n\n'
                'Use Variables & Flags to add more, or free one up.')
            return
        self.obj_flag_combo.set_constant(found[0])
        self._mark_dirty()
        if current:
            self._mw.log_message(
                f'Event Editor: object visibility flag changed from '
                f'{current} to {found[0]}')
        else:
            self._mw.log_message(
                f'Event Editor: object visibility flag set to {found[0]}')

    def _on_find_unused_flag(self):
        """Report how many flags are genuinely free, and name the next one."""
        if not self._root_dir:
            QMessageBox.information(self, 'Find Flag', 'No project loaded.')
            return

        unused = self._find_unused_flags(10000)
        if not unused:
            QMessageBox.warning(
                self, 'Unused Flags',
                'Every flag in this project is already in use.\n\n'
                'Open Variables & Flags to review which ones could be '
                'reclaimed.')
            return
        first = unused[0]
        msg = (f'Found {len(unused)} free flags.\n\n'
               f'Next available: {first}\n\n'
               f'First 10:\n' + '\n'.join(unused[:10]))
        QMessageBox.information(self, 'Unused Flags', msg)
        self._mw.log_message(
            f'Event Editor: {len(unused)} free flags found, '
            f'next available: {first}')

    # ─────────────────────────────────────────────────────────────────────
    # Script Lookup (project-wide search)
    # ─────────────────────────────────────────────────────────────────────

    def _on_find_script(self):
        """Open the project-wide script search dialog."""
        if not hasattr(self, '_script_index') or not self._script_index:
            QMessageBox.information(self, 'Find Script',
                                    'No project loaded.')
            return

        from eventide.ui.script_search_dialog import ScriptSearchDialog
        dlg = ScriptSearchDialog(self._script_index, parent=self)
        dlg.navigate_requested.connect(self._navigate_to_script_label)
        dlg.exec()

    def _navigate_to_script_label(self, label: str,
                                   map_name: str | None):
        """Navigate to a script label — load the map and select the event.

        For map scripts: loads the map, finds which event owns the label
        (either as the entry script or as a sub-page), and selects it.
        For shared scripts: loads the first map that references it, or
        shows a message if no map references it.
        """
        if not self._root_dir:
            return

        if not map_name:
            # Shared script — try to find a map that references it
            map_name = self._find_map_referencing_label(label)
            if not map_name:
                self._mw.log_message(
                    f'Find Script: "{label}" is a shared script not '
                    f'directly attached to any map event.')
                QMessageBox.information(
                    self, 'Find Script',
                    f'"{label}" is a shared script.\n\n'
                    f'It lives in data/scripts/ and may be called by '
                    f'multiple maps. Load a map that uses it to view it '
                    f'in context.')
                return

        # Check for unsaved changes
        if not self._check_unsaved_before_map_switch():
            return

        # Load the target map
        map_dir = self._root_dir / 'data' / 'maps' / map_name
        if not (map_dir / 'map.json').is_file():
            QMessageBox.warning(self, 'Find Script',
                                f'Map directory not found:\n{map_dir}')
            return

        self._load_map(map_dir)

        # Find the event that owns this label
        # 1. Direct match: event's script field == label
        for i, obj in enumerate(self._objects):
            if obj.get('script') == label:
                self.obj_combo.setCurrentIndex(i)
                self._mw.log_message(
                    f'Find Script: navigated to {label} in {map_name}')
                return

        # 2. Check page labels on each event
        for i, obj in enumerate(self._objects):
            for pi, page in enumerate(obj.get('_pages', [])):
                page_label = page.get('_label', '')
                if page_label == label:
                    self.obj_combo.setCurrentIndex(i)
                    if pi > 0:
                        self.page_tabs.setCurrentIndex(pi)
                    self._mw.log_message(
                        f'Find Script: navigated to {label} '
                        f'(page {pi + 1}) in {map_name}')
                    return

        # 3. Check inline sub-labels inside page commands
        for i, obj in enumerate(self._objects):
            for pi, page in enumerate(obj.get('_pages', [])):
                for cmd in page.get('commands', []):
                    if (cmd and cmd[0] == '_label_marker' and
                            len(cmd) > 1 and cmd[1] == label):
                        self.obj_combo.setCurrentIndex(i)
                        if pi > 0:
                            self.page_tabs.setCurrentIndex(pi)
                        self._mw.log_message(
                            f'Find Script: navigated to {label} '
                            f'(inline in page {pi + 1}) in {map_name}')
                        return

        # 4. Label is in this map's scripts.inc but not attached to an event
        #    (orphaned or map-level script). Still loaded the right map.
        self._mw.log_message(
            f'Find Script: loaded {map_name} — label "{label}" '
            f'found in scripts.inc but not attached to a visible event.')

    def _find_map_referencing_label(self, label: str) -> str | None:
        """Search map.json files for an event that references this label."""
        maps_dir = self._root_dir / 'data' / 'maps'
        if not maps_dir.is_dir():
            return None

        for map_folder in sorted(maps_dir.iterdir()):
            map_json = map_folder / 'map.json'
            if not map_json.is_file():
                continue
            try:
                text = map_json.read_text(encoding='utf-8', errors='replace')
                if f'"{label}"' in text:
                    return map_folder.name
            except OSError:
                continue
        return None

    # ─────────────────────────────────────────────────────────────────────
    # Hidden Item creation / editing
    # ─────────────────────────────────────────────────────────────────────

    def _on_hidden_item_changed(self):
        """Called when any field in the hidden item panel is edited."""
        if self._loading:
            return
        # Update the combo label to reflect the new item name
        idx = self._current_obj_idx
        if 0 <= idx < len(self._objects):
            item_const = self._hidden_item_panel.item_picker.selected_constant()
            name = _resolve_name(item_const) if item_const else '(no item)'
            self.obj_combo.setItemText(idx, f'[Hidden Item] {name}')
        self._mark_dirty()

    def _create_new_hidden_item(self):
        """Add a new hidden_item bg_event to the current map."""
        if not self._map_data:
            return

        # Auto-find an unused flag
        flags = self._find_unused_flags(1)
        flag = flags[0] if flags else ''

        # Build the new event dict
        new_ev = {
            'type': 'hidden_item',
            'x': 0,
            'y': 0,
            'elevation': 0,
            'item': 'ITEM_NONE',
            'flag': flag,
            'quantity': 1,
            'underfoot': False,
            '_event_type': 'bg',
            '_pages': [{'commands': [], '_label': '(hidden item)',
                        '_short_label': '(hidden item)'}],
        }
        self._objects.append(new_ev)
        self.obj_combo.addItem('[Hidden Item] None')
        self.obj_combo.setCurrentIndex(self.obj_combo.count() - 1)
        self._mark_dirty()

    def _delete_hidden_item(self):
        """Remove the currently selected hidden item from the map."""
        idx = self._current_obj_idx
        if idx < 0 or idx >= len(self._objects):
            return
        obj = self._objects[idx]
        if obj.get('_event_type') != 'bg' or obj.get('type') != 'hidden_item':
            return

        item_name = _resolve_name(obj.get('item', ''))
        reply = QMessageBox.question(
            self, 'Delete Hidden Item',
            f'Delete hidden item "{item_name}" at ({obj.get("x", 0)}, '
            f'{obj.get("y", 0)})?\n\nThis removes it from the map.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply != QMessageBox.StandardButton.Yes:
            return

        self._objects.pop(idx)
        self.obj_combo.removeItem(idx)
        self._current_obj_idx = -1
        if self.obj_combo.count() > 0:
            self.obj_combo.setCurrentIndex(max(0, idx - 1))
        self._mark_dirty()

    # ─────────────────────────────────────────────────────────────────────
    # New Event / Duplicate Event (Phase 1 of the pages redesign)
    #
    # Before this, EVENTide could edit any event but create almost none: a
    # walking trigger had to be placed in Porymap and hand-wired to a script.
    # These create REAL map.json events with real scripts, named safely,
    # using the same save path as everything else — nothing bypasses the
    # verbatim-unless-edited rule, because a new event's labels are new and
    # touched, so only they are written.
    # ─────────────────────────────────────────────────────────────────────

    def _on_new_event_menu(self):
        """The New Event ▾ menu: the event kinds EVENTide can create."""
        if not self._map_data:
            QMessageBox.information(self, 'New Event',
                                    'Open a map first.')
            return
        menu = QMenu(self)
        act_trig = menu.addAction('Walking Trigger (runs when stepped on)…')
        act_trig.triggered.connect(self._on_new_trigger)
        act_item = menu.addAction('Hidden Item (invisible pickup)')
        act_item.triggered.connect(self._create_new_hidden_item)
        menu.exec(self._btn_new_event.mapToGlobal(
            self._btn_new_event.rect().bottomLeft()))

    def _on_new_trigger(self):
        """Ask for the tile, then create the trigger."""
        if not self._map_data:
            return
        # Default the dialog to the selected event's tile — the user is
        # usually looking at where the action is.
        x = y = 0
        elev = 3
        if 0 <= self._current_obj_idx < len(self._objects):
            cur = self._objects[self._current_obj_idx]
            try:
                x = max(0, int(cur.get('x', 0) or 0))
                y = max(0, int(cur.get('y', 0) or 0))
            except (TypeError, ValueError):
                x = y = 0
        dlg = _NewTriggerDialog(self, x=x, y=y, elevation=elev)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._add_new_trigger(
            dlg.x_spin.value(), dlg.y_spin.value(),
            elevation=dlg.elev_spin.value(),
            run_once=dlg.run_once.isChecked())

    def _add_new_trigger(self, x: int, y: int, *, elevation: int = 3,
                         run_once: bool = False) -> int:
        """Create a genuine coord_event trigger at (x, y). Returns its index
        in the event list, or -1 if nothing was created.

        The trigger fires while its variable equals its value (that is the
        engine's rule for coord events). Default: VAR_TEMP_1 == 0 — a
        temporary variable that resets when the map reloads, so the trigger
        fires every visit. Run-once claims a free saved variable instead and
        starts the script by setting it to 1, the same pattern the Run once
        checkbox manages afterwards.
        """
        if not self._map_data:
            return -1
        if run_once:
            var = self._claim_free_variable()
            if not var:
                QMessageBox.warning(
                    self, 'New Walking Trigger',
                    'No free saved variable could be found for a run-once '
                    'trigger. Free one up in Variables && Flags, or create '
                    'the trigger without Run once and set it up later.')
                return -1
            value = '0'
            cmds = [('lock',), ('setvar', f'{var}, 1'), ('release',),
                    ('end',)]
        else:
            var = 'VAR_TEMP_1'
            value = '0'
            cmds = [('lock',), ('release',), ('end',)]

        # A second trigger on this tile that fires under the SAME condition
        # would never be reached (the engine runs the first match) — warn
        # before creating a dead event. Same tile with a different value is
        # fine and useful (staged scenes), so only an exact clash asks.
        for o in self._objects:
            if (o.get('_event_type') == 'coord'
                    and int(o.get('x', -1) or 0) == int(x)
                    and int(o.get('y', -1) or 0) == int(y)
                    and str(o.get('var', '')) == var
                    and str(o.get('var_value', '')) == str(value)):
                if QMessageBox.question(
                        self, 'New Walking Trigger',
                        f'A trigger on tile ({x}, {y}) already fires while '
                        f'{var} equals {value} — a second one with the same '
                        f'condition would never run.\n\nCreate it anyway?',
                        QMessageBox.StandardButton.Yes |
                        QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != \
                        QMessageBox.StandardButton.Yes:
                    return -1
                break

        # A safe, unique script name of its own — checked against every
        # label the project knows, never overwriting a similar one.
        map_name = self._map_label_prefix()
        taken = self._taken_labels()
        base = f'{map_name}_EventScript_Trigger'
        n = 1
        while f'{base}{n}' in taken:
            n += 1
        script = f'{base}{n}'

        new_ev = {
            'type': 'trigger',
            'x': int(x),
            'y': int(y),
            'elevation': int(elevation),
            'var': var,
            'var_value': str(value),
            'script': script,
            '_event_type': 'coord',
            '_pages': [{'commands': cmds, '_label': script,
                        '_short_label': script.split('_')[-1]}],
        }
        self._objects.append(new_ev)
        self._register_labels([script])
        self._touched_labels.add(script)
        self.obj_combo.addItem('')
        idx = len(self._objects) - 1
        self._update_obj_combo_label(idx)
        # Unblocked on purpose: selecting collects the previously shown
        # event first, exactly like a hand-made selection change.
        self.obj_combo.setCurrentIndex(idx)
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created walking trigger {script} at '
            f'({x}, {y}), fires while {var} == {value}.')
        return idx

    def _on_duplicate_event(self):
        """Duplicate the selected EVENT — map entry and script together.

        Different from the Duplicate button in the command list, which
        copies one command. The copy gets a new script name of its own, so
        editing it never changes the original (and never overwrites any
        existing script)."""
        idx = self._current_obj_idx
        if idx < 0 or idx >= len(self._objects):
            return
        obj = self._objects[idx]
        if obj.get('_event_type') == 'map_script':
            QMessageBox.information(
                self, 'Duplicate Event',
                'Map scripts are not duplicated — a map runs one script '
                'table. Use Add Map Script to add another entry to it.')
            return
        if obj.get('_stage_rows'):
            QMessageBox.information(
                self, 'Duplicate Event',
                'This trigger has several stage pages sharing one '
                'counter — a copy on the same tile would fight the '
                'original over it and never run. Create a new trigger '
                '(New Event) for another tile, or duplicate the pages’ '
                'commands with the Duplicate button below.')
            return
        if self._refuse_if_raw(obj, 'Duplicate Event'):
            return
        self._collect_current()
        new_idx = self._duplicate_event(idx)
        if new_idx >= 0:
            self.obj_combo.setCurrentIndex(new_idx)
            self._mark_dirty()

    def _duplicate_event(self, idx: int) -> int:
        """Deep-copy event *idx* with fresh labels. Returns the new index."""
        import copy as _copy
        src = self._objects[idx]
        new = _copy.deepcopy(src)
        etype = new.get('_event_type', 'object')

        # Identity fields the copy must NOT share.
        if etype == 'object':
            new.pop('local_id', None)   # local ids name ONE object
        if etype == 'bg' and new.get('type') == 'hidden_item':
            # Its flag records "already picked up" — shared, both items
            # would vanish together after collecting either.
            flags = self._find_unused_flags(1)
            if flags:
                new['flag'] = flags[0]

        old_script = str(src.get('script') or '')
        mapping: dict[str, str] = {}
        if old_script and not _is_no_script(old_script):
            taken = self._taken_labels()

            def _unique(cand: str) -> str:
                if cand not in taken:
                    return cand
                n = 2
                while f'{cand}{n}' in taken:
                    n += 1
                return f'{cand}{n}'

            new_script = _unique(f'{old_script}_Copy')
            mapping[old_script] = new_script
            taken = taken | {new_script}

            # Every page label and sub-label gets a sibling under the new
            # name. Labels built on the old script's name keep their tail;
            # anything else gets a numbered slot.
            n_extra = 1
            for page in new.get('_pages') or []:
                for key in ('_label',):
                    lbl = str(page.get(key) or '')
                    if (not lbl or lbl.startswith('(')
                            or _is_no_script(lbl) or lbl in mapping):
                        continue
                    if lbl == old_script:
                        mapping[lbl] = new_script
                    elif lbl.startswith(old_script):
                        mapping[lbl] = _unique(
                            new_script + lbl[len(old_script):])
                    else:
                        mapping[lbl] = _unique(f'{new_script}_{n_extra}')
                        n_extra += 1
                    taken = taken | {mapping[lbl]}
                for sl in list(page.get('_sub_labels') or []):
                    sl = str(sl)
                    if not sl or sl in mapping or _is_no_script(sl):
                        continue
                    if sl.startswith(old_script):
                        mapping[sl] = _unique(
                            new_script + sl[len(old_script):])
                    else:
                        mapping[sl] = _unique(f'{new_script}_{n_extra}')
                        n_extra += 1
                    taken = taken | {mapping[sl]}

            # Rewrite the copy: script pointer, page labels, sub-labels and
            # every command argument that names one of the old labels
            # (goto/call targets, label markers). \b keeps
            # Foo_EventScript_Man from matching inside
            # Foo_EventScript_Man_Flagged.
            subs = [(re.compile(rf'\b{re.escape(o)}\b'), nw)
                    for o, nw in mapping.items()]

            def _rw(s):
                if not isinstance(s, str):
                    return s
                for rx, nw in subs:
                    s = rx.sub(nw, s)
                return s

            new['script'] = mapping.get(old_script, old_script)
            for page in new.get('_pages') or []:
                if page.get('_label') in mapping:
                    page['_label'] = mapping[page['_label']]
                    page['_short_label'] = page['_label'].split('_')[-1]
                if page.get('_sub_labels'):
                    page['_sub_labels'] = [
                        mapping.get(str(sl), str(sl))
                        for sl in page['_sub_labels']]
                page['commands'] = [
                    tuple(_rw(part) for part in cmd) if isinstance(
                        cmd, (list, tuple)) else _rw(cmd)
                    for cmd in (page.get('commands') or [])]

            self._register_labels(sorted(mapping.values()))
            self._touched_labels.update(mapping.values())

        self._objects.append(new)
        self.obj_combo.addItem('')
        new_idx = len(self._objects) - 1
        self._update_obj_combo_label(new_idx)
        what = new.get('script') or new.get('type') or 'event'
        self._mw.log_message(f'Event Editor: duplicated event as {what}.')
        return new_idx

    # ─────────────────────────────────────────────────────────────────────
    # New NPC Script templates
    # ─────────────────────────────────────────────────────────────────────

    def _derived_script_name(self, obj) -> str:
        """The CANONICAL script label an object's local_id maps to
        (LOCALID_PEWTERCITY_JOE → PewterCity_EventScript_Joe), with NO uniqueness
        suffix. Used by the load-time self-heal to re-adopt an orphaned script.
        Returns '' if there's no usable local_id."""
        map_name = self._map_dir.name if self._map_dir else 'Map'
        lid = str(obj.get('local_id', '') or '')
        if not lid.startswith('LOCALID_'):
            return ''
        tail = lid[len('LOCALID_'):]
        mu = re.sub(r'[^A-Za-z0-9]+', '_', map_name).upper().strip('_')
        if tail.upper().startswith(mu + '_'):
            tail = tail[len(mu) + 1:]
        pretty = ''.join(w.capitalize() for w in tail.split('_') if w)
        return f'{map_name}_EventScript_{pretty}' if pretty else ''

    def _suggest_script_name(self, obj) -> str:
        """A sensible, UNIQUE default script label for an event that has none —
        ``<Map>_EventScript_<Role><N>`` (role guessed from the graphics)."""
        map_name = self._map_dir.name if self._map_dir else 'Map'
        existing = getattr(self, '_all_scripts', set()) or set()

        # Prefer a name derived from the event's local_id (LOCALID_PEWTERCITY_JOE
        # → PewterCity_EventScript_Joe) — far friendlier than "NPC1".
        lid = str(obj.get('local_id', '') or '')
        if lid.startswith('LOCALID_'):
            tail = lid[len('LOCALID_'):]
            mu = re.sub(r'[^A-Za-z0-9]+', '_', map_name).upper().strip('_')
            if tail.upper().startswith(mu + '_'):
                tail = tail[len(mu) + 1:]
            pretty = ''.join(w.capitalize() for w in tail.split('_') if w)
            if pretty:
                cand = f'{map_name}_EventScript_{pretty}'
                if cand not in existing:
                    return cand
                n = 2
                while f'{cand}{n}' in existing:
                    n += 1
                return f'{cand}{n}'

        gfx = (obj.get('graphics_id', '') or '').upper()
        if 'ITEM_BALL' in gfx:
            role = 'ItemBall'
        elif obj.get('_event_type') == 'coord':
            role = 'Trigger'
        elif 'SIGN' in gfx or obj.get('_event_type') == 'bg':
            role = 'Sign'
        else:
            role = 'NPC'
        base = f'{map_name}_EventScript_{role}'
        n = 1
        while f'{base}{n}' in existing:
            n += 1
        return f'{base}{n}'

    def _prompt_and_assign_script_name(self, obj) -> str:
        """Event has no script yet — ask for a label (pre-filled with a
        suggestion), assign it to the event's script pointer, and refresh the
        display. Returns the chosen label, or '' if cancelled. This is what lets
        New Script (and its templates) create a real, editable script for a
        previously-scriptless event, all in the UI — no hand-editing."""
        from PyQt6.QtWidgets import QInputDialog
        suggested = self._suggest_script_name(obj)
        name, ok = QInputDialog.getText(
            self, 'Name the New Script',
            'Script label for this event:\n'
            '(the template creates it under this name — you can rename it later)',
            text=suggested)
        if not ok or not name.strip():
            return ''
        name = name.strip().replace(' ', '_')
        if _is_no_script(name):
            # Guard: don't let the user name a script NULL/0/0x0 — those are the
            # null-pointer sentinels and emit a reserved-symbol label.
            self._mw.log_message(
                f'Event Editor: "{name}" is a reserved no-script name — pick another.')
            return ''
        obj['script'] = name
        # Give it an empty page under the new name so it's immediately usable
        # (and shows the name, not NULL) even if the user skips the template
        # menu; a chosen template replaces this page. Refresh WITHOUT collecting
        # first, or the stale 'NULL' in the Script field would overwrite `name`.
        obj['_pages'] = [{'commands': [], '_label': name,
                          '_short_label': name.split('_')[-1]}]
        self._register_labels([name])
        self.script_edit.setText(name)
        self._refresh_current_object()
        self._mark_dirty()
        return name

    def _on_new_npc_script(self):
        """Show a menu of script templates organized by category."""
        menu = QMenu(self)

        # ── New Hidden Item (always available, no script needed) ─────
        menu.addAction('New Hidden Item — invisible ground pickup',
                       self._create_new_hidden_item)
        menu.addSeparator()

        # Script-based templates require a selected event with a label
        if self._current_obj_idx < 0:
            act = menu.addAction('(Select an event to see script templates)')
            act.setEnabled(False)
            menu.exec(self._btn_new_script.mapToGlobal(
                self._btn_new_script.rect().bottomLeft()))
            return
        obj = self._objects[self._current_obj_idx]
        script = obj.get('script', '')
        if _is_no_script(script):
            # This event has no script yet (its pointer is NULL/0/0x0). Instead
            # of dead-ending, ask for a name (pre-filled with a suggestion),
            # assign it to the event, then continue to the template menu — so the
            # chosen template creates a REAL, editable script under that name.
            script = self._prompt_and_assign_script_name(obj)
            if not script:
                return  # user cancelled the name prompt

        gfx = obj.get('graphics_id', '')

        # ── Context-aware: item ball gets its template first ─────────
        if gfx == 'OBJ_EVENT_GFX_ITEM_BALL':
            menu.addAction('Item Ball — pick-up item (finditem)',
                           lambda: self._create_item_ball_script(obj, script))
            menu.addSeparator()

        # ── My Templates (user-saved from a page) ────────────────────
        my_menu = menu.addMenu('My Templates')
        my_menu.addAction('💾 Save this page as a template…',
                          lambda: self._save_current_page_as_template())
        user_templates = self._load_page_templates()
        if user_templates:
            my_menu.addSeparator()
            for tname in sorted(user_templates):
                my_menu.addAction(
                    tname,
                    lambda _=False, n=tname: self._apply_page_template(
                        obj, script, n))
            my_menu.addSeparator()
            my_menu.addAction('🗑 Manage / delete templates…',
                              lambda: self._manage_page_templates())
        menu.addSeparator()

        # ── NPC Templates ────────────────────────────────────────────
        npc_menu = menu.addMenu('NPC Scripts')
        npc_menu.addAction('Simple Talker — just says something',
                           lambda: self._create_npc_talker(obj, script))
        npc_menu.addAction('Cutscene Talker — freezes ALL NPCs while talking',
                           lambda: self._create_npc_cutscene_talker(obj, script))
        npc_menu.addAction('Trainer — battle with intro/defeat dialogue',
                           lambda: self._create_npc_trainer(obj, script))
        npc_menu.addAction('Item Giver — gives an item once (flag-gated)',
                           lambda: self._create_npc_item_giver(obj, script))
        npc_menu.addAction('Flag-gated NPC — changes dialogue based on a flag',
                           lambda: self._create_npc_flag_gated(obj, script))

        # ── Sign / BG Event Templates ────────────────────────────────
        sign_menu = menu.addMenu('Signs && BG Events')
        sign_menu.addAction('Simple Sign — displays a message',
                            lambda: self._create_sign_simple(obj, script))
        sign_menu.addAction('Hidden Item Script — finditem with custom script',
                            lambda: self._create_sign_hidden_item(obj, script))

        # ── Map/Warp Templates ───────────────────────────────────────
        map_menu = menu.addMenu('Map Scripts')
        map_menu.addAction('Door Warp — warp after door animation',
                           lambda: self._create_door_warp(obj, script))
        map_menu.addAction('Cave Warp — warp with no door',
                           lambda: self._create_cave_warp(obj, script))

        # ── Wrapper / Callstd Templates ──────────────────────────────
        wrap_menu = menu.addMenu('Standard Wrappers')
        wrap_menu.addAction('Nurse — heal party (callstd)',
                            lambda: self._create_nurse_wrapper(obj, script))
        wrap_menu.addAction('PC — access storage (callstd)',
                            lambda: self._create_pc_wrapper(obj, script))
        wrap_menu.addAction('Mart — shop with item list',
                            lambda: self._create_mart_wrapper(obj, script))

        # ── Field Object Templates ───────────────────────────────────
        field_menu = menu.addMenu('Field Objects')
        field_menu.addAction('Cut Tree — requires Cut',
                             lambda: self._create_field_cut(obj, script))
        field_menu.addAction('Rock Smash — requires Rock Smash',
                             lambda: self._create_field_rocksmash(obj, script))
        field_menu.addAction('Strength Boulder — requires Strength',
                             lambda: self._create_field_strength(obj, script))

        menu.exec(self._btn_new_script.mapToGlobal(
            self._btn_new_script.rect().bottomLeft()))

    def _find_unused_flags(self, count=1) -> list[str]:
        """Find the next N flags that are genuinely free to claim.

        The candidate list comes from the project-wide scan in
        ``var_flag_manager``: a slot is offered only when it is referenced
        nowhere in src, data, include or asm AND it sits outside the regions
        the engine addresses by slot number. Matching on the ``FLAG_UNUSED_*``
        NAME instead, as this used to, found only the nine slots vanilla
        happens to label that way — and those nine sit in the spare tail of
        the hidden-item block, exactly the ground the engine grows into, while
        hundreds of ordinary free slots named ``FLAG_0x###`` went unoffered.

        That scan is a snapshot, so two cheaper live checks are layered on top.
        ``map.json`` is re-read because a flag can be an event PROPERTY — the
        "Hide when flag" field, which appears in no script. In-memory objects
        are checked as well, so applying a template twice before saving still
        yields two different flags.
        """
        # Header order, which is slot order, so flags are handed out from the
        # bottom of the free range upwards rather than alphabetically.
        all_flags: list[str] = []
        if self._root_dir:
            try:
                all_flags = var_flag_manager.auto_claim_names(
                    var_flag_manager.cached_scan(self._root_dir, 'flag'))
            except Exception:
                all_flags = []
        if not all_flags:
            # Only when there is no project tree to scan (tests, or a
            # half-open project). Without the headers there is no way to work
            # out which region a slot is in, so this falls back to the old
            # name match — which is why it must stay a last resort.
            all_flags = sorted(f for f in ConstantsManager.FLAGS
                               if f.startswith('FLAG_UNUSED_'))

        used_flags: set[str] = set()
        maps_dir = self._root_dir / 'data' / 'maps' if self._root_dir else None
        if maps_dir and maps_dir.is_dir():
            # scripts.inc: flags referenced by script commands.
            # map.json: flags assigned as an event's visibility property.
            for pattern in ('scripts.inc', 'map.json'):
                for sf in maps_dir.rglob(pattern):
                    try:
                        text = sf.read_text(encoding='utf-8')
                    except Exception:
                        continue
                    for m in re.finditer(r'\b(FLAG_\w+)\b', text):
                        used_flags.add(m.group(1))

        # Anything assigned in this session but not yet written to disk.
        for obj in getattr(self, '_objects', None) or []:
            val = str(obj.get('flag', '') or '')
            if val.startswith('FLAG_'):
                used_flags.add(val)
            for page in obj.get('_pages', []):
                for cmd in page.get('commands', []):
                    for part in cmd or ():
                        if isinstance(part, str):
                            for m in re.finditer(r'\b(FLAG_\w+)\b', part):
                                used_flags.add(m.group(1))

        return [f for f in all_flags if f not in used_flags][:count]

    def _register_text(self, label: str, content: str):
        """Add a text entry to the in-memory texts dict and update __texts__."""
        self._texts[label] = content
        self._local_text_labels.add(label)
        texts = _ALL_SCRIPTS.get('__texts__')
        if texts is not None:
            texts[label] = content

    def _register_labels(self, labels: list[str]):
        """Add script labels to the global list for dropdown population."""
        global _SCRIPT_LABELS
        for lbl in labels:
            if lbl not in _SCRIPT_LABELS:
                _SCRIPT_LABELS.append(lbl)
        _SCRIPT_LABELS.sort()

    def _create_item_ball_script(self, obj, script):
        """Item ball that gives a finditem pickup.

        Creates a simple script with ``finditem ITEM_XXX`` and writes it
        to ``data/scripts/item_ball_scripts.inc`` so it lives alongside
        the other item ball scripts in the project.
        """
        # Let the user pick an item from the full item list
        items = sorted(ConstantsManager.ITEMS)
        if not items:
            QMessageBox.warning(self, 'Item Ball',
                                'No items loaded. Open a project first.')
            return

        # Build display list with friendly names
        display_items = []
        for const in items:
            name = _resolve_name(const)
            display_items.append(f'{name}  ({const})')

        choice, ok = QInputDialog.getItem(
            self, 'Item Ball', 'Select the item to place:', display_items,
            editable=False)
        if not ok:
            return

        # Extract constant from "Display Name  (ITEM_CONSTANT)"
        item_const = choice.rsplit('(', 1)[-1].rstrip(')')

        cmds = [
            ('finditem', item_const),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]

        # Mark this as an external script that should be saved to
        # data/scripts/item_ball_scripts.inc
        item_ball_file = self._root_dir / 'data' / 'scripts' / 'item_ball_scripts.inc'
        self._external_script_labels.add(script)
        self._external_script_files[script] = item_ball_file

        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()

        item_name = _resolve_name(item_const)
        self._mw.log_message(
            f'Event Editor: created item ball script for {script} '
            f'(item: {item_name})')

        # Update the combo box text to show the item name
        if self._current_obj_idx >= 0:
            self.obj_combo.setItemText(
                self._current_obj_idx, f'[Item] {item_name}')

        QMessageBox.information(
            self, 'Item Ball Created',
            f'Created item ball script:\n\n'
            f'  Script: {script}\n'
            f'  Item: {item_name} ({item_const})\n\n'
            f'The script will be saved to\n'
            f'data/scripts/item_ball_scripts.inc when you save.')

    # ── User-defined page templates ──────────────────────────────────────
    def _page_templates_path(self):
        """Project-level JSON store for user page templates."""
        if not self._root_dir:
            return None
        return Path(self._root_dir) / 'eventide_page_templates.json'

    #: Event properties a template is allowed to carry, beyond its commands.
    #:
    #: Deliberately a whitelist. These values are written straight into the
    #: map's ``map.json``, so an unrestricted one would let a malformed
    #: template put arbitrary keys into the map file. Position is NOT here on
    #: purpose: where an event sits is a property of that placement, never of
    #: the template.
    TEMPLATE_PROPERTIES = (
        'flag', 'graphics_id', 'movement_type', 'trainer_type',
        'elevation', 'movement_range_x', 'movement_range_y',
    )

    @classmethod
    def _template_parts(cls, entry):
        """Split one store entry into ``(commands, properties)``.

        Accepts either on-disk shape. `_load_page_templates` normalises, but
        this stays tolerant on purpose: the store is a USER file, so a
        hand-written entry — or anything else handing us a bare list — must not
        raise.
        """
        if isinstance(entry, dict):
            raw_cmds = entry.get('commands') or []
            raw_props = entry.get('properties') or {}
        else:
            raw_cmds, raw_props = entry or [], {}
        cmds = [tuple(c) for c in raw_cmds]
        props = {k: v for k, v in raw_props.items()
                 if k in cls.TEMPLATE_PROPERTIES and v not in (None, '')}
        return cmds, props

    def _load_page_templates(self) -> dict:
        """Return ``{name: {'commands': [...], 'properties': {...}}}``.

        Two on-disk shapes are accepted, because templates are a USER file and
        every one saved before event properties existed is a bare list:

        * ``"name": [[cmd], [cmd]]``                      — commands only
        * ``"name": {"commands": [...], "properties": {}}`` — with properties

        Both normalise to the dict form here so callers only handle one shape.
        The writer keeps the bare-list shape for templates that have no
        properties, so an existing store is not rewritten into a new format
        just by being read and saved.
        """
        p = self._page_templates_path()
        if not p or not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            return {}
        out = {}
        for name, entry in (data or {}).items():
            if isinstance(entry, dict):
                rows = [c for c in (entry.get('commands') or [])
                        if isinstance(c, list)]
                entry = {'commands': rows,
                         'properties': entry.get('properties') or {}}
            else:
                entry = [c for c in (entry or []) if isinstance(c, list)]
            # JSON lists → command tuples (the editor works in tuples).
            cmds, props = self._template_parts(entry)
            out[name] = {'commands': cmds, 'properties': props}
        return out

    def _save_page_templates(self, templates: dict) -> bool:
        """Write the store back, keeping the bare-list shape where possible.

        A template with no properties is written exactly as it always was, so
        saving one template never reformats the others.
        """
        p = self._page_templates_path()
        if not p:
            return False
        try:
            serializable = {}
            for n, entry in templates.items():
                if isinstance(entry, dict):
                    cmds = entry.get('commands') or []
                    props = entry.get('properties') or {}
                else:
                    cmds, props = entry, {}
                rows = [list(c) for c in cmds]
                if props:
                    serializable[n] = {'commands': rows, 'properties': props}
                else:
                    serializable[n] = rows
            p.write_text(json.dumps(serializable, indent=2, ensure_ascii=False),
                         encoding='utf-8', newline='\n')
            return True
        except Exception as e:
            QMessageBox.warning(self, 'Templates', f'Could not save:\n{e}')
            return False

    def _save_current_page_as_template(self):
        """Save the current page's commands as a reusable named template."""
        if self._current_obj_idx < 0:
            return
        # Capture what's on the page right now (desugared to real primitives).
        self._collect_current_page()
        obj = self._objects[self._current_obj_idx]
        pages = obj.get('_pages', [])
        if not (0 <= self._current_page_idx < len(pages)):
            return
        cmds = [c for c in pages[self._current_page_idx].get('commands', [])
                if c and c[0] != '_label_marker']
        if not cmds:
            QMessageBox.information(
                self, 'Save Template',
                'This page has no commands to save. Build the page first, '
                'then save it as a template.')
            return
        name, ok = QInputDialog.getText(
            self, 'Save Page Template',
            'Template name (what this page does, e.g. "Locked door"):')
        name = (name or '').strip()
        if not ok or not name:
            return

        # A template that hard-codes the flag it was built with is only good
        # once — every event made from it would share that flag and they would
        # all disappear together. Offer to parameterise it instead.
        flags_used = sorted({c[1] for c in cmds
                             if c and c[0] == 'setflag' and len(c) > 1 and c[1]
                             and c[1] != self.TEMPLATE_UNUSED_FLAG})
        if flags_used:
            shown = ', '.join(_resolve_name(f) for f in flags_used[:3])
            ret = QMessageBox.question(
                self, 'Save Page Template',
                f'This page sets {shown}.\n\n'
                f'Should each event made from this template get its OWN fresh '
                f'flag instead of reusing that one?\n\n'
                f'Say yes for a one-time thing — an item ball, a pickup, an NPC who '
                f'leaves. Say no if every event really should share the flag.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if ret == QMessageBox.StandardButton.Yes:
                cmds = [tuple(self.TEMPLATE_UNUSED_FLAG
                              if (c[0] == 'setflag' and i == 1
                                  and part in flags_used) else part
                              for i, part in enumerate(c))
                        for c in cmds]

        # A page is only half of an event. The graphic it uses, and the flag
        # that stops it coming back once it has fired, are properties of the
        # EVENT -- so a template that carries only commands reproduces an item ball
        # that works once and then reappears on every map load. Offer to
        # remember them too.
        props: dict = {}
        if obj.get('_event_type', 'object') == 'object':
            gfx = obj.get('graphics_id', '')
            ret = QMessageBox.question(
                self, 'Save Page Template',
                'Also remember this event\'s own settings?\n\n'
                f'• Graphic: {gfx or "(none)"}\n'
                '• Hide when flag: each event made from this template gets '
                'its OWN fresh flag\n\n'
                'Say yes for something that should stay gone once used — a '
                'item ball, a one-time pickup. Say no to save just the commands.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes)
            if ret == QMessageBox.StandardButton.Yes:
                if gfx:
                    props['graphics_id'] = gfx
                props['flag'] = self.TEMPLATE_UNUSED_FLAG

        templates = self._load_page_templates()
        if name in templates:
            if QMessageBox.question(
                    self, 'Overwrite?',
                    f'A template named "{name}" already exists. Overwrite it?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        templates[name] = {'commands': cmds, 'properties': props}
        if self._save_page_templates(templates):
            extra = f' + {len(props)} event propert(y/ies)' if props else ''
            self._mw.log_message(
                f'Event Editor: saved page template "{name}" '
                f'({len(cmds)} command(s){extra})')

    #: Placeholder a saved template can use anywhere a flag constant goes.
    #: Applying the template swaps it for a flag nothing else in the project
    #: uses. Without this, a "one-time pickup" template is only reusable once —
    #: every event made from it would share one flag and they would all vanish
    #: together the first time any of them fired.
    TEMPLATE_UNUSED_FLAG = '$UNUSED_FLAG$'

    def _fill_template_flag(self, name, cmds, props, title):
        """Swap ``$UNUSED_FLAG$`` for one real unused flag.

        Returns ``(cmds, props, chosen_flag)``, or ``None`` when the template
        needs a flag and the project has none left (the user is told).
        ``chosen_flag`` is '' when the template has no placeholder.

        It is one flag per use, shared by the commands and the properties, so a
        template that both sets a flag and hides the event behind it uses the
        same one. Properties are checked too: an item ball needs a flag for its
        "Hide when flag" even though its script never calls setflag -- the
        engine sets that flag itself in removeobject.
        """
        needs_flag = (any(self.TEMPLATE_UNUSED_FLAG in str(c) for c in cmds)
                      or any(self.TEMPLATE_UNUSED_FLAG in str(v)
                             for v in props.values()))
        if not needs_flag:
            return cmds, props, ''
        found = self._find_unused_flags(1)
        if not found:
            QMessageBox.warning(
                self, title,
                f'"{name}" needs a spare flag and the project has none '
                f'left.\n\nFree one up in Variables & Flags, then use '
                f'the template again.')
            return None
        chosen = found[0]
        cmds = [tuple(str(part).replace(self.TEMPLATE_UNUSED_FLAG, chosen)
                      if isinstance(part, str) else part
                      for part in c)
                for c in cmds]
        props = {k: (v.replace(self.TEMPLATE_UNUSED_FLAG, chosen)
                     if isinstance(v, str) else v)
                 for k, v in props.items()}
        return cmds, props, chosen

    def _run_template_param_dialog(self, name, fields, title):
        """Show the template's choosable settings; the user picks each one.

        Returns ``{field index: chosen constant}`` or ``None`` on Cancel.
        Separated from _fill_template_params so tests can stand in for the
        dialog without faking Qt's event loop.
        """
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        lay = QVBoxLayout(dlg)
        intro = QLabel(f'"{name}" lets you choose:')
        lay.addWidget(intro)
        form = QFormLayout()
        lay.addLayout(form)
        labels = [f['label'] for f in fields]
        pickers: list = []
        for f in fields:
            pool: list[str] = []
            for pfx in f['prefixes']:
                pool += [c for c in ConstantsManager.with_prefix(pfx)
                         if c not in pool]
            box = ConstantPicker(pool, prefix=f['prefixes'])
            if f['value']:
                box.set_constant(f['value'])
            else:
                box.setCurrentIndex(-1)
            kinds = ' or '.join(f['prefixes'])
            box.setToolTip(_tt(
                f"{f['label']}: pick from {kinds} names. Type to search.\n"
                f"The template's own choice is already filled in — OK keeps "
                f"it." + (f"\n\n{f['help']}" if f['help'] else '')))
            # The same label twice (two commands both taking an "Item") is
            # told apart by the command it belongs to.
            row = (f['label'] if labels.count(f['label']) == 1
                   else f"{f['cmd_label']} — {f['label']}")
            form.addRow(f'{row}:', box)
            pickers.append((f, box))
        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)

        def _try_accept():
            for f, box in pickers:
                if f['required'] and not box.selected_constant().strip():
                    QMessageBox.warning(
                        dlg, title,
                        f'Pick a value for "{f["label"]}" first — the '
                        f'command needs one.')
                    return
            dlg.accept()

        bb.accepted.connect(_try_accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        return {i: box.selected_constant().strip()
                for i, (f, box) in enumerate(pickers)}

    def _fill_template_params(self, name, cmds, title):
        """Ask for the template's choosable settings and write them in.

        Returns the commands (unchanged when the template has no such
        settings), or ``None`` when the user cancelled — the caller then
        inserts nothing. The companion of _fill_template_flag: the flag swap
        is silent because any spare flag will do, but WHICH item (or other
        project constant) a template hands out is the author's call, so it is
        asked, with the template's stored value preselected.
        """
        fields = _template_param_fields(cmds)
        if not fields:
            return cmds
        chosen = self._run_template_param_dialog(name, fields, title)
        if chosen is None:
            return None
        out = [list(c) for c in cmds]
        by_cmd: dict = {}
        for i, f in enumerate(fields):
            by_cmd.setdefault(f['cmd_idx'], {})[f['arg_idx']] = chosen.get(
                i, f['value'])
        for ci, repl in by_cmd.items():
            parts = (_split_args(out[ci][1])
                     if len(out[ci]) > 1 and out[ci][1] is not None else [])
            for ai, val in repl.items():
                while len(parts) <= ai:
                    parts.append('')
                parts[ai] = val
            while parts and not parts[-1]:
                parts.pop()              # trailing blanks take the macro default
            if parts:
                joined = ', '.join(parts)
                if len(out[ci]) > 1:
                    out[ci][1] = joined
                else:
                    out[ci].append(joined)
            elif len(out[ci]) > 1:
                out[ci] = [out[ci][0]]
        return [tuple(c) for c in out]

    def _add_insert_template_actions(self, menu) -> None:
        """Fill *menu* with one entry per saved template; each one inserts that
        template's commands into the page being edited, below the selected
        line. Shared by the command list's right-click menu and the
        "Insert Template" button so the two cannot drift apart."""
        templates = self._load_page_templates()
        if not templates:
            act = menu.addAction('(no saved templates yet)')
            act.setEnabled(False)
            return
        for tname in sorted(templates):
            menu.addAction(
                tname,
                lambda _=False, n=tname: self._insert_page_template(n))

    def _on_insert_template_button(self):
        menu = QMenu(self)
        self._add_insert_template_actions(menu)
        menu.exec(self.btn_insert_template.mapToGlobal(
            self.btn_insert_template.rect().bottomLeft()))

    def _insert_page_template(self, name):
        """Insert a saved template's commands into the CURRENT page, below the
        selected line (or at the end when nothing is selected), the same way
        Paste does.

        Unlike Apply (New Script → My Templates), this never touches the
        event's other commands, its other pages or its properties -- it is for
        dropping a known sequence into a script that is already being worked
        on. ``$UNUSED_FLAG$`` still becomes a fresh flag.

        A template saved from a whole page ends in ``end``. Dropped in above
        existing commands, that would stop the script there and leave
        everything below it dead, so a trailing ``end`` is left out when
        anything follows the insertion point.
        """
        if self._current_obj_idx < 0:
            return
        if self._refuse_if_raw(self._objects[self._current_obj_idx],
                               'Insert Template'):
            return
        from eventide.backend.eventide_utils import resugar_choices
        templates = self._load_page_templates()
        entry = templates.get(name)
        if not entry:
            return
        cmds, props = self._template_parts(entry)
        if not cmds:
            self._mw.log_message(
                f'Event Editor: template "{name}" has no commands to insert.')
            return
        filled = self._fill_template_flag(name, cmds, {}, 'Insert Template')
        if filled is None:
            return
        cmds, _, chosen = filled
        cmds = self._fill_template_params(name, cmds, 'Insert Template')
        if cmds is None:
            self._mw.log_message(
                f'Event Editor: insert of template "{name}" cancelled.')
            return
        # Templates are stored as the page's raw primitives; the list shows
        # the display form (Show Choices blocks), exactly like _display_page.
        cmds = resugar_choices(cmds)

        idx = self._selected_cmd_idx()
        insert_at = idx + 1 if idx >= 0 else len(self._cmd_tuples)
        dropped_end = False
        if (insert_at < len(self._cmd_tuples) and cmds
                and cmds[-1] and cmds[-1][0] == 'end'):
            cmds = cmds[:-1]
            dropped_end = True
        if not cmds:
            return

        self._push_undo()
        for i, cmd in enumerate(cmds):
            self._add_list_item(cmd, insert_at + i)
        self._cmd_list.setCurrentRow(insert_at + len(cmds) - 1)
        self._reindent_list()
        self._mark_dirty()
        note = f' (flag {chosen})' if chosen else ''
        if dropped_end:
            note += ' — left out its closing "end" so the commands below still run'
        if props:
            note += (' — its event settings ('
                     f'{", ".join(sorted(props))}) were not applied; '
                     'insert only adds commands')
        self._mw.log_message(
            f'Event Editor: inserted template "{name}" '
            f'({len(cmds)} command(s)){note}')

    def _apply_page_template(self, obj, script, name):
        """Apply a saved template's commands to the current event's page.

        Two things happen beyond copying the commands, and both exist because
        a template for a one-time event is otherwise subtly broken:

        * ``$UNUSED_FLAG$`` anywhere in the commands becomes a real unused
          flag, so each event built from the template gets its own.
        * If the template sets a flag, the object's OWN visibility flag is
          offered the same one. That is the field that stops an opened item
          ball or a taken item reappearing when the player walks back in — setting
          only the script flag leaves a bug that reads as an engine fault.
        """
        if self._refuse_if_raw(obj, 'Apply Template'):
            return
        templates = self._load_page_templates()
        entry = templates.get(name)
        if not entry:
            return
        cmds, props = self._template_parts(entry)
        if not cmds and not props:
            return

        # Apply REPLACES the event's whole page list and pushes no undo, so
        # anything already written there is gone for good. Say so first.
        # A page holding only `end` (or nothing) is not work worth a prompt --
        # that is what a just-named new script looks like.
        # Sync the list on screen into the page dict first, so unsaved edits
        # are counted.
        self._collect_current_page()
        pages = obj.get('_pages', []) or []
        real = [c for pg in pages for c in pg.get('commands', [])
                if c and c[0] not in ('end', '_label_marker')]
        if real:
            n_pages = len(pages)
            ret = QMessageBox.question(
                self, 'Replace this script?',
                f'"{name}" will REPLACE {script}\'s whole script — '
                f'{len(real)} command(s) on {n_pages} page'
                f'{"s" if n_pages != 1 else ""} — and Undo cannot bring '
                f'it back.\n\n'
                f'To add the template to what is already there, choose No '
                f'and use Insert Template (next to Add Command, or '
                f'right-click a command) instead.\n\n'
                f'Replace the script with the template?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ret != QMessageBox.StandardButton.Yes:
                self._mw.log_message(
                    f'Event Editor: kept {script} — template "{name}" '
                    f'not applied')
                return

        filled = self._fill_template_flag(name, cmds, props, 'Apply Template')
        if filled is None:
            return
        cmds, props, chosen = filled
        cmds = self._fill_template_params(name, cmds, 'Apply Template')
        if cmds is None:
            self._mw.log_message(
                f'Event Editor: apply of template "{name}" cancelled — '
                f'{script} is unchanged.')
            return

        obj['_pages'] = [{'commands': cmds,
                          '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])

        is_object = obj.get('_event_type', 'object') == 'object'
        applied: list[str] = []

        # ── Event properties the template carries ────────────────────
        for key, value in props.items():
            if key not in self.TEMPLATE_PROPERTIES:
                continue          # _load_page_templates filters too; belt and braces
            if key == 'flag':
                # Only ever fill an EMPTY visibility flag. Overwriting a real
                # one would orphan it: the old flag stays set in save files
                # that already tripped it, and the event would reappear.
                if not is_object:
                    continue
                current = str(obj.get('flag', '') or '')
                if current not in ('', '0', '0x0'):
                    continue
            obj[key] = value
            applied.append(key)

        # ── Fall back to the script's own flag ───────────────────────
        # A template with no flag PROPERTY but a setflag command still wants
        # the event hidden behind that flag; this is the pre-properties
        # behaviour and stays for every template saved before them.
        synced = ''
        if 'flag' not in applied and is_object:
            set_flags = [c[1] for c in cmds
                         if c and c[0] == 'setflag' and len(c) > 1 and c[1]]
            if set_flags:
                current = str(obj.get('flag', '') or '')
                if current in ('', '0', '0x0'):
                    obj['flag'] = chosen or set_flags[0]
                    synced = obj['flag']

        self._refresh_current_object()
        self._mark_dirty()
        note = f' (flag {chosen})' if chosen else ''
        if 'flag' in applied:
            note += f' — "Hide when flag" set to {obj.get("flag")}'
        elif synced:
            note += ' — also set as this event\'s "Hide when flag"'
        other = [k for k in applied if k != 'flag']
        if other:
            note += f' — also set {", ".join(other)}'
        self._mw.log_message(
            f'Event Editor: applied page template "{name}" to {script}{note}')

    def _manage_page_templates(self):
        """Small dialog to delete saved page templates."""
        templates = self._load_page_templates()
        if not templates:
            QMessageBox.information(self, 'Templates', 'No saved templates yet.')
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('Manage Page Templates')
        dlg.resize(360, 320)
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel('Select templates to delete:'))
        lst = QListWidget()
        lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for n in sorted(templates):
            t_cmds, t_props = self._template_parts(templates[n])
            n_cmds, n_props = len(t_cmds), len(t_props)
            label = f'{n}  ({n_cmds} cmd'
            label += f', {n_props} propert{"y" if n_props == 1 else "ies"})' \
                if n_props else ')'
            lst.addItem(label)
        v.addWidget(lst, 1)
        row = QHBoxLayout()
        row.addStretch()
        del_btn = QPushButton('Delete selected')
        close_btn = QPushButton('Close')
        row.addWidget(del_btn)
        row.addWidget(close_btn)
        v.addLayout(row)
        close_btn.clicked.connect(dlg.accept)

        def _do_delete():
            names = [i.text().rsplit('  (', 1)[0]
                     for i in lst.selectedItems()]
            if not names:
                return
            cur = self._load_page_templates()
            for n in names:
                cur.pop(n, None)
            if self._save_page_templates(cur):
                for i in lst.selectedItems():
                    lst.takeItem(lst.row(i))
                self._mw.log_message(
                    f'Event Editor: deleted {len(names)} template(s)')
        del_btn.clicked.connect(_do_delete)
        dlg.exec()

    def _create_npc_talker(self, obj, script):
        """Simple NPC that says one message."""
        text_label = f'{script}_Text'
        placeholder = 'Hello there!$'

        cmds = [
            ('message', text_label, placeholder, 'MSGBOX_NPC'),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]

        self._register_text(text_label, placeholder)
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created talker script for {script}')

    def _create_npc_cutscene_talker(self, obj, script):
        """NPC that talks with EVERY npc on the map frozen (cutscene style).

        Uses ``lockall`` (freeze ALL objects) instead of the per-npc lock that
        ``MSGBOX_NPC`` does internally — so the message uses ``MSGBOX_DEFAULT``
        (plain show-text, no lock of its own). Without this the msgbox's own
        lock/release would fight the map-wide lockall.

        Ends with ``release``, NOT ``releaseall`` (2026-11-18). Both unfreeze
        every object, but only ``release`` clears the turn ``faceplayer`` left
        on this NPC; after ``releaseall`` the NPC stood frozen facing the
        player for good (see release_all_leaves_npc_frozen).
        """
        text_label = f'{script}_Text'
        placeholder = 'Everyone, listen up!$'

        cmds = [
            ('lockall',),
            ('faceplayer',),
            ('message', text_label, placeholder, 'MSGBOX_DEFAULT'),
            ('release',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]

        self._register_text(text_label, placeholder)
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created cutscene talker script for {script}')

    def _load_porysuite_trainers(self) -> dict:
        """Load PorySuite's trainers.json for trainer names and metadata."""
        if not self._root_dir:
            return {}
        trainers_json = self._root_dir / 'src' / 'data' / 'trainers.json'
        if not trainers_json.exists():
            return {}
        try:
            import json
            with trainers_json.open(encoding='utf-8') as fh:
                return json.load(fh)
        except Exception:
            return {}

    def _trainer_display_name(self, const: str, data: dict) -> str:
        """Extract display name from trainer data, e.g. 'IRIS' from '_("IRIS")'."""
        raw = data.get('trainerName', '')
        # Parse _("NAME") format
        import re
        m = re.search(r'_\(\s*"([^"]*)"\s*\)', raw)
        if m and m.group(1):
            return m.group(1).title()
        # Fallback: derive from constant name (TRAINER_LASS_IRIS → Iris)
        parts = const.replace('TRAINER_', '').split('_')
        return parts[-1].title() if parts else 'Trainer'

    def _create_npc_trainer(self, obj, script):
        """Trainer NPC — pick from PorySuite's trainer list, auto-scaffold everything."""
        # Load PorySuite trainer data for the picker
        ps_trainers = self._load_porysuite_trainers()

        # Build a picker dialog with trainer names
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox
        dlg = QDialog(self)
        dlg.setWindowTitle('Select Trainer')
        dlg.resize(400, 120)
        dlg_layout = QVBoxLayout(dlg)
        dlg_layout.addWidget(QLabel(
            'Pick the trainer constant (from PorySuite\'s trainer editor):'))
        trainer_picker = ConstantPicker(ConstantsManager.TRAINERS, prefix='TRAINER_')
        dlg_layout.addWidget(trainer_picker)

        # Show trainer's display name as a preview
        name_preview = QLabel('')
        name_preview.setStyleSheet('color: #888; font-style: italic;')
        dlg_layout.addWidget(name_preview)

        def _on_trainer_changed():
            const = trainer_picker.selected_constant()
            if const in ps_trainers:
                display = self._trainer_display_name(const, ps_trainers[const])
                cls = ps_trainers[const].get('trainerClass', '')
                cls_short = cls.replace('TRAINER_CLASS_', '').replace('_', ' ').title()
                name_preview.setText(f'{cls_short} {display}')
            else:
                name_preview.setText('')

        trainer_picker.currentTextChanged.connect(lambda _: _on_trainer_changed())

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        dlg_layout.addWidget(btns)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        trainer_const = trainer_picker.selected_constant()
        if not trainer_const:
            return

        # Get a short name for label naming from PorySuite's data
        trainer_data = ps_trainers.get(trainer_const, {})
        short_name = self._trainer_display_name(trainer_const, trainer_data)

        # Build map-specific text labels
        map_name = self._map_dir.name if self._map_dir else 'Map'
        intro_label = f'{map_name}_Text_{short_name}Intro'
        defeat_label = f'{map_name}_Text_{short_name}Defeat'
        post_label = f'{map_name}_Text_{short_name}PostBattle'

        # Get trainer class for flavor text
        cls = trainer_data.get('trainerClass', '')
        cls_display = cls.replace('TRAINER_CLASS_', '').replace('_', ' ').title()
        name_display = short_name

        self._register_text(intro_label,
                            f"I'm {cls_display} {name_display}!\\nReady to battle!$")
        self._register_text(defeat_label,
                            f"You beat me...$")
        self._register_text(post_label,
                            f"That was a good battle!$")

        cmds = [
            ('trainerbattle_single',
             f'{trainer_const}, {intro_label}, {defeat_label}'),
            ('message', post_label, 'That was a good battle!$', 'MSGBOX_AUTOCLOSE'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]

        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created trainer script for {trainer_const}\n'
            f'  Intro: {intro_label}\n'
            f'  Defeat: {defeat_label}\n'
            f'  Post-battle: {post_label}')

    def _create_npc_item_giver(self, obj, script):
        """NPC that gives an item once, using a flag to track it."""
        flags = self._find_unused_flags(1)
        if not flags:
            QMessageBox.warning(self, 'New NPC Script',
                                'No unused flags available (FLAG_UNUSED_*).')
            return
        flag = flags[0]

        text_give = f'{script}_Text_Give'
        text_done = f'{script}_Text_AlreadyGot'
        label_done = f'{script}_AlreadyGot'

        self._register_text(text_give,
                            'Here, take this!$')
        self._register_text(text_done,
                            'I hope that item is useful to you!$')

        main_cmds = [
            ('goto_if_set', flag, label_done),
            ('message', text_give, 'Here, take this!$', 'MSGBOX_DEFAULT'),
            ('additem', 'ITEM_POTION, 1'),
            ('setflag', flag),
            ('end',),
        ]
        done_cmds = [
            ('message', text_done,
             'I hope that item is useful to you!$', 'MSGBOX_NPC'),
        ]

        obj['_pages'] = [
            {'commands': main_cmds, '_label': script,
             '_short_label': script.split('_')[-1]},
            {'commands': done_cmds, '_label': label_done,
             '_short_label': 'AlreadyGot'},
        ]

        self._register_labels([script, label_done])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created item giver for {script} (flag: {flag})')
        QMessageBox.information(
            self, 'Item Giver Created',
            f'Created item giver script:\n\n'
            f'  Flag: {flag}\n'
            f'  Page 1: Gives item, sets flag\n'
            f'  Page 2: Already-received dialogue\n\n'
            f'Double-click the Give Item command to change\n'
            f'the item. Edit the text to change what the NPC says.')

    def _create_npc_flag_gated(self, obj, script):
        """NPC that says different things based on a flag."""
        flags = self._find_unused_flags(1)
        if not flags:
            QMessageBox.warning(self, 'New NPC Script',
                                'No unused flags available (FLAG_UNUSED_*).')
            return
        flag = flags[0]

        text_before = f'{script}_Text_Before'
        text_after = f'{script}_Text_After'
        label_after = f'{script}_After'

        self._register_text(text_before,
                            "I'm waiting for something to happen...$")
        self._register_text(text_after,
                            "Things are different now!$")

        main_cmds = [
            ('goto_if_set', flag, label_after),
            ('message', text_before,
             "I'm waiting for something to happen...$", 'MSGBOX_NPC'),
        ]
        after_cmds = [
            ('message', text_after,
             "Things are different now!$", 'MSGBOX_NPC'),
        ]

        obj['_pages'] = [
            {'commands': main_cmds, '_label': script,
             '_short_label': script.split('_')[-1]},
            {'commands': after_cmds, '_label': label_after,
             '_short_label': 'After'},
        ]

        self._register_labels([script, label_after])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created flag-gated script for {script} (flag: {flag})')
        QMessageBox.information(
            self, 'Flag-Gated NPC Created',
            f'Created flag-gated NPC script:\n\n'
            f'  Flag: {flag}\n'
            f'  Page 1: Default dialogue (flag not set)\n'
            f'  Page 2: After flag is set\n\n'
            f'Set the flag from another script (e.g. a trigger\n'
            f'or another NPC) to change what this NPC says.')

    # ─────────────────────────────────────────────────────────────────────
    # Sign / BG Event templates
    # ─────────────────────────────────────────────────────────────────────

    def _create_sign_simple(self, obj, script):
        """Simple sign that shows a message when examined."""
        text_label = f'{script}_Text'
        self._register_text(text_label, 'This is a sign.$')

        cmds = [
            ('message', text_label, 'This is a sign.$', 'MSGBOX_SIGN'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created sign script for {script}')

    def _create_sign_hidden_item(self, obj, script):
        """Hidden item pickup — invisible item on a BG event tile."""
        items = sorted(ConstantsManager.ITEMS)
        if not items:
            QMessageBox.warning(self, 'Hidden Item',
                                'No items loaded. Open a project first.')
            return

        display_items = []
        for const in items:
            name = _resolve_name(const)
            display_items.append(f'{name}  ({const})')

        choice, ok = QInputDialog.getItem(
            self, 'Hidden Item', 'Select the hidden item:', display_items,
            editable=False)
        if not ok:
            return
        item_const = choice.rsplit('(', 1)[-1].rstrip(')')

        flags = self._find_unused_flags(1)
        if not flags:
            QMessageBox.warning(self, 'Hidden Item',
                                'No unused flags available (FLAG_UNUSED_*).')
            return
        flag = flags[0]

        cmds = [
            ('finditem', item_const),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        item_name = _resolve_name(item_const)
        self._mw.log_message(
            f'Event Editor: created hidden item script for {script} '
            f'(item: {item_name})')

    # ─────────────────────────────────────────────────────────────────────
    # Map / Warp templates
    # ─────────────────────────────────────────────────────────────────────

    def _create_door_warp(self, obj, script):
        """Door warp — plays door open/close, then warps the player."""
        cmds = [
            ('lockall',),
            ('applymovement', 'OBJ_EVENT_ID_PLAYER, Common_Movement_WalkInPlace'),
            ('waitmovement', '0'),
            ('setvar', 'VAR_0x8004, 0'),
            ('setvar', 'VAR_0x8005, 0'),
            ('special', 'DoFallWarp'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created door warp for {script}')
        QMessageBox.information(
            self, 'Door Warp Created',
            f'Created door warp script:\n\n'
            f'Edit the warp destination by changing the\n'
            f'VAR_0x8004 (map) and VAR_0x8005 (warp ID)\n'
            f'values, or replace with a direct warp command.')

    def _create_cave_warp(self, obj, script):
        """Simple warp with no door animation."""
        cmds = [
            ('lockall',),
            ('warp', 'MAP_PALLET_TOWN, 0, 5, 5'),
            ('waitstate',),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created cave warp for {script}')
        QMessageBox.information(
            self, 'Warp Created',
            f'Created warp script:\n\n'
            f'Double-click the warp command to change the\n'
            f'destination map, warp ID, and coordinates.')

    # ─────────────────────────────────────────────────────────────────────
    # Standard wrapper templates (callstd)
    # ─────────────────────────────────────────────────────────────────────

    def _create_nurse_wrapper(self, obj, script):
        """Nurse NPC — heals the party. pokefirered has no
        STD_POKEMON_CENTER_NURSE (pokeemerald constant); it uses the shared
        EventScript_PkmnCenterNurse, which handles lock / heal / goodbye."""
        cmds = [
            ('lock',),
            ('faceplayer',),
            ('goto', 'EventScript_PkmnCenterNurse'),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created nurse script for {script}')

    def _create_pc_wrapper(self, obj, script):
        """PC — opens the storage system. pokefirered has no STD_PC (that's a
        pokeemerald constant); it uses the shared EventScript_PC, which does
        its own lockall / menu / end."""
        cmds = [
            ('goto', 'EventScript_PC'),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created PC script for {script}')

    def _create_mart_wrapper(self, obj, script):
        """Mart NPC — opens a shop with an editable item list."""
        text_label = f'{script}_Text'
        mart_label = f'{script}_Mart'
        self._register_text(text_label, 'Welcome! How may I help you?$')

        cmds = [
            ('lock',),
            ('faceplayer',),
            ('message', text_label, 'Welcome! How may I help you?$',
             'MSGBOX_DEFAULT'),
            ('pokemart', mart_label),
            ('release',),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created mart script for {script}')
        QMessageBox.information(
            self, 'Mart Created',
            f'Created mart script:\n\n'
            f'The mart item list label is: {mart_label}\n'
            f'You will need to define the item list in your\n'
            f'scripts.inc file as a .align 2 / .2byte block.')

    # ─────────────────────────────────────────────────────────────────────
    # Field object templates (Cut/Rock Smash/Strength)
    # ─────────────────────────────────────────────────────────────────────

    def _create_field_cut(self, obj, script):
        """Cut tree — standard cuttable tree script."""
        cmds = [
            ('lockall',),
            ('special', 'EventScript_CutTree'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(f'Event Editor: created cut tree script for {script}')
        QMessageBox.information(
            self, 'Cut Tree Created',
            f'Created cut tree script.\n\n'
            f'Make sure the object graphic is set to the\n'
            f'cuttable tree sprite for your project.')

    def _create_field_rocksmash(self, obj, script):
        """Rock Smash — standard smashable rock script."""
        cmds = [
            ('lockall',),
            ('special', 'EventScript_SmashRock'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created rock smash script for {script}')

    def _create_field_strength(self, obj, script):
        """Strength boulder — pushable boulder script."""
        cmds = [
            ('lockall',),
            ('special', 'EventScript_StrengthBoulder'),
            ('end',),
        ]
        obj['_pages'] = [{'commands': cmds, '_label': script,
                          '_short_label': script.split('_')[-1]}]
        self._register_labels([script])
        self._refresh_current_object()
        self._mark_dirty()
        self._mw.log_message(
            f'Event Editor: created strength boulder script for {script}')

    # ─────────────────────────────────────────────────────────────────────
    # Find in commands (Ctrl+F)
    # ─────────────────────────────────────────────────────────────────────

    def _toggle_search(self):
        """Show/hide the inline search bar."""
        if self._search_bar.isVisible():
            self._close_search()
        else:
            self._search_bar.show()
            self._search_edit.setFocus()
            self._search_edit.selectAll()

    def _close_search(self):
        """Hide the search bar and clear highlights."""
        self._search_bar.hide()
        self._search_edit.clear()
        self._search_count_lbl.clear()
        # Remove highlight from all items
        for i in range(self._cmd_list.count()):
            item = self._cmd_list.item(i)
            if item:
                item.setBackground(QColor(0, 0, 0, 0))

    def _command_item(self, row: int):
        """The item at *row*, or None when that row is not a command.

        The trailing "@>" line is a place to insert at rather than a command,
        so searching, highlighting and jumping all have to step over it.
        """
        item = self._cmd_list.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:
            return None
        return item

    def _on_search_commands(self, text):
        """Highlight matching commands as the user types."""
        text = text.lower().strip()
        match_count = 0
        for i in range(self._cmd_list.count()):
            item = self._command_item(i)
            if not item:
                continue
            if text and text in item.text().lower():
                item.setBackground(QColor(52, 152, 219, 60))  # subtle blue
                match_count += 1
            else:
                item.setBackground(QColor(0, 0, 0, 0))
        if text:
            self._search_count_lbl.setText(f'{match_count} found')
        else:
            self._search_count_lbl.clear()

    def _on_search_next(self):
        """Jump to the next matching command after current selection."""
        text = self._search_edit.text().lower().strip()
        if not text:
            return
        start = self._cmd_list.currentRow() + 1
        for i in range(start, self._cmd_list.count()):
            item = self._command_item(i)
            if item and text in item.text().lower():
                self._cmd_list.setCurrentRow(i)
                return
        # Wrap around to the top
        for i in range(0, start):
            item = self._command_item(i)
            if item and text in item.text().lower():
                self._cmd_list.setCurrentRow(i)
                return

    def _on_search_prev(self):
        """Jump to the previous matching command before current selection."""
        text = self._search_edit.text().lower().strip()
        if not text:
            return
        start = self._cmd_list.currentRow() - 1
        for i in range(start, -1, -1):
            item = self._command_item(i)
            if item and text in item.text().lower():
                self._cmd_list.setCurrentRow(i)
                return
        # Wrap around to the bottom
        for i in range(self._cmd_list.count() - 1, start, -1):
            item = self._command_item(i)
            if item and text in item.text().lower():
                self._cmd_list.setCurrentRow(i)
                return

    # ─────────────────────────────────────────────────────────────────────
    # Save
    # ─────────────────────────────────────────────────────────────────────

    def _labels_still_referenced(self, labels) -> set:
        """Labels something on disk still points at (finding 0j)."""
        try:
            root = getattr(self._mw, 'project_dir', None) or \
                getattr(self._mw, 'root_dir', None)
            if root is None:
                proj = getattr(self._mw, 'project_info', None) or {}
                root = proj.get('dir')
            if not root:
                # Cannot establish what references what. Keep everything:
                # an orphan is harmless, a dangling reference is not.
                return set(labels or ())
            return _labels_referenced_in_project(root, labels)
        except Exception:
            logging.exception('0j reference check failed; keeping all labels')
            return set(labels or ())

    def reset_deleted_script_labels(self) -> None:
        """Forget the deletions staged this session.

        Finding 0j. Called at VERIFIED state transitions — after a project or
        map load has actually completed, and after a successful save — never
        on merely *entering* a load. A load that fails partway must not
        silently discard recoverable pending edits.
        """
        self._deleted_script_labels = set()

    def reset_modified_movements(self) -> None:
        """Forget movement-route edits staged against the previous map.

        Finding 0f. `_modified_movements` is keyed by movement LABEL, and
        those labels are not unique across maps. Every entry was written into
        whichever map happened to be open at save time:

            for mov_label, mov_steps in self._modified_movements.items():
                save_pages[mov_label] = mov_steps

        So an edit made with one map open could be written into another, and
        the dict survived F5 — the action that is supposed to discard pending
        edits.

        Called at the same verified transition as the deleted-label reset,
        and for the same reason: at the END of a load that succeeded, never
        on entering one.
        """
        self._modified_movements = {}
        self._modified_movements_owner = getattr(self, '_map_dir', None)

    def _serialise_events_for_map_json(self):
        """Build map.json's three event arrays WITHOUT touching live objects.

        Finding 0h. The save used to `obj.pop('_pages')` and
        `obj.pop('_event_type')` straight off the live objects before writing.
        Those two keys are the editor's own bookkeeping — `_pages` holds the
        parsed script pages the UI renders, and `_event_type` decides which
        map.json array an event belongs to. When the write then failed, the
        live objects were left stripped: the editor unusable until reloaded,
        and a retry would have misfiled every event as an object because its
        type had already been removed.

        So this serialises DETACHED COPIES. A failed save must cost the user
        the write, not the editor state as well.

        Returns ``(object_events, coord_events, bg_events, normalised_ids)``.
        `normalised_ids` pairs each live object with its repaired local_id so
        the caller can apply them AFTER a successful write — applying them
        before would leave the editor carrying changes that never reached
        disk, which is this same defect in miniature.

        Split into its own method so the no-mutation guarantee can be
        exercised directly rather than inferred from reading the save path.
        """
        _PRIVATE = ('_pages', '_event_type', '_stage_rows', '_stage',
                    '_coord_order', '_raw_mode', '_raw_labels', '_raw_edits',
                    '_raw_files')
        obj_events: list = []
        coord_records: list = []    # (original file order, record)
        bg_events: list = []
        normalised_ids: list = []
        _new_order = 1_000_000      # new rows go after every original one
        for obj in self._objects:
            etype = obj.get('_event_type', 'object')
            record = {k: v for k, v in obj.items() if k not in _PRIVATE}
            if etype == 'object':
                # Guarantee a valid local_id: the build emits
                # `#define <local_id> <index>`, so a stray number/word
                # (e.g. a hand-typed "001") would compile-break. Normalize
                # every object, not just the edited one, so an existing bad
                # id is repaired on the next save.
                lid = record.get('local_id')
                if lid:
                    norm = self._normalize_local_id(str(lid))
                    if norm:
                        record['local_id'] = norm
                    else:
                        record.pop('local_id', None)
                    normalised_ids.append((obj, norm))
                obj_events.append(record)
            elif etype == 'coord':
                # A stage group is one editor entry but SEVERAL map.json
                # rows; each goes back at its original file position so an
                # untouched save stays byte-identical (vanilla interleaves
                # its stacks — Route 22 stores all value-1 rows, then all
                # value-3 rows). Rows created this session have no original
                # position and append at the end, in creation order.
                for row in (obj.get('_stage_rows') or [obj]):
                    rrec = {k: v for k, v in row.items()
                            if k not in _PRIVATE}
                    order = row.get('_coord_order')
                    if order is None:
                        order = _new_order
                        _new_order += 1
                    coord_records.append((order, rrec))
            elif etype == 'bg':
                bg_events.append(record)
            # map_script entries are synthetic — don't write to map.json
        coord_records.sort(key=lambda t: t[0])
        coord_events = [rec for _, rec in coord_records]
        return obj_events, coord_events, bg_events, normalised_ids

    def _movements_for_current_map(self) -> dict:
        """Staged movement edits that belong to the map now open.

        Split out of the save path so the ownership decision can be exercised
        directly rather than inferred from reading it.
        """
        staged = getattr(self, '_modified_movements', None) or {}
        if not staged:
            return {}
        owner = getattr(self, '_modified_movements_owner', None)
        if owner is not None and owner != getattr(self, '_map_dir', None):
            try:
                self._mw.log_message(
                    'Event Editor: ignored %d movement edit(s) staged on a '
                    'different map.' % len(staged))
            except Exception:
                pass
            return {}
        return dict(staged)

    # ─────────────────────────────────────────────────────────────────────
    # Opt-in file repair — damage is shown, never fixed behind the user
    # ─────────────────────────────────────────────────────────────────────

    def _detect_repairable_issues(self) -> list[str]:
        """Plain-English descriptions of known damage in this map's files.

        Two kinds, both left behind by bugs in older versions: a leftover
        ``NULL::`` (or 0/0x0) stub block — NULL is a reserved symbol that
        can stop the build — and a text block defined in scripts.inc that
        text.inc also defines, a duplicate symbol that stops the build.
        Detection only: nothing here writes a byte.
        """
        if not self._map_dir:
            return []
        from eventide.backend.eventide_utils import find_duplicate_text_blocks
        issues: list[str] = []
        sp = self._map_dir / 'scripts.inc'
        tp = self._map_dir / 'text.inc'
        for lbl in _find_sentinel_blocks(sp):
            issues.append(
                f"scripts.inc has a leftover '{lbl}::' stub block (an old "
                f"version wrote it by mistake; it can break the build)")
        for lbl in _find_sentinel_blocks(tp):
            issues.append(
                f"text.inc has a leftover '{lbl}::' stub block (an old "
                f"version wrote it by mistake; it can break the build)")
        for lbl in find_duplicate_text_blocks(sp, self._local_text_labels):
            issues.append(
                f"scripts.inc defines the text '{lbl}' that text.inc also "
                f"defines — a duplicate that stops the build")
        return issues

    def _refresh_repair_banner(self):
        """Show or hide the repair banner from a fresh detection pass."""
        banner = getattr(self, 'repair_banner', None)
        if banner is None:
            return
        issues = self._detect_repairable_issues()
        if not issues:
            banner.hide()
            return
        head = ('This map’s files carry damage from an older version. '
                'Saving leaves it untouched — click Repair to review '
                'and fix it: ')
        self.repair_lbl.setText(head + '; '.join(issues))
        banner.show()
        for line in issues:
            self._mw.log_message(
                f'Event Editor: {self._map_dir.name}: {line} — '
                f'use the Repair button to fix it.')

    def _on_repair_script_issues(self):
        """The deliberate repair: list exactly what will be removed, ask,
        then remove only that. Requires a clean editor (repair rewrites the
        files on disk, so unsaved edits would be built on a stale baseline).
        """
        if not self._map_dir:
            return
        if self._mw.isWindowModified():
            QMessageBox.information(
                self, 'Repair map files',
                'Save or refresh (F5) first — repairing rewrites the '
                'files on disk, and unsaved edits would get out of step '
                'with them.')
            return
        issues = self._detect_repairable_issues()
        if not issues:
            self._refresh_repair_banner()
            return
        msg = ('EVENTide found damage in this map’s files that an '
               'older version left behind:\n\n'
               + '\n'.join(f'• {s}' for s in issues)
               + '\n\nRemove the listed blocks now? Nothing else in the '
                 'files is touched.')
        if QMessageBox.question(
                self, 'Repair map files', msg,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != \
                QMessageBox.StandardButton.Yes:
            return
        from eventide.backend.eventide_utils import (
            strip_duplicate_text_blocks)
        sp = self._map_dir / 'scripts.inc'
        tp = self._map_dir / 'text.inc'
        did: list[str] = []
        if _strip_sentinel_blocks(sp):
            did.append('removed stub block(s) from scripts.inc')
        if _strip_sentinel_blocks(tp):
            did.append('removed stub block(s) from text.inc')
        dropped = strip_duplicate_text_blocks(sp, self._local_text_labels)
        if dropped:
            did.append('removed duplicate text block(s): '
                       + ', '.join(dropped))
        self._mw.log_message(
            f'Event Editor: repaired {self._map_dir.name} — '
            + ('; '.join(did) if did else 'nothing needed removing') + '.')
        # Reload so every baseline matches what is now on disk.
        self._load_map(self._map_dir)

    def _ensure_map_inc_registered(self, kind: str):
        """Ensure `.include "data/maps/<Map>/<kind>"` exists in event_scripts.s.

        Map headers are auto-generated, but scripts.inc and text.inc are each
        hand-listed in event_scripts.s. A map created/imported without those
        lines leaves its scripts / text labels undefined at link time.
        """
        if not self._map_dir or not self._root_dir:
            return
        map_name = self._map_dir.name
        es = Path(self._root_dir) / 'data' / 'event_scripts.s'
        if not es.is_file():
            return
        inc_key = f'data/maps/{map_name}/{kind}'
        try:
            text = es.read_text(encoding='utf-8')
        except OSError:
            return
        if inc_key in text:
            return
        import re as _re
        lines = text.replace('\r\n', '\n').split('\n')
        pat = _re.compile(r'\.include\s+"data/maps/.+?/' + _re.escape(kind) + '"')
        last = -1
        for i, ln in enumerate(lines):
            if pat.search(ln):
                last = i
        inc = f'\t.include "{inc_key}"'
        if last >= 0:
            lines.insert(last + 1, inc)
        else:
            lines.append(inc)
        # Keep the file's own line endings: a forced '\n' turned the whole of
        # a CRLF event_scripts.s into LF to add one line.
        from eventide.backend.eventide_utils import file_newline
        es.write_text('\n'.join(lines), encoding='utf-8',
                      newline=file_newline(es))
        self._mw.log_message(
            f'Event Editor: registered {map_name}/{kind} in event_scripts.s')

    def _materialize_inline_text(self):
        """Turn every inline message (text but no label) into a real text
        label written to text.inc.

        pokefirered's `msgbox` macro takes a POINTER, not an inline string —
        `msgbox "hi, there", TYPE` makes gas split on the comma and die with
        "too many positional arguments". So a message must always compile to
        `msgbox <Label>, TYPE` with the text living in text.inc as a .string.
        """
        if not self._map_dir:
            return
        map_name = self._map_dir.name
        used = set(self._texts.keys())
        counter = 0

        def _next_label():
            nonlocal counter
            while True:
                counter += 1
                lbl = f'{map_name}_Text_{counter}'
                if lbl not in used:
                    used.add(lbl)
                    return lbl

        for obj in self._objects:
            for page in obj.get('_pages', []):
                cmds = page.get('commands', [])
                for i, ct in enumerate(cmds):
                    if not ct or ct[0] != 'message':
                        continue
                    label = ct[1] if len(ct) > 1 else None
                    text = ct[2] if len(ct) > 2 else ''
                    render = ct[4] if len(ct) > 4 else 'normal'
                    # braille already forces a label; only plain inline text
                    # with no label needs materialising.
                    if label or not text or render == 'braille':
                        continue
                    lbl = _next_label()
                    self._texts[lbl] = text
                    self._local_text_labels.add(lbl)
                    new = list(ct)
                    while len(new) < 4:
                        new.append('' if len(new) != 1 else None)
                    new[1] = lbl
                    cmds[i] = tuple(new)

    def _scene_suffix(self, local_id: str, page_idx: int) -> str:
        """A stable, valid-C-identifier suffix for an NPC-state Set script."""
        import re as _re
        short = local_id
        if short.startswith('LOCALID_'):
            short = short[len('LOCALID_'):]
        short = _re.sub(r'[^A-Za-z0-9]', '', short.title())
        return f'{short}{page_idx}'

    def _inject_scene_scripts(self, save_pages: 'OrderedDict'):
        """Turn every NPC's per-page State Appearance into the map's On
        Transition script (+ one Set script per state) and wire the map script
        table to run it.

        Contained by design: this only does anything when at least one NPC has
        a condition page with a State Appearance set. Maps with none are left
        exactly as they were. Existing On Transition content (world-map flags,
        other NPCs' states) is preserved.
        """
        from eventide.backend.eventide_utils import build_scene_scripts

        map_name = self._map_dir.name

        # Gather the states the user set in the UI. `managed` holds every NPC
        # the user is controlling scene-wise this save (even one whose state was
        # just CLEARED) so its old on-map state is regenerated / removed rather
        # than left stale.
        ui_states: list = []
        managed: set = set()
        for obj in self._objects:
            if obj.get('_event_type') != 'object':
                continue
            pages = obj.get('_pages', []) or []
            # Which pages carry an appearance override?
            appr_pages = [(i, p) for i, p in enumerate(pages)
                          if (p.get('_appearance') and not self._page_is_default(p))]
            if not appr_pages:
                continue
            # This NPC needs a local_id to be targeted by the map script.
            local_id = self._normalize_local_id(str(obj.get('local_id', '')))
            if not local_id:
                # Derive one from the script name (same rule as elsewhere).
                base = obj.get('script') or f'{map_name}_EventScript_Npc'
                nm = base.split('_EventScript_')[-1] if '_EventScript_' in base else base
                local_id = self._normalize_local_id(nm) or self._normalize_local_id('Npc')
            obj['local_id'] = local_id
            managed.add(local_id)
            for i, page in appr_pages:
                appr = page.get('_appearance') or {}
                # A cleared state (only remembers its old label) removes itself —
                # skip building a state for it; `managed` already flags removal.
                if not (appr.get('movement') or 'x' in appr):
                    continue
                conds = self._page_conditions(page)
                if not conds:
                    self._mw.log_message(
                        f'Event Editor: skipped a State Appearance on {local_id} '
                        f'— the page has no condition to trigger it.')
                    continue
                # Reuse a folded-in Set label so a round-trip keeps its name.
                sl = appr.get('_set_label')
                suffix = (sl.split('_EventScript_Set')[-1] if sl
                          else self._scene_suffix(local_id, i))
                st = {
                    'suffix': suffix,
                    'localid': local_id,
                    'condition': tuple(conds[0]),
                }
                if appr.get('movement'):
                    st['movement'] = appr['movement']
                if appr.get('x') is not None and appr.get('y') is not None:
                    st['x'] = appr['x']
                    st['y'] = appr['y']
                ui_states.append(st)

        if not managed:
            return  # feature dormant — leave the map untouched

        from eventide.backend.eventide_utils import (
            _CALL_TO_GOTO, _scene_argparts)

        def _setbody_localid(body):
            for b in body or []:
                if b and b[0] in ('setobjectmovementtype', 'setobjectxyperm'):
                    p = _scene_argparts(b)
                    if p:
                        return p[0]
            return None

        # Walk the EXISTING On Transition. Keep its non-scene preamble and any
        # other NPC's call lines + Set scripts VERBATIM (so a hand-written or
        # vanilla scene script is preserved byte-for-byte). Drop the entries for
        # NPCs we're regenerating this save.
        existing_ot = self._all_scripts.get(f'{map_name}_OnTransition', []) or []
        preamble: list = []
        kept_calls: list = []          # (call_tuple, set_label, body)
        replaced_labels: set = set()   # managed NPCs' old Set labels
        for ct in existing_ot:
            if not ct:
                continue
            if ct[0] in _CALL_TO_GOTO:
                a = _scene_argparts(ct)
                set_label = a[-1] if a else ''
                body = self._all_scripts.get(set_label, [])
                if _setbody_localid(body) in managed:
                    replaced_labels.add(set_label)
                    continue
                kept_calls.append((ct, set_label, body))
            elif ct[0] != 'end':
                preamble.append(ct)

        # Generate the Set scripts + call lines for the states set in the UI.
        gen, ot_label = build_scene_scripts(map_name, ui_states, preamble=None)
        gen_ot = gen.pop(f'{map_name}_OnTransition', [])
        ui_calls = [c for c in gen_ot if c and c[0] != 'end']

        # Assemble the final On Transition: preamble, kept calls, our calls, end.
        final_ot = (list(preamble)
                    + [kc[0] for kc in kept_calls]
                    + ui_calls
                    + [('end',)])
        save_pages[f'{map_name}_OnTransition'] = final_ot

        # Our new Set scripts.
        for label, body in gen.items():
            save_pages[label] = body
        # Preserved Set scripts, verbatim.
        for (_ct, set_label, body) in kept_calls:
            if set_label:
                save_pages[set_label] = body

        # Remove orphaned Set scripts of managed NPCs whose label changed.
        if not hasattr(self, '_deleted_script_labels'):
            self._deleted_script_labels = set()
        for old in replaced_labels:
            if old not in gen:
                save_pages.pop(old, None)
                self._deleted_script_labels.add(old)

        # Ensure the map script table runs our On Transition, preserving any
        # other map_script entries (on-load, on-frame, etc.).
        table_label = f'{map_name}_MapScripts'
        # Build on what the save is ABOUT to write, not on what is still on
        # disk. The object loop above has already put the table into
        # save_pages from the editor's own pseudo-event, so a row the user
        # added with Add Map Script this session lives there and nowhere else.
        # Reading `_all_scripts` alone — as this did — rebuilt the table from
        # the pre-edit state and silently dropped every entry added since the
        # map was loaded, which is the one way these two features could
        # collide: a map with both State Appearance data and a hand-added
        # On Load would lose the On Load on the first save.
        existing_table = (save_pages.get(table_label)
                          if table_label in save_pages
                          else self._all_scripts.get(table_label, [])) or []
        new_table: list = []
        for ct in existing_table:
            if not ct or ct[0] not in ('map_script', 'map_script_2'):
                continue  # keep only real table entries (drop .byte/end/stray)
            if ct[0] == 'map_script' and 'MAP_SCRIPT_ON_TRANSITION' in str(
                    ct[1] if len(ct) > 1 else ''):
                continue  # replace the old on-transition entry
            new_table.append(ct)
        new_table.append(('map_script', f'MAP_SCRIPT_ON_TRANSITION, {ot_label}'))
        new_table.append(('.byte', '0'))
        save_pages[table_label] = new_table
        # Make sure the pseudo-event copies of these labels don't overwrite ours
        # later (save_pages preserves insertion order; these are authoritative).

    def _on_save(self, *, external_ack: bool = False):
        """Write the current map to disk.

        *external_ack*: the caller has ALREADY told the user about an external
        change and been told to save anyway. Only reload_current_map() passes
        it, and only from the Save branch of its own prompt — otherwise the
        user answers two dialogs back to back for one decision, the second of
        which defaults to Cancel and so would abandon the save they just asked
        for. Keyword-only on purpose: `clicked` would otherwise hand us its
        bool and silently disable the check.
        """
        if not self._map_dir or not self._map_data:
            QMessageBox.information(self, 'Save', 'No map loaded.')
            return

        # Refuse to write over anything that changed under us since it was
        # read. This runs BEFORE _collect_current and before any writer, so a
        # Cancel or a Reload leaves every file exactly as it is. See the
        # External-change detection block above for why this lives here and
        # not in the file watcher.
        overwriting_external = external_ack
        if not external_ack:
            stale = self._changed_on_disk()
            if stale:
                if not self._confirm_overwrite_external(stale):
                    return
                overwriting_external = True

        self._collect_current()
        # Inline message text can't assemble (the msgbox macro needs a label);
        # convert any to real text.inc labels before writing.
        self._materialize_inline_text()
        # The text the user edits in the message dialog lives in the
        # command TUPLE; until this sync existed it only reached
        # self._texts as a side effect of rendering script blocks —
        # which happens AFTER text.inc is written below, so a text-only
        # edit (label and commands unchanged) landed one save late and
        # looked like it "reverted" after a build. Push every labeled
        # message's text into self._texts NOW, before text.inc is
        # written.
        self._sync_message_texts()

        from eventide.backend.eventide_utils import (
            write_scripts_inc, write_text_inc,
        )

        # Collect all page data keyed by their actual script label.
        # Pages may contain merged sub-labels separated by _label_marker
        # pseudo-commands — split them back into separate label:: blocks.
        # Condition pages need their conditional gotos re-inserted into the
        # entry label (they were extracted for display).
        # Skip external scripts — those live in their own files.
        #
        # IMPORTANT: Process the currently-selected event LAST.
        # Multiple events can share sub-labels via goto (e.g. three triggers
        # all goto the same battle script).  Each event has its own merged
        # copy of the sub-label.  The user can only edit one at a time, so
        # the currently-selected event's copy has the latest edits — it must
        # be saved last so it overwrites stale copies from other events.
        save_pages = OrderedDict()
        # Which object contributed each label, and whether that object was
        # touched this session — the verbatim-unless-edited filter below
        # needs it: an untouched object's labels are preserved as written on
        # disk, INCLUDING any synthetic _Skip/_When labels the condition
        # pipeline would mint for it (writing those while preserving the
        # entry appends orphan junk).
        _save_label_touched: dict[str, bool] = {}
        ordered_objects = list(self._objects)
        if 0 <= self._current_obj_idx < len(ordered_objects):
            current_obj = ordered_objects.pop(self._current_obj_idx)
            ordered_objects.append(current_obj)
        for obj in ordered_objects:
            script = obj.get('script', '')
            if _is_no_script(script):
                # The event has no script label yet. If the user actually put
                # commands or a condition on it (e.g. edited a NULL NPC), DON'T
                # drop them — auto-create a script label and save it. Only a
                # genuinely empty event stays script-less.
                pages_chk = obj.get('_pages', []) or []
                has_content = any(
                    (p.get('commands') or self._page_conditions(p))
                    for p in pages_chk)
                if not has_content:
                    continue
                script = self._suggest_script_name(obj)
                obj['script'] = script
                self._register_labels([script])
                self._mw.log_message(
                    f'Event Editor: auto-created script {script} for an event '
                    f'that had commands but no script label')
            _obj_touched = self._object_touched(obj)

            # Raw Page events bypass the page pipeline (see
            # _object_to_save_pages, kept in mirror): unedited labels emit
            # baseline commands for the verbatim filter to drop; raw edits
            # emit the user's exact text as RawBlocks, always written.
            if obj.get('_raw_mode'):
                from eventide.backend.eventide_utils import RawBlock
                _edits = obj.get('_raw_edits') or {}
                for page in obj.get('_pages') or []:
                    lbl = str(page.get('_label') or '')
                    if not lbl or _is_no_script(lbl) \
                            or lbl in self._external_script_labels:
                        continue
                    if lbl in _edits:
                        save_pages[lbl] = RawBlock(_edits[lbl])
                        _save_label_touched[lbl] = True
                    else:
                        save_pages[lbl] = [
                            tuple(c) for c in (page.get('commands') or [])]
                        _save_label_touched[lbl] = _obj_touched
                continue

            # One unit per script this object renders: ordinary events are
            # one unit; a stage-grouped trigger saves each stacked row's
            # script as its own unit, exactly like an independent trigger.
            for _unit_idx, (script, pages) in enumerate(
                    self._script_units(obj)):
              if _is_no_script(script):
                continue
              # Every unit needs a DEFAULT (unconditional) page to act as
              # the entry — otherwise a page whose only content is a
              # condition would save a self-referencing / bodyless script.
              unit_scoped = bool(obj.get('_stage_rows'))
              self._ensure_default_page(
                  obj, script,
                  pages=pages if unit_scoped else None,
                  stage=_unit_idx if unit_scoped else None)
              if not unit_scoped:
                  pages = obj.get('_pages', [{'commands': []}])
              # Fix stale NULL_Sub* labels minted before the script was named.
              self._normalize_page_labels(obj, script, pages=pages)

              # Identify condition pages and lower their conditions into the
              # command tuples that select each one (positive jump or guard
              # block). These get prepended to the entry/default page.
              entry_label, condition_gotos = self._lower_page_conditions(
                  pages, script)

              # The unit's ENTRY is the first default page and only it. A
              # later condition-less page (New Page before any condition is
              # ticked) must never be written under the entry label — doing so
              # replaced Page 1's block wholesale in save_pages: silent data
              # loss (BUGS.md 2026-11-25). Later defaults keep their own label:
              # unreachable until they get a condition, but always preserved.
              first_default = next(
                  (p for p in pages if self._page_is_default(p)), None)

              # Process each page — split on _label_marker boundaries
              for page in pages:
                page_label = page.get('_label', script)
                if _is_no_script(page_label):
                    continue
                all_cmds = page.get('commands', [])

                # For the entry page, detect preamble commands that were
                # shared with condition pages, then insert the condition
                # gotos after the preamble.
                is_default = page is first_default
                if self._page_is_default(page) and not is_default:
                    if page_label == entry_label:
                        page_label = f'{entry_label}_{pages.index(page) + 1}'
                        page['_label'] = page_label

                if is_default and condition_gotos:
                    # Find where preamble ends in this page's commands
                    _PREAMBLE = frozenset({
                        'lock', 'lockall', 'faceplayer', 'textcolor'})
                    preamble_end = 0
                    for ci, ct in enumerate(all_cmds):
                        if ct and ct[0] in _PREAMBLE:
                            preamble_end = ci + 1
                        else:
                            break
                    # Reconstruct: preamble + condition gotos + body
                    reconstructed = (list(all_cmds[:preamble_end])
                                     + list(condition_gotos)
                                     + list(all_cmds[preamble_end:]))
                    all_cmds = reconstructed
                    page_label = entry_label  # save under entry label
                elif not self._page_is_default(page):
                    # Condition page inherits the entry's lock/faceplayer — strip
                    # any leading copy so it never runs twice. A doubled
                    # lock/faceplayer makes the second lock cancel the first
                    # faceplayer's turn, so the NPC faces wrong on that page.
                    # (A later DEFAULT page is neither: its commands are
                    # written untouched under its own label.)
                    all_cmds = self._strip_leading_preamble(all_cmds)

                # Split on _label_marker boundaries
                current_label = page_label
                current_cmds: list[tuple] = []
                for cmd in all_cmds:
                    if cmd and cmd[0] == '_label_marker':
                        if current_label not in self._external_script_labels:
                            save_pages[current_label] = current_cmds
                            _save_label_touched[current_label] = _obj_touched
                        current_label = cmd[1] if len(cmd) > 1 else current_label
                        current_cmds = []
                    else:
                        current_cmds.append(cmd)
                if current_label not in self._external_script_labels:
                    save_pages[current_label] = current_cmds
                    _save_label_touched[current_label] = _obj_touched

        # Include any modified movement routes in save_pages.
        #
        # Finding 0f: these are keyed by movement LABEL, and labels are not
        # unique across maps, so this used to write every staged edit into
        # whichever map was open. The reset at the end of a successful map
        # load is the primary guard; this owner check is the backstop, so a
        # future path that reaches a save without going through _load_map
        # still cannot write one map's movements into another.
        for mov_label, mov_steps in self._movements_for_current_map().items():
            save_pages[mov_label] = mov_steps
            # These are MODIFIED routes by definition — the verbatim filter
            # below must treat them as real edits, not preserve the stale
            # on-disk route.
            _save_label_touched[mov_label] = True
            self._touched_labels.add(mov_label)

        # Turn per-page State Appearance into the map's On Transition script.
        # No-op unless an NPC actually has a per-page appearance set.
        # Scene-script injection is editor-owned regeneration. Its output is
        # an intended write ONLY when some appearance-owning NPC was
        # actually edited this session — regeneration re-renders formatting,
        # so marking its delta touched unconditionally rewrote the scene
        # scripts of four reference maps on saves with no edits at all.
        _appearance_owner_touched = any(
            (str(o.get('script') or '') in self._touched_labels
             or any(str(p.get('_label') or '') in self._touched_labels
                    for p in (o.get('_pages') or [])))
            for o in self._objects
            if any((p or {}).get('_appearance')
                   for p in (o.get('_pages') or [])))
        from eventide.backend.eventide_utils import RawBlock as _RawBlk
        _pre_inject = {k: (v if isinstance(v, _RawBlk)
                           else [tuple(c) for c in (v or [])])
                       for k, v in save_pages.items()}
        self._inject_scene_scripts(save_pages)
        if _appearance_owner_touched:
            for _k, _v in save_pages.items():
                if isinstance(_v, _RawBlk):
                    continue            # raw text: never a scene artifact
                if (_k not in _pre_inject
                        or _pre_inject[_k] != [tuple(c) for c in (_v or [])]):
                    _save_label_touched[_k] = True
                    self._touched_labels.add(_k)

        # ── Verbatim-unless-edited (Phase 0 of the pages redesign) ───────
        # The writer re-renders every label handed to it, and re-rendering
        # is only as faithful as the parser — an unusual script's structure
        # can come back "normalized". So: a label whose commands still equal
        # the load-time baseline keeps its exact bytes (left out of the
        # rewrite, the writer copies the original block). A label that
        # DIFFERS but was never touched by the user was restructured by the
        # page pipeline itself, not by an edit — it is preserved too, and
        # logged, never silently simplified. Only labels the user actually
        # edited are re-rendered. New labels are always written.
        # The rule assumes the file on disk still IS the baseline. When the
        # user chose to overwrite an acknowledged external change, it is
        # not: "keep the original bytes" would keep the EXTERNAL version,
        # the opposite of what they asked. The editor's state must win, so
        # everything is re-rendered, as before this rule existed.
        baseline = ({} if overwriting_external
                    else getattr(self, '_script_baseline', {}) or {})
        touched = getattr(self, '_touched_labels', set()) or set()
        preserved_untouched: list[str] = []
        if not overwriting_external:
            # Entry labels the MAP references but no file defines: the
            # game build fails on them ("undefined reference"), so their
            # definition is always written, touched or not — Save is the
            # repair. (Externally-defined scripts are not dangling.)
            _ext = getattr(self, '_external_script_labels', set()) or set()
            dangling_entries: set = set()
            for _o in self._objects:
                for _ent in [_o.get('script')] + [
                        r.get('script')
                        for r in (_o.get('_stage_rows') or ())]:
                    _ent = str(_ent or '')
                    if (_ent and not _is_no_script(_ent)
                            and _ent not in baseline and _ent not in _ext
                            and not self._label_defined_in_project(_ent)):
                        dangling_entries.add(_ent)
            from eventide.backend.eventide_utils import RawBlock as _RawBlock
            for _label in list(save_pages.keys()):
                if isinstance(save_pages[_label], _RawBlock):
                    # A deliberate Raw Page edit: the user's exact text,
                    # always written as-is.
                    continue
                contributor_touched = _save_label_touched.get(_label, True)
                if _label not in baseline:
                    # A label that is not on disk is written only when a
                    # TOUCHED object produced it. An untouched object's new
                    # labels are synthetics the condition pipeline minted
                    # while restructuring (e.g. _Skip/_When for an inline
                    # guard chain) — appending them while preserving the
                    # entry would litter the file with orphan blocks.
                    # EXCEPT a dangling entry: the map requires it to
                    # exist, and dropping it preserves a broken build.
                    if (not contributor_touched
                            and _label not in dangling_entries):
                        del save_pages[_label]
                    continue
                _now = [tuple(c) for c in (save_pages[_label] or [])]
                if _now == baseline[_label]:
                    del save_pages[_label]
                elif _label not in touched:
                    del save_pages[_label]
                    preserved_untouched.append(_label)
        for _label in preserved_untouched:
            self._mw.log_message(
                f'Event Editor: left {_label} exactly as written on disk — '
                f'EVENTide cannot re-render its structure losslessly and '
                f'it was not edited')

        scripts_path = self._map_dir / 'scripts.inc'
        text_path = self._map_dir / 'text.inc'

        try:
            # text.inc is written BEFORE scripts.inc, deliberately: a new
            # script usually references new text labels, so if the save
            # dies between the two files, this order leaves an orphan text
            # block (harmless), while the old order left scripts.inc
            # naming text that never landed — an undefined reference that
            # stops the project linking (Phase 2 save-safety audit).
            #
            # Only write labels that came from this map's text.inc (or were
            # created during editing).  Global labels from data/text/*.inc
            # must NOT be dumped into the map's local text.inc.
            local_texts = OrderedDict()
            for label, content in self._texts.items():
                if label in self._local_text_labels:
                    local_texts[label] = content
            # Verbatim-unless-edited, text side: rewrite text.inc only when
            # some local text actually changed since load. The writer
            # re-renders wrapping/quoting, so an unconditional write changed
            # bytes on maps nobody edited.
            _texts_unchanged = (
                not overwriting_external
                and dict(local_texts) == getattr(
                    self, '_texts_baseline', None))
            if local_texts and not _texts_unchanged:
                write_text_inc(local_texts, text_path)
                # The editor wrote this itself — snapshot it now, so if a
                # LATER step of this save fails, the retry doesn't mistake
                # our own write for an external change and raise the
                # overwrite dialog over nothing.
                self._remember_disk_state(text_path)
                # Self-heal: a map's text.inc is only assembled if
                # event_scripts.s .include's it (a separate list from
                # scripts.inc). A map imported without that line — or a map
                # that never had local text before — would leave every text
                # label undefined at link. Register it if missing.
                self._ensure_map_inc_registered('text.inc')

            # With nothing to re-render (every label preserved verbatim) the
            # file is not rewritten at all — a full rewrite normalizes line
            # endings and whitespace across blocks nobody touched, which is
            # exactly what verbatim-unless-edited forbids. Deleted-label
            # stripping below edits the file surgically and still runs.
            if save_pages:
                write_scripts_inc(
                    save_pages, self._hidden_lines, self._texts, scripts_path)
                # text.inc owns this map's dialogue, so the same label defined
                # in scripts.inc too is a duplicate symbol and the build
                # stops. Only duplicates THIS save introduced (the paste flow)
                # are cleaned up — ones already on disk at load are unrelated
                # damage, shown in the repair banner and fixed only through
                # the deliberate Repair action, never as a save side effect.
                try:
                    from eventide.backend.eventide_utils import (
                        strip_duplicate_text_blocks)
                    dropped = strip_duplicate_text_blocks(
                        scripts_path, self._local_text_labels,
                        ignore_labels=getattr(
                            self, '_dup_texts_at_load', None))
                    if dropped:
                        self._mw.log_message(
                            'Event Editor: removed '
                            f'{len(dropped)} duplicate text block(s) from '
                            f'scripts.inc ({", ".join(dropped)}) — they are '
                            f'defined in text.inc and would fail the build.')
                except Exception as e:
                    self._mw.log_message(
                        f'Event Editor: duplicate-text check failed: {e}')
                # Our own write (and the duplicate strip's, when it ran):
                # snapshot it, or a failure in a LATER step makes the
                # retry mistake it for an external change.
                self._remember_disk_state(scripts_path)
                # scripts.inc is hand-listed in event_scripts.s — make sure
                # the map we just wrote is actually assembled. Only when
                # something WAS written: an untouched save must not modify
                # project files, event_scripts.s included.
                self._ensure_map_inc_registered('scripts.inc')

            # Dialogue borrowed from another map is not in local_texts above
            # and would otherwise be dropped without a word.
            self._save_external_texts()

            # Leftover NULL:: stub blocks (an old bug's damage) are NOT
            # stripped here anymore: saving must never modify content the
            # user didn't touch. They are detected at load, shown in the
            # repair banner, and removed only through the deliberate Repair
            # action (_on_repair_script_issues). The writers above never
            # emit them, so a save cannot introduce new ones.

            # Split objects back into their original map.json arrays
            (obj_events, coord_events, bg_events,
             normalised_ids) = self._serialise_events_for_map_json()
            # A key the file never had is not invented just to hold an empty
            # list — an untouched save must not add "coord_events": [] to a
            # map.json that managed without it. (Stock maps always carry all
            # three keys; this matters for hand-trimmed or imported ones.)
            for _key, _arr in (('object_events', obj_events),
                               ('coord_events', coord_events),
                               ('bg_events', bg_events)):
                if _arr or _key in self._map_data:
                    self._map_data[_key] = _arr
            map_json = self._map_dir / 'map.json'
            # Written to a sibling file and swapped in, so a failure midway
            # (full disk, crash) can never leave a truncated map.json next
            # to an already-updated scripts.inc.
            map_json_tmp = self._map_dir / 'map.json.tmp'
            with map_json_tmp.open('w', encoding='utf-8', newline='\n') as fh:
                json.dump(self._map_data, fh, indent=2)
                fh.write('\n')
            os.replace(map_json_tmp, map_json)

            # Remove the script blocks of any events the user DELETED this
            # session (write_scripts_inc preserves unmanaged blocks, so they'd
            # otherwise stay orphaned in scripts.inc). Also drop their `_Text`.
            #
            # Deliberately AFTER the map.json write, for two reasons. The
            # reference scan reads files on disk, so running it before the
            # map.json write made it see the stale rows still naming the
            # deleted scripts and keep every block (Phase 2 finding). And
            # the old order could strip a block and THEN fail the map.json
            # write — leaving a dangling reference that stops the project
            # linking; this way the worst failure leaves a harmless orphan.
            deleted = getattr(self, '_deleted_script_labels', None)
            if deleted:
                # Finding 0j. This set is per-session and survives F5, so a
                # delete the user UNDID by reverting still had its label
                # stripped on the next save — while map.json, reloaded from
                # disk, still pointed at it. The link then failed with
                # `undefined reference to '<label>'` from map_events.o, and
                # nothing in that message points back at the deleted event.
                #
                # So a label is only stripped when nothing surviving still
                # refers to it. Where ownership is uncertain the definition is
                # KEPT: a harmless orphan beats an undefined reference that
                # stops the project linking. Legitimate orphan cleanup still
                # happens for labels nothing references.
                still_used = self._labels_still_referenced(deleted)
                strippable = set(deleted) - still_used
                if still_used:
                    self._mw.log_message(
                        'Event Editor: kept %d script block(s) that are still '
                        'referenced: %s'
                        % (len(still_used), ', '.join(sorted(still_used)[:6])))
                if strippable:
                    n = _strip_label_blocks(scripts_path, strippable)
                    _strip_label_blocks(
                        text_path,
                        {f'{l}_Text' for l in strippable} | set(strippable))
                    if n:
                        self._mw.log_message(
                            f'Event Editor: removed {n} deleted script block(s) '
                            f'from scripts.inc.')
                self._deleted_script_labels = set()

            # The write succeeded, so the local_id repairs that went into the
            # file can now safely be reflected in the live objects. Doing this
            # BEFORE the write would have left the editor carrying changes
            # that never reached disk (finding 0h's shape, in miniature).
            for live_obj, norm in normalised_ids:
                if norm:
                    live_obj['local_id'] = norm
                else:
                    live_obj.pop('local_id', None)

            # Raw Page edits to scripts that live in other files go into
            # those files exactly as typed.
            self._save_foreign_raw_edits()
            # Save any modified external scripts back to their source files
            self._save_external_scripts()

            self._mw.log_message(
                f'Event Editor: saved {self._map_dir.name} '
                f'(scripts.inc + text.inc + map.json)')
            self._mw.setWindowModified(False)
            QMessageBox.information(self, 'Save', f'Saved {self._map_dir.name}.')
            self._load_map(self._map_dir)

        except Exception as e:
            QMessageBox.critical(self, 'Save', str(e))

    def _save_external_texts(self):
        """Write CHANGED borrowed texts back to the map that owns them.

        The mirror of ``_save_external_scripts``, for dialogue. The map save
        path writes only ``_local_text_labels`` and drops everything else, so
        without this an edit to borrowed text goes nowhere at all — see
        docs/BUGS.md → "EVENTide: editing a text that belongs to ANOTHER map
        is dropped on save".

        Only labels whose text differs from what was read are written, for the
        same reason the shared-script writer compares against a baseline:
        writing all of them would rewrite other maps' files on every save.

        Borrowed text is SHARED. Changing it changes it everywhere it is
        shown, exactly as editing a shared script does, so the user is told
        which files were touched rather than left to find out.
        """
        if not self._external_text_files:
            return
        from eventide.backend.eventide_utils import patch_text_in_file

        changed = {
            label: self._texts[label]
            for label in self._external_text_files
            if label in self._texts
            and self._texts[label] != self._external_text_baseline.get(label)
        }
        if not changed:
            return

        written: dict = {}
        for label, content in changed.items():
            src = self._external_text_files[label]
            if patch_text_in_file(src, label, content):
                written.setdefault(src, []).append(label)
                self._external_text_baseline[label] = content
                self._remember_disk_state(src)
            else:
                self._mw.log_message(
                    f'Event Editor: WARNING — could not update {label} in '
                    f'{src.name}; the edit was NOT saved.')
        for src, labels in written.items():
            self._mw.log_message(
                f'Event Editor: updated {len(labels)} shared text(s) in '
                f'{src.parent.name}/{src.name} ({", ".join(sorted(labels))}) '
                f'— this text is shown wherever that label is used.')

    def _save_foreign_raw_edits(self):
        """Write Raw Page edits to scripts that live OUTSIDE this map.

        A Raw Page can show a script the event borrows from a shared file
        or another map (``_raw_files``). An edit to one of those blocks is
        the user's exact text, so it is spliced into the owning file
        verbatim: the same writer, and the same promise, as a raw edit to
        this map's own scripts.inc. Blocks nobody edited are not touched.
        """
        from eventide.backend.eventide_utils import (
            RawBlock, file_newline, write_scripts_inc,
        )
        by_file: dict = {}
        for obj in self._objects:
            if not obj.get('_raw_mode'):
                continue
            files = obj.get('_raw_files') or {}
            for lbl, text in (obj.get('_raw_edits') or {}).items():
                src = files.get(lbl)
                if src is not None:
                    by_file.setdefault(
                        Path(src), OrderedDict())[lbl] = RawBlock(text)
        for src, blocks in by_file.items():
            write_scripts_inc(blocks, {}, self._texts, src,
                              newline=file_newline(src))
            self._remember_disk_state(src)
            self._mw.log_message(
                f'Event Editor: updated {len(blocks)} script block(s) in '
                f'{self._script_file_display(src)}, exactly as typed '
                f'({", ".join(blocks)}). Every event that uses them now '
                f'runs the new version.')

    def _save_external_scripts(self):
        """Write CHANGED external scripts back to their source files.

        External labels live in shared files (``data/scripts/*.inc``,
        ``data/event_scripts.s``) that the whole project uses. Opening a map
        resolves every label its events reference so the editor can display
        them, which is NOT the same as the user editing them — so each label's
        current commands are compared against the baseline captured at resolve
        time and only genuine edits are written. Writing all of them used to
        rewrite project-wide files on any save, stripping their comments.
        See docs/BUGS.md → "EVENTide: saving a map rewrites shared scripts".

        Two rules, the same two the map's own save follows:

        * VERBATIM UNLESS EDITED. Only an event the user actually edited
          contributes anything. Looking at events is not editing them.
        * WHAT IS WRITTEN IS WHAT THE MAP SAVE WOULD WRITE. A script that
          opens with condition jumps is shown as condition pages, with the
          jumps lifted out of its command list. They are put back here by
          the very same flattening (``_object_to_save_pages``).

        Without them a shared script that opens with `goto_if_set FLAG,
        ..._AlreadyDone` lost that line on a save with no edits at all: the
        page's commands (jump lifted out) were compared with the file (jump
        present), looked "changed", and were written. Move tutors taught
        their move again, the VS Seeker was handed out again.
        """
        if not self._external_script_labels:
            return

        from eventide.backend.eventide_utils import (
            file_newline, lines_from_commands, merge_hidden_lines,
            write_file_atomically,
        )

        # Collect the shared scripts of every EDITED event.
        #
        # A resolved shared script is NOT a page of its own — it is appended
        # into the calling page's command list behind a `_label_marker`, which
        # is how the user sees `Std_ObtainItem` listed under the event that
        # calls it. So the page's own `_label` is the CALLER's label, and
        # testing only that found no external script to write: edits to a
        # shared script were shown in the list, silently dropped on save, and
        # the game kept running the old version. The flattening splits on the
        # markers and hands back each segment under the label that owns it.
        #
        # Every event that uses a shared script holds its OWN copy from load,
        # and only the one the user edited differs from what was read. So a
        # copy that carries no change is never recorded, and can never
        # replace one that does: three signs sharing one script used to keep
        # an edit only when it was made on the third.
        ext_pages: dict[str, list] = {}
        seen: set = set()
        for obj in self._objects:
            # A Raw Page is never re-rendered from commands: its borrowed
            # blocks are either untouched, or already written verbatim by
            # _save_foreign_raw_edits.
            if obj.get('_raw_mode') or not self._object_touched(obj):
                continue
            seen.update(self._object_to_save_pages(obj, borrowed_only=True))
            ext_pages.update(self._borrowed_blocks_that_differ(obj))

        if not ext_pages:
            return
        self._mw.log_message(
            f'Event Editor: {len(ext_pages)} shared script(s) changed, '
            f'{len(seen - set(ext_pages))} left untouched.')

        # Group labels by source file
        by_file: dict[Path, dict[str, list]] = {}
        for label, cmds in ext_pages.items():
            src = self._external_script_files.get(label)
            if src:
                by_file.setdefault(src, {})[label] = cmds

        label_re = re.compile(r'^([A-Za-z0-9_]+)::')

        for src_file, labels_to_update in by_file.items():
            # Read existing file (create if it doesn't exist)
            try:
                if src_file.exists():
                    original = src_file.read_text(encoding='utf-8')
                else:
                    original = ''
            except Exception:
                continue

            lines = original.splitlines(keepends=True)

            # Track which labels already exist in the file
            existing_labels: set[str] = set()
            for line in lines:
                m = label_re.match(line.strip())
                if m:
                    existing_labels.add(m.group(1))

            def _render(label):
                """Rebuild one label's body, comments and blank lines included."""
                hidden = self._external_hidden_lines.get(label, [])
                cmd_lines = lines_from_commands(
                    labels_to_update[label], self._texts, None, hidden)
                return merge_hidden_lines(cmd_lines, hidden)

            # Rebuild the file, replacing existing label blocks
            output: list[str] = []
            current_label = None
            skipping = False

            for line in lines:
                m = label_re.match(line.strip())
                if m:
                    lbl = m.group(1)
                    if skipping and current_label in labels_to_update:
                        # Emit replacement content for previous label
                        output.extend(_render(current_label))

                    current_label = lbl
                    output.append(line)
                    skipping = lbl in labels_to_update
                    continue

                if skipping:
                    continue  # skip old content
                output.append(line)

            # Flush final label
            if skipping and current_label in labels_to_update:
                output.extend(_render(current_label))

            # Append new labels that weren't in the original file
            for label in labels_to_update:
                if label not in existing_labels:
                    output.append(f'\n{label}::\n')
                    output.extend(_render(label))

            try:
                src_file.parent.mkdir(parents=True, exist_ok=True)
                # The file's OWN line endings, and all-or-nothing. A plain
                # write_text put the platform's line ending on every line,
                # so changing one script in a shared file rewrote the whole
                # file on Windows (LF -> CRLF) — and a failure partway
                # through would have left it cut short.
                write_file_atomically(src_file, ''.join(output),
                                      newline=file_newline(src_file))
                self._remember_disk_state(src_file)
                self._mw.log_message(
                    f'Event Editor: updated {len(labels_to_update)} script(s) '
                    f'in {self._script_file_display(src_file)}')
            except Exception as e:
                self._mw.log_message(
                    f'Event Editor: WARNING — could not update {src_file.name}: {e}')

    # ═════════════════════════════════════════════════════════════════════════
    # Porymap bridge API — called by unified_mainwindow bridge signal handlers
    # ═════════════════════════════════════════════════════════════════════════

    @property
    def _current_map(self) -> str:
        """Return the currently loaded map name, or empty string."""
        if self._map_dir:
            return self._map_dir.name
        return ''

    def navigate_to_map(self, map_name: str):
        """Load a map by name (e.g. 'PalletTown'). No-op if already loaded."""
        if self._current_map == map_name:
            return
        if not self._root_dir:
            return
        map_dir = self._root_dir / 'data' / 'maps' / map_name
        if (map_dir / 'map.json').is_file():
            self._load_map(map_dir)

    def select_event_by_bridge(self, event_type: str, event_index: int,
                                script_label: str = '') -> bool:
        """Select an event by Porymap's type/index. Maps Porymap event types
        to our obj_combo indices. Returns True if an event was selected."""
        if not self._objects:
            return False

        # Try matching by script label first (most reliable)
        if script_label:
            for i, obj in enumerate(self._objects):
                if obj.get('script', '') == script_label:
                    self.obj_combo.setCurrentIndex(i)
                    return True
                # A later stage of a stacked trigger: select the group,
                # then land on that stage's page.
                for row in obj.get('_stage_rows') or ():
                    if row.get('script', '') == script_label:
                        self.obj_combo.setCurrentIndex(i)
                        for pi, page in enumerate(obj.get('_pages', [])):
                            if page.get('_label', '') == script_label:
                                self.page_tabs.setCurrentIndex(pi)
                                break
                        return True
                # Check page labels too. (The key is `_label` — this read
                # `label` for years and never matched anything.)
                for pi, page in enumerate(obj.get('_pages', [])):
                    if page.get('_label', '') == script_label:
                        self.obj_combo.setCurrentIndex(i)
                        self.page_tabs.setCurrentIndex(pi)
                        return True

        # Fall back to type + index matching
        # Porymap types: "Object", "Warp", "Trigger", "Sign", "HiddenItem"
        # Our _objects list mixes all types with type markers
        type_map = {
            'Object': 'object_events',
            'Warp': 'warp_events',
            'Trigger': 'coord_events',
            'WeatherTrigger': 'coord_events',
            'Sign': 'bg_events',
            'HiddenItem': 'bg_events',
            'SecretBase': 'bg_events',
        }
        target_group = type_map.get(event_type, '')
        if not target_group:
            return False

        # Count through objects to find the matching one
        group_count = 0
        for i, obj in enumerate(self._objects):
            if obj.get('_event_group', '') == target_group:
                if group_count == event_index:
                    self.obj_combo.setCurrentIndex(i)
                    return True
                group_count += 1
        return False

    def select_event_at_position(self, x: int, y: int) -> bool:
        """Select the event closest to (x, y) on the current map.
        Returns True if an event within 2 tiles was found and selected."""
        if not self._objects:
            return False
        best_idx = -1
        best_dist = float('inf')
        for i, obj in enumerate(self._objects):
            ox = obj.get('x', -999)
            oy = obj.get('y', -999)
            dist = abs(ox - x) + abs(oy - y)
            if dist < best_dist:
                best_dist = dist
                best_idx = i
        if best_idx >= 0 and best_dist <= 2:
            self.obj_combo.setCurrentIndex(best_idx)
            return True
        return False

    def reload_current_map(self, force: bool = False):
        """Reload the currently loaded map from disk (e.g. after Porymap saves).

        If the Event Editor has unsaved edits and *force* is False, prompts
        the user before clobbering their work. The watcher-driven call paths
        (Porymap bridge, SharedFileWatcher) always use the guarded default.
        """
        if not (self._map_dir and (self._map_dir / 'map.json').is_file()):
            return
        if not force and self._mw.isWindowModified():
            from PyQt6.QtWidgets import QMessageBox
            ret = QMessageBox.question(
                self, 'External Changes Detected',
                'The current map changed outside the Event Editor (most '
                'likely Porymap), and you have unsaved changes here too.\n\n'
                'Save — keep your edits and write them out, replacing the '
                'outside change.\n'
                'Discard — throw away your edits and take what is on disk.\n'
                'Cancel — change nothing and keep working; the outside change '
                'stays on disk and your edits stay here.',
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ret == QMessageBox.StandardButton.Save:
                # The user has just been told about the external change and
                # chosen to overwrite it. Asking again in _on_save would be
                # the same question twice — and its default is Cancel, so an
                # Enter press would silently drop the save.
                self._on_save(external_ack=True)
                return
            if ret != QMessageBox.StandardButton.Discard:
                return  # Cancel / closed dialog — keep user's work intact
        self._load_map(self._map_dir)

    def _on_open_in_porymap(self):
        """Open in Porymap button clicked — delegate to unified window."""
        # Walk up to the unified window and call its method
        parent = self.parent()
        while parent:
            if hasattr(parent, '_open_in_porymap'):
                parent._open_in_porymap()
                return
            parent = parent.parent()
