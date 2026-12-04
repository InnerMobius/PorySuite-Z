# ==================================================================================================
# PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE PRIORITY
# WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
#
# Some functions in this module are part of PorySuite-Z's protected music architecture (sections 5
#   of docs/MUSIC_ARCHITECTURE.md); each one carries its own "PROTECTED MUSIC BEHAVIOR" warning.
#   Behaviour in them that looks redundant or backwards is intentional. A general bug-fix, audit,
#   data-preservation or clean-up request does NOT authorize changing them;
#   tests/test_music_architecture_contract.py checks them. The rest of this module is not covered by
#   that protection.
# ==================================================================================================
"""
Shared File Watcher — monitors project files that both PorySuite-Z and Porymap edit.

When Porymap saves a map, tileset, or layout change, this watcher detects the
file modification and emits signals so PorySuite-Z can prompt the user to reload.

Watched paths (relative to project root):
    data/maps/*/map.json         — map events, connections, header
    data/maps/*/scripts.inc      — map scripts (EVENTide)
    data/layouts/layouts.json    — layout definitions
    data/maps/map_groups.json    — map group structure
    src/data/wild_encounters.json — wild encounter tables
    src/data/heal_locations.json — heal locations (the source; the .h files
                                   are generated from it by the build)

The bridge watcher handles real-time signals from a patched Porymap, but this
file watcher serves as a safety net for stock Porymap and for cases where bridge
messages are missed (e.g., Porymap saves from File > Save rather than Ctrl+S).

Only FOLDERS are watched, never the files themselves: on Windows a Qt watch on
a file makes replacing that file fail with "Access is denied" now and then
(measured 13 of 200), and every EVENTide save replaces scripts.inc / map.json
(write a .tmp, swap it in). A change in a watched folder is answered by
comparing the modification times of the files this watcher reports.

PorySuite's own saves change these files too. An editor records what its save
wrote (``core/own_writes``), and a reported file that still holds exactly that
is dropped here, so the editor is not told to reload what it just saved. A file
changed again by anything else has different content and is still reported.
"""

import os

from PyQt6.QtCore import QObject, QFileSystemWatcher, pyqtSignal, QTimer


class SharedFileWatcher(QObject):
    """Watches shared project files for external modifications."""

    # Emitted when a map's map.json changes externally.
    # Args: map_folder (str) — e.g. "PalletTown"
    map_json_changed = pyqtSignal(str)

    # Emitted when a map's scripts.inc changes externally.
    # Args: map_folder (str)
    scripts_changed = pyqtSignal(str)

    # Emitted when data/layouts/layouts.json changes.
    layouts_changed = pyqtSignal()

    # Emitted when data/maps/map_groups.json changes.
    map_groups_changed = pyqtSignal()

    # Emitted when src/data/wild_encounters.json changes.
    wild_encounters_changed = pyqtSignal()

    # Emitted when src/data/heal_locations.json changes.
    heal_locations_changed = pyqtSignal()

    # Emitted when a sound .s file (sound/songs/midi/<label>.s) changes
    # externally — e.g. a hand-edit in a text editor. Args: label (str, the
    # song stem without ".s"). The .s files are gitignored build artifacts, so
    # an external edit must be captured back into the committed .mid source
    # (via the song-integrity sweep) or it's lost on the next clean build.
    sound_s_changed = pyqtSignal(str)
    # Emitted when sound/songs/midi/midi.cfg changes (a git pull or another
    # program rewrote it). Seen through the folder watch only: a watch on the
    # file itself would block replacing it on Windows.
    midi_cfg_changed = pyqtSignal()

    # Generic signal for any shared file change — carries the relative path.
    # This is handy for logging or showing a single "files changed" banner.
    file_changed = pyqtSignal(str)

    def __init__(self, project_dir: str, parent=None):
        super().__init__(parent)
        self._project_dir = project_dir
        self._watcher = None
        self._active = False

        # Track file modification times to avoid spurious signals
        # (QFileSystemWatcher can fire multiple times for a single save)
        self._mtimes: dict[str, float] = {}

        # Debounce: collect all changes in a short window, then emit once
        self._pending_changes: set[str] = set()
        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(500)
        self._debounce_timer.timeout.connect(self._flush_changes)

    def start(self):
        """Start watching shared project files."""
        self._active = True
        self._watcher = QFileSystemWatcher(parent=self)
        self._watcher.directoryChanged.connect(self._on_dir_changed)
        self._register_paths()

    def stop(self):
        """Stop watching."""
        self._active = False
        if self._watcher:
            self._watcher.deleteLater()
            self._watcher = None

    # The files reported, by the folder they live in (relative to the root).
    # Map folders (data/maps/<Map>) and sound .s files are handled separately.
    _FOLDER_FILES = {
        os.path.join("data", "layouts"): ("layouts.json",),
        os.path.join("data", "maps"): ("map_groups.json",),
        os.path.join("src", "data"): ("wild_encounters.json",
                                      "heal_locations.json"),
    }
    _MAP_FILES = ("map.json", "scripts.inc")

    def _maps_dir(self) -> str:
        return os.path.join(self._project_dir, "data", "maps")

    def _sound_dir(self) -> str:
        return os.path.join(self._project_dir, "sound", "songs", "midi")

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §5 first. Contracts it carries: C19.
    # What: In sound/songs/midi, reports midi.cfg and *.s files (not .mid).
    # Why: Folder watch only: a Qt watch on a file blocks replacing it on Windows (docstring;
    #   2026-11-15 note).
    # Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change
    #   made the build rebuild every song - 2026-11-15'
    def _files_of(self, dir_path: str) -> list:
        """The reported files that live directly in a watched folder."""
        norm = os.path.normcase(os.path.normpath(dir_path))
        for rel, names in self._FOLDER_FILES.items():
            full = os.path.join(self._project_dir, rel)
            if os.path.normcase(os.path.normpath(full)) == norm:
                return [os.path.join(full, n) for n in names]
        if (os.path.normcase(os.path.dirname(os.path.normpath(dir_path)))
                == os.path.normcase(os.path.normpath(self._maps_dir()))):
            return [os.path.join(dir_path, n) for n in self._MAP_FILES]
        if norm == os.path.normcase(os.path.normpath(self._sound_dir())):
            out = [os.path.join(dir_path, "midi.cfg")]
            try:
                out += [e.path for e in os.scandir(dir_path)
                        if e.is_file() and e.name.endswith(".s")]
            except OSError:
                pass
            return out
        return []

    def _watch_dir(self, dir_path: str):
        """Watch a folder and note the current times of its files."""
        if not os.path.isdir(dir_path):
            return
        if dir_path not in self._watcher.directories():
            self._watcher.addPath(dir_path)
        for f in self._files_of(dir_path):
            self._record_mtime(f)

    def _register_paths(self):
        """Register the shared FOLDERS with the QFileSystemWatcher."""
        root = self._project_dir
        for rel in self._FOLDER_FILES:
            self._watch_dir(os.path.join(root, rel))
        maps_dir = self._maps_dir()
        if os.path.isdir(maps_dir):
            for entry in os.scandir(maps_dir):
                if entry.is_dir():
                    self._watch_dir(entry.path)
        # sound/songs/midi/*.s are gitignored build artifacts regenerated from
        # the committed .mid. An EXTERNAL edit to a .s (a hand-fix in a text
        # editor) lives only in that gitignored file, so it must be captured
        # back into the .mid or it's lost on the next clean build.
        self._watch_dir(self._sound_dir())

    def _record_mtime(self, path: str):
        """Record the current mtime for a file."""
        try:
            self._mtimes[path] = os.path.getmtime(path)
        except OSError:
            self._mtimes[path] = 0

    def _on_dir_changed(self, dir_path: str):
        """A watched folder changed: report its files whose time moved, and
        start watching map folders that appeared."""
        if not self._active or not self._watcher:
            return
        if os.path.normcase(os.path.normpath(dir_path)) ==                 os.path.normcase(os.path.normpath(self._maps_dir())):
            for entry in os.scandir(dir_path):
                if entry.is_dir() and entry.path not in self._watcher.directories():
                    self._watch_dir(entry.path)
        for path in self._files_of(dir_path):
            try:
                new_mtime = os.path.getmtime(path)
            except OSError:
                continue  # deleted, or not there yet
            if new_mtime == self._mtimes.get(path, 0):
                continue
            self._mtimes[path] = new_mtime
            self._pending_changes.add(path)
            self._debounce_timer.start()

    # PROTECTED MUSIC BEHAVIOR — DO NOT REFACTOR, REPLACE, DISABLE OR CHANGE SOURCE
    # PRIORITY WITHOUT EXPLICIT PROJECT-OWNER AUTHORIZATION.
    # Read docs/MUSIC_ARCHITECTURE.md §5 first. Contracts it carries: C19-C21.
    # What: Emits midi_cfg_changed / sound_s_changed for reported changes not claimed as own writes.
    # Why: Feeds the per-song sweep and the midi.cfg settle.
    # Record: BUGS.md: 'FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change
    #   made the build rebuild every song - 2026-11-15'
    def _flush_changes(self):
        """Process all pending file changes after debounce window."""
        if not self._pending_changes:
            return

        # Looked up at call time, the same module the saving editor used.
        from core import own_writes

        changes = self._pending_changes.copy()
        self._pending_changes.clear()

        for path in changes:
            # Still exactly what one of PorySuite's own saves wrote: the
            # editor that saved it already shows it.
            if own_writes.claim(path):
                continue
            rel = os.path.relpath(path, self._project_dir).replace("\\", "/")

            # Emit generic signal
            self.file_changed.emit(rel)

            # Emit specific signals based on path
            if rel.endswith("/map.json") and rel.startswith("data/maps/"):
                parts = rel.split("/")
                if len(parts) >= 4:
                    map_folder = parts[2]
                    self.map_json_changed.emit(map_folder)

            elif rel.endswith("/scripts.inc") and rel.startswith("data/maps/"):
                parts = rel.split("/")
                if len(parts) >= 4:
                    map_folder = parts[2]
                    self.scripts_changed.emit(map_folder)

            elif rel == "data/layouts/layouts.json":
                self.layouts_changed.emit()

            elif rel == "data/maps/map_groups.json":
                self.map_groups_changed.emit()

            elif rel == "src/data/wild_encounters.json":
                self.wild_encounters_changed.emit()

            elif rel == "src/data/heal_locations.json":
                self.heal_locations_changed.emit()

            elif rel == "sound/songs/midi/midi.cfg":
                self.midi_cfg_changed.emit()

            elif rel.startswith("sound/songs/midi/") and rel.endswith(".s"):
                # A gitignored build-artifact .s was edited externally — emit the
                # song label so the main window can capture it back into the .mid.
                label = os.path.basename(rel)[:-2]   # strip ".s"
                self.sound_s_changed.emit(label)
