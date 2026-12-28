"""
Shared rename dialog used for species, moves, items, and trainers.

Layout (species)
----------------
  Renaming:     SPECIES_BULBASAUR          (read-only label)
  Display name: [Bulbasaur__________] 5/10 (PRIMARY input -- drives constant)
  New constant: SPECIES_ [BULBASAUR______] (auto-derived, editable override)
  Preview:      src/data/... -> ...        (read-only text area)

The constant suffix auto-derives from the display name as you type.
If you manually edit the constant field it stops auto-syncing (override mode).

Opening the dialog changes nothing. The constant only starts following the
name once the name's DERIVATION differs from what the prefilled name derived
to, so a capitalisation, spacing or punctuation edit never moves the constant
("KARATE CHOP" -> "Karate Chop" keeps MOVE_KARATE_CHOP; before 2026-11-30 the
dialog opened already proposing MOVE_KARATECHOP).

Independent mode (items, trainers)
----------------------------------
With ``name_drives_constant=False`` the two boxes are independent: both open
holding the current values and each changes only when the user edits it. An
item's or trainer's constant is not derived from its name (ITEM_SAFARI_BALL is
named "SAFARI BALL"; TRAINER_LEADER_BROCK is named "BROCK"), so deriving one
from the other would propose a project-wide constant rename the moment the
dialog opened.

A rename that is already staged
-------------------------------
A constant rename is staged and written on File > Save; until then the editor
keeps the old constant. When the entry already has one staged, the caller says
so with ``set_staged_rename``: the dialog names it, opens with the STAGED
constant in the constant box (so OK without typing keeps it), and offers a
"Cancel the staged rename" button, which closes the dialog with the result
``RenameDialog.CANCEL_STAGED``.

Derivation rules
----------------
  ♀  ->  _F       ♂  ->  _M
  spaces  ->  removed (Bulba Saur  -> BULBASAUR)
  dashes  ->  removed (Ho-Oh       -> HOOH)
  apostrophes / periods  ->  removed (Farfetch'd -> FARFETCHD)
  everything else non-alphanumeric  ->  removed
  result uppercased

Constants have no practical length limit in GCC/C99 (63+ chars guaranteed).
Display names are capped at POKEMON_NAME_LENGTH = 10.
"""
import logging
import re

from PyQt6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QLineEdit,
    QDialogButtonBox,
    QPlainTextEdit,
    QPushButton,
    QWidget,
)
from PyQt6.QtGui import QFont, QPalette
from PyQt6.QtCore import Qt


# ── Conversion helper ─────────────────────────────────────────────────────────

_GENDER_MAP = [
    ("\u2640", "_F"),   # ♀  ->  _F
    ("\u2642", "_M"),   # ♂  ->  _M
]


def _display_to_suffix(text: str) -> str:
    """Derive an ALL_CAPS_UNDERSCORE constant suffix from a display name.

    Rules (applied in order):
      ♀ → _F, ♂ → _M
      apostrophes and periods → removed (Farfetch'd → FARFETCHD)
      spaces → removed (Bulba Saur → BULBASAUR, not BULBA_SAUR)
      dashes → removed (Dusk-Dusk → DUSKDUSK, Ho-Oh → HOOH)
      any remaining non-alphanumeric-non-underscore char → removed
      uppercase, collapse __ runs, strip leading/trailing underscores

    A C identifier can't contain a hyphen, so a hyphenated display name must lose it. We STRIP it (like spaces)
    rather than converting to '_': the '_' form (e.g. BAGO_BAGO) can bleed into places that render as game text -- a
    nickname, a species-name string -- where the font has no '_' glyph and the build/encoder rejects it outright.
    Stripping keeps the constant a clean alnum token (DUSKDUSK) that is always safe to reuse as a name.
    """
    for sym, repl in _GENDER_MAP:
        text = text.replace(sym, repl)
    text = text.replace("'", "").replace(".", "")
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"\-+", "", text)
    text = re.sub(r"[^A-Za-z0-9_]", "", text)
    text = re.sub(r"_+", "_", text.upper()).strip("_")
    return text


# ── Dialog ────────────────────────────────────────────────────────────────────

class RenameDialog(QDialog):
    """
    Rename dialog for any constant that has a fixed prefix.

    Parameters
    ----------
    parent      : QWidget parent
    prefix      : The locked prefix string, e.g. "SPECIES_", "MOVE_", "ITEM_"
    entity_type : Human-readable type name shown in the title, e.g. "Species"
    show_display: Whether to show the display name field.
    name_drives_constant:
                  True (default): the display name drives the constant as the
                  user types. False: the two boxes are independent.
    display_limit: The project's real name limit, when the caller knows it.
                  Without it a per-type fallback is used.
    display_measure:
                  Optional ``text -> used`` function for names whose limit is
                  not a character count (an item name is limited in ENCODED
                  BYTES). It may return ``None`` for "cannot be measured",
                  which is never treated as too long. When given, the name box
                  is not capped by the widget — over-limit text is refused at
                  OK instead, because a widget cap silently truncates a stored
                  name the moment it is loaded.
    """

    # Upper bound for a measured name box. Far above any nameable length; it
    # exists only so the box cannot grow without bound.
    _TYPING_CEILING = 64

    # exec() result when the user pressed "Cancel the staged rename".
    # (QDialog uses 0 for Rejected and 1 for Accepted.)
    CANCEL_STAGED = 2

    def __init__(
        self,
        parent=None,
        prefix="SPECIES_",
        entity_type="Species",
        show_display=True,
        name_drives_constant=True,
        display_limit=None,
        display_measure=None,
    ):
        super().__init__(parent)
        self._prefix = prefix
        self._show_display = show_display
        self._name_drives_constant = bool(name_drives_constant)
        self._display_measure = display_measure
        self._display_max = 0
        self.ok_button = None    # created with the button box, below
        self._auto_sync = True   # False once user manually edits suffix_edit
        # What the dialog opened with: the constant's suffix, and what the
        # prefilled name derives to (None until set_display_name is called).
        self._suffix_at_open = ""
        self._derived_at_open = None
        self._staged_box = None  # built by set_staged_rename, when needed
        self.setWindowTitle("Rename " + entity_type)
        self.setMinimumWidth(540)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # ── Row 1: read-only old constant ─────────────────────────────────────
        self._old_label = QLabel()
        self._old_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        bold = QFont()
        bold.setBold(True)
        self._old_label.setFont(bold)
        old_row_label = QLabel("Renaming:")
        old_row_label.setToolTip(
            "The constant that will be renamed.\n"
            "Select a different entry from the list to change which one."
        )
        form.addRow(old_row_label, self._old_label)

        mono = QFont("Courier New", 10)
        mono.setBold(True)

        # ── Row 2: display name — PRIMARY input ──────────────────────────────
        if show_display:
            # Fallback character limits, for callers that do not pass the
            # project's own limit in ``display_limit``.
            _NAME_LIMITS = {"Species": 10, "Move": 12, "Ability": 12}
            _DISP_MAX = (int(display_limit) if display_limit
                         else _NAME_LIMITS.get(entity_type, 10))
            self._display_max = _DISP_MAX
            _unit = "characters" if display_measure is None else "bytes"
            self.display_edit = QLineEdit()
            # A measured limit cannot be a widget cap: setMaxLength truncates
            # inside setText(), which would shorten a stored name on open.
            self.display_edit.setMaxLength(
                _DISP_MAX if display_measure is None else self._TYPING_CEILING)
            self.display_edit.setPlaceholderText({
                "Move": "e.g. Tackle",
                "Item": "e.g. Potion",
                "Trainer": "e.g. Brock",
            }.get(entity_type, "e.g. Bulbasaur"))
            display_label = QLabel("Display name:")
            if self._name_drives_constant:
                display_label.setToolTip(
                    f"The human-readable name shown in-game and in the editor.\n"
                    f"Maximum {_DISP_MAX} characters.\n"
                    "As you type, the constant below is auto-derived:\n"
                    "  spaces → removed  (Bulba Saur → BULBASAUR)\n"
                    "  dashes → underscore  (Ho-Oh → HO_OH)\n"
                    "  ♀ → _F,  ♂ → _M\n"
                    "  apostrophes and periods removed\n"
                    "You can still edit the constant manually if needed."
                )
            else:
                display_label.setToolTip(
                    f"The name shown in-game.\n"
                    f"Maximum {_DISP_MAX} {_unit}.\n"
                    "Changing it does not change the constant below — edit "
                    "that box too if you want the constant renamed as well."
                )
            disp_counter = QLabel("0/{0}".format(_DISP_MAX))
            disp_counter.setStyleSheet(
                "color: #888888; font-size: 10px; font-family: 'Courier New';"
            )
            disp_counter.setToolTip(
                f"{_unit.capitalize()} used / max ({_DISP_MAX})")

            def _update_disp(text, _lbl=disp_counter, _max=_DISP_MAX):
                used = self._display_used(text)
                _lbl.setText("{0}/{1}".format(
                    "?" if used is None else used, _max))
                if used is None:
                    color = "#888888"   # grey — cannot be measured
                elif used >= _max:
                    color = "#cc3333"   # red — at limit
                elif used >= max(1, int(_max * 0.85)):
                    color = "#cc8800"   # amber — 85 % warning
                else:
                    color = "#888888"   # grey — fine
                _lbl.setStyleSheet(
                    f"color: {color}; font-size: 10px; font-family: 'Courier New';"
                )
                self._refresh_ok()

            self.display_edit.textChanged.connect(_update_disp)
            self.display_edit.textChanged.connect(self._on_display_changed)

            disp_row = QHBoxLayout()
            disp_row.setContentsMargins(0, 0, 0, 0)
            disp_row.setSpacing(6)
            disp_row.addWidget(self.display_edit)
            disp_row.addWidget(disp_counter)
            form.addRow(display_label, disp_row)
        else:
            self.display_edit = None

        # ── Row 3: new constant — locked prefix + editable suffix ─────────────
        const_row = QHBoxLayout()
        const_row.setSpacing(2)

        self._prefix_label = QLabel(prefix)
        self._prefix_label.setToolTip(
            "This prefix is fixed — all constants of this type must keep it."
        )
        pal = self._prefix_label.palette()
        pal.setColor(QPalette.ColorRole.WindowText, pal.color(QPalette.ColorRole.Mid))
        self._prefix_label.setPalette(pal)
        self._prefix_label.setFont(mono)
        const_row.addWidget(self._prefix_label)

        self.suffix_edit = QLineEdit()
        self.suffix_edit.setFont(mono)
        self.suffix_edit.setPlaceholderText("NEW_NAME")
        if show_display and self._name_drives_constant:
            self.suffix_edit.setToolTip(
                "Auto-derived from the display name above.\n"
                "You can edit this directly to override — it will stop auto-syncing.\n\n"
                "Rules: spaces removed, dashes → underscores, ♀ → _F, ♂ → _M,\n"
                "apostrophes/periods removed, result uppercased.\n\n"
                "C macro names have no practical length limit (C99 guarantees 63+ chars).\n"
                "Full constant: " + prefix + "<suffix>"
            )
        else:
            self.suffix_edit.setToolTip(
                "The constant's name in the code. Edit it to rename the "
                "constant across the whole project;\n"
                "leave it as it is to keep the constant unchanged.\n\n"
                "Letters, digits and underscores only; it is uppercased for you.\n"
                "Full constant: " + prefix + "<suffix>"
            )
        const_row.addWidget(self.suffix_edit)

        new_row_label = QLabel("New constant:")
        new_row_label.setToolTip(
            "The new C macro constant. The '" + prefix + "' prefix is fixed."
        )
        form.addRow(new_row_label, const_row)

        layout.addLayout(form)

        # ── Live preview ──────────────────────────────────────────────────────
        preview_label = QLabel(
            "Source file changes preview "
            "(first 20 hits — all matching tokens updated on Save):"
        )
        preview_label.setWordWrap(True)
        layout.addWidget(preview_label)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(160)
        self.preview.setPlaceholderText(
            "Type a display name above to see which source files will be updated..."
        )
        mono2 = QFont("Courier New", 9)
        self.preview.setFont(mono2)
        layout.addWidget(self.preview)

        # ── OK / Cancel ───────────────────────────────────────────────────────
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._refresh_ok()

        # Auto-uppercase on every change (programmatic or user)
        self.suffix_edit.textChanged.connect(self._enforce_upper)
        # Detect manual user edits to disable auto-sync
        self.suffix_edit.textEdited.connect(self._on_suffix_user_edited)

    # ── Signal handlers ───────────────────────────────────────────────────────

    def _display_used(self, text: str):
        """How much of the name limit *text* uses: characters, or whatever the
        caller's measure reports (``None`` = cannot be measured). Never raises —
        this runs inside a Qt slot."""
        if self._display_measure is None:
            return len(text)
        try:
            return self._display_measure(text)
        except Exception:
            return None

    def _refresh_ok(self) -> None:
        """Refuse a name that is MEASURABLY over the limit. A plain character
        limit is already enforced by the widget; an unmeasurable name is never
        refused."""
        if self.ok_button is None:
            return
        over = False
        if self._display_measure is not None and self.display_edit is not None:
            used = self._display_used(self.display_edit.text())
            over = used is not None and used > self._display_max
        self.ok_button.setEnabled(not over)

    def _on_display_changed(self, text: str) -> None:
        """Auto-derive constant suffix from display name (when not overridden)."""
        if not self._name_drives_constant or not self._auto_sync:
            return
        derived = _display_to_suffix(text)
        # The constant follows the name only when the name's DERIVATION has
        # moved from what it was when the dialog opened. Prefilling the name,
        # or changing only its capitalisation / spacing / punctuation, derives
        # the same suffix as before — and that must leave the constant exactly
        # as it is. Deriving anyway is what made MOVE_KARATE_CHOP ("KARATE
        # CHOP") open as MOVE_KARATECHOP: the derivation removes spaces.
        if (self._derived_at_open is not None
                and derived == self._derived_at_open):
            derived = self._suffix_at_open
        self.suffix_edit.blockSignals(True)
        self.suffix_edit.setText(derived)
        self.suffix_edit.blockSignals(False)

    def _on_suffix_user_edited(self, _text: str) -> None:
        """User manually typed in the constant field — disable auto-sync."""
        self._auto_sync = False

    def _enforce_upper(self, text: str) -> None:
        """Keep the constant-suffix field a legal C identifier token as the user types.

        Guard: uppercase and DROP anything that isn't A-Z/0-9/underscore -- spaces, hyphens, apostrophes, etc. A
        hyphen typed here would otherwise produce an illegal constant (and, if it slipped through, a '_' the game
        font can't render). Letters/digits/underscore are the only characters a C constant may contain.
        """
        upper = re.sub(r"[^A-Z0-9_]", "", text.upper())
        if upper != text:
            cur = self.suffix_edit.cursorPosition()
            self.suffix_edit.blockSignals(True)
            self.suffix_edit.setText(upper)
            self.suffix_edit.setCursorPosition(cur)
            self.suffix_edit.blockSignals(False)

    # ── Public API ────────────────────────────────────────────────────────────

    def set_old_constant(self, constant: str) -> None:
        """Display the old constant (read-only) and pre-fill the suffix."""
        self._old_label.setText(constant)
        if constant.startswith(self._prefix):
            suffix = constant[len(self._prefix):]
        else:
            suffix = constant
        self.suffix_edit.blockSignals(True)
        self.suffix_edit.setText(suffix)
        self.suffix_edit.blockSignals(False)
        self.suffix_edit.selectAll()
        self._suffix_at_open = self.suffix_edit.text()

    def set_staged_rename(self, staged_constant: str) -> None:
        """Say that a rename of this entry is already staged for the next
        Save. Call it after ``set_old_constant``.

        The constant box then opens on the STAGED constant — that is what
        Save will do if nothing is typed — and a line above the form names
        the staged change and offers to cancel it. Cancelling closes the
        dialog with ``CANCEL_STAGED``; it is the caller that drops the staged
        rename, and nothing else the user has edited is involved.
        """
        if staged_constant.startswith(self._prefix):
            suffix = staged_constant[len(self._prefix):]
        else:
            suffix = staged_constant
        self.suffix_edit.blockSignals(True)
        self.suffix_edit.setText(suffix)
        self.suffix_edit.blockSignals(False)
        self._suffix_at_open = self.suffix_edit.text()

        if self._staged_box is None:
            self._staged_box = QWidget(self)
            row = QHBoxLayout(self._staged_box)
            row.setContentsMargins(0, 0, 0, 0)
            self._staged_label = QLabel()
            self._staged_label.setWordWrap(True)
            self._staged_label.setStyleSheet("color: #ffb74d;")
            self.cancel_staged_button = QPushButton("Cancel the staged rename")
            self.cancel_staged_button.setAutoDefault(False)
            self.cancel_staged_button.setToolTip(
                "Drop this staged rename and keep the current constant.\n"
                "Nothing else is discarded: every other unsaved edit, a new "
                "name included, is kept.")
            self.cancel_staged_button.clicked.connect(
                lambda: self.done(self.CANCEL_STAGED))
            row.addWidget(self._staged_label, 1)
            row.addWidget(self.cancel_staged_button)
            self.layout().insertWidget(0, self._staged_box)
        self._staged_label.setText(
            "Already staged for the next Save:  {0}  \u2192  {1}".format(
                self._old_label.text(), staged_constant))

    def set_display_name(self, name: str) -> None:
        """Prefill the name box with the CURRENT name. Opening the dialog must
        change nothing, so this records what that name derives to; the
        constant only starts following the name once the user types one that
        derives to something else (see ``_on_display_changed``)."""
        if self.display_edit is not None:
            # Never let the widget's cap shorten a name that is already
            # stored: setText() truncates to maxLength without a word.
            if len(name) > self.display_edit.maxLength():
                self.display_edit.setMaxLength(len(name))
            self._derived_at_open = _display_to_suffix(name)
            self.display_edit.setText(name)
            self._auto_sync = True

    def set_preview(self, preview) -> None:
        """Display preview entries as plain text (list of 4-tuples)."""
        lines = [
            "{0}:{1}  {2}  ->  {3}".format(p[0], p[1], p[2], p[3])
            for p in preview[:20]
        ]
        if not lines:
            self.preview.setPlainText("(No references found in source files yet)")
        else:
            self.preview.setPlainText("\n".join(lines))

    def exec_with_preview(self, service, preview_for) -> int:
        """Run the dialog, keeping the preview in step with what is typed.

        ``preview_for(new_constant, display_name)`` returns the entries.
        *service* is the rename service: it reads the project once for the
        whole dialog instead of once per letter (``preview_session``).

        The scan lets Qt handle events, so a letter can arrive while one is
        running. It is not answered from inside that scan (the older, slower
        answer would then be shown last); the preview is made again after it,
        from what the boxes hold by then.
        """
        busy = again = False

        def _refresh(*_):
            nonlocal busy, again
            again = True
            if busy:
                return
            busy = True
            try:
                while again:
                    again = False
                    old, new, name = self.get_values()
                    if new == old:
                        self.preview.clear()
                        continue
                    try:
                        entries = preview_for(new, name) or []
                    except Exception as exc:
                        # Shown where the preview would be: a message box
                        # would come up on every letter.
                        logging.getLogger(__name__).exception(
                            "rename preview failed")
                        entries = [("preview unavailable", 0,
                                    type(exc).__name__, str(exc))]
                    if not again:
                        self.set_preview(entries)
            finally:
                busy = False

        self.suffix_edit.textChanged.connect(_refresh)
        if self.display_edit is not None:
            self.display_edit.textChanged.connect(_refresh)
        with service.preview_session():
            return self.exec()

    def get_values(self):
        """
        Return (old_constant, new_constant, display_name).
        new_constant is assembled as  prefix + suffix.upper().
        """
        old = self._old_label.text().strip()
        suffix = self.suffix_edit.text().strip().upper()
        new = self._prefix + suffix if suffix else old
        display = self.display_edit.text().strip() if self.display_edit else ""
        return old, new, display

    # ── Backwards-compat shims ────────────────────────────────────────────────

    @property
    def old_edit(self):
        """Legacy shim — exposes old_label as a pseudo-QLineEdit."""
        return _LabelShim(self._old_label)

    @property
    def new_edit(self):
        """Legacy shim — exposes suffix_edit as the 'new' field."""
        return self.suffix_edit


class _LabelShim:
    """Thin wrapper so legacy callers can do dialog.old_edit.setText(x)."""

    def __init__(self, label):
        self._label = label

    def setText(self, text):
        self._label.setText(text)

    def text(self):
        return self._label.text()

    def setReadOnly(self, _):
        pass  # always read-only
