"""Shared audio playback helpers for PorySuite-Z.

Currently only Pokemon cries are supported. A cry is played the way the game
plays it, from the .wav the project's own cry list names (``core.cry_data``).
A species that list does not name falls back to the plain file
``<project>/sound/direct_sound_samples/cries/<slug>.wav``, where ``<slug>``
is the lowercase portion of a ``SPECIES_*`` constant (e.g. ``SPECIES_BULBASAUR``
-> ``bulbasaur.wav``, ``SPECIES_NIDORAN_F`` -> ``nidoran_f.wav``).

Music tracks (``MUS_*``) and sound effects (``SE_*``) are driven by the GBA
music engine from compiled MIDI + voicegroup instrument samples.  Those are
not directly playable on the desktop and therefore have no preview here.
"""

from __future__ import annotations

import os
from typing import Optional

import numpy as np
from PyQt6.QtCore import QBuffer, QByteArray, QObject, QUrl, pyqtSignal
from PyQt6.QtMultimedia import QMediaPlayer, QAudioOutput

from core.cry_codec import CryAudioError, read_wav, wav_from_float
from core.cry_data import cry_as_game

#: Silence played around every sound, in seconds. Qt's player stops before
#: its last ~40 ms are out, which is half of a very short cry.
_LEAD, _TAIL = 0.1, 0.3


def with_room(blob: bytes) -> bytes:
    """*blob* with silence around it for the player to lose instead of sound.
    A .wav `read_wav` cannot read is returned as it is."""
    try:
        sound, info = read_wav(blob)
    except CryAudioError:
        return blob
    return wav_from_float(np.concatenate([
        np.zeros(int(_LEAD * info.rate)), sound,
        np.zeros(int(_TAIL * info.rate))]), info.rate)


class AudioPlayer(QObject):
    """Thin wrapper around QMediaPlayer for one-shot cry/SFX playback."""

    playback_error = pyqtSignal(str)

    _instance: Optional["AudioPlayer"] = None

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._output = QAudioOutput(self)
        self._player.setAudioOutput(self._output)
        self._output.setVolume(0.9)
        self._project_root: Optional[str] = None
        self._memory: Optional[QBuffer] = None

    # ------------------------------------------------------------------ API
    @classmethod
    def instance(cls) -> "AudioPlayer":
        if cls._instance is None:
            cls._instance = AudioPlayer()
        return cls._instance

    def set_project_root(self, root: str) -> None:
        self._project_root = root or None

    def stop(self) -> None:
        self._player.stop()

    def play_wav_bytes(self, blob: bytes) -> None:
        """Play a .wav that exists only in memory."""
        self._player.stop()
        old = self._memory
        self._memory = QBuffer(self)
        self._memory.setData(QByteArray(with_room(blob)))
        self._memory.open(QBuffer.OpenModeFlag.ReadOnly)
        self._player.setSourceDevice(self._memory, QUrl("cry.wav"))
        self._player.play()
        if old is not None:
            old.deleteLater()

    # -- Cries -----------------------------------------------------------
    def cry_path_for_species(self, species_constant: str) -> Optional[str]:
        """Return the .wav path for ``SPECIES_XXX`` or None if missing."""
        if not self._project_root or not species_constant:
            return None
        if not species_constant.upper().startswith("SPECIES_"):
            slug = species_constant.lower()
        else:
            slug = species_constant[len("SPECIES_"):].lower()
        if not slug or slug in ("none", "egg"):
            return None
        candidate = os.path.join(
            self._project_root,
            "sound", "direct_sound_samples", "cries", f"{slug}.wav",
        )
        if os.path.exists(candidate):
            return candidate
        return None

    def play_cry(self, species_constant: str) -> bool:
        """Play a Pokemon cry.  Returns True if playback started."""
        if self._project_root and species_constant:
            blob = cry_as_game(self._project_root, species_constant)
            if blob:
                self.play_wav_bytes(blob)
                return True
        path = self.cry_path_for_species(species_constant)
        if not path:
            self.playback_error.emit(
                f"No cry file found for {species_constant}."
            )
            return False
        try:
            with open(path, "rb") as fh:
                blob = fh.read()
        except OSError as e:
            self.playback_error.emit(f"{path} cannot be read: {e}")
            return False
        self.play_wav_bytes(blob)
        return True


def get_audio_player() -> AudioPlayer:
    """Convenience accessor for the module-level shared player."""
    return AudioPlayer.instance()
