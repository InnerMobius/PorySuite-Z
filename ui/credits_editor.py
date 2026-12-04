"""
credits_editor.py — Credits Editor for PorySuite-Z

Parses the credits text entries from src/strings.c and the credits script
from src/credits.c, presents them in an editable list, and writes changes
back to both files.

Each visible credits entry is a pair: a role/title line and a names line.
The script sequence controls the order, timing, and map backgrounds.
"""

import os
import re

from PyQt6.QtCore import Qt, QSize, pyqtSignal
from PyQt6.QtGui import QFont, QColor, QIcon
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QPushButton, QLineEdit, QTextEdit, QPlainTextEdit,
    QListWidgetItem, QGroupBox, QFrame,
    QSpinBox, QComboBox, QSplitter, QMessageBox, QScrollArea,
    QSizePolicy,
)

from dex_description_edit import DexDescriptionEdit
from ui.custom_widgets.reorderable_list import (
    ReorderableListWidget, reorder_rows)

# Credits window is 30 tiles wide (240 px, full GBA screen width).
# Variable-width font means ~30 characters per line in practice.
# Each credits screen shows 6 lines at a time.
_CREDITS_MAX_CHARS_PER_LINE = 30
_CREDITS_MAX_LINES = 6

# What a credits entry stays on screen for when the script does not say.
_DEFAULT_DURATION = 210


def _enum_name(title_symbol: str) -> str:
    """The name the credits script uses to refer to an entry.

    ``gCreditsString_Game_Designers`` is printed by
    ``CREDITS_PRINT(GAME_DESIGNERS, 211)``, so this is what ties an entry to
    its command in the script. Deriving it in one place matters: the saved
    enum, the script's commands and the matching done here all have to agree
    on an entry's name, and three separate copies of this line would not have
    to.
    """
    return title_symbol.replace("gCreditsString_", "").upper()


# ── Parsing helpers ──────────────────────────────────────────────────────────

# Matches: ALIGNED(4) const u8 gCreditsString_SomeName[] = _("...");
_RE_CREDITS_STRING = re.compile(
    r'ALIGNED\(4\)\s+const\s+u8\s+(gCreditsString_\w+)\[\]\s*=\s*_\("(.*)"\)\s*;'
)

# Matches entries in sCreditsTexts[]: { gCreditsString_X, gCreditsString_Y, TRUE/FALSE }
_RE_CREDITS_TEXT_ENTRY = re.compile(
    r'\{\s*(gCreditsString_\w+|gString_Dummy)\s*,'
    r'\s*(gCreditsString_\w+|gString_Dummy)\s*,'
    r'\s*(TRUE|FALSE)\s*\}'
)

# Matches script commands like CREDITS_PRINT(NAME, 300). A duration may be a
# number or a project's own macro.
_RE_SCRIPT_PRINT = re.compile(r'CREDITS_PRINT\(\s*(\w+)\s*,\s*(\w+)\s*\)')
_RE_SCRIPT_MAPNEXT = re.compile(r'CREDITS_MAPNEXT\(\s*(\w+)\s*,\s*(\w+)\s*\)')
_RE_SCRIPT_MAP = re.compile(r'CREDITS_MAP\(\s*(\w+)\s*,\s*(\w+)\s*\)')
_RE_SCRIPT_MON = re.compile(r'CREDITS_MON\(\s*(\w+)\s*\)')
_RE_SCRIPT_THEEND = re.compile(r'CREDITS_THEENDGFX\(\s*(\w+)\s*,\s*(\w+)\s*\)')
_RE_SCRIPT_WAIT = re.compile(r'CREDITS_WAITBUTTON\(\s*(\w+)\s*\)')

# Any definition of a credits string, whatever shape it is written in.
_RE_CREDITS_STRING_DEF = re.compile(r'\b(gCreditsString_\w+)\s*\[\s*\]\s*=')
_RE_ENUM_SLOT = re.compile(r'^\s*CREDITS_STRING_(\w+)\b')


def _split_code_comment(line: str) -> tuple[str, str]:
    """('    CREDITS_PRINT(X, 5),', ' // note') for one source line."""
    i = line.find("//")
    j = line.find("/*")
    cut = min(k for k in (i, j, len(line)) if k >= 0)
    code = line[:cut]
    stripped = code.rstrip()
    return stripped, line[len(stripped):]


def _with_comma(line: str) -> str:
    code, rest = _split_code_comment(line)
    if code and not code.endswith(","):
        return code + "," + rest
    return line


def _refill_slots(lines: list[str], slot_of_line: dict, keys: list,
                  render_slot, render_new) -> list[str]:
    """Rebuild one C array/enum body in place.

    *lines* are the body's original lines, *slot_of_line* maps the index of
    every line that holds one item to that item (its key). *keys* is the new
    order of items. Lines that are not slots (comments, #if, blank lines,
    things the editor does not understand) stay exactly where they are.
    Surviving items fill the surviving slots in their new order
    (``render_slot(line, key)``); a removed item's line is dropped; a new
    item (one with no slot) gets a fresh line (``render_new(key, indent)``)
    right after the item before it.
    """
    orig = set(slot_of_line.values())
    present = [k for k in keys if k in orig]
    present_set = set(present)
    avail = [i for i in sorted(slot_of_line) if slot_of_line[i] in present_set]
    fill = dict(zip(avail, present))
    new_after: dict = {}
    prev = None
    for k in keys:
        if k in orig:
            prev = k
        else:
            new_after.setdefault(id(prev) if prev is not None else None, []).append(k)
    indent = "    "
    if avail:
        first = lines[avail[0]]
        indent = first[:len(first) - len(first.lstrip())]
    out: list[str] = []

    def _emit_new(after_key):
        for k in new_after.get(after_key, []):
            if out and slot_seen[0]:
                out[last_item[0]] = _with_comma(out[last_item[0]])
            out.append(render_new(k, indent) + ",")
            last_item[0] = len(out) - 1
            slot_seen[0] = True

    slot_seen = [False]
    last_item = [-1]
    for i, line in enumerate(lines):
        if i in slot_of_line:
            if not slot_seen[0]:
                _emit_new(None)
            if i not in fill:
                continue                    # that item was removed
            out.append(render_slot(line, fill[i]))
            last_item[0] = len(out) - 1
            slot_seen[0] = True
            _emit_new(id(fill[i]))
        else:
            out.append(line)
    if not avail:
        # No surviving slot to anchor on: new items go before the trailing
        # (blank) line of the body.
        tail = out.pop() if out and not out[-1].strip() else None
        _emit_new(None)
        if tail is not None:
            out.append(tail)
    return out


def _unescape_credits(raw: str) -> str:
    """Convert C escape sequences to readable text."""
    return raw.replace("\\n", "\n")


def _escape_credits(text: str) -> str:
    """Convert readable text back to C escape sequences.

    The GBA charmap has no double-quote or single-quote characters,
    so any quotes (straight or smart/curly) are replaced with
    parentheses to avoid build errors.
    """
    # Smart/curly quotes → parentheses (GBA font has no quote glyphs)
    text = text.replace("\u201c", "(").replace("\u201d", ")")  # " "
    text = text.replace("\u2018", "(").replace("\u2019", ")")  # ' '
    # Straight double quotes → parentheses (alternating open/close)
    while '"' in text:
        text = text.replace('"', "(", 1)
        text = text.replace('"', ")", 1)
    text = text.replace("\n", "\\n")
    return text


class CreditsEntry:
    """One credits text pair: title (role) + names."""
    def __init__(self, title_symbol: str, names_symbol: str,
                 title_text: str, names_text: str, unused: bool = False):
        self.title_symbol = title_symbol
        self.names_symbol = names_symbol
        self.title_text = title_text      # Human-readable (newlines as \n chars)
        self.names_text = names_text
        self.unused = unused
        # The `{ title, names, FALSE }` text as it appears in sCreditsTexts[]
        # ("" for an entry added in the editor).
        self.table_text = ""


class ScriptCommand:
    """One command in the credits script sequence."""
    def __init__(self, cmd_type: str, param: str = "", duration: int = 0,
                 raw_line: str = ""):
        self.cmd_type = cmd_type   # "PRINT", "MAPNEXT", "MAP", "MON", "THEENDGFX", "WAITBUTTON"
        self.param = param         # The macro parameter (e.g. "DIRECTOR", "ROUTE23")
        self.duration = duration
        self.raw_line = raw_line
        # A duration written as a macro (duration is then 0) — kept as text
        # so an untouched command is written back exactly.
        self.duration_text = ""
        # (cmd_type, param, duration) as parsed; None for a command added in
        # the editor. A command still equal to this is written back verbatim.
        self.parsed = None

    def render(self) -> str:
        dur = (self.duration_text if self.duration_text and self.duration == 0
               else str(self.duration))
        if self.cmd_type == "MON":
            return f"CREDITS_MON({self.param})"
        if self.cmd_type == "WAITBUTTON":
            return f"CREDITS_WAITBUTTON({dur})"
        return f"CREDITS_{self.cmd_type}({self.param}, {dur})"


# ── Main Widget ──────────────────────────────────────────────────────────────

class CreditsEditorWidget(QWidget):
    """Credits editor — edit the game's ending credits text and sequence."""

    # Emitted whenever the tab transitions from clean → dirty.
    modified = pyqtSignal()
    # Emitted after a successful save (internal Save button OR global Ctrl+S).
    saved = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project_dir = ""
        self._strings: dict[str, str] = {}      # symbol -> raw C string content
        self._entries: list[CreditsEntry] = []   # parsed text pairs
        self._script: list[ScriptCommand] = []   # parsed script sequence
        self._dirty = False
        # Set of title_symbol strings for entries with unsaved edits.
        # Survives _populate_list() rebuilds so amber tinting is re-applied.
        self._dirty_symbols: set[str] = set()
        # mtime snapshot taken on load; checked at save to detect external
        # edits (external-tool modifications to strings.c / credits.c).
        self._loaded_mtimes: dict[str, float] = {}
        # {"texts"|"enum"|"script": (body, lines, {line_index: item})} — the
        # source lines each table was read from, so save rewrites in place.
        self._layouts: dict = {}
        # Credits strings defined in a form the editor cannot parse.
        self._unparsed_strings: set = set()
        self._build_ui()

    # ═════════════════════════════════════════════════════════════════════════
    # UI Construction
    # ═════════════════════════════════════════════════════════════════════════

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # ── Header ───────────────────────────────────────────────────────────
        header = QHBoxLayout()
        title = QLabel("Credits Editor")
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        header.addWidget(title)
        header.addStretch()

        self._status_label = QLabel("")
        self._status_label.setStyleSheet("color: #888; font-size: 11px;")
        header.addWidget(self._status_label)

        self._save_btn = QPushButton("Save Credits")
        self._save_btn.setToolTip("Write changes back to strings.c and credits.c")
        self._save_btn.clicked.connect(self._on_save)
        self._save_btn.setEnabled(False)
        header.addWidget(self._save_btn)

        root.addLayout(header)

        # ── Splitter: list on left, editor on right ──────────────────────────
        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # ── Left: credits entry list ─────────────────────────────────────────
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(4)

        list_label = QLabel("Credits Entries")
        list_label.setStyleSheet("font-weight: bold;")
        left_lay.addWidget(list_label)

        self._entry_list = ReorderableListWidget()
        self._entry_list.setAlternatingRowColors(True)
        self._entry_list.setFont(QFont("Source Code Pro", 10))
        self._entry_list.currentRowChanged.connect(self._on_entry_selected)
        self._entry_list.rows_move_requested.connect(
            self._on_rows_move_requested)
        left_lay.addWidget(self._entry_list, 1)

        # ── List buttons ─────────────────────────────────────────────────────
        list_btns = QHBoxLayout()
        self._add_btn = QPushButton("+ Add Entry")
        self._add_btn.clicked.connect(self._on_add_entry)
        self._remove_btn = QPushButton("- Remove Entry")
        self._remove_btn.clicked.connect(self._on_remove_entry)
        self._remove_btn.setEnabled(False)
        list_btns.addWidget(self._add_btn)
        list_btns.addWidget(self._remove_btn)
        list_btns.addStretch()
        left_lay.addLayout(list_btns)

        splitter.addWidget(left)

        # ── Middle: entry editor ─────────────────────────────────────────────
        mid = QWidget()
        mid_lay = QVBoxLayout(mid)
        mid_lay.setContentsMargins(8, 0, 0, 0)
        mid_lay.setSpacing(8)

        # ── Title (Role) ─────────────────────────────────────────────────────
        title_box = QGroupBox("Role / Title")
        title_box_lay = QVBoxLayout(title_box)
        title_box_lay.addWidget(QLabel(
            "The category or job title shown in the credits.\n"
            "Each line break (Enter) becomes a new line on screen.\n"
            "The game shows 6 lines per screen — pad with blank lines if needed."
        ))
        self._title_edit = DexDescriptionEdit(
            max_chars_per_line=_CREDITS_MAX_CHARS_PER_LINE,
            max_lines=_CREDITS_MAX_LINES,
        )
        self._title_edit.setFont(QFont("Source Code Pro", 11))
        self._title_edit.setMaximumHeight(140)
        self._title_edit.setPlaceholderText("e.g.\n\nDirector\n\n\n")
        self._title_counter = QLabel("")
        self._title_counter.setTextFormat(Qt.TextFormat.RichText)
        self._title_edit.set_counter_label(self._title_counter)
        self._title_edit.textChanged.connect(self._on_text_changed)
        title_box_lay.addWidget(self._title_edit)
        title_box_lay.addWidget(self._title_counter)
        mid_lay.addWidget(title_box)

        # ── Names ────────────────────────────────────────────────────────────
        names_box = QGroupBox("Names")
        names_box_lay = QVBoxLayout(names_box)
        names_box_lay.addWidget(QLabel(
            "The people listed under this role.\n"
            "One name per line. The game shows 6 lines per screen."
        ))
        self._names_edit = DexDescriptionEdit(
            max_chars_per_line=_CREDITS_MAX_CHARS_PER_LINE,
            max_lines=_CREDITS_MAX_LINES,
        )
        self._names_edit.setFont(QFont("Source Code Pro", 11))
        self._names_edit.setMaximumHeight(140)
        self._names_edit.setPlaceholderText("e.g.\n\n\nJohn Smith\n\n")
        self._names_counter = QLabel("")
        self._names_counter.setTextFormat(Qt.TextFormat.RichText)
        self._names_edit.set_counter_label(self._names_counter)
        self._names_edit.textChanged.connect(self._on_text_changed)
        names_box_lay.addWidget(self._names_edit)
        names_box_lay.addWidget(self._names_counter)
        mid_lay.addWidget(names_box)

        # ── Script info ──────────────────────────────────────────────────────
        script_box = QGroupBox("Timing")
        script_lay = QFormLayout(script_box)
        script_lay.addRow(QLabel(
            "How long this entry stays on screen (in frames, 60 = 1 second)."
        ))
        self._duration_spin = QSpinBox()
        self._duration_spin.setRange(1, 9999)
        self._duration_spin.setValue(_DEFAULT_DURATION)
        self._duration_spin.setSuffix(" frames")
        self._duration_spin.valueChanged.connect(self._on_duration_changed)
        script_lay.addRow("Display duration:", self._duration_spin)
        mid_lay.addWidget(script_box)

        mid_lay.addStretch()
        splitter.addWidget(mid)

        # ── Right: preview column ────────────────────────────────────────────
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(8, 0, 0, 0)
        right_lay.setSpacing(8)

        preview_box = QGroupBox("Preview (how it looks in-game)")
        preview_box_lay = QVBoxLayout(preview_box)
        preview_box_lay.addWidget(QLabel(
            "Title (blue) and names (white) are drawn on the same screen.\n"
            "Use blank lines to position them so they don't overlap. 6 lines total."
        ))
        self._preview = QLabel("")
        self._preview.setFont(QFont("Source Code Pro", 11))
        self._preview.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._preview.setStyleSheet(
            "background: #1a1a2e; color: #e0e0e0; padding: 16px; "
            "border-radius: 4px;"
        )
        self._preview.setWordWrap(True)
        self._preview.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        preview_box_lay.addWidget(self._preview, 1)
        preview_box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        right_lay.addWidget(preview_box, 1)

        splitter.addWidget(right)

        splitter.setSizes([250, 400, 300])

        # Disable editor until data is loaded
        self._set_editor_enabled(False)

    def _set_editor_enabled(self, enabled: bool):
        self._title_edit.setEnabled(enabled)
        self._names_edit.setEnabled(enabled)
        self._title_counter.setVisible(enabled)
        self._names_counter.setVisible(enabled)
        self._duration_spin.setEnabled(enabled)
        self._add_btn.setEnabled(enabled)

    # ═════════════════════════════════════════════════════════════════════════
    # Data Loading
    # ═════════════════════════════════════════════════════════════════════════

    def load_project(self, project_dir: str):
        """Parse credits data from the project's source files."""
        self._project_dir = project_dir
        self._strings.clear()
        self._entries.clear()
        self._script.clear()

        strings_path = os.path.join(project_dir, "src", "strings.c")
        credits_path = os.path.join(project_dir, "src", "credits.c")

        if not os.path.isfile(strings_path):
            self._status_label.setText("strings.c not found")
            return
        if not os.path.isfile(credits_path):
            self._status_label.setText("credits.c not found")
            return

        # Record the mtimes we loaded so save-time can detect external edits
        try:
            self._loaded_mtimes = {
                strings_path: os.path.getmtime(strings_path),
                credits_path: os.path.getmtime(credits_path),
            }
        except OSError:
            self._loaded_mtimes = {}

        # ── Parse strings.c for gCreditsString_* definitions ─────────────────
        with open(strings_path, "r", encoding="utf-8") as f:
            strings_src = f.read()
        for line in strings_src.split("\n"):
            m = _RE_CREDITS_STRING.match(line.strip())
            if m:
                self._strings[m.group(1)] = m.group(2)
        # Credits strings defined in a shape the editor cannot read. They are
        # shown read-only and never get a second definition on save.
        self._unparsed_strings = (
            set(_RE_CREDITS_STRING_DEF.findall(strings_src)) - set(self._strings))

        # ── Parse credits.c for sCreditsTexts[] ─────────────────────────────
        with open(credits_path, "r", encoding="utf-8") as f:
            credits_src = f.read()

        # Extract the sCreditsTexts array
        texts_match = re.search(
            r'sCreditsTexts\[\]\s*=\s*\{(.*?)\};',
            credits_src, re.DOTALL
        )
        self._layouts = {}
        texts_slots: dict = {}
        texts_lines = texts_match.group(1).split("\n") if texts_match else []
        for li, tline in enumerate(texts_lines):
            if tline.lstrip().startswith(("//", "/*", "#")):
                continue
            found = list(_RE_CREDITS_TEXT_ENTRY.finditer(tline))
            if len(found) != 1:
                continue
            m = found[0]
            title_sym = m.group(1)
            names_sym = m.group(2)
            unused = m.group(3) == "TRUE"
            # The trailing dummy entry is not a credits entry; its line
            # stays where it is.
            if title_sym == "gString_Dummy" and names_sym == "gString_Dummy":
                continue
            title_text = _unescape_credits(self._strings.get(title_sym, ""))
            names_text = _unescape_credits(self._strings.get(names_sym, ""))
            entry = CreditsEntry(title_sym, names_sym, title_text, names_text, unused)
            entry.table_text = m.group(0)
            entry.parsed_texts = (title_text, names_text)
            self._entries.append(entry)
            texts_slots[li] = entry
        if texts_match:
            self._layouts["texts"] = (texts_match.group(1), texts_lines, texts_slots)

        # enum CreditsString: one slot per entry, by name
        enum_match = re.search(r'enum\s+CreditsString\s*\{(.*?)\};',
                               credits_src, re.DOTALL)
        if enum_match:
            by_name = {_enum_name(e.title_symbol): e for e in self._entries}
            enum_lines = enum_match.group(1).split("\n")
            enum_slots = {}
            for li, eline in enumerate(enum_lines):
                m = _RE_ENUM_SLOT.match(eline)
                if m and m.group(1) in by_name and by_name[m.group(1)] not in enum_slots.values():
                    enum_slots[li] = by_name[m.group(1)]
            self._layouts["enum"] = (enum_match.group(1), enum_lines, enum_slots)

        # ── Parse the script sequence ────────────────────────────────────────
        script_match = re.search(
            r'sCreditsScript\[\]\s*=\s*\{(.*?)\};',
            credits_src, re.DOTALL
        )
        if script_match:
            script_lines = script_match.group(1).split("\n")
            script_slots: dict = {}
            for li, raw in enumerate(script_lines):
                line = raw.strip().rstrip(",")
                # Comments, #if lines and anything that is not exactly one
                # known command stay in the file untouched, in place.
                if not line or line.startswith(("//", "/*", "#")):
                    continue
                code = _split_code_comment(raw)[0].strip().rstrip(",").strip()
                cmd = None
                for kind, rx in (("PRINT", _RE_SCRIPT_PRINT),
                                 ("MAPNEXT", _RE_SCRIPT_MAPNEXT),
                                 ("MAP", _RE_SCRIPT_MAP),
                                 ("MON", _RE_SCRIPT_MON),
                                 ("THEENDGFX", _RE_SCRIPT_THEEND),
                                 ("WAITBUTTON", _RE_SCRIPT_WAIT)):
                    m = rx.fullmatch(code)
                    if not m:
                        continue
                    if kind == "MON":
                        cmd = ScriptCommand(kind, m.group(1), 0, code)
                    else:
                        param = "" if kind == "WAITBUTTON" else m.group(1)
                        dur = m.group(m.lastindex)
                        cmd = ScriptCommand(kind, param,
                                            int(dur) if dur.isdigit() else 0, code)
                        if not dur.isdigit():
                            cmd.duration_text = dur
                    break
                if cmd is None:
                    continue
                cmd.parsed = (cmd.cmd_type, cmd.param, cmd.duration)
                self._script.append(cmd)
                script_slots[li] = cmd
            self._layouts["script"] = (script_match.group(1), script_lines,
                                       script_slots)

        self._dirty_symbols.clear()
        self._populate_list()
        self._set_editor_enabled(True)
        self._status_label.setText(f"{len(self._entries)} entries loaded")
        self._status_label.setStyleSheet("color: #888; font-size: 11px;")
        self._dirty = False
        self._save_btn.setEnabled(False)

    def _populate_list(self, select: int | None = 0):
        """Repaint the list from the entries.

        *select* is the row to leave selected, or None to choose nothing --
        used after a drag, where the row to keep selected is the one the
        dragged entry landed on rather than the first.
        """
        self._entry_list.clear()
        for entry in self._entries:
            # Show a clean display: "Role: Names" on one line
            title_clean = entry.title_text.strip().replace("\n", " ").strip()
            names_clean = entry.names_text.strip().replace("\n", ", ").strip()
            if not title_clean:
                title_clean = "(blank)"
            display = f"{title_clean}"
            if names_clean:
                display += f"  —  {names_clean}"
            item = QListWidgetItem(display)
            # Re-apply amber tint if this entry had unsaved edits before the rebuild.
            if entry.title_symbol in self._dirty_symbols:
                item.setBackground(QColor("#3d2e00"))
            self._entry_list.addItem(item)

        if self._entries and select is not None:
            self._entry_list.setCurrentRow(
                max(0, min(select, len(self._entries) - 1)))

    # ═════════════════════════════════════════════════════════════════════════
    # Entry Selection & Editing
    # ═════════════════════════════════════════════════════════════════════════

    def _on_entry_selected(self, row: int):
        self._remove_btn.setEnabled(row >= 0)
        if row < 0 or row >= len(self._entries):
            self._title_edit.blockSignals(True)
            self._names_edit.blockSignals(True)
            self._title_edit.clear()
            self._names_edit.clear()
            self._preview.setText("")
            self._title_edit.blockSignals(False)
            self._names_edit.blockSignals(False)
            return

        entry = self._entries[row]
        self._title_edit.blockSignals(True)
        self._names_edit.blockSignals(True)
        self._title_edit.setPlainText(entry.title_text)
        self._names_edit.setPlainText(entry.names_text)
        self._title_edit.blockSignals(False)
        self._names_edit.blockSignals(False)

        # Find duration from script
        self._duration_spin.blockSignals(True)
        self._duration_spin.setValue(self._duration_for_entry(entry))
        self._duration_spin.blockSignals(False)

        self._update_preview()

    def _print_cmd_for_entry(self, entry) -> "ScriptCommand | None":
        """The script command that puts *entry* on screen, found by name.

        Matched by the entry's own name rather than by counting PRINT
        commands. Counting was wrong in both directions: the script contains
        blank DUMMY prints used as pauses, which are not entries at all, so
        every entry after the first pause was lined up with another entry's
        command -- reading one entry's duration off another, and writing an
        edited duration onto the wrong line of the script. A project whose
        script prints entries in an order of its own was mismatched from the
        first entry on.
        """
        want = _enum_name(entry.title_symbol)
        for cmd in self._script:
            if cmd.cmd_type == "PRINT" and cmd.param == want:
                return cmd
        return None

    def _duration_for_entry(self, entry) -> int:
        """How long *entry* stays on screen, per the script."""
        cmd = self._print_cmd_for_entry(entry)
        if cmd is None or cmd.duration <= 0:
            return _DEFAULT_DURATION
        return cmd.duration

    def _on_text_changed(self):
        row = self._entry_list.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        entry = self._entries[row]
        entry.title_text = self._title_edit.toPlainText()
        entry.names_text = self._names_edit.toPlainText()
        self._update_preview()
        self._mark_dirty()

        # Update list display
        title_clean = entry.title_text.strip().replace("\n", " ").strip()
        names_clean = entry.names_text.strip().replace("\n", ", ").strip()
        if not title_clean:
            title_clean = "(blank)"
        display = f"{title_clean}"
        if names_clean:
            display += f"  —  {names_clean}"
        item = self._entry_list.item(row)
        if item:
            item.setText(display)

    def _on_duration_changed(self, value: int):
        row = self._entry_list.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        cmd = self._print_cmd_for_entry(self._entries[row])
        if cmd is None:
            return          # nothing in the script shows this entry
        cmd.duration = value
        self._mark_dirty()

    def _update_preview(self):
        title = self._title_edit.toPlainText()
        names = self._names_edit.toPlainText()

        # The GBA draws both title (blue) and names (white) on the SAME
        # screen simultaneously.  The \n padding in each string positions
        # them vertically so they don't overlap.  We merge both into one
        # 6-line grid, colouring each line by which string provided it.
        title_lines = (title.split("\n") if title else [])[:_CREDITS_MAX_LINES]
        names_lines = (names.split("\n") if names else [])[:_CREDITS_MAX_LINES]

        # Pad both to exactly 6 lines
        while len(title_lines) < _CREDITS_MAX_LINES:
            title_lines.append("")
        while len(names_lines) < _CREDITS_MAX_LINES:
            names_lines.append("")

        html_parts = []
        html_parts.append(
            "<div style='margin-bottom:4px; color:#667; font-size:9px; "
            "text-align:center;'>— In-Game Preview —</div>"
        )

        for i in range(_CREDITS_MAX_LINES):
            t = title_lines[i].strip()
            n = names_lines[i].strip()
            if t and n:
                # Both have text on this line — show title in blue, names in white
                html_parts.append(
                    f"<div style='text-align:center; line-height:1.6;'>"
                    f"<span style='color:#aaccff;'>{t}</span>"
                    f" / "
                    f"<span style='color:#ffffff;'>{n}</span></div>"
                )
            elif t:
                html_parts.append(
                    f"<div style='text-align:center; color:#aaccff; "
                    f"line-height:1.6;'>{t}</div>"
                )
            elif n:
                html_parts.append(
                    f"<div style='text-align:center; color:#ffffff; "
                    f"line-height:1.6;'>{n}</div>"
                )
            else:
                html_parts.append(
                    "<div style='line-height:1.6;'>&nbsp;</div>"
                )

        self._preview.setText("".join(html_parts))

    def _mark_dirty(self, tint_all: bool = False):
        """Mark the tab dirty.

        If *tint_all* is True (used after drag-reorder or bulk operations),
        every list item is tinted amber because the entire ordering changed.
        Otherwise only the currently selected item is tinted.
        """
        self._dirty = True
        self._save_btn.setEnabled(True)
        self._status_label.setText("Unsaved changes")
        self._status_label.setStyleSheet("color: #e8a44a; font-size: 11px;")

        if tint_all:
            # Mark every entry dirty and tint every row.
            for entry in self._entries:
                self._dirty_symbols.add(entry.title_symbol)
            for i in range(self._entry_list.count()):
                item = self._entry_list.item(i)
                if item:
                    item.setBackground(QColor("#3d2e00"))
        else:
            # Mark only the selected entry dirty and tint its row.
            row = self._entry_list.currentRow()
            if 0 <= row < len(self._entries):
                self._dirty_symbols.add(self._entries[row].title_symbol)
                item = self._entry_list.item(row)
                if item:
                    item.setBackground(QColor("#3d2e00"))

        self.modified.emit()

    def _on_rows_move_requested(self, rows, dest: int):
        """Move the dragged entries, then repaint the list from the result.

        The list widget is never asked to move its own rows -- see
        ReorderableListWidget for what Qt does to them if it is. The old
        handler here was wired to the list model's "rows moved" signal, which
        a dropped row never emits, so it could not keep the entries in step
        with what the list was showing however Qt behaved.
        """
        moved, landed = reorder_rows(self._entries, rows, dest)
        if moved == self._entries:
            return                  # dropped where it already was
        self._entries = moved
        self._reorder_script_prints()
        self._populate_list(select=landed[0] if landed else None)
        # Reorder affects every entry — tint all rows amber.
        self._mark_dirty(tint_all=True)

    def _reorder_script_prints(self):
        """Put the entries' script commands into the order the list now shows.

        The order the credits actually play in is the SCRIPT's order, not the
        order of the text table -- the table is addressed by name, and saving
        rewrites the names to match the table, so the two cancel out.
        Reordering the list alone therefore changed nothing in the game at
        all. Each entry's command has to move with it.

        Only the commands that show an entry are moved. Map changes, cameos
        and the blank DUMMY pauses stay exactly where they are, because they
        are the pacing of the sequence rather than part of the list. Whole
        commands are moved rather than just their names, so each entry keeps
        its own display duration.
        """
        order = {_enum_name(e.title_symbol): i
                 for i, e in enumerate(self._entries)}
        slots = [i for i, cmd in enumerate(self._script)
                 if cmd.cmd_type == "PRINT" and cmd.param in order]
        cmds = [self._script[i] for i in slots]
        # Stable, so a name the script happens to print more than once keeps
        # its own commands in the order they were already in.
        cmds.sort(key=lambda cmd: order[cmd.param])
        for slot, cmd in zip(slots, cmds):
            self._script[slot] = cmd

    # ═════════════════════════════════════════════════════════════════════════
    # Add / Remove Entries
    # ═════════════════════════════════════════════════════════════════════════

    def _on_add_entry(self):
        """Add a new blank credits entry."""
        # Generate a unique symbol name
        idx = len(self._entries)
        base = f"gCreditsString_Custom_{idx}"
        while base in self._strings:
            idx += 1
            base = f"gCreditsString_Custom_{idx}"
        title_sym = f"{base}_Title"
        names_sym = f"{base}_Names"

        entry = CreditsEntry(
            title_sym, names_sym,
            "\n\nNew Role\n\n\n",
            "\n\n\nYour Name Here\n\n",
            False
        )
        self._entries.append(entry)
        self._strings[title_sym] = _escape_credits(entry.title_text)
        self._strings[names_sym] = _escape_credits(entry.names_text)

        # Add a PRINT command to the script (before THEENDGFX)
        insert_pos = len(self._script)
        for i, cmd in enumerate(self._script):
            if cmd.cmd_type in ("THEENDGFX", "WAITBUTTON"):
                insert_pos = i
                break
        self._script.insert(insert_pos, ScriptCommand(
            "PRINT", _enum_name(title_sym), _DEFAULT_DURATION))

        self._populate_list()
        self._entry_list.setCurrentRow(len(self._entries) - 1)
        self._mark_dirty()

    def _on_remove_entry(self):
        row = self._entry_list.currentRow()
        if row < 0 or row >= len(self._entries):
            return
        entry = self._entries[row]
        ret = QMessageBox.question(
            self, "Remove Entry",
            f"Remove the credits entry for:\n{entry.title_text.strip()[:60]}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        removed_symbol = entry.title_symbol
        self._entries.pop(row)

        # Remove the command that showed it, found by name -- counting PRINT
        # commands popped a different entry's line whenever the script had a
        # blank DUMMY pause before this one.
        cmd = self._print_cmd_for_entry(entry)
        if cmd is not None:
            self._script.remove(cmd)

        # The entry is gone — remove from dirty tracking.
        self._dirty_symbols.discard(removed_symbol)

        self._populate_list()
        if self._entries:
            self._entry_list.setCurrentRow(min(row, len(self._entries) - 1))

        # Mark section dirty (the deletion itself is the change) without
        # tinting any specific remaining row — those weren't edited.
        self._dirty = True
        self._save_btn.setEnabled(True)
        self._status_label.setText("Unsaved changes")
        self._status_label.setStyleSheet("color: #e8a44a; font-size: 11px;")
        self.modified.emit()

    # ═════════════════════════════════════════════════════════════════════════
    # Saving
    # ═════════════════════════════════════════════════════════════════════════

    def _on_save(self):
        if not self._project_dir:
            return
        # Guard: has strings.c or credits.c been modified externally since
        # we loaded it? Warn before overwriting — an external editor's
        # changes would be silently clobbered otherwise.
        stale = []
        for path, prev_mtime in self._loaded_mtimes.items():
            try:
                now_mtime = os.path.getmtime(path)
            except OSError:
                continue
            if now_mtime - prev_mtime > 1.0:  # 1s tolerance for FS clock drift
                stale.append(os.path.basename(path))
        if stale:
            ret = QMessageBox.question(
                self, "External Changes Detected",
                f"The following file(s) were modified outside PorySuite-Z "
                f"since you loaded them:\n\n  " + "\n  ".join(stale) +
                "\n\nSaving will overwrite those external edits. "
                "Continue anyway, or reload from disk first?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if ret == QMessageBox.StandardButton.Discard:
                # Reload from disk, throwing away unsaved UI edits.
                self.load_project(self._project_dir)
                self._dirty = False
                self._save_btn.setEnabled(False)
                self._status_label.setText("Reloaded from disk")
                self._status_label.setStyleSheet("color: #d3a73a; font-size: 11px;")
                return
            if ret != QMessageBox.StandardButton.Save:
                return  # Cancel
        try:
            self._write_strings()
            self._write_credits_c()
            self._dirty = False
            self._dirty_symbols.clear()
            self._save_btn.setEnabled(False)
            self._status_label.setText("Saved successfully")
            self._status_label.setStyleSheet("color: #7cbb5e; font-size: 11px;")
            # Clear amber tinting on all list items.
            for i in range(self._entry_list.count()):
                item = self._entry_list.item(i)
                if item:
                    item.setBackground(QColor(0, 0, 0, 0))
            # Refresh mtime snapshot after successful save
            for path in list(self._loaded_mtimes.keys()):
                try:
                    self._loaded_mtimes[path] = os.path.getmtime(path)
                except OSError:
                    pass
            self.saved.emit()
        except Exception as e:
            QMessageBox.critical(self, "Save Error", f"Failed to save credits:\n{e}")

    def _write_strings(self):
        """Update the gCreditsString_* definitions in strings.c.

        Only a string whose text the user changed is rewritten (on its own
        line); new entries' strings are added after the last credits string.
        A string defined in a shape the editor cannot read is never given a
        second definition; editing one is refused.
        """
        strings_path = os.path.join(self._project_dir, "src", "strings.c")
        with open(strings_path, "r", encoding="utf-8", newline="") as f:
            text = f.read()
        nl = "\r\n" if "\r\n" in text else "\n"
        lines = text.replace("\r\n", "\n").split("\n")

        updated = {}
        for entry in self._entries:
            parsed = getattr(entry, "parsed_texts", None)
            for sym, txt, idx in ((entry.title_symbol, entry.title_text, 0),
                                  (entry.names_symbol, entry.names_text, 1)):
                if parsed is not None and txt == parsed[idx]:
                    continue                # untouched: leave the line alone
                if sym in self._unparsed_strings:
                    raise ValueError(
                        f"{sym} is written in strings.c in a form the Credits "
                        f"editor cannot rewrite, so its text cannot be changed "
                        f"here. Edit it in strings.c by hand. Nothing was saved.")
                updated[sym] = _escape_credits(txt)

        existing_symbols = set(self._unparsed_strings)
        last_credits_line = -1
        for i, line in enumerate(lines):
            m = _RE_CREDITS_STRING.match(line.strip())
            if m:
                sym = m.group(1)
                existing_symbols.add(sym)
                last_credits_line = i
                if sym in updated:
                    lines[i] = f'ALIGNED(4) const u8 {sym}[] = _("{updated[sym]}");'

        new_lines = [f'ALIGNED(4) const u8 {sym}[] = _("{val}");'
                     for sym, val in updated.items() if sym not in existing_symbols]
        if new_lines:
            at = last_credits_line + 1 if last_credits_line >= 0 else len(lines)
            lines[at:at] = new_lines

        out = "\n".join(lines).replace("\n", nl)
        if out != text:
            with open(strings_path, "w", encoding="utf-8", newline="") as f:
                f.write(out)

    def _write_credits_c(self):
        """Update sCreditsTexts[], sCreditsScript[] and enum CreditsString.

        Each is rebuilt in place from the lines it was loaded from: comments,
        #if lines, blank lines and anything the editor does not understand
        stay where they are, and every entry or command that did not change
        keeps its line exactly. An untouched save changes nothing.
        """
        credits_path = os.path.join(self._project_dir, "src", "credits.c")
        with open(credits_path, "r", encoding="utf-8", newline="") as f:
            original = f.read()
        nl = "\r\n" if "\r\n" in original else "\n"
        content = original.replace("\r\n", "\n")

        def _texts_slot(line, entry):
            m = _RE_CREDITS_TEXT_ENTRY.search(line)
            return line[:m.start()] + self._table_text(entry) + line[m.end():]

        def _enum_slot(line, entry):
            return _RE_ENUM_SLOT.sub(
                lambda m: m.group(0).replace(m.group(1), _enum_name(entry.title_symbol)),
                line, count=1)

        def _script_slot(line, cmd):
            # An unchanged command keeps its own source text; the slot keeps
            # its indentation, comma and trailing comment.
            unchanged = cmd.parsed == (cmd.cmd_type, cmd.param, cmd.duration)
            text = cmd.raw_line if unchanged and cmd.raw_line else cmd.render()
            code, rest = _split_code_comment(line)
            indent = code[:len(code) - len(code.lstrip())]
            comma = "," if code.endswith(",") else ""
            return indent + text + comma + rest

        plans = (
            ("texts", r'(sCreditsTexts\[\]\s*=\s*\{)(.*?)(\};)', self._entries,
             _texts_slot, lambda e, ind: ind + self._table_text(e)),
            ("enum", r'(enum\s+CreditsString\s*\{)(.*?)(\};)', self._entries,
             _enum_slot, lambda e, ind: f"{ind}CREDITS_STRING_{_enum_name(e.title_symbol)}"),
            ("script", r'(sCreditsScript\[\]\s*=\s*\{)(.*?)(\};)', self._script,
             _script_slot, lambda c, ind: ind + c.render()),
        )
        for name, pattern, items, render_slot, render_new in plans:
            layout = self._layouts.get(name)
            m = re.search(pattern, content, re.DOTALL)
            if layout is None or m is None:
                continue
            body, lines, slots = layout
            if m.group(2) != body:
                raise ValueError(
                    "credits.c changed on disk since it was loaded. Reload the "
                    "Credits editor before saving. Nothing was saved.")
            new_body = "\n".join(_refill_slots(lines, slots, list(items),
                                               render_slot, render_new))
            content = content[:m.start(2)] + new_body + content[m.end(2):]

        out = content.replace("\n", nl)
        if out != original:
            with open(credits_path, "w", encoding="utf-8", newline="") as f:
                f.write(out)

    @staticmethod
    def _table_text(entry) -> str:
        if entry.table_text:
            return entry.table_text
        unused_str = "TRUE" if entry.unused else "FALSE"
        return f"{{ {entry.title_symbol}, {entry.names_symbol}, {unused_str} }}"

    # ═════════════════════════════════════════════════════════════════════════
    # Public API
    # ═════════════════════════════════════════════════════════════════════════

    def has_unsaved_changes(self) -> bool:
        return self._dirty
