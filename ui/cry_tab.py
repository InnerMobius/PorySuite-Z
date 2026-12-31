"""Pokemon > Cry: hear, import and tune one species' cry at a time.

The table lists the same cry stored at several qualities with the ROM room
each takes, and plays each the way the game will. Nothing is chosen for the
user beyond a starting version, and nothing is written before Save.

File work is in core/cry_data.py and the sound maths in core/cry_codec.py.
"""
from __future__ import annotations

import logging
import math
import os
from ui import project_file_dialogs as pfd
from dataclasses import replace

import numpy as np
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPixmap, QRegion
from PyQt6.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFrame, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QMessageBox, QPushButton, QScrollArea, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.cry_codec import (
    CryAudioError, CrySettings, bright_words, build, for_listening,
    loud_words, loudest, noise_words, prepare, read_wav, resample,
    round_off, silent_edges, wav_from_float,
)
from core.cry_data import SOURCES, CryEdit, CryProject
from ui.custom_widgets.flow_layout import FlowLayout
from ui.custom_widgets.scroll_guard import install_scroll_guard_recursive

_log = logging.getLogger("PorySuite.Cries")

#: Same shape in both states, so marking a change never moves anything.
_FRAME_SS = (
    "QGroupBox {{ border: 1px solid {0}; border-radius: 4px;"
    " margin-top: 18px; }}"
    "QGroupBox::title {{ subcontrol-origin: margin; left: 2px; }}")
_CLEAN_SS = _FRAME_SS.format("palette(mid)")
_DIRTY_SS = _FRAME_SS.format("#ffb74d")
_AMBER = QColor("#3d2e00")
#: `loudest` of a middling stock cry. They run from 0.18 to 0.43.
TYPICAL_LOUDNESS = 0.29
#: Matching goes at most this far past full volume; more sounds rough.
_MAX_ROUNDED = 9.0
_MAX_GAIN = 30
_PLAY_RATE = 48000
#: Badge text and color: is the saved cry the one FireRed came with?
_STOCK, _MODIFIED = ("VANILLA", "#2e7d32"), ("MODIFIED", "#7e57c2")

_COLUMNS = ["Listen", "Sample rate", "Stored as", "ROM size",
            "Compared with now", "Noise", "Brightness", ""]
_USE = len(_COLUMNS) - 1
_USE_TEXT = "Use this one"


def _matched(audio: np.ndarray, rate: int, s: CrySettings) -> CrySettings:
    """*s* with the volume that makes the cry seem as loud as a typical one,
    or as near to that as `_MAX_ROUNDED` lets it come."""
    # Measured at the new rate: a lower one loses some loudness.
    y = resample(prepare(audio, rate, replace(s, gain_db=0.0)), rate, s.rate)
    peak = float(np.abs(y).max())
    if peak <= 0:
        return s

    def level(gain: float) -> float:
        return loudest(round_off(y * 10 ** (gain / 20)), s.rate)

    # In half dB steps, and louder is always louder.
    low = -2 * _MAX_GAIN
    high = int(min(2 * _MAX_GAIN,
                   2 * (_MAX_ROUNDED - 20 * math.log10(peak))))
    while low < high:
        mid = (low + high) // 2
        if level(mid / 2) < TYPICAL_LOUDNESS:
            low = mid + 1
        else:
            high = mid
    return replace(s, gain_db=high / 2)


def _rounded_note(db: float) -> str:
    """What going past full volume does to the sound, or ""."""
    if db < 0.5:
        return ""
    return (f"That is {db:.1f} dB past full volume, so its loudest parts are "
            "rounded off. The cry gets fuller and a bit rougher. If you hear "
            "too much of that, lower the volume under Adjust the sound.")


def _trimmed(audio: np.ndarray, rate: int, s: CrySettings) -> CrySettings:
    """*s* with the silent start and end cut off."""
    a, b = silent_edges(audio, rate)
    return replace(s, trim_start_ms=int(a * 1000 / rate),
                   trim_end_ms=int(b * 1000 / rate))


class ImportOptions(QDialog):
    """What to do to a .wav on its way in. The file itself is not changed."""

    def __init__(self, parent: QWidget, title: str, audio: np.ndarray,
                 info, plain: CrySettings, match: bool,
                 trim: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        cut = _trimmed(audio, info.rate, plain)
        silence = cut.trim_start_ms + cut.trim_end_ms
        gain = _matched(audio, info.rate, plain).gain_db
        v = QVBoxLayout(self)
        self.match = QCheckBox("Match the volume of other cries")
        self.match.setChecked(match)
        v.addWidget(self.match)
        v.addWidget(self._note(
            "Already about as loud as a typical cry." if abs(gain) < 1 else
            f"{'Louder' if gain > 0 else 'Quieter'} by {abs(gain):.1f} dB. "
            "Keeps this cry from standing out as too loud or too quiet. "
            + _rounded_note(gain + 20 * math.log10(
                max(1e-9, float(np.abs(audio).max()))))))
        self.trim = QCheckBox("Cut silence from the start and end")
        self.trim.setChecked(trim)
        v.addWidget(self.trim)
        v.addWidget(self._note(
            f"Removes {silence / 1000:.2f} seconds. Silence takes as much "
            "ROM as sound." if silence else "This sound has none."))
        v.addWidget(self._note(
            "Stereo and sample rate are always converted for you. You can "
            "change all of this afterwards under Adjust the sound, and your "
            ".wav stays as it is.", 0))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Import")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        v.addWidget(buttons)

    @staticmethod
    def _note(text: str, indent: int = 24) -> QLabel:
        w = QLabel(text)
        w.setWordWrap(True)
        w.setMinimumWidth(420)
        w.setContentsMargins(indent, 0, 0, 8)
        return w


def _bytes(n: int) -> str:
    return f"{n:,} bytes"


def _packing(compressed: bool) -> str:
    return "Compressed" if compressed else "Uncompressed"


def _name(species_or_label: str) -> str:
    for p in ("SPECIES_", "Cry_"):
        if species_or_label.startswith(p):
            species_or_label = species_or_label[len(p):]
    return species_or_label.replace("_", " ").title()


class _Versions(QTableWidget):
    """The list of versions, always as wide as the page: spare width is
    shared between the columns, and when there is too little the texts wrap
    onto two lines, so no column ends up out of sight."""

    _ROW, _TALL_ROW, _PAD = 37, 46, 14

    def __init__(self, rows: int, columns: int) -> None:
        super().__init__(rows, columns)
        self._button = QPushButton(_USE_TEXT, self)  # only measured
        self._button.hide()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self.fit()

    def _widths(self, c: int) -> tuple[int, int]:
        """(least, comfortable) width of column *c*."""
        if c == _USE:
            # Room for each text the button can have, whichever it has now.
            fm = self._button.fontMetrics()
            whole = self._button.sizeHint().width() + 6
            return (whole - fm.horizontalAdvance(_USE_TEXT)
                    + fm.horizontalAdvance("Chosen"), whole)
        extra = self._PAD
        texts = [(self.horizontalHeader().fontMetrics(), _COLUMNS[c])]
        for r in range(self.rowCount()):
            item = self.item(r, c)
            if item is not None:
                texts.append((QFontMetrics(item.font()), item.text()))
        return (max(fm.horizontalAdvance(w) for fm, t in texts
                    for w in t.split()) + extra,
                max(fm.horizontalAdvance(t) for fm, t in texts) + extra)

    def fit(self) -> None:
        rows = self.rowCount()
        if not rows:
            return
        sizes = [self._widths(c) for c in range(self.columnCount())]
        least, whole = (sum(w) for w in zip(*sizes))
        frame = 2 * self.frameWidth()
        bar = self.verticalScrollBar().sizeHint().width()
        width = self.width() - frame
        tight = width - bar < whole
        head = self.horizontalHeader()
        line = head.fontMetrics().lineSpacing()
        head_height = line * (2 if tight else 1) + 12
        row = max(self._ROW, 2 * line + 4) if tight else self._ROW
        room = self.height() - frame - head_height
        if room < rows * row:
            width -= bar
        else:
            row = max(row, min(self._TALL_ROW, room // rows))
        self.setMaximumHeight(
            frame + head_height + rows * max(row, self._TALL_ROW))
        head.setFixedHeight(head_height)
        for c, text in enumerate(_COLUMNS):
            self.horizontalHeaderItem(c).setText(
                text.replace(" ", "\n", 1) if tight else text)
        self.verticalHeader().setDefaultSectionSize(row)
        if tight:
            share = max(0.0, (width - least) / max(1, whole - least))
            widths = [int(a + (b - a) * share) for a, b in sizes]
        else:
            each = (width - whole) // (_USE - 1)
            widths = [b + (each if 0 < c < _USE else 0)
                      for c, (_, b) in enumerate(sizes)]
        for c, w in enumerate(widths):
            self.setColumnWidth(c, w)
        for r in range(rows):
            button = self.cellWidget(r, _USE)
            if button is not None and button.text() != "Chosen":
                button.setText("Use" if tight else _USE_TEXT)


class CryTab(QWidget):
    modified = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._project: CryProject | None = None
        self._species = ""
        self._label: str | None = None
        self._edits: dict[str, CryEdit] = {}
        self._loading = False
        self._stale = False
        self._source = b""
        self._source_name = ""
        self._audio: np.ndarray | None = None
        self._info = None
        self._settings = CrySettings()
        self._rows: list[CrySettings] = []
        self._builds: dict[int, object] = {}
        self._now_size = 0
        self._now_version: tuple[bytes, CrySettings] | None = None
        #: Match volume, cut silence: the last import's answers.
        self._import_opts = (True, True)
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(250)
        self._settle.timeout.connect(self._settings_settled)
        self._worker = QTimer(self)
        self._worker.setInterval(0)
        self._worker.timeout.connect(self._build_next)
        self._make_ui()
        self._show_nothing("Select a Pokémon to see its cry.")

    # ── layout ──
    def _make_ui(self) -> None:
        # On a small window the page scrolls instead of crushing the list.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        page = QWidget()
        scroll.setWidget(page)
        v = QVBoxLayout(page)
        v.addWidget(self._make_now_box())

        self._edit_box = QGroupBox("Change it")
        e = QVBoxLayout(self._edit_box)
        e.addWidget(self._text(
            "<b>1. Choose the sound.</b> Keep the one it has, or import your "
            "own .wav. Any ordinary .wav works."))
        self._choose = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        row = FlowLayout()
        self._import_btn = QPushButton("Import .wav…")
        self._import_btn.setToolTip(
            "Stereo becomes mono and the sample rate is converted for you.")
        self._import_btn.clicked.connect(self._on_import)
        self._own_btn = QPushButton()
        self._own_btn.setToolTip(
            "This file carries the Pokémon's name, but the game does not "
            "use it.")
        self._own_btn.clicked.connect(self._on_use_own_file)
        self._play_src = QPushButton("▶ Play before converting")
        self._play_src.setToolTip(
            "Plays the sound you are starting from, at its own sample rate, "
            "with any changes from Adjust the sound.\n"
            "It is only for comparing and is not what goes in the game. To "
            "hear that, use Play at the top or the ▶ buttons in the list.")
        self._play_src.clicked.connect(self._on_play_source)
        self._adjust_btn = QPushButton()
        self._adjust_btn.setCheckable(True)
        self._adjust_btn.setToolTip(
            "Volume, trimming, fading and hiss removal. All optional.")
        self._adjust_btn.toggled.connect(self._on_adjust_toggled)
        self._src_lbl = self._text()
        for w in (self._import_btn, self._own_btn, self._play_src,
                  self._adjust_btn):
            row.addWidget(w)
        self._choose.addLayout(row)
        self._choose.addWidget(self._src_lbl, 1)
        e.addLayout(self._choose)
        self._kept_lbl = self._text()
        self._kept_lbl.setToolTip(
            "Kept copies are never built into the game. If you delete one, "
            "that cry can only start from its converted file.")
        e.addWidget(self._kept_lbl)
        self._adjust = QWidget()
        self._adjust.setLayout(self._make_settings())
        self._adjust.setVisible(False)
        e.addWidget(self._adjust)

        e.addWidget(self._text(
            "<b>2. Pick a version.</b> Every version is made from the sound "
            "in step 1, not from the last one you saved. Press ▶ to hear each "
            "one as the game "
            "will play it, then use the smallest that sounds good to you. A "
            "higher sample rate is brighter but bigger. Compressed takes "
            "about half the room but adds some noise."))
        # The list grows first; what it cannot use goes to the bottom.
        e.addWidget(self._make_table(), 1000)
        row = QHBoxLayout()
        self._step_lbl = self._text()
        # Room for two lines, so choosing a version never moves the list.
        self._step_lbl.setMinimumHeight(
            2 * self._step_lbl.fontMetrics().lineSpacing() + 2)
        self._undo_btn = QPushButton("Undo changes")
        self._undo_btn.setToolTip("Forget the unsaved changes to this cry.")
        self._undo_btn.clicked.connect(self._on_undo)
        row.addWidget(self._step_lbl, 1)
        row.addWidget(self._undo_btn)
        e.addLayout(row)
        self._note_lbl = self._text()
        self._note_lbl.setStyleSheet("color: #ffb74d;")
        e.addWidget(self._note_lbl)
        e.addStretch(1)
        v.addWidget(self._edit_box, 1)
        self._total_lbl = self._text()
        v.addWidget(self._total_lbl)
        install_scroll_guard_recursive(self)

    @staticmethod
    def _text(text: str = "") -> QLabel:
        w = QLabel(text)
        w.setWordWrap(True)
        return w

    def _make_now_box(self) -> QGroupBox:
        box = QGroupBox("In the game now")
        box.setStyleSheet(_CLEAN_SS)
        across = QHBoxLayout(box)
        across.setSpacing(14)
        self._sprite = QPixmap()
        self._sprite_lbl = QLabel()
        self._sprite_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sprite_lbl.setVisible(False)
        across.addWidget(self._sprite_lbl)
        g = QVBoxLayout()
        across.addLayout(g, 1)
        g.addStretch(1)
        self._intro_lbl = self._text()
        g.addWidget(self._intro_lbl)
        origin = QHBoxLayout()
        self._badge = QLabel()
        self._origin_lbl = self._text()
        self._badge.setToolTip(
            "FireRed's own sound files carry a small tag that sound editors "
            "and this tab do not write. A cry file without it has been "
            "replaced or edited.")
        origin.addWidget(self._badge)
        origin.addWidget(self._origin_lbl, 1)
        g.addLayout(origin)
        row = FlowLayout(spacing=18, spread=True)
        self._play_now = QPushButton("▶ Play")
        self._play_now.setToolTip("Plays the saved cry file your game is built from, the way the "
            "game plays it. Unsaved changes are not in it.")
        self._play_now.clicked.connect(self._on_play_now)
        row.addWidget(self._play_now)
        self._facts: dict[str, QLabel] = {}
        for name, tip in (
                ("Sample rate", "How many sound samples the game has for "
                                "each second of this cry."),
                ("Stored as", "Compressed takes about half the room but adds "
                              "some noise."),
                ("ROM size", "Room this cry takes in the finished game."),
                ("Length", "How long the cry lasts."),
                ("Loudness", "How loud the saved cry seems in the game next "
                             "to stock FireRed cries. Ears hardly pick up "
                             "deep sounds, so a deep cry can seem quiet at "
                             "full volume.")):
            fact = QWidget()
            column = QVBoxLayout(fact)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            caption, value = QLabel(name), QLabel()
            value.setStyleSheet("font-weight: bold;")
            for w in (caption, value):
                w.setToolTip(tip)
                column.addWidget(w)
            row.addWidget(fact)
            self._facts[name] = value
        g.addLayout(row)
        self._now_lbl = self._text()
        g.addWidget(self._now_lbl)
        self._warn_lbl = self._text()
        self._warn_lbl.setStyleSheet("color: #ffb74d;")
        g.addWidget(self._warn_lbl)
        g.addStretch(1)
        return box

    def show_sprite(self, sprite: QPixmap | None) -> None:
        """The front sprite the Info tab shows, in the colors it shows."""
        art = sprite or QPixmap()
        if not art.isNull():
            # Without the empty margin most sprites have around them.
            art = art.copy(QRegion(art.mask()).boundingRect()
                           if art.hasAlphaChannel() else art.rect())
        self._sprite = art
        self._fit_to_window()

    def _fit_to_window(self) -> None:
        self._choose.setDirection(
            QBoxLayout.Direction.LeftToRight if self.width() >= 900
            else QBoxLayout.Direction.TopToBottom)
        art = self._sprite
        self._sprite_lbl.setVisible(not art.isNull())
        if art.isNull():
            return
        side = 96 if self.height() < 800 or self.width() < 620 else 128
        self._sprite_lbl.setFixedSize(side, side)
        # Whole steps only, so every pixel of the art stays square.
        times = max(1, side // max(art.width(), art.height()))
        self._sprite_lbl.setPixmap(art.scaled(art.size() * times))

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._fit_to_window()

    def _make_settings(self) -> FlowLayout:
        flow = FlowLayout(spacing=10)
        self._gain = QDoubleSpinBox()
        self._gain.setRange(-_MAX_GAIN, _MAX_GAIN)
        self._gain.setSingleStep(0.5)
        self._gain.setDecimals(1)
        self._gain.setSuffix(" dB")
        self._trim_a, self._trim_b = self._ms(), self._ms()
        self._fade = self._ms()
        self._soften = QSpinBox()
        self._soften.setRange(0, 6000)
        self._soften.setSingleStep(250)
        self._soften.setSuffix(" Hz")
        self._soften.setSpecialValueText("Off")
        self._soften.setToolTip(
            "Removes sounds above this pitch. Less hiss compresses with less "
            "noise, but the cry gets duller.")
        for text, w in (
                ("Volume", self._gain), ("Cut from start", self._trim_a),
                ("Cut from end", self._trim_b), ("Fade out", self._fade),
                ("Remove hiss above", self._soften)):
            pair = QWidget()
            column = QVBoxLayout(pair)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(QLabel(text))
            column.addWidget(w)
            flow.addWidget(pair)
            w.valueChanged.connect(self._on_setting)
        self._loud_btn = QPushButton("Match typical loudness")
        self._loud_btn.setToolTip(
            "Sets the volume so the version you chose seems about as loud as "
            "a stock FireRed cry. Deep cries need more than others, because "
            "ears hardly pick up deep sounds.")
        self._loud_btn.clicked.connect(self._on_match_loudness)
        self._trim_btn = QPushButton("Trim silence")
        self._trim_btn.setToolTip("Cuts the silent start and end. Silence "
                                  "takes as much ROM as sound.")
        self._trim_btn.clicked.connect(self._on_trim)
        flow.addWidget(self._loud_btn)
        flow.addWidget(self._trim_btn)
        return flow

    def _make_table(self) -> _Versions:
        t = self._table = _Versions(0, len(_COLUMNS))
        t.setHorizontalHeaderLabels(_COLUMNS)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        t.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        t.setMinimumHeight(190)
        for h in (t.horizontalHeader(), t.verticalHeader()):
            h.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
            h.setMinimumSectionSize(20)
        for c, tip in (
                (1, "How many samples per second are kept. Lower is smaller "
                    "and duller."),
                (2, "Compressed takes about half the room but adds noise to "
                    "hissy or sharp sounds."),
                (3, "Room this cry takes in the finished game."),
                (4, "Bigger or smaller than the cry in the game now."),
                (5, "Hiss and crackle added by storing it this way."),
                (6, "How much of the cry's high, crisp sound is left.")):
            t.horizontalHeaderItem(c).setToolTip(tip)
        return t

    @staticmethod
    def _ms() -> QSpinBox:
        w = QSpinBox()
        w.setRange(0, 60000)
        w.setSingleStep(10)
        w.setSuffix(" ms")
        return w

    # ── called by the main window ──
    def load(self, root: str, keep_edits: bool = False) -> None:
        """Read the project again and forget every unsaved change, unless
        *keep_edits* (a reload after a save that could not write them)."""
        self._settle.stop()
        self._worker.stop()
        if not keep_edits:
            self._edits.clear()
        self._project = CryProject(root) if root else None
        self._show_nothing("Select a Pokémon to see its cry.")
        if self._species:
            self.load_species(self._species)

    def load_species(self, species: str) -> None:
        self._flush_settings()
        self._species = species or ""
        self._stale = True
        if self.isVisible():
            self._show_species()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if self._stale:
            self._show_species()

    def has_unsaved_changes(self) -> bool:
        self._flush_settings()
        return bool(self._edits)

    def flush_to_disk(self) -> tuple[int, list[str]]:
        """Save every changed cry. A cry that fails keeps its change."""
        self._flush_settings()
        if not self._edits or self._project is None:
            return 0, []
        done, problems = self._project.save(list(self._edits.values()))
        for e in done:
            self._edits.pop(e.label, None)
        self._stale = True
        if self.isVisible():
            self._show_species()
        return len(done), problems

    # ── showing a species ──
    def _show_nothing(self, text: str) -> None:
        self._worker.stop()
        self._label = None
        self._audio = None
        self._rows, self._builds = [], {}
        self._table.setRowCount(0)
        self._intro_lbl.setText(text)
        self._show_origin(None)
        for w in (self._now_lbl, self._warn_lbl, self._src_lbl,
                  self._kept_lbl, self._note_lbl, self._total_lbl, *self._facts.values()):
            w.setText("")
        self._warn_lbl.setVisible(False)
        self._show_settings(CrySettings())
        self._play_now.setEnabled(False)
        self._edit_box.setEnabled(False)
        self._own_btn.setVisible(False)

    def _show_species(self) -> None:
        self._stale = False
        self._settle.stop()
        p = self._project
        if p is None or not self._species:
            self._show_nothing("Select a Pokémon to see its cry.")
            return
        if p.unsupported:
            self._show_nothing(p.unsupported)
            return
        link = p.link(self._species)
        me = _name(self._species)
        self._show_nothing(
            f"This is the sound {me} makes in the game. Here you can hear "
            "it, replace it, or make it take less room.")
        warnings = self._link_warnings(link)
        # Only ever this species' own cry: another one's is edited on its
        # own page.
        if link.own is None:
            self._now_lbl.setText("No cry of its own.")
        else:
            self._describe_now(link.own, warnings)
            self._label = link.own
            self._edit_box.setEnabled(True)
            self._start_editing()
            own = p.unused_own_wav(self._species)
            self._own_btn.setVisible(bool(own))
            if own:
                self._own_btn.setText(f"Use {os.path.basename(own)}")
        self._warn_lbl.setText("\n".join(warnings))
        self._warn_lbl.setVisible(bool(warnings))
        self._show_total()

    def _link_warnings(self, link) -> list[str]:
        p, out = self._project, []
        me = _name(self._species)
        if link.own is None:
            base = p.form_of.get(self._species)
            if link.placeholder:
                out.append(
                    f"The game plays a placeholder sound ({link.played}) for "
                    f"{me}, not a Pokémon's cry.")
            elif link.played and base and link.played == p.link(base).played:
                out.append(
                    f"{me} is a form of {_name(base)} and uses the same cry. "
                    f"To hear or change it, open {_name(base)}'s Cry tab.")
            elif link.played:
                out.append(
                    f"The game uses {_name(link.played)}'s cry for {me}, so "
                    "there is nothing to change here.")
            else:
                out.append(
                    f"No cry named after {me} was found. If it was just "
                    "added or renamed, save first.")
            return out
        if link.problem == "unknown":
            out.append("This project's code for picking cries could not be "
                       f"followed. The cry shown is the one named after {me}.")
        elif link.played != link.own:
            plays = (f"plays {_name(link.played)}'s cry" if link.played
                     else "plays no proper cry")
            out.append(
                f"The game {plays} for {me}, because its code picks the wrong "
                f"cry (SpeciesToCryId in src/pokemon.c). Changes here go to "
                f"{me}'s own cry. It will not be heard until that code is "
                "corrected.")
        elif link.shared_with:
            names = ", ".join(_name(s) for s in link.shared_with[:4])
            more = len(link.shared_with) - 4
            out.append(f"Also played by {names}"
                       + (f" and {more} more" if more > 0 else "") + ".")
        stem = os.path.basename(p.wav_rel(link.own))[:-4]
        if p.stem(link.own, self._species) != stem:
            out.append(
                f"This cry uses {stem}.wav, which belongs to something else. "
                f"Saving a change gives {me} its own file and leaves "
                f"{stem}.wav alone.")
        if p.silent(link.own):
            out.append("This cry's table entry does not match how its sound "
                       "is stored, so the game plays it wrong or not at all. "
                       "Saving a change corrects that.")
        return out

    def _show_origin(self, info, label: str = "") -> None:
        """The badge, and what it means in words."""
        for w in (self._badge, self._origin_lbl):
            w.setVisible(info is not None)
        if info is None:
            return
        if info.stock:
            text = "FireRed's own sound, unchanged."
        else:
            try:
                from_stock = read_wav(self._project.saved_source(
                    label, self._species)[0])[1].stock
            except (OSError, CryAudioError):
                from_stock = False
            text = ("Made from FireRed's own sound." if from_stock
                    else "Not one of FireRed's own sounds.")
            same = self._project.same_sound(label)
            if same:
                text += (f" {same} other cr{'y has' if same == 1 else 'ies have'}"
                         " this exact same sound.")
        name, color = _STOCK if info.stock else _MODIFIED
        self._badge.setText(name)
        self._badge.setStyleSheet(
            f"background: {color}; color: white; font-weight: bold;"
            " border-radius: 4px; padding: 2px 8px;")
        self._origin_lbl.setText(text)

    def _describe_now(self, label: str, warnings: list[str]) -> None:
        p = self._project
        self._now_size = p.size(label)
        rel = p.wav_rel(label)
        built = p.last_build(label)
        try:
            with open(p.path(rel), "rb") as fh:
                _, info = read_wav(fh.read())
        except (OSError, CryAudioError) as e:
            reason = (str(e) if isinstance(e, CryAudioError)
                      else "The file is missing.")
            self._now_lbl.setText(f"File: {rel}. {reason}")
            return
        self._show_origin(info, label)
        packed = p.compressed(label)
        rate = info.rate
        if built and built.current:
            rate, packed = built.rate, built.compressed
            self._now_size = built.size
            state = "This is how your last build stored it."
        elif built:
            state = ("Saved, but not built yet. Build the game to put it in. "
                     f"Your last build still has {built.rate:,} Hz, "
                     f"{_packing(built.compressed).lower()}, "
                     f"{_bytes(built.size)}.")
        else:
            state = "Not built yet. Build the game to put it in."
        for name, value in (
                ("Sample rate", f"{rate:,} Hz"),
                ("Stored as", _packing(packed)),
                ("ROM size", _bytes(self._now_size)),
                ("Length", f"{info.seconds:.2f} seconds"),
                ("Loudness", "Silent" if p.silent(label) else loud_words(
                    loudest(p.game_preview(label), p.engine.rate),
                    TYPICAL_LOUDNESS))):
            self._facts[name].setText(value)
        self._now_lbl.setText(f"{state} File: {rel}")
        self._play_now.setEnabled(not p.silent(label))
        if rate > p.engine.rate:
            warnings.append(f"The game plays all sound at {p.engine.rate:,} "
                            "Hz. A higher sample rate than that takes up ROM "
                            "without sounding better.")
        limit = p.engine.max_seconds
        if info.seconds > limit + 0.02:
            warnings.append(f"The game stops a cry after {limit:.1f} seconds. "
                            "The rest takes up ROM and is never heard.")

    def _start_editing(self) -> None:
        """Fill the edit area from the unsaved change or the saved source."""
        edit = self._edits.get(self._label)
        note = ""
        settings = CrySettings()
        self._now_version = None
        p = self._project
        try:
            blob, name, kept, note = p.saved_source(self._label, self._species)
            rate = read_wav(blob)[1].rate
            now = kept or CrySettings(rate=rate,
                                      compressed=p.compressed(self._label))
            self._now_version = (blob, now)
            settings = CrySettings(**{
                **vars(now), "rate": min(now.rate, p.engine.rate)})
        except (OSError, CryAudioError) as e:
            _log.info("no usable source for %s: %s", self._label, e)
            blob = name = None
        if edit:
            blob, name, settings, note = (edit.source, edit.source_name,
                                          edit.settings, "")
        if blob is None:
            self._audio = None
            self._src_lbl.setText("No sound yet. Import a .wav to start.")
            self._kept_lbl.setText("")
        else:
            self._set_source(blob, name)
        self._note_lbl.setText(note)
        self._show_settings(settings)
        self._fill_table()

    def _set_source(self, blob: bytes, name: str) -> None:
        self._audio, self._info = read_wav(blob)
        self._source, self._source_name = blob, name
        kept = self._project.kept_original(self._label, blob)
        if kept:
            text = (f"Your original is kept in {kept} ({_bytes(len(blob))} on "
                    "your disk, none in the game), so you can go smaller now "
                    "and bigger again later.")
        else:
            text = (f"Saving a change also keeps a copy of this sound in "
                    f"{SOURCES}/ ({_bytes(len(blob))} on your disk, none in "
                    "the game), so you can go smaller now and bigger again "
                    "later.")
        self._kept_lbl.setText(text)

    def _describe_source(self, s: CrySettings) -> None:
        i = self._info
        ways = {1: "mono", 2: "stereo, mixed to mono"}.get(
            i.channels, f"{i.channels} channels, mixed to mono")
        text = (f"Starting from {self._source_name}: {i.rate:,} Hz, {ways}, "
                f"{i.seconds:.2f} seconds")
        if s.gain_db:
            text += f", volume {s.gain_db:+.1f} dB"
        if s.trim_start_ms or s.trim_end_ms:
            text += (f", {(s.trim_start_ms + s.trim_end_ms) / 1000:.2f} "
                     "seconds cut")
        try:
            level = loudest(round_off(prepare(self._audio, i.rate, s)),
                            i.rate)
        except CryAudioError:
            level = TYPICAL_LOUDNESS
        if level < 0.6 * TYPICAL_LOUDNESS:
            text += (". Much quieter than a stock cry: try Match typical "
                     "loudness under Adjust the sound")
        self._src_lbl.setText(text)

    def _show_settings(self, s: CrySettings) -> None:
        self._settings = s
        on = self._audio is not None
        if on:
            self._describe_source(s)
        self._loading = True
        try:
            for w, value in ((self._gain, s.gain_db),
                             (self._trim_a, s.trim_start_ms),
                             (self._trim_b, s.trim_end_ms),
                             (self._fade, s.fade_out_ms),
                             (self._soften, s.soften_hz)):
                w.setValue(value)
                w.setEnabled(on)
        finally:
            self._loading = False
        for w in (self._loud_btn, self._trim_btn, self._play_src):
            w.setEnabled(on)
        dirty = self._label in self._edits
        self._undo_btn.setEnabled(dirty)
        self._adjust_btn.setEnabled(on)
        self._label_adjust_button()
        if not on:
            step = ""
        elif dirty:
            step = (f"<b>3. Save, then build the game.</b> You chose "
                    f"{s.rate:,} Hz, {_packing(s.compressed).lower()}, "
                    f"{_bytes(self._edits[self._label].built.size)}. Saving "
                    "replaces the .wav your game is built from with it.")
        else:
            step = ("<b>3. Save, then build the game.</b> Nothing has been "
                    "changed yet.")
        self._step_lbl.setText(step)
        self._edit_box.setStyleSheet(_DIRTY_SS if dirty else _CLEAN_SS)

    def _label_adjust_button(self) -> None:
        plain = CrySettings(rate=self._settings.rate,
                            compressed=self._settings.compressed)
        self._adjust_btn.setText(
            ("▾ " if self._adjust_btn.isChecked() else "▸ ")
            + "Adjust the sound"
            + (" (in use)" if self._settings != plain else ""))

    def _on_adjust_toggled(self, on: bool) -> None:
        self._adjust.setVisible(on)
        self._label_adjust_button()

    # ── the list of versions ──
    def _fill_table(self) -> None:
        self._worker.stop()
        self._builds = {}
        self._rows = []
        if self._audio is None:
            self._table.setRowCount(0)
            return
        top = self._project.engine.rate
        useful = min(top, self._info.rate)
        rates = {r for r in (top, 10512, 8000, top // 2, top * 2 // 5)
                 if r <= useful} | {useful, self._settings.rate}
        if self._now_version and self._now_version[0] == self._source:
            rates.add(self._now_version[1].rate)
        self._rows = [self._with(rate=r, compressed=c)
                      for r in sorted(rates, reverse=True)
                      for c in (False, True)]
        t = self._table
        t.setRowCount(len(self._rows))
        for i, s in enumerate(self._rows):
            play = QPushButton("▶")
            play.setFixedWidth(34)
            play.clicked.connect(lambda _=False, n=i: self._on_play_row(n))
            use = QPushButton(_USE_TEXT)
            use.clicked.connect(lambda _=False, n=i: self._on_use_row(n))
            for c, button in ((0, play), (_USE, use)):
                # A list scrolls to whichever button takes the focus, which
                # slid other rows under the mouse on every click.
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setEnabled(False)
                t.setCellWidget(i, c, button)
            texts = (f"{s.rate:,} Hz",
                     _packing(s.compressed),
                     "…", "", "", "")
            for c, text in enumerate(texts, 1):
                t.setItem(i, c, QTableWidgetItem(text))
        self._mark_chosen()
        self._worker.start()

    def _with(self, **changes) -> CrySettings:
        return CrySettings(**{**vars(self._settings), **changes})

    def _build_next(self) -> None:
        """Work out one version per pass, so the window stays responsive."""
        i = len(self._builds)
        if i >= len(self._rows) or self._audio is None:
            self._worker.stop()
            return
        try:
            b = build(self._audio, self._info.rate, self._rows[i],
                      self._project.engine)
        except CryAudioError as e:
            self._worker.stop()
            self._note_lbl.setText(str(e))
            return
        self._builds[i] = b
        change = b.size - self._now_size
        if self._now_version == (self._source, self._rows[i]):
            built = self._project.last_build(self._label)
            compared = ("In the game now" if built and built.current
                        else "Saved, not built")
        elif change:
            compared = f"{abs(change):,} {'bigger' if change > 0 else 'smaller'}"
        else:
            compared = "Same size"
        for c, text in ((3, _bytes(b.size)), (4, compared),
                        (5, noise_words(b.noise_db)),
                        (6, f"{bright_words(b.highs)} "
                            f"({round(b.highs * 100)}%)")):
            self._table.item(i, c).setText(text)
        self._table.item(i, 5).setToolTip(
            f"The noise is {b.noise_db:.0f} dB below the cry.")
        if compared in ("In the game now", "Saved, not built"):
            for c in range(1, _USE):
                item = self._table.item(i, c)
                font = item.font()
                font.setBold(True)
                item.setFont(font)
        self._table.fit()
        for c in (0, _USE):
            self._table.cellWidget(i, c).setEnabled(True)
        if i == 0:
            notes = []
            if b.rounded_db >= 0.5:
                notes.append(_rounded_note(b.rounded_db))
            if b.cut_off > 0.02:
                notes.append(f"The last {b.cut_off:.2f} seconds are never "
                             "played. Cut them from the end to save ROM.")
            if notes:
                self._note_lbl.setText(" ".join(notes))

    def _mark_chosen(self) -> None:
        edit = self._edits.get(self._label)
        for i, s in enumerate(self._rows):
            chosen = edit is not None and edit.settings == s
            self._table.cellWidget(i, _USE).setText(
                "Chosen" if chosen else _USE_TEXT)
            for c in range(1, _USE):
                item = self._table.item(i, c)
                item.setData(Qt.ItemDataRole.BackgroundRole,
                             _AMBER if chosen else None)
                item.setData(Qt.ItemDataRole.ForegroundRole,
                             QColor("#ffb74d") if chosen else None)
        self._table.fit()

    def _show_total(self) -> None:
        p = self._project
        total = p.total_size()
        text = f"All cries: {_bytes(total)} of ROM"
        if self._edits:
            change = sum(e.built.size - p.size(e.label)
                         for e in self._edits.values())
            text += f", {total + change:,} after saving"
        count, size = p.kept_total()
        if count:
            text += (f". Kept in {SOURCES}/: {count} "
                     f"{'sound' if count == 1 else 'sounds'}, {_bytes(size)} "
                     "on your disk, none in the game")
        self._total_lbl.setText(text)

    # ── user actions ──
    def _stage(self, settings: CrySettings, built=None) -> bool:
        """Make *settings* this cry's unsaved change."""
        try:
            built = built or build(self._audio, self._info.rate, settings,
                                   self._project.engine)
        except CryAudioError as e:
            self._note_lbl.setText(str(e))
            return False
        self._note_lbl.setText("")
        self._edits[self._label] = CryEdit(
            self._label, self._species, self._source, self._source_name,
            settings, built)
        self._show_settings(settings)
        self._show_total()
        self.modified.emit()
        return True

    def _on_import(self) -> None:
        path = pfd.get_open_file_name(
            self, f"Import a cry for {_name(self._species)}", "cry_wav",
            "Wave sound (*.wav)")
        if path:
            self._import_with_options(path)

    def _on_use_own_file(self) -> None:
        rel = self._project.unused_own_wav(self._species)
        if rel:
            self._import_with_options(self._project.path(rel))

    def _import_with_options(self, path: str) -> None:
        try:
            with open(path, "rb") as fh:
                audio, info = read_wav(fh.read())
        except (OSError, CryAudioError):
            self.import_file(path)  # says what is wrong with the file
            return
        ask = ImportOptions(
            self, f"Import {os.path.basename(path)} for "
                  f"{_name(self._species)}", audio, info,
            CrySettings(rate=min(info.rate, self._project.engine.rate)),
            *self._import_opts)
        if ask.exec() == QDialog.DialogCode.Accepted:
            self._import_opts = (ask.match.isChecked(), ask.trim.isChecked())
            self.import_file(path, *self._import_opts)

    def import_file(self, path: str, match_volume: bool = False,
                    trim: bool = False) -> bool:
        if self._label is None:
            return False
        self._settle.stop()
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
            self._set_source(blob, os.path.basename(path))
        except (OSError, CryAudioError) as e:
            QMessageBox.warning(
                self, "Import cry",
                f"{os.path.basename(path)} was not imported.\n\n{e}")
            return False
        s = CrySettings(rate=min(self._info.rate, self._project.engine.rate))
        if trim:
            s = _trimmed(self._audio, self._info.rate, s)
        if match_volume:
            s = _matched(self._audio, self._info.rate, s)
        ok = self._stage(s)
        self._fill_table()
        return ok

    def _on_undo(self) -> None:
        self._settle.stop()
        self._edits.pop(self._label, None)
        self._start_editing()
        self._show_total()

    def _on_setting(self) -> None:
        if not self._loading and self._audio is not None:
            self._settle.start()

    def _flush_settings(self) -> None:
        """Take in a number typed a moment ago before moving on."""
        if self._settle.isActive():
            self._settle.stop()
            self._settings_settled()

    def _settings_settled(self) -> None:
        new = self._with(
            gain_db=self._gain.value(), trim_start_ms=self._trim_a.value(),
            trim_end_ms=self._trim_b.value(), fade_out_ms=self._fade.value(),
            soften_hz=self._soften.value())
        if new != self._settings and self._stage(new):
            self._fill_table()

    def _on_match_loudness(self) -> None:
        self._flush_settings()
        self._gain.setValue(_matched(self._audio, self._info.rate,
                                     self._settings).gain_db)

    def _on_trim(self) -> None:
        s = _trimmed(self._audio, self._info.rate, self._settings)
        self._trim_a.setValue(s.trim_start_ms)
        self._trim_b.setValue(s.trim_end_ms)

    def _on_use_row(self, i: int) -> None:
        self._flush_settings()
        if i in self._builds and self._stage(self._rows[i], self._builds[i]):
            self._mark_chosen()

    # ── listening ──
    @staticmethod
    def _play(blob: bytes) -> None:
        from ui.audio_player import get_audio_player
        get_audio_player().play_wav_bytes(blob)

    def _on_play_now(self) -> None:
        try:
            sound = self._project.game_preview(self._label)
        except (OSError, CryAudioError) as e:
            QMessageBox.warning(self, "Play cry", str(e))
            return
        self._play(for_listening(sound, self._project.engine))

    def _on_play_source(self) -> None:
        self._flush_settings()
        try:
            y = round_off(prepare(self._audio, self._info.rate,
                                  self._settings))
        except CryAudioError as e:
            self._note_lbl.setText(str(e))
            return
        rate = self._info.rate
        if rate < _PLAY_RATE:
            y, rate = resample(y, rate, _PLAY_RATE), _PLAY_RATE
        # As loud as the versions below, so the two can be compared.
        self._play(wav_from_float(y * self._project.engine.scale, rate))

    def _on_play_row(self, i: int) -> None:
        b = self._builds.get(i)
        if b is not None:
            self._play(for_listening(b.preview, self._project.engine))
