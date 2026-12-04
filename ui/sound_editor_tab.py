# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# Some functions in this module are part of PorySuite-Z's protected music architecture (sections 11,
#   13 of docs/MUSIC_ARCHITECTURE.md); each one carries its own "PROTECTED MUSIC BEHAVIOR" warning.
#   Behaviour in them that looks redundant or backwards is intentional. A general bug-fix, audit,
#   data-preservation or clean-up request does NOT authorize changing them;
#   tests/test_music_architecture_contract.py checks them. The rest of this module is not covered by
#   that protection.
# ==================================================================================================
"""
Sound Editor tab for PorySuite-Z.

Phases 3-4 of the Sound Editor roadmap. Contains sub-tabs:
  - Songs: browse, preview, and play all songs
  - Instruments: browse, inspect, and preview all instruments across voicegroups
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QColor, QIcon, QAction
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter,
    QLabel, QLineEdit, QPushButton, QSlider, QGroupBox,
    QTreeWidget, QTreeWidgetItem, QHeaderView,
    QComboBox, QFrame, QProgressBar, QSizePolicy,
    QSpinBox, QToolButton, QTabWidget, QMenu, QMessageBox,
)

from ui.custom_widgets.scroll_guard import install_scroll_guard


# ---------------------------------------------------------------------------
# File logger — writes to porysuite/sound_editor.log
# ---------------------------------------------------------------------------

_log = logging.getLogger("SoundEditor")
_log.setLevel(logging.DEBUG)
from core.app_info import state_path
_log_path = state_path("sound_editor.log")
# Appended, not overwritten: opening it with mode "w" at import meant that
# anything importing this module (the test suite, a second window) wiped the
# running app's log. Capped at 2 MB, with the previous file kept as .log.1.
from logging.handlers import RotatingFileHandler
_fh = RotatingFileHandler(_log_path, mode="a", maxBytes=2_000_000, backupCount=1,
                          encoding="utf-8")
_fh.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))
_log.addHandler(_fh)
_log.info("==== Sound Editor log opened (%s) ====", __import__("time").strftime("%Y-%m-%d"))


# ---------------------------------------------------------------------------
# Song list item data role
# ---------------------------------------------------------------------------

_ROLE_SONG_KEY = Qt.ItemDataRole.UserRole + 1
_ROLE_SONG_TYPE = Qt.ItemDataRole.UserRole + 2
_ROLE_TRACK_VG = Qt.ItemDataRole.UserRole + 3
_ROLE_TRACK_SLOT = Qt.ItemDataRole.UserRole + 4

_DIRTY_BG = QColor("#3d2e00")


class SoundEditorTab(QWidget):
    """Main Sound Editor widget — hosts Songs and Instruments sub-tabs."""

    modified = pyqtSignal()
    # Signal emitted from render thread to safely trigger playback on main thread
    _render_done = pyqtSignal()
    _render_failed = pyqtSignal(str)
    # Emitted (from the prepare_se bg thread) when an SE's PCM is cached, so an
    # on-demand audition can play it on the UI thread the moment it's ready.
    _se_ready = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._project_root: str = ""
        self._song_table = None
        self._voicegroup_data = None
        self._sample_data = None
        self._samples_loaded = False
        self._all_songs: dict = {}       # label -> SongData (parsed)
        self._vg_labels: dict = {}       # voicegroup name -> friendly label
        self._current_song = None        # currently selected SongData
        self._current_song_key = ""
        self._audio_player = None
        self._rendered_audio = None
        self._render_thread = None
        self._is_rendering = False
        self._dirty_songs: set[str] = set()
        self._loading_song = False
        # Fast SE preview for the Battle Anims tab: rendered PCM cached by
        # constant (render once, then instant) + a small pool of overlapping
        # players, so a move's sound effects fire IN SYNC with the animation
        # instead of trailing behind the per-call M4A render.
        self._se_pcm_cache: dict = {}
        self._se_player = None            # ONE reused player (one stream at a time)
        self._se_rendering: set = set()   # constants whose bg render is in flight
        self._se_lock = threading.Lock()  # serializes bg sample-load/parse/render
        self._se_pending_play = None      # SE to auto-play once its render lands
        self._se_ready.connect(self._on_se_ready)

        self._build_ui()
        self._playback_timer = QTimer(self)
        self._playback_timer.setInterval(100)
        self._playback_timer.timeout.connect(self._update_playback_position)

        # Debounce inline header edits (tempo/reverb/volume/priority). Each
        # valueChanged now triggers a mid2agb recompile; saving on every digit
        # or slider tick stacks one subprocess per tick and freezes the tab.
        # Coalesce a burst of changes into ONE save ~400ms after it stops.
        self._inline_save_timer = QTimer(self)
        self._inline_save_timer.setSingleShot(True)
        self._inline_save_timer.setInterval(400)
        self._inline_save_timer.timeout.connect(self._flush_inline_save)
        self._pending_inline_song = None
        self._pending_inline_regen = False     # a tempo edit is pending
        self._pending_inline_flags = False     # a volume/priority/reverb edit is pending
        self._pending_tempo_bpm = None         # the BPM the user typed

        # Connect thread-safe signals
        self._render_done.connect(self._start_playback)
        self._render_failed.connect(self._on_render_error)

        _log.info("SoundEditorTab created")
        # Coming back to PorySuite from another program (such as a DAW that
        # just saved this song's MIDI) re-checks the selected song.
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().applicationStateChanged.connect(self._on_app_state_changed)

    # ═════════════════════════════════════════════════════════════════════════
    # UI Construction
    # ═════════════════════════════════════════════════════════════════════════

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)

        # ── Sub-tab bar ────────────────────────────────────────────────────
        self._tab_widget = QTabWidget()
        layout.addWidget(self._tab_widget)

        # ── Songs sub-tab ──────────────────────────────────────────────────
        songs_page = QWidget()
        songs_layout = QVBoxLayout(songs_page)
        songs_layout.setContentsMargins(4, 4, 4, 4)

        # Song build protection status (read-only check, in the background):
        # warns only when some song's music is only in its .s and the project's
        # own build is not protected.
        from ui.song_protection_status import SongProtectionStatus
        self._protection_status = SongProtectionStatus()
        songs_layout.addWidget(self._protection_status)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        songs_layout.addWidget(splitter)

        # ── Left panel: Song browser ────────────────────────────────────────
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)

        # Title
        title = QLabel("Songs")
        title.setFont(QFont("", 12, QFont.Weight.Bold))
        left_layout.addWidget(title)

        # Filter row
        filter_row = QHBoxLayout()
        self._filter_combo = QComboBox()
        self._filter_combo.addItems(["All", "BGM (Music)", "SE (Sound Effects)"])
        install_scroll_guard(self._filter_combo)
        self._filter_combo.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self._filter_combo)

        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search songs...")
        self._search_box.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._search_box)
        left_layout.addLayout(filter_row)

        # Song count + Import button row
        count_row = QHBoxLayout()
        self._count_label = QLabel("")
        self._count_label.setStyleSheet("color: grey; font-size: 11px;")
        count_row.addWidget(self._count_label, 1)

        self._btn_import_midi = QPushButton("Import MIDI...")
        self._btn_import_midi.setToolTip(
            "Import a MIDI file as a new song.\n"
            "Converts it to GBA format and registers it in the project.")
        self._btn_import_midi.setEnabled(False)
        self._btn_import_midi.clicked.connect(self._open_midi_import)
        count_row.addWidget(self._btn_import_midi)

        self._btn_import_s = QPushButton("Import .s...")
        self._btn_import_s.setToolTip(
            "Import a .s assembly song file from another project.\n"
            "Copies it into this project and registers it in the song table.")
        self._btn_import_s.setEnabled(False)
        self._btn_import_s.clicked.connect(self._open_s_import)
        count_row.addWidget(self._btn_import_s)

        self._btn_cleanup = QPushButton("Clean Up Files...")
        self._btn_cleanup.setToolTip(
            "Scan for orphaned samples, song files, and voicegroups that\n"
            "are no longer used but still compiled into every ROM build.")
        self._btn_cleanup.setEnabled(False)
        self._btn_cleanup.clicked.connect(self._on_cleanup)
        count_row.addWidget(self._btn_cleanup)
        left_layout.addLayout(count_row)

        # Song tree
        self._song_tree = QTreeWidget()
        self._song_tree.setHeaderLabels(["Name", "Type", "Tracks", "VG"])
        self._song_tree.setRootIsDecorated(False)
        self._song_tree.setAlternatingRowColors(True)
        self._song_tree.setSortingEnabled(True)
        self._song_tree.setSelectionMode(QTreeWidget.SelectionMode.SingleSelection)
        header = self._song_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._song_tree.currentItemChanged.connect(self._on_song_selected)
        self._song_tree.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self._song_tree.customContextMenuRequested.connect(
            self._on_song_context_menu)
        left_layout.addWidget(self._song_tree)

        splitter.addWidget(left)

        # ── Right panel: Song details and playback ──────────────────────────
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        # Song info section
        info_group = QGroupBox("Song Details")
        info_layout = QVBoxLayout(info_group)

        self._song_name_label = QLabel("No song selected")
        self._song_name_label.setFont(QFont("", 14, QFont.Weight.Bold))
        self._song_name_label.setWordWrap(True)
        info_layout.addWidget(self._song_name_label)

        self._song_const_label = QLabel("")
        self._song_const_label.setStyleSheet("color: grey;")
        info_layout.addWidget(self._song_const_label)

        # Properties grid
        props_frame = QFrame()
        props_layout = QHBoxLayout(props_frame)
        props_layout.setContentsMargins(0, 8, 0, 0)

        # Left column
        props_left = QVBoxLayout()
        vg_row = QHBoxLayout()
        self._detail_voicegroup = QLabel("Voicegroup: —")
        vg_row.addWidget(self._detail_voicegroup)
        self._btn_goto_vg = QPushButton("Open ▶")
        self._btn_goto_vg.setFixedSize(55, 22)
        self._btn_goto_vg.setToolTip(
            "Open this voicegroup in the Voicegroups tab\n"
            "to view and edit its instrument slots.")
        self._btn_goto_vg.setVisible(False)
        self._btn_goto_vg.clicked.connect(self._on_goto_voicegroup)
        vg_row.addWidget(self._btn_goto_vg)
        vg_row.addStretch()
        self._detail_tracks = QLabel("Tracks: —")

        tempo_row = QHBoxLayout()
        tempo_row.setContentsMargins(0, 0, 0, 0)
        tempo_row.addWidget(QLabel("Tempo:"))
        self._spin_tempo = QSpinBox()
        self._spin_tempo.setRange(1, 510)
        self._spin_tempo.setValue(120)
        self._spin_tempo.setEnabled(False)
        self._spin_tempo.setToolTip("Song tempo in BPM. Edits save immediately to the .s file.")
        install_scroll_guard(self._spin_tempo)
        tempo_row.addWidget(self._spin_tempo)
        tempo_row.addWidget(QLabel("BPM"))
        tempo_row.addStretch()

        props_left.addLayout(vg_row)
        props_left.addWidget(self._detail_tracks)
        props_left.addLayout(tempo_row)

        # Right column
        props_right = QVBoxLayout()

        reverb_row = QHBoxLayout()
        reverb_row.setContentsMargins(0, 0, 0, 0)
        reverb_row.addWidget(QLabel("Reverb:"))
        self._spin_reverb = QSpinBox()
        self._spin_reverb.setRange(0, 127)
        self._spin_reverb.setValue(0)
        self._spin_reverb.setEnabled(False)
        self._spin_reverb.setToolTip("Song reverb level (0–127, 0 = off). Edits save immediately.")
        install_scroll_guard(self._spin_reverb)
        reverb_row.addWidget(self._spin_reverb)
        reverb_row.addStretch()

        volume_row = QHBoxLayout()
        volume_row.setContentsMargins(0, 0, 0, 0)
        volume_row.addWidget(QLabel("Volume:"))
        self._spin_volume = QSpinBox()
        self._spin_volume.setRange(0, 127)
        self._spin_volume.setValue(127)
        self._spin_volume.setEnabled(False)
        self._spin_volume.setToolTip(
            "Song master volume (0–127). Scales all track volumes.\n"
            "Edits save immediately to the .s file.")
        install_scroll_guard(self._spin_volume)
        volume_row.addWidget(self._spin_volume)
        volume_row.addStretch()

        priority_row = QHBoxLayout()
        priority_row.setContentsMargins(0, 0, 0, 0)
        priority_row.addWidget(QLabel("Priority:"))
        self._spin_priority = QSpinBox()
        self._spin_priority.setRange(0, 127)
        self._spin_priority.setValue(0)
        self._spin_priority.setEnabled(False)
        self._spin_priority.setToolTip(
            "Playback priority (0–127). Higher = less likely to be cut off when\n"
            "another sound plays. Edits save immediately to the .s file + midi.cfg.")
        install_scroll_guard(self._spin_priority)
        priority_row.addWidget(self._spin_priority)
        priority_row.addStretch()

        self._detail_loop = QLabel("Loop: —")
        props_right.addLayout(reverb_row)
        props_right.addLayout(volume_row)
        props_right.addLayout(priority_row)
        props_right.addWidget(self._detail_loop)

        props_layout.addLayout(props_left)
        props_layout.addLayout(props_right)
        info_layout.addWidget(props_frame)

        # Shown only when the song's .mid and .s disagree (see midi_refresh).
        self._midi_sync_label = QLabel("")
        self._midi_sync_label.setWordWrap(True)
        self._midi_sync_label.setStyleSheet("color: #ffb74d;")
        self._midi_sync_label.setVisible(False)
        info_layout.addWidget(self._midi_sync_label)

        right_layout.addWidget(info_group)

        # ── Transport controls ──────────────────────────────────────────────
        transport_group = QGroupBox("Playback")
        transport_layout = QVBoxLayout(transport_group)

        # Buttons row
        btn_row = QHBoxLayout()

        self._btn_play = QPushButton("Play")
        self._btn_play.setFixedWidth(80)
        self._btn_play.clicked.connect(self._on_play)
        self._btn_play.setEnabled(False)
        btn_row.addWidget(self._btn_play)

        self._btn_stop = QPushButton("Stop")
        self._btn_stop.setFixedWidth(80)
        self._btn_stop.clicked.connect(self._on_stop)
        self._btn_stop.setEnabled(False)
        btn_row.addWidget(self._btn_stop)

        self._btn_piano_roll = QPushButton("Piano Roll")
        self._btn_piano_roll.setFixedWidth(90)
        self._btn_piano_roll.setToolTip(
            "Open a visual piano roll view of this song.\n"
            "Shows all notes as colored bars on a grid.")
        self._btn_piano_roll.clicked.connect(self._open_piano_roll)
        self._btn_piano_roll.setEnabled(False)
        btn_row.addWidget(self._btn_piano_roll)

        self._btn_refresh_midi = QPushButton("Refresh from MIDI")
        self._btn_refresh_midi.setToolTip(
            "Rebuild just this song's .s from its .mid — what a game build would do.\n"
            "Use it after editing the song's MIDI in another program (such as PoryDAW).\n"
            "The .mid and midi.cfg are not changed; the old .s is kept as a backup.")
        self._btn_refresh_midi.clicked.connect(self._on_refresh_from_midi)
        self._btn_refresh_midi.setVisible(False)
        btn_row.addWidget(self._btn_refresh_midi)

        btn_row.addStretch()

        # Volume slider
        vol_label = QLabel("Vol:")
        btn_row.addWidget(vol_label)
        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setRange(0, 100)
        # Read default volume from settings
        try:
            from app_info import get_settings_path
            from PyQt6.QtCore import QSettings as _QS
            _sv = int(_QS(get_settings_path(), _QS.Format.IniFormat).value(
                "sound/preview_volume", 80))
        except Exception:
            _sv = 80
        self._vol_slider.setValue(_sv)
        self._vol_slider.setFixedWidth(100)
        install_scroll_guard(self._vol_slider)
        self._vol_slider.valueChanged.connect(self._on_volume_changed)
        btn_row.addWidget(self._vol_slider)

        transport_layout.addLayout(btn_row)

        # Progress bar (doubles as timeline)
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(True)
        self._progress_bar.setFormat("0:00 / 0:00")
        transport_layout.addWidget(self._progress_bar)

        # Render status
        self._render_label = QLabel("")
        self._render_label.setStyleSheet("color: grey; font-size: 11px;")
        transport_layout.addWidget(self._render_label)

        right_layout.addWidget(transport_group)

        # ── Track list (mute/solo per track) ────────────────────────────────
        tracks_group = QGroupBox("Tracks")
        tracks_layout = QVBoxLayout(tracks_group)

        self._track_tree = QTreeWidget()
        self._track_tree.setHeaderLabels(["#", "Channel", "Notes", "Instrument"])
        self._track_tree.setRootIsDecorated(False)
        self._track_tree.setAlternatingRowColors(True)
        header = self._track_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self._track_tree.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu)
        self._track_tree.customContextMenuRequested.connect(
            self._on_track_context_menu)
        tracks_layout.addWidget(self._track_tree)

        right_layout.addWidget(tracks_group)
        right_layout.addStretch()

        splitter.addWidget(right)
        splitter.setSizes([350, 550])

        self._tab_widget.addTab(songs_page, "Songs")

        # ── Instruments sub-tab ────────────────────────────────────────────
        from ui.instruments_tab import InstrumentsTab
        self._instruments_tab = InstrumentsTab()
        self._tab_widget.addTab(self._instruments_tab, "Instruments")
        self._instruments_tab.modified.connect(self.modified.emit)

        # ── Voicegroups sub-tab ────────────────────────────────────────────
        from ui.voicegroups_tab import VoicegroupsTab
        self._voicegroups_tab = VoicegroupsTab()
        self._voicegroups_tab.set_sound_editor_ref(self)
        self._tab_widget.addTab(self._voicegroups_tab, "Voicegroups")
        self._voicegroups_tab.modified.connect(self.modified.emit)

        # Cross-link: instruments tab marks voicegroups dirty when editing
        self._instruments_tab._voicegroups_tab_ref = self._voicegroups_tab

        # Load samples automatically when switching to Instruments/Voicegroups
        self._tab_widget.currentChanged.connect(self._on_tab_changed)

        # Inline song property editors
        self._spin_tempo.valueChanged.connect(self._on_song_tempo_changed)
        self._spin_reverb.valueChanged.connect(self._on_song_reverb_changed)
        self._spin_volume.valueChanged.connect(self._on_song_volume_changed)
        self._spin_priority.valueChanged.connect(self._on_song_priority_changed)

    def _on_tab_changed(self, index: int):
        """Load sample data when switching to tabs that need it."""
        widget = self._tab_widget.widget(index)
        if widget in (self._instruments_tab, self._voicegroups_tab):
            self._ensure_samples_loaded()

    # ═════════════════════════════════════════════════════════════════════════
    # Project loading
    # ═════════════════════════════════════════════════════════════════════════

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §2, §17 first. Contracts it carries: C5, C12, C78.
    # What: Opening a project runs the integrity sweep over every song BEFORE the song list paints,
    #   so every .s-only song that plays notes gets the .mid other MIDI tools (PoryDAW) need.
    # Why: Hand-edited .s files beside placeholder .mid's were emptied by a rebuild (2026-10-29);
    #   the sweep was put back by the owner on 2026-12-04 and is permanent. Only the sweep call is
    #   protected here; the rest of project loading is ordinary code.
    # Record: BUGS.md: 'PorySuite: owner-authorized music correction pass — three audit regressions
    #   and protection gaps — FIXED 2026-12-04'
    # Record: BUGS.md: 'SONG WRITER — CORRECTION … — 2026-10-29'
    def load_project(self, project_root: str):
        """Load all sound data from the project. Called when project opens."""
        self._project_root = project_root
        self._song_tree.clear()
        self._track_tree.clear()
        self._samples_loaded = False
        self._dirty_songs.clear()

        try:
            from core.sound.song_table_manager import load_song_table
            from core.sound.voicegroup_parser import load_voicegroup_data

            # NOTE: Do NOT call cleanup_orphaned_songs() here.
            # .s files are build artifacts — they don't exist until the project
            # is compiled.  Treating missing .s as "orphaned" and auto-deleting
            # from songs.h / song_table.inc / midi.cfg is catastrophic after a
            # fresh git pull (all .s files are gitignored, so git clean removes
            # them all, and the cleanup nukes every MUS_ entry).

            self._song_table = load_song_table(project_root)
            self._voicegroup_data = load_voicegroup_data(project_root)
            # Defer sample loading until playback — keeps startup fast
            self._sample_data = None

            # Run the song-integrity sweep BEFORE the song list paints.
            # For every song whose .s has content but whose .mid is a
            # placeholder, render a content-matching .mid from the .s
            # and backdate timestamps.  This is the structural protection
            # against the "hand-edited .s + placeholder .mid" failure
            # mode that wiped storms_short and sun_short — even if the
            # user composed by text-editing the .s without ever opening
            # PorySuite, the sweep populates a matching .mid on the
            # NEXT project open so a future Make run can't destroy the
            # composition. Non-fatal: errors are logged and the sweep
            # continues to other songs.
            try:
                from core.sound.song_integrity import run_sweep
                _report = run_sweep(project_root)
                if _report.regenerated:
                    _log.info(
                        "Song integrity sweep regenerated %d .mid file(s): %s",
                        len(_report.regenerated),
                        ", ".join(_report.regenerated))
                if _report.errors:
                    for label, err in _report.errors:
                        _log.warning(
                            "Song integrity sweep: %s — %s", label, err)
            except Exception as exc:
                _log.warning("Song integrity sweep failed: %s", exc,
                             exc_info=True)

            # Load any saved friendly voicegroup labels (UI-only).
            # If none exist for this project yet (every project gets its own
            # cache slug, hashed from the absolute project path — two
            # different folders both running pokefirered will have separate
            # cache slugs and separate label files), auto-generate them
            # from the song table so the user sees readable names on first
            # open instead of bare "VG 000" / "VG 001" placeholders.
            # The user can still rename any of them via the Voicegroups tab.
            from core.sound.voicegroup_labels import (
                load_labels, save_labels, generate_labels_from_song_table,
            )
            self._vg_labels = load_labels(project_root)
            if not self._vg_labels and self._song_table is not None:
                try:
                    generated = generate_labels_from_song_table(self._song_table)
                    if generated:
                        self._vg_labels = generated
                        save_labels(project_root, self._vg_labels)
                except Exception as exc:
                    _log.warning(
                        "Auto-generating voicegroup labels failed: %s", exc)

            self._populate_song_list()
            self._protection_status.refresh(project_root)

            self._btn_import_midi.setEnabled(True)
            self._btn_import_s.setEnabled(True)
            self._btn_cleanup.setEnabled(True)

            # Pass data to sub-tabs
            if hasattr(self, '_instruments_tab'):
                self._instruments_tab.load_data(
                    project_root, self._voicegroup_data)
            if hasattr(self, '_voicegroups_tab'):
                self._voicegroups_tab.load_data(
                    project_root, self._voicegroup_data,
                    self._song_table, self._vg_labels)
        except Exception as e:
            self._song_name_label.setText(f"Failed to load sound data: {e}")
            import traceback
            traceback.print_exc()

    def _check_audio_deps(self) -> bool:
        """Check if numpy and sounddevice are installed."""
        try:
            import numpy  # noqa: F401
            import sounddevice  # noqa: F401
            return True
        except ImportError as e:
            _log.error("Missing audio dependency: %s", e)
            self._render_label.setText(
                f"Missing package: {e.name}. Open the Setup Wizard from the "
                f"launcher to install it, then restart.")
            self._btn_play.setEnabled(False)
            return False

    def _ensure_samples_loaded(self):
        """Load PCM sample data on first use (deferred from startup)."""
        if self._samples_loaded:
            _log.info("Samples already loaded")
            return
        if not self._project_root:
            _log.warning("No project root set")
            return
        try:
            _log.info("Loading samples from %s ...", self._project_root)
            from core.sound.sample_loader import load_sample_data
            self._sample_data = load_sample_data(self._project_root, load_pcm=True)
            self._samples_loaded = True
            _log.info("Loaded %d DS samples, %d waves",
                       len(self._sample_data.direct_sound),
                       len(self._sample_data.programmable_waves))
            # Share samples with instruments tab for preview
            if hasattr(self, '_instruments_tab'):
                self._instruments_tab.set_sample_data(self._sample_data)
            # Share samples with voicegroups tab for sample picker
            if hasattr(self, '_voicegroups_tab'):
                self._voicegroups_tab.set_sample_data(self._sample_data)
        except Exception as e:
            _log.error("Failed to load samples: %s", e, exc_info=True)

    def _populate_song_list(self):
        """Fill the song tree with all entries from the song table."""
        if not self._song_table:
            return

        self._song_tree.clear()
        self._song_tree.setSortingEnabled(False)

        for entry in self._song_table.entries:
            # Determine type
            if entry.constant.startswith("MUS_"):
                song_type = "BGM"
            elif entry.constant.startswith("SE_"):
                song_type = "SE"
            else:
                song_type = "?"

            item = QTreeWidgetItem()
            item.setText(0, entry.friendly_name)
            item.setText(1, song_type)
            item.setText(2, "")  # track count filled after parse
            item.setText(3, f"VG{entry.voicegroup_index}" if entry.voicegroup_index is not None else "—")
            item.setData(0, _ROLE_SONG_KEY, entry.label)
            item.setData(0, _ROLE_SONG_TYPE, song_type)
            item.setToolTip(0, f"{entry.constant} (#{entry.index})")
            if entry.label in self._dirty_songs:
                for col in range(self._song_tree.columnCount()):
                    item.setBackground(col, _DIRTY_BG)
            self._song_tree.addTopLevelItem(item)

        self._song_tree.setSortingEnabled(True)
        self._song_tree.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self._update_count_label()

        # Check how many songs are missing .s files and show a build notice
        midi_dir = os.path.join(self._project_root, "sound", "songs", "midi")
        missing_count = 0
        mus_count = 0
        for entry in self._song_table.entries:
            if not entry.constant.startswith("MUS_"):
                continue
            mus_count += 1
            s_path = os.path.join(midi_dir, f"{entry.label}.s")
            if not os.path.isfile(s_path):
                missing_count += 1

        if missing_count > 0 and missing_count == mus_count:
            self._song_name_label.setText(
                "Build required — no .s assembly files found. "
                "Run Project > Make (Ctrl+M) to compile the project first, "
                "then reopen this tab.")
        elif missing_count > 0:
            self._song_name_label.setText(
                f"{missing_count} of {mus_count} songs are missing .s files. "
                "Run Project > Make (Ctrl+M) to generate them.")

    def _update_count_label(self):
        """Update the visible/total count label."""
        visible = 0
        total = self._song_tree.topLevelItemCount()
        for i in range(total):
            if not self._song_tree.topLevelItem(i).isHidden():
                visible += 1
        if visible == total:
            self._count_label.setText(f"{total} songs")
        else:
            self._count_label.setText(f"Showing {visible} of {total} songs")

    # ═════════════════════════════════════════════════════════════════════════
    # Filtering
    # ═════════════════════════════════════════════════════════════════════════

    def _apply_filter(self):
        """Filter the song list by type and search text."""
        filter_idx = self._filter_combo.currentIndex()
        search = self._search_box.text().lower()

        for i in range(self._song_tree.topLevelItemCount()):
            item = self._song_tree.topLevelItem(i)
            song_type = item.data(0, _ROLE_SONG_TYPE)

            # Type filter
            type_ok = True
            if filter_idx == 1 and song_type != "BGM":
                type_ok = False
            elif filter_idx == 2 and song_type != "SE":
                type_ok = False

            # Text filter
            text_ok = True
            if search:
                name = item.text(0).lower()
                key = (item.data(0, _ROLE_SONG_KEY) or "").lower()
                text_ok = search in name or search in key

            item.setHidden(not (type_ok and text_ok))

        self._update_count_label()

    # ═════════════════════════════════════════════════════════════════════════
    # Song selection
    # ═════════════════════════════════════════════════════════════════════════

    def _on_song_selected(self, current, previous):
        """User clicked a song in the list."""
        if current is None:
            self._clear_details()
            return

        song_label = current.data(0, _ROLE_SONG_KEY)
        if not song_label:
            return

        self._current_song_key = song_label

        # Find the song table entry
        entry = self._song_table.by_label(song_label) if self._song_table else None
        if entry is None:
            self._song_name_label.setText(song_label)
            return

        if self._needs_parse(song_label):
            self._parse_song(entry)

        song = self._all_songs.get(song_label)

        # Update details panel
        self._song_name_label.setText(entry.friendly_name)
        self._song_const_label.setText(f"{entry.constant}  (#{entry.index})")

        if song == "MISSING_S_FILE":
            # .s assembly file doesn't exist — needs a build
            self._detail_voicegroup.setText(f"Voicegroup: VG{entry.voicegroup_index}")
            self._btn_goto_vg.setVisible(False)
            self._detail_tracks.setText(
                "Build required — the .s assembly file for this song "
                "does not exist yet. Run Project > Make (Ctrl+M) first.")
            self._spin_tempo.setEnabled(False)
            self._spin_reverb.setEnabled(False)
            self._spin_volume.setEnabled(False)
            self._spin_priority.setEnabled(False)
            self._detail_loop.setText("")
            self._btn_play.setEnabled(False)
            self._btn_piano_roll.setEnabled(False)
            # Clear the track list. This branch used to leave it exactly as
            # the last song left it, so a song with no .s was displayed with
            # ANOTHER song's tracks — seven rows of named instruments and note
            # counts, all of it somebody else's — directly under the words
            # "Build required". A populated table reads as fact.
            #
            # The header spinboxes are deliberately NOT blanked. They are
            # greyed out, which reads as "not applicable", and tempo's range
            # starts at 1, so zeroing it would display "1 BPM" — a different
            # wrong number rather than no number.
            self._track_tree.clear()
            current.setText(2, "")
        elif song:
            from core.sound.song_parser import get_song_tempo, get_loop_info
            bpm = get_song_tempo(song)
            loop_start, loop_end = get_loop_info(song)

            self._detail_voicegroup.setText(f"Voicegroup: {song.voicegroup}")
            self._btn_goto_vg.setVisible(bool(song.voicegroup))
            self._detail_tracks.setText(f"Tracks: {len(song.tracks)}")
            # Commit any pending debounced header edit on the OUTGOING song
            # before we populate the spinboxes for this one.
            self._flush_inline_save()
            self._loading_song = True
            self._spin_tempo.setValue(bpm)
            self._spin_tempo.setEnabled(True)
            self._spin_reverb.setValue(song.reverb)
            self._spin_reverb.setEnabled(True)
            self._spin_volume.setValue(song.master_volume)
            self._spin_volume.setEnabled(True)
            self._spin_priority.setValue(getattr(song, 'priority', 0) or 0)
            self._spin_priority.setEnabled(True)
            self._loading_song = False

            if loop_start is not None:
                self._detail_loop.setText(f"Loop: tick {loop_start} -> {loop_end}")
            else:
                self._detail_loop.setText("Loop: None")

            # Update track count in the tree item
            current.setText(2, str(len(song.tracks)))

            # Populate track list
            self._populate_track_list(song)
            self._btn_play.setEnabled(True)
            self._btn_piano_roll.setEnabled(True)
        else:
            self._detail_voicegroup.setText(f"Voicegroup: VG{entry.voicegroup_index}")
            self._btn_goto_vg.setVisible(False)
            self._detail_tracks.setText("Tracks: (not parsed)")
            self._spin_tempo.setEnabled(False)
            self._spin_reverb.setEnabled(False)
            self._spin_volume.setEnabled(False)
            self._spin_priority.setEnabled(False)
            self._detail_loop.setText("Loop: —")
            self._btn_play.setEnabled(False)
            self._btn_piano_roll.setEnabled(False)
        self._update_midi_sync(song_label)

    def _on_app_state_changed(self, state) -> None:
        if state == Qt.ApplicationState.ApplicationActive and self._current_song_key:
            self._update_midi_sync(self._current_song_key)

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §11 first. Contracts it carries: C52.
    # What: Shows the Refresh from MIDI button only when the song can be refreshed.
    # Why: Button shown only when applicable (2026-11-15).
    # Record: BUGS_ARCHIVE: 'FIXED - A song's .mid changed by another program could only reach
    #   PorySuite through a full game build - 2026-11-15'
    def _update_midi_sync(self, label: str) -> None:
        """Show whether *label*'s .s still matches its .mid, and offer Refresh
        from MIDI when it does not."""
        self._midi_sync_label.setVisible(False)
        self._btn_refresh_midi.setVisible(False)
        if not self._project_root:
            return
        from core.sound.midi_refresh import midi_sync_status
        try:
            status = midi_sync_status(self._project_root, label)
        except Exception as exc:
            _log.warning("Could not compare %s with its MIDI: %s", label, exc)
            return
        if status.can_refresh:
            self._midi_sync_label.setText(status.message())
            self._midi_sync_label.setVisible(True)
            self._btn_refresh_midi.setVisible(True)

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §11 first. Contracts it carries: C51, C52.
    # What: Refuses while the Piano Roll has unsaved edits; asks (default No); passes allow_conflict
    #   only for a confirmed conflict.
    # Why: Same.
    # Record: BUGS_ARCHIVE: 'FIXED - A song's .mid changed by another program could only reach
    #   PorySuite through a full game build - 2026-11-15'
    def _on_refresh_from_midi(self):
        label = self._current_song_key
        if not label or not self._project_root:
            return
        from core.sound.midi_refresh import midi_sync_status, refresh_from_midi
        from core.sound.safe_song_save import SongSaveRefused
        prw = self._live_piano_roll()
        same = prw is not None and prw._song.label == label
        if same:
            if prw.has_unsaved_changes():
                QMessageBox.warning(
                    self, "Refresh from MIDI",
                    f"The Piano Roll has unsaved edits to {label}. Save or discard them "
                    "first — refreshing would replace the song they were made on.")
                return
        status = midi_sync_status(self._project_root, label)
        if not status.can_refresh:
            self._update_midi_sync(label)
            return
        conflict = status.state == 'conflict'
        detail = f"\n\nWhat differs: {status.detail}" if status.detail else ""
        ask = QMessageBox.question(
            self, "Refresh from MIDI",
            status.message() + detail + "\n\n"
            + ("Replace the .s with what the MIDI builds to? (The current .s is "
               "kept as a backup in PorySuite's cache folder.)" if conflict else
               "Rebuild this song's .s from its MIDI now? The .mid and midi.cfg are "
               "not changed, and the old .s is kept as a backup."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ask != QMessageBox.StandardButton.Yes:
            return
        if prw is not None and same:
            prw.close()
            self._piano_roll_window = None
        try:
            refresh_from_midi(self._project_root, label, allow_conflict=conflict)
        except SongSaveRefused as exc:
            QMessageBox.warning(self, "Refresh from MIDI", f"Not refreshed: {exc}")
            return
        self._all_songs.pop(label, None)
        current = self._song_tree.currentItem()
        if current is not None and current.data(0, _ROLE_SONG_KEY) == label:
            self._on_song_selected(current, None)
        QMessageBox.information(self, "Refresh from MIDI",
                                f"{label} now matches its MIDI file.")

    # ═════════════════════════════════════════════════════════════════════════
    # Song context menu (rename / delete)
    # ═════════════════════════════════════════════════════════════════════════

    def _on_song_context_menu(self, pos):
        """Right-click on a song — Rename / Delete."""
        item = self._song_tree.itemAt(pos)
        if item is None:
            return

        song_label = item.data(0, _ROLE_SONG_KEY)
        if not song_label or not self._song_table:
            return

        entry = self._song_table.by_label(song_label)
        if not entry:
            return

        menu = QMenu(self)
        rename_action = menu.addAction("Rename Song...")
        replace_action = menu.addAction("Replace with .s File...")
        export_action = menu.addAction("Export .s File...")
        menu.addSeparator()
        delete_action = menu.addAction("Delete Song")

        chosen = menu.exec(self._song_tree.viewport().mapToGlobal(pos))
        if not chosen:
            return

        if chosen == rename_action:
            self._rename_song(entry)
        elif chosen == replace_action:
            self._replace_song(entry)
        elif chosen == export_action:
            self._export_song(entry)
        elif chosen == delete_action:
            self._delete_song(entry)

    def _rename_song(self, entry):
        """Rename a song — ask for new display name, update everything."""
        from PyQt6.QtWidgets import QInputDialog, QMessageBox
        import re

        old_name = entry.friendly_name
        new_name, ok = QInputDialog.getText(
            self, "Rename Song", "New song name:",
            text=old_name)

        if not ok or not new_name or not new_name.strip():
            return

        new_name = new_name.strip()

        # Derive constant from display name
        prefix = "MUS_" if entry.constant.startswith("MUS_") else "SE_"
        clean = re.sub(r'[^a-zA-Z0-9\s_-]', '', new_name)
        clean = re.sub(r'[\s-]+', '_', clean).upper()
        clean = re.sub(r'_+', '_', clean).strip('_')
        if not clean:
            QMessageBox.warning(self, "Invalid Name",
                                "Could not derive a valid constant from that name.")
            return

        new_constant = prefix + clean

        # Check for duplicates (skip self)
        if new_constant != entry.constant:
            from core.sound.midi_importer import validate_constant_name
            valid, err = validate_constant_name(new_constant, self._project_root)
            if not valid:
                QMessageBox.warning(self, "Invalid Name", err)
                return

        if new_constant == entry.constant:
            return  # No change

        try:
            from core.sound.song_table_manager import (
                rename_song, load_song_table)

            old_label = entry.label
            new_label = rename_song(
                self._project_root, entry.constant, new_constant)

            # Clear cached parse for old label
            self._all_songs.pop(old_label, None)

            # Reload
            self._song_table = load_song_table(self._project_root)
            self._populate_song_list()
            self.select_song_by_constant(new_constant)
            self.modified.emit()

            _log.info("Renamed song %s -> %s", old_label, new_label)
        except Exception as e:
            QMessageBox.critical(self, "Rename Failed", str(e))
            _log.error("Rename failed: %s", e)

    def _delete_song(self, entry):
        """Delete a song after confirmation."""
        from PyQt6.QtWidgets import QMessageBox
        from core.sound.song_table_manager import (
            find_song_references, delete_song, load_song_table)

        # Check for references
        refs = find_song_references(self._project_root, entry.constant)

        msg = f"Delete '{entry.friendly_name}' ({entry.constant})?\n\n"
        msg += "This will remove the song from songs.h, song_table.inc, "
        msg += "midi.cfg, and delete the .s file.\n\n"

        if refs:
            msg += "⚠ This song is referenced in:\n"
            for r in refs[:10]:
                msg += f"  • {r}\n"
            if len(refs) > 10:
                msg += f"  ... and {len(refs) - 10} more\n"
            msg += "\nThose references will break. Continue anyway?"
        else:
            msg += "No references found in project source."

        btn = QMessageBox.question(
            self, "Delete Song", msg,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)

        if btn != QMessageBox.StandardButton.Yes:
            return

        try:
            label = entry.label

            # Stop playback if this song is playing
            if self._current_song_key == label:
                self._on_stop()

            delete_song(self._project_root, entry.constant)

            # Clear cached parse
            self._all_songs.pop(label, None)
            self._current_song = None
            self._current_song_key = ""

            # Reload
            self._song_table = load_song_table(self._project_root)
            self._populate_song_list()
            self._clear_details()
            self.modified.emit()

            _log.info("Deleted song %s (%s)", label, entry.constant)
        except Exception as e:
            QMessageBox.critical(self, "Delete Failed", str(e))
            _log.error("Delete failed: %s", e)

    def _export_song(self, entry):
        """Export a song's .s file to a user-chosen location."""
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        import shutil

        midi_dir = os.path.join(self._project_root, "sound", "songs", "midi")
        s_file = os.path.join(midi_dir, f"{entry.label}.s")

        if not os.path.isfile(s_file):
            QMessageBox.warning(self, "Export Failed",
                                f"Song file not found:\n{s_file}")
            return

        dest, _ = QFileDialog.getSaveFileName(
            self, "Export Song .s File",
            f"{entry.label}.s",
            "Assembly Files (*.s);;All Files (*)")
        if not dest:
            return

        try:
            shutil.copy2(s_file, dest)
            QMessageBox.information(self, "Export Complete",
                                    f"Exported to:\n{dest}")
            _log.info("Exported song %s to %s", entry.label, dest)
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", str(e))

    def _replace_song(self, entry):
        """Replace a song's .s file via the full import wizard, keeping its slot.

        Routes through SFileImportDialog in "replace" mode so the user gets the
        SAME setup as a fresh import — voicegroup picker, per-track instrument
        mapping, and reverb/volume/priority — plus the same companion-.mid
        render and build-timestamp protection. The song's constant and its index
        in songs.h / song_table.inc are preserved (the wizard skips
        re-registration). This replaces the old hand-rolled path, which ignored
        the voicegroup (kept the source file's reference, so it defaulted to 00)
        and offered no instrument step.
        """
        if not self._project_root:
            return

        # Close any open piano roll first: it caches the SongData it was built
        # with, and a later Save could write that stale parse back over the
        # replacement.
        prw = self._live_piano_roll()
        if prw is not None:
            try:
                if hasattr(prw, "_is_dirty"):
                    prw._is_dirty = False
                prw.close()
            except Exception:
                pass
            self._piano_roll_window = None

        from ui.dialogs.s_file_import_dialog import SFileImportDialog
        dlg = SFileImportDialog(self._project_root, self._build_vg_names(),
                                voicegroup_data=self._voicegroup_data,
                                parent=self, replace_target=entry)
        dlg.song_imported.connect(self._on_s_imported)
        dlg.exec()

    def _needs_parse(self, song_label: str) -> bool:
        """True when this song's `.s` should be read (again).

        "No .s yet" is NEVER a final answer. A song registered outside
        PorySuite — PoryDAW writes the table row and the `.mid`, not the `.s`
        — has no `.s` until the project is built, and the entire point of
        building is that the file then exists.

        The sentinel used to be cached like any parsed song, so it stuck for
        the life of the session: the song went on saying "Build required" and
        stayed unplayable long after a successful build had written its `.s`.
        Restarting the app was the only way out, and nothing on screen said
        so.

        Re-reading costs one `os.path.isfile` plus a parse of a file that is
        usually there, and only for a song the user has actually clicked.
        """
        cached = self._all_songs.get(song_label, None)
        return cached is None or cached == "MISSING_S_FILE"

    def _parse_song(self, entry):
        """Parse a song's .s file on demand."""
        from core.sound.song_parser import parse_song_file

        # Construct the .s file path
        midi_dir = os.path.join(self._project_root, "sound", "songs", "midi")
        s_file = os.path.join(midi_dir, f"{entry.label}.s")

        if not os.path.isfile(s_file):
            # Store a sentinel so the UI shows "build required" instead of
            # silently treating it as an unparseable song
            self._all_songs[entry.label] = "MISSING_S_FILE"
            return

        try:
            song = parse_song_file(s_file)
            self._all_songs[entry.label] = song
        except Exception as e:
            print(f"Failed to parse {entry.label}: {e}")

    def _populate_track_list(self, song):
        """Fill the track detail tree with track info."""
        self._track_tree.clear()

        for track in song.tracks:
            note_count = sum(1 for c in track.commands if c.cmd == "NOTE")

            # Find the first VOICE command to show instrument name
            first_voice = None
            for cmd in track.commands:
                if cmd.cmd == "VOICE" and cmd.value is not None:
                    first_voice = cmd.value
                    break

            # Look up instrument name from voicegroup
            inst_name = ""
            track_vg_name = song.voicegroup or ""
            if first_voice is not None and self._voicegroup_data and song.voicegroup:
                vg = self._voicegroup_data.get_voicegroup(song.voicegroup)
                if vg:
                    inst = vg.get_instrument(first_voice)
                    if inst:
                        inst_name = inst.friendly_name

            item = QTreeWidgetItem()
            item.setText(0, str(track.index + 1))
            item.setText(1, str(track.midi_channel) if track.midi_channel is not None else "—")
            item.setText(2, str(note_count))
            item.setText(3, inst_name or f"Voice {first_voice}" if first_voice is not None else "—")

            # Store voicegroup + slot for "Go to Instrument" context menu
            if first_voice is not None and track_vg_name:
                item.setData(0, _ROLE_TRACK_VG, track_vg_name)
                item.setData(0, _ROLE_TRACK_SLOT, first_voice)

            self._track_tree.addTopLevelItem(item)

    def _clear_details(self):
        """Reset the details panel."""
        self._song_name_label.setText("No song selected")
        self._song_const_label.setText("")
        self._detail_voicegroup.setText("Voicegroup: —")
        self._btn_goto_vg.setVisible(False)
        self._detail_tracks.setText("Tracks: —")
        self._spin_tempo.setEnabled(False)
        self._spin_tempo.blockSignals(True)
        self._spin_tempo.setValue(120)
        self._spin_tempo.blockSignals(False)
        self._spin_reverb.setEnabled(False)
        self._spin_reverb.blockSignals(True)
        self._spin_reverb.setValue(0)
        self._spin_reverb.blockSignals(False)
        self._spin_volume.setEnabled(False)
        self._spin_volume.blockSignals(True)
        self._spin_volume.setValue(127)
        self._spin_volume.blockSignals(False)
        self._spin_priority.setEnabled(False)
        self._spin_priority.blockSignals(True)
        self._spin_priority.setValue(0)
        self._spin_priority.blockSignals(False)
        self._detail_loop.setText("Loop: —")
        self._track_tree.clear()
        self._btn_play.setEnabled(False)
        self._btn_piano_roll.setEnabled(False)

    def _on_song_tempo_changed(self, value: int):
        if self._loading_song:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song or not hasattr(song, 'tracks') or not song.tracks:
            return
        tbs = song.tempo_base if song.tempo_base else 1
        # cmd.value must store the evaluated expression BPM * tbs / 2,
        # NOT the raw BPM — _raw_tempo() reverses that to recover the
        # integer X for "TEMPO , X*tbs/2".  Storing raw BPM here makes
        # _raw_tempo double the byte value every time the song is saved.
        for cmd in song.tracks[0].commands:
            if cmd.cmd == 'TEMPO':
                cmd.value = int(value * tbs / 2)
                break
        # The save edits ONLY the tempo events inside the existing .mid
        # (safe_song_save.save_song_tempo) — never a re-drawn .mid. Remember
        # the exact BPM typed: cmd.value above cannot hold an odd BPM.
        self._pending_tempo_bpm = int(value)
        self._schedule_inline_save(song, regen_mid=True)

    def _on_song_reverb_changed(self, value: int):
        if self._loading_song:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song or not hasattr(song, 'reverb'):
            return
        song.reverb = value
        self._schedule_inline_save(song)

    def _on_song_volume_changed(self, value: int):
        if self._loading_song:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song or not hasattr(song, 'master_volume'):
            return
        song.master_volume = value
        self._schedule_inline_save(song)

    def _on_song_priority_changed(self, value: int):
        if self._loading_song:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song or not hasattr(song, 'priority'):
            return
        song.priority = value
        self._schedule_inline_save(song)

    def _schedule_inline_save(self, song, regen_mid: bool = False):
        """Debounce an inline header save. The caller has already updated the
        in-memory song value (so the spinbox + preview are instant); this only
        defers the disk write until the user stops adjusting, so dragging a
        slider or typing digits doesn't fire one mid2agb run per tick.

        A burst can hold both kinds of edit, and each is remembered on its own:
        ``regen_mid=True`` marks a tempo edit, anything else a header edit
        (volume / priority / reverb). The flush saves exactly the kinds that
        happened, so a volume tweak never drags the tempo path along."""
        self._pending_inline_song = song
        if regen_mid:
            self._pending_inline_regen = True
        else:
            self._pending_inline_flags = True
        self._inline_save_timer.start()  # restarts the countdown each tick

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C67.
    # What: Flushes the debounced inline save, saving exactly the kinds of edit made.
    # Why: A volume tweak never drags the tempo path along (docstring).
    def _flush_inline_save(self):
        """Run the pending debounced inline save now — fired by the timer, or
        forced before switching songs / closing so an edit is never lost."""
        self._inline_save_timer.stop()
        song = self._pending_inline_song
        if song is None:
            return
        tempo = self._pending_inline_regen
        flags = self._pending_inline_flags
        bpm = self._pending_tempo_bpm
        self._pending_inline_song = None
        self._pending_inline_regen = False
        self._pending_inline_flags = False
        self._pending_tempo_bpm = None
        self._save_song_inline(song, tempo=tempo, flags=flags, tempo_bpm=bpm)

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §13 first. Contracts it carries: C67.
    # What: Runs the tempo and/or header save, re-reads the song from disk, reports refusals.
    # Why: No fallback to PorySuite's own .s writer (2026-11-15).
    # Record: BUGS_ARCHIVE: 'FIXED - Sound Editor tempo save rewrites the song's .mid through a
    #   lossy converter and destroys music - 2026-11-15'
    def _save_song_inline(self, song, *, tempo: bool = False, flags: bool = False,
                          tempo_bpm=None):
        """Persist inline header edits through core.sound.safe_song_save.

        * Tempo: only the tempo events inside the song's existing .mid change
          (every tempo scaled by the same factor), then mid2agb rebuilds the .s.
          A song whose .s is its only source gets just its TEMPO lines edited.
        * Volume / priority / reverb / voicegroup: midi.cfg's flags change and
          mid2agb rebuilds the .s from the UNCHANGED .mid. The voicegroup is
          passed every time so a bank change can never be reverted by a stale
          -G (the old "the -G thing didn't stick" bug).

        Every save is checked before it writes: mid2agb runs in a temp folder
        and the result may differ from the old .s only where this edit allows.
        Otherwise nothing is written and the user is told why. There is no
        fallback to PorySuite's own .s writer — that writer was the thing
        destroying songs (BUGS.md 2026-11-15).
        """
        from core.sound import safe_song_save as SSS
        from core.sound.song_parser import get_song_tempo
        from core.sound.song_table_manager import voicegroup_index_from_name
        root, label = self._project_root, song.label
        problems = []
        saved = []
        if tempo:
            try:
                bpm = tempo_bpm if tempo_bpm is not None else get_song_tempo(song)
                r = SSS.save_song_tempo(root, label, int(bpm))
                if r.changed:
                    saved.append(r.message)
            except SSS.SongSaveRefused as e:
                problems.append(f"Tempo not saved: {e}")
            except Exception as e:
                _log.exception("Tempo save crashed for %s", label)
                problems.append(f"Tempo not saved (unexpected error): {e}")
        if flags:
            try:
                if SSS.save_song_header(
                        root, label,
                        priority=getattr(song, 'priority', None),
                        reverb=getattr(song, 'reverb', None),
                        volume=getattr(song, 'master_volume', None),
                        voicegroup=voicegroup_index_from_name(getattr(song, 'voicegroup', None))):
                    saved.append("volume / priority / reverb")
            except SSS.SongSaveRefused as e:
                problems.append(f"Volume / priority / reverb not saved: {e}")
            except Exception as e:
                _log.exception("Header save crashed for %s", label)
                problems.append(f"Volume / priority / reverb not saved (unexpected error): {e}")

        # Whatever happened, the song in memory must now say what the disk says,
        # so the spinboxes and the preview never show an edit that was refused.
        self._resync_song_from_disk(song)

        if problems:
            for p in problems:
                _log.error("Inline save refused for %s: %s", label, p)
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "Song not saved",
                f"<b>{label}</b> was left exactly as it was on disk.<br><br>"
                + "<br><br>".join(problems))
            return
        # Data is on disk — clear any existing dirty tint for this song.
        # Do NOT add to _dirty_songs; inline saves don't leave pending changes.
        self._dirty_songs.discard(label)
        self._tint_song_row(label, False)
        _log.info("Inline save: %s (%s)", label, ", ".join(saved) or "nothing changed")

    def _resync_song_from_disk(self, song) -> None:
        """Copy the tempo and header values from the .s on disk back into the
        in-memory *song*, in place (other windows may hold the same object)."""
        from core.sound.song_parser import parse_song_file, get_song_tempo
        s_path = os.path.join(self._project_root, "sound", "songs", "midi", song.label + ".s")
        try:
            fresh = parse_song_file(s_path)
        except Exception as e:
            _log.warning("Could not re-read %s after saving: %s", song.label, e)
            return
        for attr in ("reverb", "master_volume", "priority", "voicegroup", "tempo_base"):
            if hasattr(fresh, attr):
                setattr(song, attr, getattr(fresh, attr))
        mine = [c for t in song.tracks for c in t.commands if c.cmd == 'TEMPO']
        theirs = [c for t in fresh.tracks for c in t.commands if c.cmd == 'TEMPO']
        if len(mine) == len(theirs):
            for a, b in zip(mine, theirs):
                a.value = b.value
                a.parsed_value = b.parsed_value
        else:
            self._all_songs[song.label] = fresh
        if self._current_song_key == song.label:
            self._loading_song = True
            try:
                self._spin_tempo.setValue(get_song_tempo(fresh))
                self._spin_reverb.setValue(fresh.reverb)
                self._spin_volume.setValue(fresh.master_volume)
                self._spin_priority.setValue(getattr(fresh, 'priority', 0) or 0)
            finally:
                self._loading_song = False

    def _on_goto_voicegroup(self):
        """Click the 'Open' button next to the voicegroup label."""
        if not self._current_song_key:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song or not song.voicegroup:
            return
        self._tab_widget.setCurrentWidget(self._voicegroups_tab)
        self._voicegroups_tab.select_voicegroup(song.voicegroup)

    def _live_piano_roll(self):
        """The open Piano Roll window, or None. The window deletes itself when
        closed, and calling into a deleted window ended the whole program, so
        every use goes through this check."""
        from PyQt6 import sip
        win = getattr(self, "_piano_roll_window", None)
        if win is None or sip.isdeleted(win):
            self._piano_roll_window = None
            return None
        return win

    def _open_piano_roll(self):
        """Open the Piano Roll window for the currently selected song."""
        if not self._current_song_key:
            return
        song = self._all_songs.get(self._current_song_key)
        if not song:
            return

        # Make sure samples are loaded for playback
        self._ensure_samples_loaded()

        from ui.piano_roll_window import PianoRollWindow
        # Close any existing piano roll window
        if self._live_piano_roll() is not None:
            try:
                self._piano_roll_window.close()
            except RuntimeError:
                pass
        win = PianoRollWindow(
            song,
            voicegroup_data=self._voicegroup_data,
            sample_data=self._sample_data,
            vg_labels=self._vg_labels,
            project_root=self._project_root,
            song_table=self._song_table,
        )
        win.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        song_key = self._current_song_key
        win.modified.connect(lambda: self._on_piano_roll_modified(song_key))
        win.saved.connect(lambda: self._on_piano_roll_saved(song_key))
        self._piano_roll_window = win
        win.show()

    def _tint_song_row(self, key: str, dirty: bool) -> None:
        bg = _DIRTY_BG if dirty else QColor(0, 0, 0, 0)
        for i in range(self._song_tree.topLevelItemCount()):
            item = self._song_tree.topLevelItem(i)
            if item.data(0, _ROLE_SONG_KEY) == key:
                for col in range(self._song_tree.columnCount()):
                    item.setBackground(col, bg)
                break

    def _on_piano_roll_modified(self, key: str) -> None:
        self._dirty_songs.add(key)
        self._tint_song_row(key, True)
        self.modified.emit()

    def _on_piano_roll_saved(self, key: str) -> None:
        self._dirty_songs.discard(key)
        self._tint_song_row(key, False)

    # ═════════════════════════════════════════════════════════════════════════
    # Track context menu
    # ═════════════════════════════════════════════════════════════════════════

    def _on_track_context_menu(self, pos):
        """Right-click on a track — Go to Instrument / Go to Voicegroup."""
        item = self._track_tree.itemAt(pos)
        if item is None:
            return

        vg_name = item.data(0, _ROLE_TRACK_VG)
        slot_idx = item.data(0, _ROLE_TRACK_SLOT)

        # Also get the song's voicegroup for "Go to Voicegroup"
        song_vg = ""
        if self._current_song_key:
            song = self._all_songs.get(self._current_song_key)
            if song:
                song_vg = song.voicegroup or ""

        # Need at least one valid target
        if not vg_name and not song_vg:
            return

        menu = QMenu(self)

        # "Go to Instrument" — only if we know the specific slot
        go_inst_action = None
        if vg_name and slot_idx is not None:
            go_inst_action = menu.addAction("Go to Instrument")

        # "Go to Voicegroup" — always available if the song has a VG
        go_vg_action = None
        target_vg = vg_name or song_vg
        if target_vg:
            go_vg_action = menu.addAction("Go to Voicegroup")

        chosen = menu.exec(self._track_tree.viewport().mapToGlobal(pos))
        if not chosen:
            return

        if chosen == go_inst_action and vg_name and slot_idx is not None:
            self._tab_widget.setCurrentWidget(self._instruments_tab)
            if not self._instruments_tab.select_instrument(vg_name, slot_idx):
                _log.warning("Could not find instrument vg=%s slot=%d",
                             vg_name, slot_idx)

        elif chosen == go_vg_action and target_vg:
            self._tab_widget.setCurrentWidget(self._voicegroups_tab)
            self._voicegroups_tab.select_voicegroup(target_vg)

    # ═════════════════════════════════════════════════════════════════════════
    # Playback
    # ═════════════════════════════════════════════════════════════════════════

    def _on_play(self):
        """Render the selected song and play it."""
        _log.info("Play clicked")
        song_label = self._current_song_key
        song = self._all_songs.get(song_label)
        if not song or not self._voicegroup_data:
            _log.warning("Cannot play: song=%s, vg_data=%s", song is not None, self._voicegroup_data is not None)
            return

        # Check dependencies first
        if not self._check_audio_deps():
            return

        # Load samples on first play
        _log.info("Ensuring samples loaded...")
        self._ensure_samples_loaded()
        if not self._sample_data:
            _log.error("Sample data is None after loading attempt")
            self._render_label.setText("Failed to load audio samples")
            return
        _log.info("Samples OK: %d DirectSound, %d waves",
                   len(self._sample_data.direct_sound),
                   len(self._sample_data.programmable_waves))

        # If already playing, stop audio but don't reset rendering flag
        self._playback_timer.stop()
        if self._audio_player:
            self._audio_player.stop()
            self._audio_player = None

        self._btn_play.setEnabled(False)
        self._btn_play.setText("Rendering...")
        self._render_label.setText("Rendering song — this may take a few seconds...")
        self._progress_bar.setValue(0)
        self._is_rendering = True

        # Capture references for the thread (avoid accessing self from thread)
        vg_data = self._voicegroup_data
        sample_data = self._sample_data

        def _do_render():
            _log.info("Render thread started for %s", song_label)
            try:
                from core.sound.track_renderer import render_song, OUTPUT_SAMPLE_RATE
                _log.info("Calling render_song: %d tracks, vg=%s", len(song.tracks), song.voicegroup)
                # Read loop count from settings (default 2)
                from app_info import get_settings_path
                from PyQt6.QtCore import QSettings
                _s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
                _loops = int(_s.value("sound/loop_count", 2))
                audio = render_song(song, vg_data, sample_data,
                                    loop_count=_loops)
                _log.info("Render complete: shape=%s, peak=%.3f", audio.shape, float(audio.max()))

                if self._is_rendering:
                    self._rendered_audio = audio
                    self._render_sample_rate = OUTPUT_SAMPLE_RATE
                    _log.info("Emitting _render_done signal")
                    self._render_done.emit()
                else:
                    _log.warning("Render cancelled (_is_rendering=False)")
            except Exception as e:
                _log.error("Render FAILED: %s", e, exc_info=True)
                self._render_failed.emit(str(e))

        self._render_thread = threading.Thread(target=_do_render, daemon=True)
        self._render_thread.start()
        _log.info("Render thread launched")

    def _start_playback(self):
        """Called on the main thread via _render_done signal after rendering completes."""
        _log.info("_start_playback called, audio=%s",
                   "present" if self._rendered_audio is not None else "None")
        if self._rendered_audio is None:
            _log.warning("No rendered audio — aborting playback")
            self._btn_play.setText("Play")
            self._btn_play.setEnabled(True)
            return

        self._is_rendering = False
        self._btn_play.setEnabled(True)
        self._btn_stop.setEnabled(True)
        self._render_label.setText("")

        # Calculate duration
        from core.sound.track_renderer import OUTPUT_SAMPLE_RATE
        duration_sec = len(self._rendered_audio) / OUTPUT_SAMPLE_RATE
        self._playback_duration = duration_sec
        _log.info("Audio duration: %.1fs", duration_sec)

        # Initialize audio player
        try:
            from core.sound.audio_engine import AudioPlayer
            self._audio_player = AudioPlayer()
            self._audio_player.volume = self._vol_slider.value() / 100.0
            _log.info("Starting AudioPlayer at %dHz, vol=%.2f",
                       OUTPUT_SAMPLE_RATE, self._audio_player.volume)
            from PyQt6.QtCore import QSettings
            _mono = QSettings("PorySuite", "PorySuiteZ").value(
                "sound/output_mode", "Stereo") == "Mono"
            self._audio_player.play(self._rendered_audio, OUTPUT_SAMPLE_RATE,
                                    mono=_mono)
            _log.info("AudioPlayer started, is_playing=%s", self._audio_player.is_playing)
        except Exception as e:
            _log.error("AudioPlayer FAILED: %s", e, exc_info=True)
            self._render_label.setText(f"Playback failed: {e}")
            self._btn_play.setText("Play")
            return

        # Start position timer
        self._playback_timer.start()

        self._btn_play.setText("Pause")
        try:
            self._btn_play.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self._btn_play.clicked.connect(self._on_pause_resume)

    def _on_pause_resume(self):
        """Toggle pause/resume."""
        if self._audio_player is None:
            return

        if self._audio_player.is_playing:
            self._audio_player.pause()
            self._btn_play.setText("Resume")
        else:
            self._audio_player.resume()
            self._btn_play.setText("Pause")

    def _on_stop(self):
        """Stop playback."""
        _log.info("Stop")
        self._is_rendering = False
        self._playback_timer.stop()

        if self._audio_player:
            self._audio_player.stop()
            self._audio_player = None

        self._rendered_audio = None
        self._progress_bar.setValue(0)
        self._progress_bar.setFormat("0:00 / 0:00")
        self._btn_stop.setEnabled(False)
        self._render_label.setText("")

        # Reset play button
        self._btn_play.setText("Play")
        self._btn_play.setEnabled(self._current_song_key in self._all_songs)
        try:
            self._btn_play.clicked.disconnect()
        except (TypeError, RuntimeError):
            pass
        self._btn_play.clicked.connect(self._on_play)

    def _on_render_error(self, error_msg: str):
        """Called when rendering fails."""
        _log.error("Render error: %s", error_msg)
        self._is_rendering = False
        self._btn_play.setText("Play")
        self._btn_play.setEnabled(True)
        self._render_label.setText(f"Render failed: {error_msg}")

    def _on_volume_changed(self, value: int):
        """Volume slider moved."""
        if self._audio_player:
            self._audio_player.volume = value / 100.0

    def _update_playback_position(self):
        """Update the progress bar during playback."""
        if self._audio_player is None or self._rendered_audio is None:
            return

        from core.sound.track_renderer import OUTPUT_SAMPLE_RATE

        pos_samples = self._audio_player.position
        pos_sec = pos_samples / OUTPUT_SAMPLE_RATE
        total_sec = self._playback_duration

        if total_sec > 0:
            progress = int((pos_sec / total_sec) * 1000)
            self._progress_bar.setValue(min(progress, 1000))

        pos_min, pos_s = divmod(int(pos_sec), 60)
        tot_min, tot_s = divmod(int(total_sec), 60)
        self._progress_bar.setFormat(f"{pos_min}:{pos_s:02d} / {tot_min}:{tot_s:02d}")

        # Check if playback finished
        if not self._audio_player.is_playing and pos_samples > 0:
            self._on_stop()

    # ═════════════════════════════════════════════════════════════════════════
    # Public API — cross-editor integration
    # ═════════════════════════════════════════════════════════════════════════

    def prepare_se(self, constant: str) -> None:
        """Warm the SE PCM cache ENTIRELY on a BACKGROUND thread — sample load,
        song parse, AND the M4A render — so NOTHING heavy ever runs on the UI
        thread (the one-time sample load and the synth render each blocked/froze
        the app there). The Battle Anims tab calls this at play-start for each
        sound the move fires; already-cached or in-flight constants are skipped.
        No Qt/UI is touched off the main thread."""
        if (not constant or constant in self._se_pcm_cache
                or constant in self._se_rendering):
            return
        if not (self._song_table and self._voicegroup_data and self._project_root):
            return
        self._se_rendering.add(constant)

        def _bg():
            pcm = None
            try:
                with self._se_lock:   # serialize: one sample-load/parse/render at a time
                    # Samples (file I/O + decode — NON-UI; skip the instruments-tab
                    # share that _ensure_samples_loaded does, which touches widgets).
                    if not self._samples_loaded:
                        from core.sound.sample_loader import load_sample_data
                        self._sample_data = load_sample_data(
                            self._project_root, load_pcm=True)
                        self._samples_loaded = True
                    if self._sample_data:
                        entry = self._song_table.by_constant(constant)
                        if entry:
                            song = self._all_songs.get(entry.label)
                            if not song:
                                from core.sound.song_parser import parse_song_file
                                import os
                                s_path = os.path.join(
                                    self._project_root, 'sound', 'songs',
                                    'midi', entry.label + '.s')
                                if os.path.isfile(s_path):
                                    song = parse_song_file(s_path)
                                    self._all_songs[entry.label] = song
                            if song:
                                from core.sound.track_renderer import render_song
                                pcm = render_song(song, self._voicegroup_data,
                                                  self._sample_data, loop_count=1)
            except Exception:
                _log.exception("SE bg prepare failed for %s", constant)
                pcm = None
            self._se_pcm_cache[constant] = pcm
            self._se_rendering.discard(constant)
            # Tell the UI thread it's ready (an on-demand audition may be waiting).
            self._se_ready.emit(constant)

        threading.Thread(target=_bg, daemon=True).start()

    def _on_se_ready(self, constant: str) -> None:
        """An SE finished rendering (UI thread). If an on-demand audition was
        waiting for it, play it now."""
        if constant and constant == self._se_pending_play:
            self._se_pending_play = None
            self.play_se_fast(constant)

    def play_se_ondemand(self, constant: str) -> bool:
        """Audition an SE on demand (the timeline's ▶ Sound button / EVENTide-style
        playback): play instantly if cached, else render in the background and play
        it the moment it's ready. Render NEVER runs on the UI thread. Returns True
        if it played immediately. Unlike play_se_fast (cache-only, for the rapid
        move playback), this one does NOT drop the first, uncached fire."""
        if not constant:
            return False
        if self.play_se_fast(constant):     # cached → played now
            self._se_pending_play = None
            return True
        self._se_pending_play = constant    # not cached: play_se_fast kicked the
        return False                        # render; _on_se_ready plays it when done

    def play_se_fast(self, constant: str) -> bool:
        """Play an SE for the Battle Anims preview from the CACHED PCM (instant,
        in sync). If it isn't cached yet, kick a background render and skip this
        fire (it'll be ready next time) — NEVER render on the UI thread. Uses ONE
        reused player (the previous SE is stopped, then the new one plays) — the
        proven single-stream pattern. A pool of concurrent sounddevice streams
        on rapid loopsewithpan fires risked a native crash; the preview only
        needs to convey the sound, not layer it."""
        pcm = self._se_pcm_cache.get(constant)
        if pcm is None:
            self.prepare_se(constant)   # not ready (or never tried) → warm it
            return False
        if len(pcm) == 0:
            return False
        try:
            from core.sound.audio_engine import AudioPlayer
            from core.sound.track_renderer import OUTPUT_SAMPLE_RATE
            from PyQt6.QtCore import QSettings
            mono = QSettings("PorySuite", "PorySuiteZ").value(
                "sound/output_mode", "Stereo") == "Mono"
            if self._se_player is None:
                self._se_player = AudioPlayer()
            self._se_player.volume = (self._vol_slider.value() / 100.0
                                      if hasattr(self, "_vol_slider") else 0.8)
            # play() stops the previous stream first, so only one is ever open.
            self._se_player.play(pcm, OUTPUT_SAMPLE_RATE, mono=mono)
            return True
        except Exception:
            _log.exception("fast SE play failed for %s", constant)
            return False

    def preview_song_by_constant(self, constant: str) -> bool:
        """Play a song by its MUS_*/SE_* constant name **without switching tabs**.

        Called from EVENTide command widgets.  Renders in a background thread
        and plays audio silently — the user stays on whatever page they're on.
        Returns True if rendering was started.
        """
        if not self._song_table or not self._voicegroup_data:
            return False
        entry = self._song_table.by_constant(constant)
        if not entry:
            return False

        # Parse the song if not already loaded
        song_label = entry.label
        song = self._all_songs.get(song_label)
        if not song:
            try:
                from core.sound.song_parser import parse_song_file
                import os
                s_path = os.path.join(
                    self._project_root, 'sound', 'songs', 'midi',
                    song_label + '.s')
                if os.path.isfile(s_path):
                    song = parse_song_file(s_path)
                    self._all_songs[song_label] = song
            except Exception:
                pass
        if not song:
            return False

        # Check deps and load samples
        if not self._check_audio_deps():
            return False
        self._ensure_samples_loaded()
        if not self._sample_data:
            return False

        # Stop any current playback
        self._playback_timer.stop()
        if self._audio_player:
            self._audio_player.stop()
            self._audio_player = None

        # Render in background thread, play when done
        vg_data = self._voicegroup_data
        sample_data = self._sample_data

        def _bg_render():
            try:
                from core.sound.track_renderer import render_song, OUTPUT_SAMPLE_RATE
                from app_info import get_settings_path
                from PyQt6.QtCore import QSettings
                _s = QSettings(get_settings_path(), QSettings.Format.IniFormat)
                _loops = int(_s.value("sound/loop_count", 2))
                audio = render_song(song, vg_data, sample_data,
                                    loop_count=_loops)
                if audio is not None and len(audio) > 0:
                    self._rendered_audio = audio
                    self._render_sample_rate = OUTPUT_SAMPLE_RATE
                    self._render_done.emit()
            except Exception as e:
                _log.error("Background preview render failed: %s", e)

        self._is_rendering = True
        self._render_thread = threading.Thread(target=_bg_render, daemon=True)
        self._render_thread.start()
        return True

    def select_song_by_constant(self, constant: str) -> bool:
        """Select (but don't play) a song by its constant name.

        Used by "Open in Sound Editor" buttons.  Returns True if found.
        """
        if not self._song_table:
            return False
        entry = self._song_table.by_constant(constant)
        if not entry:
            return False

        self._tab_widget.setCurrentIndex(0)

        for i in range(self._song_tree.topLevelItemCount()):
            item = self._song_tree.topLevelItem(i)
            if item.data(0, _ROLE_SONG_KEY) == entry.label:
                self._song_tree.setCurrentItem(item)
                self._song_tree.scrollToItem(item)
                return True
        return False

    def stop_preview(self):
        """Stop any currently playing preview.  Safe to call from anywhere."""
        self._on_stop()

    @property
    def is_playing(self) -> bool:
        """True if audio is currently playing."""
        return self._audio_player is not None and self._audio_player.is_playing

    @property
    def song_table(self):
        """Expose the song table for EVENTide integration."""
        return self._song_table

    # ═════════════════════════════════════════════════════════════════════════
    # MIDI Import
    # ═════════════════════════════════════════════════════════════════════════

    def _open_midi_import(self):
        """Open the MIDI Import wizard dialog."""
        if not self._project_root:
            return

        # Build voicegroup name list for the dialog
        vg_names = []
        if self._voicegroup_data:
            for name in sorted(self._voicegroup_data.voicegroups.keys()):
                vg = self._voicegroup_data.voicegroups[name]
                # Count non-filler slots
                non_filler = sum(
                    1 for inst in vg.instruments
                    if inst.voice_type not in (0x00,) or inst.sample_label
                )
                label = self._vg_labels.get(name, '')
                if label:
                    vg_names.append(
                        f"voicegroup{vg.number:03d} ({non_filler} instruments) — {label}")
                else:
                    vg_names.append(
                        f"voicegroup{vg.number:03d} ({non_filler} instruments)")

        from ui.dialogs.midi_import_dialog import MidiImportDialog
        dlg = MidiImportDialog(self._project_root, vg_names,
                               voicegroup_data=self._voicegroup_data,
                               parent=self)
        dlg.song_imported.connect(self._on_midi_imported)
        dlg.exec()

    def _on_midi_imported(self, constant: str):
        """Called after a MIDI was successfully imported."""
        # Reload the song table to pick up the new entry
        try:
            from core.sound.song_table_manager import load_song_table
            self._song_table = load_song_table(self._project_root)
            self._populate_song_list()

            # Select the new song
            self.select_song_by_constant(constant)

            # Mark dirty so the user sees there are unsaved changes
            self.modified.emit()
        except Exception as e:
            _log.error("Failed to reload after MIDI import: %s", e)

    def _build_vg_names(self) -> list:
        """Voicegroup name list (friendly label + instrument count) for the .s
        import / replace wizard. Shared by the Import button and right-click
        Replace so both offer the same voicegroup picker."""
        vg_names = []
        if self._voicegroup_data:
            for name in sorted(self._voicegroup_data.voicegroups.keys()):
                vg = self._voicegroup_data.voicegroups[name]
                non_filler = sum(
                    1 for inst in vg.instruments
                    if inst.voice_type not in (0x00,) or inst.sample_label
                )
                label = self._vg_labels.get(name, '')
                if label:
                    vg_names.append(
                        f"voicegroup{vg.number:03d} ({non_filler} instruments) — {label}")
                else:
                    vg_names.append(
                        f"voicegroup{vg.number:03d} ({non_filler} instruments)")
        return vg_names

    def _open_s_import(self):
        """Open the .s file import wizard dialog."""
        if not self._project_root:
            return
        from ui.dialogs.s_file_import_dialog import SFileImportDialog
        dlg = SFileImportDialog(self._project_root, self._build_vg_names(),
                                voicegroup_data=self._voicegroup_data,
                                parent=self)
        dlg.song_imported.connect(self._on_s_imported)
        dlg.exec()

    def _on_s_imported(self, constant: str):
        """Called after a .s file was successfully imported."""
        try:
            from core.sound.song_table_manager import load_song_table

            # Invalidate the parsed-song cache for this label. If a prior
            # failed import (or a stale parse) left a 0-track SongData in
            # _all_songs, the UI keeps showing that stale parse on every
            # subsequent selection because _on_song_selected only re-parses
            # when the key is missing. Drop the cached entry so the next
            # selection forces a fresh parse_song_file() against disk.
            label = constant.lower()
            self._all_songs.pop(label, None)

            self._song_table = load_song_table(self._project_root)
            self._populate_song_list()

            # Select the new song
            self.select_song_by_constant(constant)

            # Mark dirty so the user sees there are unsaved changes
            self.modified.emit()
        except Exception as e:
            _log.error("Failed to reload after .s import: %s", e)

    def _on_cleanup(self):
        """Open the Sound Cleanup dialog to find and delete orphaned audio data."""
        from ui.dialogs.sound_cleanup_dialog import SoundCleanupDialog
        dlg = SoundCleanupDialog(self._project_root, self._sample_data, parent=self)
        dlg.exec()
