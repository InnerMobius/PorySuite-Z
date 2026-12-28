"""Audio maths for Pokemon cries: reading, converting and previewing them.

Nothing here touches a project. `core/cry_data.py` knows about files, and
`ui/cry_tab.py` is the editor.

WHAT THE GAME DOES WITH A CRY
A cry is 8-bit mono sound in one of two forms:

* uncompressed: one byte per sample;
* compressed: 33 bytes per 64 samples. Each block starts with one full sample,
  then every sample is the previous one plus one of 16 fixed steps. It cannot
  follow fast, hissy sounds, and what it misses is heard as noise.

The sound engine then plays it at its own rate, drawing straight lines between
samples, turned down by the volume settings and cut to 8 bits again.

WHY THE COMPRESSED FORM IS SEARCHED HERE
The project's converter (`wav2agb -c -l 1`) picks each step greedily. It
reproduces exactly any sound that is already reachable in steps. So
`dpcm_best` finds the best reachable sound and that is what gets saved in the
.wav: the build then loses nothing more, and no build rule has to change.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

import numpy as np

BLOCK = 64
BLOCK_BYTES = 33
HEADER_BYTES = 16
#: gDeltaEncodingTable
STEPS = np.array([0, 1, 4, 9, 16, 25, 36, 49,
                  -64, -49, -36, -25, -16, -9, -4, -1], dtype=np.int32)


class CryAudioError(ValueError):
    """A sound file that cannot be used, with a plain-language reason."""


# ── reading and writing .wav ────────────────────────────────────────────────

@dataclass
class WavInfo:
    rate: int
    channels: int
    bits: int
    samples: int
    floating: bool = False
    stock: bool = False
    """Has the "agbp" tag of the decomp's own sound files. Sound editors drop
    it and nothing a user imports with writes it, so a cry without it is not
    the one the game came with."""

    @property
    def seconds(self) -> float:
        return self.samples / self.rate if self.rate else 0.0


def read_wav(blob: bytes) -> tuple[np.ndarray, WavInfo]:
    """Any ordinary .wav -> mono floats in -1..1, plus what the file was."""
    if len(blob) < 12 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        raise CryAudioError("This is not a .wav file.")
    fmt = data = None
    stock = False
    pos = 12
    while pos + 8 <= len(blob):
        cid = blob[pos:pos + 4]
        size = struct.unpack_from("<I", blob, pos + 4)[0]
        body = blob[pos + 8:pos + 8 + size]
        if cid == b"fmt " and fmt is None:
            fmt = body
        elif cid == b"data" and data is None:
            data = body
        elif cid == b"agbp":
            stock = True
        pos += 8 + size + (size & 1)
    if fmt is None or len(fmt) < 16 or data is None:
        raise CryAudioError("This .wav has no sound data in it.")
    tag, channels, rate, _, align, bits = struct.unpack_from("<HHIIHH", fmt)
    if tag == 0xFFFE and len(fmt) >= 26:            # "extensible" header
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if tag not in (1, 3):
        raise CryAudioError(
            "This .wav holds compressed sound. Save it as a normal (PCM) "
            ".wav in your sound editor and import that.")
    width = bits // 8
    if channels < 1 or rate < 1 or align != width * channels:
        raise CryAudioError("This .wav's header does not make sense.")
    count = len(data) // align
    if count == 0:
        raise CryAudioError("This .wav is empty.")
    raw = data[:count * align]
    if tag == 3 and bits in (32, 64):
        x = np.frombuffer(raw, "<f4" if bits == 32 else "<f8").astype(float)
        x = np.nan_to_num(x, nan=0.0, posinf=1.0, neginf=-1.0)
    elif tag == 1 and bits == 8:
        x = (np.frombuffer(raw, np.uint8).astype(float) - 128.0) / 128.0
    elif tag == 1 and bits == 16:
        x = np.frombuffer(raw, "<i2") / 32768.0
    elif tag == 1 and bits == 24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        x = ((b[:, 0] << 8 | b[:, 1] << 16 | b[:, 2] << 24) >> 8) / 8388608.0
    elif tag == 1 and bits == 32:
        x = np.frombuffer(raw, "<i4") / 2147483648.0
    else:
        raise CryAudioError(f"{bits}-bit .wav files are not supported.")
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return x, WavInfo(rate, channels, bits, count, tag == 3, stock)


def _wav(rate: int, bits: int, raw: bytes) -> bytes:
    pad = b"\0" if len(raw) & 1 else b""
    width = bits // 8
    return (b"RIFF" + struct.pack("<I", 36 + len(raw) + len(pad)) + b"WAVE"
            + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * width,
                                    width, bits)
            + b"data" + struct.pack("<I", len(raw)) + raw + pad)


def wav_from_s8(samples: np.ndarray, rate: int) -> bytes:
    """8-bit .wav whose samples the converter reads back exactly."""
    raw = (np.asarray(samples, dtype=np.int32) + 128).astype(np.uint8)
    return _wav(rate, 8, raw.tobytes())


def wav_from_float(x: np.ndarray, rate: int) -> bytes:
    """16-bit .wav, for listening on the computer."""
    y = np.clip(np.asarray(x) * 32767.0, -32768, 32767).astype("<i2")
    return _wav(rate, 16, y.tobytes())


# ── changing the sound ──────────────────────────────────────────────────────

def _spectrum_shape(freqs: np.ndarray, cutoff: float, width: float):
    t = np.clip((freqs - (cutoff - width)) / width, 0.0, 1.0)
    return 0.5 * (1.0 + np.cos(np.pi * t))


def resample(x: np.ndarray, rate_in: int, rate_out: int) -> np.ndarray:
    """Band-limited rate change (nothing folds back as whistles)."""
    x = np.asarray(x, dtype=float)
    if rate_in == rate_out or len(x) == 0:
        return x.copy()
    g = math.gcd(rate_in, rate_out)
    unit_in, unit_out = rate_in // g, rate_out // g
    pad = int(0.03 * rate_in) + 1
    units = -(-(len(x) + 2 * pad) // unit_in)
    # Pad the front by whole units' worth of output samples, so sample 0 of
    # the result is exactly sample 0 of the input.
    front = -(-pad // unit_in) * unit_in
    units += front // unit_in + 1
    n_in, n_out = units * unit_in, units * unit_out
    buf = np.zeros(n_in)
    buf[front:front + len(x)] = x
    spec = np.fft.rfft(buf)
    half = min(rate_in, rate_out) / 2.0
    spec *= _spectrum_shape(np.fft.rfftfreq(n_in, 1.0 / rate_in),
                            half, half * 0.06)
    out = np.zeros(n_out // 2 + 1, dtype=complex)
    k = min(len(out), len(spec))
    out[:k] = spec[:k]
    y = np.fft.irfft(out, n_out) * (n_out / n_in)
    start = front // unit_in * unit_out
    return y[start:start + max(1, round(len(x) * rate_out / rate_in))]


def soften(x: np.ndarray, rate: int, cutoff: float) -> np.ndarray:
    """Roll off everything above *cutoff* Hz."""
    if cutoff <= 0 or cutoff >= rate / 2 or len(x) == 0:
        return np.asarray(x, dtype=float).copy()
    pad = int(0.03 * rate) + 1
    buf = np.concatenate([np.zeros(pad), x, np.zeros(pad)])
    spec = np.fft.rfft(buf)
    spec *= _spectrum_shape(np.fft.rfftfreq(len(buf), 1.0 / rate),
                            cutoff * 1.15, cutoff * 0.3)
    return np.fft.irfft(spec, len(buf))[pad:pad + len(x)]


def _as_heard(x: np.ndarray, rate: int) -> np.ndarray:
    """*x* with each pitch turned down as far as ears turn it down (the
    standard A curve). Deep sounds lose most: 200 Hz loses 11 dB."""
    f2 = np.fft.rfftfreq(len(x), 1.0 / rate) ** 2
    curve = 1.2589 * 12194 ** 2 * f2 ** 2 / (
        (f2 + 20.6 ** 2) * (f2 + 12194 ** 2)
        * np.sqrt((f2 + 107.7 ** 2) * (f2 + 737.9 ** 2)))
    return np.fft.irfft(np.fft.rfft(x) * curve, len(x))


def loudest(x: np.ndarray, rate: int) -> float:
    """How loud a cry seems: the level of its loudest 50 ms as ears judge it.
    Plain level is no guide, a deep rumble can have plenty and be hardly
    heard."""
    if len(x) < 2:
        return 0.0
    x = _as_heard(np.asarray(x, dtype=float), rate)
    w = min(len(x), max(1, int(rate * 0.05)))
    c = np.concatenate([[0.0], np.cumsum(np.square(x, dtype=float))])
    return float(math.sqrt(max(0.0, (c[w:] - c[:-w]).max() / w)))


def round_off(x: np.ndarray) -> np.ndarray:
    """*x* kept below full volume by rounding off what goes over, instead of
    chopping it flat. The further over, the more of the sound is rounded.
    That adds overtones, which is also what makes a deep sound heard."""
    peak = float(np.abs(x).max()) if len(x) else 0.0
    if peak <= 1.0:
        return x
    top = 0.98
    knee = max(0.3, top - (peak - 1.0))
    over = np.abs(x) - knee
    room = top - knee
    return np.where(over <= 0, x, np.sign(x) * (
        knee + room * np.tanh(np.maximum(over, 0) / room)))


def silent_edges(x: np.ndarray, rate: int, level: float = 0.012):
    """(samples of silence at the start, at the end) that can be cut."""
    loud = np.flatnonzero(np.abs(x) > level * max(1e-9, np.abs(x).max()
                                                  if len(x) else 1.0))
    if len(loud) == 0:
        return 0, 0
    keep = int(rate * 0.005)
    return (max(0, int(loud[0]) - keep),
            max(0, len(x) - 1 - int(loud[-1]) - keep))


# ── the two stored forms ────────────────────────────────────────────────────

def to_s8(x: np.ndarray) -> np.ndarray:
    return np.clip(np.round(np.asarray(x) * 128.0), -128, 127).astype(np.int32)


def _blocks(s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rows of 64 samples plus which of them are real."""
    n = len(s)
    rows = -(-n // BLOCK)
    buf = np.zeros(rows * BLOCK, dtype=np.int32)
    buf[:n] = s
    real = np.zeros(rows * BLOCK, dtype=bool)
    real[:n] = True
    return buf.reshape(rows, BLOCK), real.reshape(rows, BLOCK)


def dpcm_best(s8: np.ndarray) -> np.ndarray:
    """The closest sound to *s8* that the compressed form can hold.

    A full search (every level, every step), so nothing closer exists. The
    result has an even length: the converter drops the last sample of an odd
    one, which would click.
    """
    s = np.asarray(s8, dtype=np.int32)
    if len(s) & 1:
        s = np.append(s, s[-1])
    if len(s) == 0:
        return s
    target, real = _blocks(s)
    rows = len(target)
    levels = np.arange(-128, 128, dtype=np.int32)
    cost = np.square(target[:, :1] - levels[None, :]).astype(np.int32)
    back = np.empty((BLOCK, rows, 256), dtype=np.uint8)
    big = np.int32(1 << 30)
    for t in range(1, BLOCK):
        best = np.full((rows, 256), big, dtype=np.int32)
        pick = np.zeros((rows, 256), dtype=np.uint8)
        for i, d in enumerate(STEPS):
            d = int(d)
            lo, hi = max(0, d), min(256, 256 + d)
            cand = cost[:, lo - d:hi - d]
            view, pv = best[:, lo:hi], pick[:, lo:hi]
            better = cand < view
            np.copyto(view, cand, where=better)
            pv[better] = i
        err = np.square(target[:, t:t + 1] - levels[None, :])
        cost = best + np.where(real[:, t:t + 1], err, 0).astype(np.int32)
        back[t] = pick
    out = np.empty((rows, BLOCK), dtype=np.int32)
    level = cost.argmin(axis=1)
    idx = np.arange(rows)
    for t in range(BLOCK - 1, -1, -1):
        out[:, t] = level - 128
        if t:
            level = level - STEPS[back[t, idx, level]]
    return out.reshape(-1)[:len(s)]


def dpcm_greedy(s8: np.ndarray) -> np.ndarray:
    """What `wav2agb -c -l 1` turns *s8* into, decoded again. Used to show
    how a cry nobody has edited here sounds in the game."""
    s = np.asarray(s8, dtype=np.int32)
    if len(s) == 0:
        return s
    target, _ = _blocks(s)
    out = np.empty_like(target)
    level = target[:, 0].copy()
    out[:, 0] = level
    for t in range(1, BLOCK):
        new = level[:, None] + STEPS[None, :]
        err = np.square(target[:, t:t + 1] - new)
        err = np.where((new >= -128) & (new <= 127), err, 1 << 30)
        level = new[np.arange(len(new)), err.argmin(axis=1)]
        out[:, t] = level
    return out.reshape(-1)[:len(s)]


def rom_bytes(samples: int, compressed: bool) -> int:
    """Room the built cry takes, header and 4-byte alignment included."""
    if compressed:
        full, rest = divmod(samples, BLOCK)
        n = full * BLOCK_BYTES + (1 + rest // 2 if rest else 0)
    else:
        n = samples
    return (HEADER_BYTES + n + 3) & ~3


# ── what the player hears ───────────────────────────────────────────────────

@dataclass(frozen=True)
class EngineParams:
    """Settings the game's sound engine plays cries with."""
    rate: int = 13379
    master_volume: int = 12
    cry_volume: int = 120
    max_ticks: int = 140

    @property
    def scale(self) -> float:
        envelope = ((self.master_volume + 1) * 255) >> 4
        track = ((self.cry_volume * 64) >> 5) * 128 >> 8
        channel = min(255, (127 * 128 * track) >> 14)
        return max(1, (envelope * channel) >> 8) / 256.0

    @property
    def max_seconds(self) -> float:
        return self.max_ticks / 59.7275


def play_through_engine(samples: np.ndarray, rate: int, p: EngineParams,
                        coarse: bool = True) -> np.ndarray:
    """*samples* (-128..127) as the game outputs them, scaled back so that
    full volume is 1.0. coarse=False leaves out the cut to 8 bits."""
    s = np.asarray(samples, dtype=float)
    if len(s) < 2:
        return np.zeros(1)
    n = int((len(s) - 1) * p.rate / rate)
    n = max(1, min(n, int(p.max_seconds * p.rate)))
    y = np.interp(np.arange(n) * (rate / p.rate), np.arange(len(s)), s)
    k = p.scale
    if coarse:
        y = (np.floor(y * k) + 0.5) / k
    return y / 128.0


def for_listening(sound: np.ndarray, p: EngineParams) -> bytes:
    """A .wav of what the game outputs, as loud as the game puts it out. Its
    steps are kept: the console does not smooth between samples, and the
    computer's player would."""
    n = int(len(sound) * 48000 / p.rate)
    return wav_from_float(
        sound[np.arange(n) * p.rate // 48000] * p.scale, 48000)


# ── one finished cry ────────────────────────────────────────────────────────

@dataclass
class CrySettings:
    """How a source sound becomes the cry in the game."""
    rate: int = 13379
    compressed: bool = True
    gain_db: float = 0.0
    trim_start_ms: int = 0
    trim_end_ms: int = 0
    fade_out_ms: int = 0
    soften_hz: int = 0


@dataclass
class CryBuild:
    settings: CrySettings
    samples: np.ndarray
    rate: int
    size: int
    preview: np.ndarray = field(repr=False)
    noise_db: float = 99.0
    """How far the added noise sits below the cry. Higher is cleaner."""
    highs: float = 1.0
    """Share of the cry's high sounds (2 kHz and up) that is left."""
    rounded_db: float = 0.0
    """How far the volume goes past full, and so is rounded off."""
    seconds: float = 0.0
    cut_off: float = 0.0
    """Seconds at the end the game never plays."""

    def wav(self) -> bytes:
        return wav_from_s8(self.samples, self.rate)


def prepare(x: np.ndarray, rate: int, s: CrySettings) -> np.ndarray:
    """Trim, volume, soften and fade, still at the source's own rate. Can
    go past full volume: see `round_off`."""
    a = int(rate * max(0, s.trim_start_ms) / 1000)
    b = len(x) - int(rate * max(0, s.trim_end_ms) / 1000)
    if b - a < 2:
        raise CryAudioError("The trim settings cut away the whole cry.")
    y = np.asarray(x[a:b], dtype=float) * 10 ** (s.gain_db / 20.0)
    y = soften(y, rate, s.soften_hz)
    fade = min(len(y), int(rate * max(0, s.fade_out_ms) / 1000))
    if fade > 1:
        y[-fade:] *= np.linspace(1.0, 0.0, fade)
    return y


def _db(signal: float, noise: float) -> float:
    if noise <= 1e-12:
        return 99.0
    if signal <= 1e-12:
        return 0.0
    return min(99.0, 10 * math.log10(signal / noise))


def build(x: np.ndarray, rate: int, s: CrySettings,
          p: EngineParams) -> CryBuild:
    y = prepare(x, rate, s)
    full = resample(y, rate, s.rate)
    z = round_off(full)
    s8 = to_s8(z)
    samples = dpcm_best(s8) if s.compressed else s8
    heard = play_through_engine(samples, s.rate, p)
    ideal = play_through_engine(z * 128.0, s.rate, p, coarse=False)
    n = min(len(heard), len(ideal))
    noise = float(np.square(heard[:n] - ideal[:n]).sum())
    want = resample(y, rate, p.rate)
    shrunk = play_through_engine(full * 128.0, s.rate, p, coarse=False)
    m = min(len(want), len(shrunk))

    highs = 1.0
    if m > 1:
        # Only what still follows the original counts. A low rate also makes
        # false high sounds of its own.
        top = np.fft.rfftfreq(m, 1.0 / p.rate) >= 2000
        whole, got = np.fft.rfft(want[:m]), np.fft.rfft(shrunk[:m])[top]
        wanted = whole[top]
        energy = float((np.abs(wanted) ** 2).sum())
        if energy > 0.01 * float((np.abs(whole) ** 2).sum()):
            alike = float((wanted.conj() * got).real.sum()) / energy
            highs = min(1.0, max(0.0, alike))
    seconds = len(samples) / s.rate
    return CryBuild(
        settings=s, samples=samples, rate=s.rate,
        size=rom_bytes(len(samples), s.compressed), preview=heard,
        noise_db=_db(float(np.square(ideal[:n]).sum()), noise),
        highs=highs,
        rounded_db=20 * math.log10(max(1.0, float(np.abs(full).max()))),
        seconds=seconds,
        cut_off=max(0.0, seconds - p.max_seconds))


def loud_words(level: float, typical: float) -> str:
    """*level* and *typical* as `loudest` gives them."""
    share = level / typical
    if share < 0.6:
        return "Much quieter than a stock cry"
    if share < 0.8:
        return "A little quiet"
    if share > 1.4:
        return "Louder than a stock cry"
    return "Like a stock cry"


def bright_words(kept: float) -> str:
    if kept >= 0.9:
        return "Full"
    if kept >= 0.6:
        return "A little dull"
    if kept >= 0.35:
        return "Dull"
    return "Very dull"


def noise_words(db: float) -> str:
    if db >= 24:
        return "Very clean"
    if db >= 18:
        return "Clean"
    if db >= 14:
        return "Some noise"
    return "Noisy"
